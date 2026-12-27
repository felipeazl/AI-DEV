from __future__ import annotations
from support.apply_support import WorktreeSupport
import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from support.apply_support import load_aidw, make_sandbox, run_aidw


class Phase5AdaptersAndT3Test(WorktreeSupport, unittest.TestCase):
    """Plan v4 (F5): host detection, SessionStart T3 hook, worktree guard (snapshot/check), provider adapters
    (Claude, Codex, Gemini), cross-provider executor outside T3, Gemini CLI extension install/uninstall,
    t3-capabilities.json autoload and record --host t3 --t3-task."""

    def test_host_detection_and_session_start_hook(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            run_aidw(root, "apply")
            clean_env = {"T3CODE_THREAD_ID": None, "CLAUDE_CODE_ENTRYPOINT": None, "CLAUDECODE": None,
                         "CODEX_THREAD_ID": None, "GEMINI_CLI": None, "GEMINI_SESSION_ID": None}

            p_t3 = run_aidw(root, "host", env_extra={**clean_env, "T3CODE_THREAD_ID": "th-1", "CLAUDECODE": "1",
                                                     "CLAUDE_CODE_ENTRYPOINT": "t3-code"})
            self.assertEqual(p_t3.returncode, 0, p_t3.stderr)
            self.assertEqual(json.loads(p_t3.stdout),
                             {"host": "t3-code", "provider": "claude", "surface": "t3-code", "thread": "th-1"})

            p_cc = run_aidw(root, "host", env_extra={**clean_env, "CLAUDECODE": "1", "CLAUDE_CODE_ENTRYPOINT": "cli"})
            self.assertEqual(json.loads(p_cc.stdout), {"host": "claude-code", "provider": "claude", "surface": "cli"})

            p_cx = run_aidw(root, "host", env_extra={**clean_env, "CODEX_THREAD_ID": "cx-1"})
            self.assertEqual(json.loads(p_cx.stdout)["provider"], "codex")

            p_gm = run_aidw(root, "host", env_extra={**clean_env, "GEMINI_CLI": "1"})
            self.assertEqual((json.loads(p_gm.stdout)["host"], json.loads(p_gm.stdout)["provider"]), ("gemini", "gemini"))

            p_ag = run_aidw(root, "host", env_extra={**clean_env, "TERM_PROGRAM": "antigravity"})
            self.assertEqual((json.loads(p_ag.stdout)["host"], json.loads(p_ag.stdout)["provider"]),
                             ("antigravity", "gemini"))

            # SessionStart hook: injects T3 host line inside T3 Code, nothing outside T3 Code
            payload = json.dumps({"hook_event_name": "SessionStart", "source": "startup", "session_id": "s-new"})
            env_in = {**os.environ, "T3CODE_THREAD_ID": "th-1", "CLAUDE_CODE_ENTRYPOINT": "t3-code"}
            hook_in = subprocess.run([sys.executable, str(root / "aidw_guard.py")], input=payload, cwd=root,
                                     env=env_in, capture_output=True, text=True)
            self.assertEqual(hook_in.returncode, 0)
            ctx_line = json.loads(hook_in.stdout)["hookSpecificOutput"]["additionalContext"]
            self.assertIn("AiDW host: T3 Code", ctx_line)
            self.assertIn("t3-capabilities.json", ctx_line)

            env_out = {k: v for k, v in os.environ.items()
                       if k not in ("T3CODE_THREAD_ID", "CLAUDE_CODE_ENTRYPOINT")}
            hook_out = subprocess.run([sys.executable, str(root / "aidw_guard.py")], input=payload, cwd=root,
                                      env=env_out, capture_output=True, text=True)
            self.assertEqual((hook_out.returncode, hook_out.stdout.strip()), (0, ""), "silent outside T3 Code")

    def test_guard_snapshot_and_check_catches_edits(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            wt_dir = Path(tmp).resolve() / "repo"
            wt_dir.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=wt_dir, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=wt_dir, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=wt_dir, check=True)
            (wt_dir / "app.txt").write_text("v1\n", encoding="utf-8")
            subprocess.run(["git", "add", "app.txt"], cwd=wt_dir, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=wt_dir, check=True)
            demand = root / "contexts" / "exemplo" / "demandas" / "us-55"
            demand.mkdir(parents=True)

            snap = run_aidw(root, "guard", "snapshot", "--worktree", str(wt_dir), "--demand", str(demand), "--json")
            self.assertEqual(snap.returncode, 0, snap.stdout + snap.stderr)
            self.assertTrue(json.loads(snap.stdout)["ok"])

            ok = run_aidw(root, "guard", "check", "--worktree", str(wt_dir), "--demand", str(demand), "--json")
            self.assertEqual(ok.returncode, 0)
            self.assertEqual(json.loads(ok.stdout)["changed"], False)

            (wt_dir / "app.txt").write_text("v2 edited by reviewer\n", encoding="utf-8")
            bad = run_aidw(root, "guard", "check", "--worktree", str(wt_dir), "--demand", str(demand), "--json")
            self.assertEqual(bad.returncode, 1)
            data = json.loads(bad.stdout)
            self.assertEqual((data["changed"], data["state"]), (True, "agent_wrote"))

            # Two snapshots at the same time keep both labels; a label never falls back to another one's snapshot.
            aidw = load_aidw(root)
            from concurrent.futures import ThreadPoolExecutor

            with ThreadPoolExecutor(2) as pool:
                list(pool.map(lambda name: aidw.guard_snapshot(wt_dir, demand, label=name), ("first", "second")))
            for name in ("first", "second"):
                self.assertTrue(aidw.guard_check(wt_dir, demand, label=name)["ok"], name)
            missing = aidw.guard_check(wt_dir, demand, label="never-snapshotted")
            self.assertEqual((missing["ok"], missing.get("changed")), (False, None))
            self.assertFalse(missing["ok"], "must not reuse another label's snapshot")

    def test_provider_adapter_contracts_claude_codex_gemini(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            self.assertEqual(run_aidw(root, "apply").returncode, 0)
            aidw = load_aidw(root)
            cfg, catalog = aidw.load_config(), aidw.load_catalog()
            rep = aidw.Report(quiet=True)
            ctx = aidw.load_context(cfg, rep)
            resolved = aidw.resolve(cfg, catalog, ctx, aidw.available_skills(ctx, rep), rep)
            servers = aidw.resolve_mcp(cfg, rep)
            demand = root / "contexts" / "exemplo" / "demandas" / "us-70"
            demand.mkdir(parents=True)
            (demand / "task.md").write_text("Review E1.\n", encoding="utf-8")
            ns = argparse.Namespace(demand=str(demand), max_turns=None, timeout=60)

            # Claude adapter: read-only denies Edit/Write; coder allows them; parses stream-json result
            c_rev, _, _ = aidw.build_claude_cmd(resolved["reviewer"], "reviewer", resolved["reviewer"]["model"],
                                                "high", "review", ns, ctx, cfg, servers, exe="claude")
            self.assertIn("--disallowedTools", c_rev)
            self.assertIn("--effort", c_rev)
            c_dev, _, _ = aidw.build_claude_cmd(resolved["coder"], "coder", resolved["coder"]["model"],
                                                "high", "code", ns, ctx, cfg, servers, exe="claude")
            self.assertNotIn("--disallowedTools", c_dev)
            self.assertNotIn("--strict-mcp-config", c_dev)
            task = demand / "mcp-task.md"
            ns.task = str(task)
            for task_text, strict in (("AiDW-MCP: none\nResearch.\n", True),
                                      ("AiDW-MCP: context7\nResearch.\n", False),
                                      ("Research.\nAiDW-MCP: none\n", False),
                                      ("AiDW-MCP: none\nAiDW-MCP: none\nResearch.\n", False)):
                task.write_text(task_text, encoding="utf-8")
                cmd, _, _ = aidw.build_claude_cmd(resolved["coder"], "coder", resolved["coder"]["model"],
                                                   "high", "code", ns, ctx, cfg, servers, exe="claude")
                self.assertEqual("--strict-mcp-config" in cmd, strict, task_text)
            ns.task = str(demand / "missing.md")
            missing, _, _ = aidw.build_claude_cmd(resolved["coder"], "coder", resolved["coder"]["model"],
                                                  "high", "code", ns, ctx, cfg, servers, exe="claude")
            self.assertNotIn("--strict-mcp-config", missing)
            c_out = aidw.parse_claude_output(
                json.dumps({"type": "result", "is_error": False, "result": 'ok\n{"state": "review_approved"}',
                            "num_turns": 4, "duration_ms": 5000, "total_cost_usd": 0.12,
                            "usage": {"input_tokens": 100, "cache_creation_input_tokens": 50,
                                      "cache_read_input_tokens": 200, "output_tokens": 80}}) + "\n",
                "", 0, 5)
            self.assertEqual((c_out["ok"], c_out["tokens_in"], c_out["tokens_out"], c_out["turns"]),
                             (True, 350, 80, 4))

            # Codex adapter: read-only uses `-s read-only` plus approval_policy never; coder uses `-s workspace-write`;
            # `-C` and the working directory follow the worktree when informed; parses JSONL
            codex_model = {"model_id": "gpt-6.2-sol", "name": "GPT Sol", "efforts": ["low", "medium", "high"]}
            ns_wt = argparse.Namespace(demand=str(demand), max_turns=None, timeout=60, worktree=str(demand.parent),
                                       task=str(demand / "task.md"))
            x_rev, x_in, x_last = aidw.build_codex_cmd(resolved["reviewer"], "reviewer", codex_model,
                                                       "high", "review", ns_wt, ctx, cfg, servers, exe="codex")
            self.assertEqual(x_rev[x_rev.index("-s") + 1], "read-only")
            self.assertIn('approval_policy="never"', x_rev)
            self.assertEqual(x_rev[x_rev.index("-C") + 1], str(demand.parent.resolve()))
            self.assertIn("You cannot write files", x_in)
            self.assertIn("vertexaisearch.cloud.google.com", x_in)
            x_dev, x_dev_in, _ = aidw.build_codex_cmd(resolved["coder"], "coder", codex_model,
                                                      "high", "code", ns_wt, ctx, cfg, servers, exe="codex")
            self.assertEqual(x_dev[x_dev.index("-s") + 1], "workspace-write")
            self.assertNotIn("You cannot write files", x_dev_in)
            x_out = aidw.parse_codex_output(
                "\n".join([
                    json.dumps({"type": "thread.started", "thread_id": "t-1"}),
                    json.dumps({"type": "turn.completed", "usage": {"input_tokens": 500, "output_tokens": 120,
                                                                    "reasoning_output_tokens": 30}}),
                    json.dumps({"item": {"type": "agent_message", "text": 'done\n{"state": "review_approved"}'}}),
                ]), "", 0, 8, x_last)
            self.assertEqual((x_out["ok"], x_out["tokens_in"], x_out["tokens_out"], x_out["turns"]),
                             (True, 500, 150, 1))

            # Antigravity adapter: `agy` stream-json, deny settings and temp prompt file; writing roles refused
            gem_model = {"model_id": "gemini-4-neon-medium", "name": "Gemini Neon", "efforts": ["low", "medium", "high"]}
            g_rev, g_in, g_file = aidw.build_gemini_cmd(resolved["reviewer"], "reviewer", gem_model,
                                                       "medium", "review", ns_wt, ctx, cfg, servers, exe="agy")
            self.assertEqual(g_rev[0], "agy")
            self.assertEqual(g_rev[g_rev.index("--model") + 1], "gemini-4-neon-medium")
            self.assertEqual(g_rev[g_rev.index("--output-format") + 1], "stream-json")
            self.assertEqual(g_rev[g_rev.index("--print-timeout") + 1], "60s")
            self.assertEqual(g_rev[g_rev.index("--settings") + 1],
                             '{"permissions":{"deny":["write_file(*)","command(*)"]}}')
            self.assertNotIn("--mode", g_rev)
            self.assertNotIn("--effort", g_rev)
            self.assertNotIn("--approval-mode", g_rev)
            instruction = next(a for a in g_rev if a.startswith("-p="))
            self.assertIn(g_file.name, instruction)
            self.assertIn(str(demand), str(g_file.parent))
            self.assertIn("# Agent definition", g_in)
            self.assertIn("You cannot write files", g_in)
            self.assertIn("Review E1.", g_in)
            with self.assertRaises(ValueError):
                aidw.build_gemini_cmd(resolved["coder"], "coder", gem_model, "medium", "code",
                                      ns_wt, ctx, cfg, servers, exe="agy")
            g_out = aidw.parse_gemini_output("\n".join([
                json.dumps({"event": "step_update", "step_update": {
                    "state": "DONE", "step_type": "agent_response",
                    "usage": {"input_tokens": 1000, "cache_read_tokens": 400, "output_tokens": 200,
                              "thinking_tokens": 50}}}),
                json.dumps({"event": "result", "result": {
                    "status": "SUCCESS", "response": 'all good\n{"state": "review_approved"}',
                    "usage": {"input_tokens": 1000, "cache_read_tokens": 400, "output_tokens": 200},
                    "denied_actions": ["command(git status)"]}}),
            ]), "", 0, 6)
            self.assertEqual((g_out["ok"], g_out["tokens_in"], g_out["tokens_out"], g_out["denials"]),
                             (True, 1400, 200, ["command(git status)"]))

    def test_cross_provider_executor_and_read_only_guard(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            self.assertEqual(run_aidw(root, "apply").returncode, 0)
            aidw = load_aidw(root)
            wt_dir = Path(tmp).resolve() / "wt-repo"
            wt_dir.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=wt_dir, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=wt_dir, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=wt_dir, check=True)
            (wt_dir / "file.cs").write_text("class A {}\n", encoding="utf-8")
            subprocess.run(["git", "add", "file.cs"], cwd=wt_dir, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=wt_dir, check=True)
            demand = root / "contexts" / "exemplo" / "demandas" / "us-71"
            demand.mkdir(parents=True)
            task = demand / "task-reviewer-e1.md"
            task.write_text("Review E1.\n", encoding="utf-8")

            (demand / "routes.json").write_text(json.dumps({
                "active": {"reviewer": {"provider": "antigravity", "method": "cli", "model_id": "gemini-4-neon",
                                        "effort": "high", "delivery": "", "kind": "default", "level": "standard",
                                        "signals": []}},
                "history": [],
            }), encoding="utf-8")
            events = [
                {"event": "step_update", "step_update": {
                    "state": "ACTIVE", "step_type": "tool", "tool_name": "search_web",
                    "tool_info": {"parameters": {"query": "python release notes"}}}},
                {"event": "step_update", "step_update": {
                    "state": "DONE", "step_type": "agent_response",
                    "usage": {"input_tokens": 800, "cache_read_tokens": 200, "output_tokens": 150}}},
                {"event": "result", "result": {
                    "status": "SUCCESS", "response": 'Looks clean.\n{"state": "review_approved"}',
                    "usage": {"input_tokens": 800, "cache_read_tokens": 200, "output_tokens": 150},
                    "denied_actions": []}},
            ]
            args = argparse.Namespace(provider="antigravity", agent="reviewer", model="gemini-4-neon", effort="high",
                                      task=str(task), demand=str(demand), worktree=str(wt_dir), label="e1-r1",
                                      max_turns=None, timeout=60)
            cfg, catalog = aidw.load_config(), aidw.load_catalog()
            seen_cmds, seen_live = [], []

            def fake_stream(cmd, *, cwd, text, env, timeout, on_line, on_beat):
                seen_cmds.append((cmd, Path(cwd), text))
                prompt_files = list(demand.glob(".prompt-*"))
                self.assertEqual(len(prompt_files), 1)
                self.assertIn("# Agent definition", prompt_files[0].read_text(encoding="utf-8"))
                self.assertIn("Review E1.", prompt_files[0].read_text(encoding="utf-8"))
                for event in events:
                    on_line(json.dumps(event) + "\n")
                seen_live.append(json.loads(next(demand.glob("worker-live-*.json")).read_text(encoding="utf-8")))
                on_beat()
                return "\n".join(json.dumps(event) for event in events) + "\n", "", 0

            tests_globals = aidw.run_gemini.__globals__
            buf = io.StringIO()
            with mock.patch.object(aidw.shutil, "which", return_value="agy"), \
                 mock.patch.dict(tests_globals, {"run_streaming": fake_stream}), \
                 contextlib.redirect_stdout(buf):
                rc = aidw.delegate(cfg, catalog, args)
            out = json.loads(buf.getvalue())
            self.assertEqual((rc, out["provider"], out["model"], out["state"], out["tokens_in"], out["tokens_out"]),
                             (0, "antigravity", "gemini-4-neon", "review_approved", 1000, 150))
            self.assertFalse(out["guard"]["changed"])
            cmd, cwd, stdin_text = seen_cmds[0]
            self.assertEqual(cmd[0], "agy")
            self.assertEqual(cwd, demand.resolve())
            self.assertEqual(stdin_text, "")
            self.assertIn("--add-dir", cmd)
            self.assertEqual(seen_live[0]["provider"], "antigravity")
            self.assertEqual(seen_live[0]["tokens"], 1150)
            self.assertEqual(seen_live[0]["action"], {"kind": "web", "target": "python release notes"})
            self.assertEqual(list(demand.glob(".prompt-*")), [])
            self.assertEqual(list(demand.glob("worker-live-*")), [])
            self.assertIn("gemini-4-neon", (demand / "metrics.md").read_text(encoding="utf-8"))
            runs = [json.loads(x) for x in (demand / "worker-runs.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual((runs[-1]["provider"], runs[-1]["ok"], runs[-1]["state"]),
                             ("antigravity", True, "review_approved"))

            # A valid state for another role cannot be accepted as this review's result.
            def invalid_stream(cmd, **kw):
                stdout, stderr, code = fake_stream(cmd, **kw)
                return stdout.replace("review_approved", "implementation_complete"), stderr, code

            invalid_buf = io.StringIO()
            with mock.patch.object(aidw.shutil, "which", return_value="agy"), \
                 mock.patch.dict(tests_globals, {"run_streaming": invalid_stream}), \
                 contextlib.redirect_stdout(invalid_buf):
                invalid_rc = aidw.delegate(cfg, catalog, args)
            invalid = json.loads(invalid_buf.getvalue())
            self.assertEqual((invalid_rc, invalid["state"], invalid["is_error"]), (1, "environment_blocked", True))
            self.assertIsNone(invalid["output"])
            self.assertIn("Invalid agent output", invalid["error"])
            self.assertIn("implementation_complete", Path(invalid["result_file"]).read_text(encoding="utf-8"))

            # If a read-only cross-provider agent edits the worktree, the guard overrides state to `agent_wrote`
            def fake_stream_dirty(cmd, **kw):
                (wt_dir / "file.cs").write_text("class A { /* oops */ }\n", encoding="utf-8")
                return fake_stream(cmd, **kw)

            buf2 = io.StringIO()
            dirty_args = argparse.Namespace(**{**vars(args), "label": "e1-r2"})
            with mock.patch.object(aidw.shutil, "which", return_value="agy"), \
                 mock.patch.dict(tests_globals, {"run_streaming": fake_stream_dirty}), \
                 contextlib.redirect_stdout(buf2):
                rc2 = aidw.delegate(cfg, catalog, dirty_args)
            out2 = json.loads(buf2.getvalue())
            self.assertEqual((rc2, out2["state"], out2["guard"]["changed"]), (1, "agent_wrote", True))

    def test_gemini_extension_install_uninstall_and_t3_record(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            gem_home = root.parent / "gemini-home"
            gem_home.mkdir(parents=True)
            (gem_home / "models_cache.json").write_text(json.dumps({
                "models": ["gemini-4-carbon", "gemini-4-neon", "gemini-helium", "gemini-4-hydrogen"]
            }), encoding="utf-8")

            # Install the Antigravity plugin
            inst = run_aidw(root, "install", "--provider", "gemini")
            self.assertEqual(inst.returncode, 0, inst.stdout + inst.stderr)
            ext = root.parent / "antigravity-plugins" / "aidw"
            self.assertEqual(json.loads((ext / "plugin.json").read_text(encoding="utf-8"))["name"], "aidw")
            mcp = json.loads((ext / "mcp_config.json").read_text(encoding="utf-8"))["mcpServers"]
            self.assertIn("playwright", mcp)
            self.assertFalse([k for k, s in mcp.items() if "command" not in s and "serverUrl" not in s])
            entry = (ext / "skills" / "aidw" / "SKILL.md").read_text(encoding="utf-8")
            for own in ("invoke_subagent", "route.subagent_model", "Antigravity's own models", "Gemini (Antigravity)", "/aidw-done"):
                self.assertIn(own, entry)
            for foreign in ("native Claude Code subagents", "spawn_agent", "AskUserQuestion", "Skill tool", "$aidw"):
                self.assertNotIn(foreign, entry)
            rules = ext / "skills" / "aidw" / "reference" / "context-rules.md"
            self.assertIn(rules.as_posix(), entry, "the entry skill must send the chat to the moved rules")
            self.assertIn("# Policies", rules.read_text(encoding="utf-8"))
            self.assertNotIn("# Policies", entry)
            for skill in (ext / "skills").glob("*/SKILL.md"):
                self.assertLess(skill.stat().st_size, 24_000, f"Antigravity cuts {skill.parent.name}")
            coder = (ext / "agents" / "aidw-coder.md").read_text(encoding="utf-8")
            self.assertIn("name: aidw-coder\n", coder)
            self.assertIn("  - edit_file\n", coder)
            self.assertNotIn("  - edit_file\n", (ext / "agents" / "aidw-explorer.md").read_text(encoding="utf-8"))
            self.assertEqual(len(list((ext / "agents").glob("*.md"))), 5, "planner and reviewer stay in chat")
            self.assertTrue((ext / "agents" / "aidw-qa.md").is_file(), "QA data and automated runs are delegated")
            for inline_role in ("planner", "reviewer", "qa"):
                self.assertTrue((ext / "skills" / "aidw" / "roles" / f"{inline_role}.md").is_file())

            # Outside T3, the reviewer runs as a native Claude subagent.
            (root / "aidw.config.toml").write_text(
                '[ui]\nlanguage = "en"\n[workspace]\nproject_dirs = []\n'
                '[execution]\nprofile = "work"\nproviders = ["claude", "gemini"]\n', encoding="utf-8")
            wt = self
            clean_env = {"T3CODE_THREAD_ID": None, "CLAUDE_CODE_ENTRYPOINT": None}
            p_rt = run_aidw(root, "route", "--role", "reviewer", "--host", "claude-code", "--chat-provider", "claude",
                            "--no-save", "--json", env_extra=clean_env)
            self.assertEqual(p_rt.returncode, 0, p_rt.stdout + p_rt.stderr)
            rt_out = json.loads(p_rt.stdout)
            self.assertEqual((rt_out["provider"], rt_out["model_id"], rt_out["method"]),
                             ("claude", "sonnet", "native"))

            # Inside T3, saving t3-capabilities.json in state_dir auto-loads without --capabilities
            state_dir = root / "contexts" / "exemplo" / "demandas"
            state_dir.mkdir(parents=True, exist_ok=True)
            (state_dir / "t3-capabilities.json").write_text(json.dumps({
                "providers": [
                    {"provider": "claudeAgent", "providerInstanceId": "claudeAgent", "canRunChildTask": True,
                     "models": [{"id": "opus"}, {"id": "sonnet"}, {"id": "haiku"}]},
                    {"providerInstanceId": "opencode", "canRunChildTask": True,
                     "models": [{"id": "opencode-go/deepseek-v4.1-flash", "options": [{"id": "variant", "values": ["high"]}]}]},
                    {"provider": "antigravity", "providerInstanceId": "antigravity", "canRunChildTask": True,
                     "models": [{"id": "gemini-4.5-carbon"}, {"id": "gemini-4.5-neon"}, {"id": "gemini-4.5-hydrogen"}]},
                ]
            }), encoding="utf-8")
            p_t3 = run_aidw(root, "route", "--role", "coder", "--host", "t3-code", "--chat-provider", "claude",
                            "--no-save", "--json")
            t3_out = json.loads(p_t3.stdout)
            self.assertEqual((t3_out["provider"], t3_out["model_id"], t3_out["method"]),
                             ("opencode", "opencode-go/deepseek-v4.1-flash", "t3"))

            # `record --host t3 --t3-task --provider gemini` formats header with provider and never estimates tokens
            demand = state_dir / "us-88"
            demand.mkdir(parents=True)
            code, rec = wt.aidw_json(root, "record", "--agent", "reviewer", "--provider", "gemini",
                                     "--model", "gemini-4.5-neon", "--effort", "high", "--host", "t3",
                                     "--t3-task", "t3-task-42", "--demand", str(demand), "--label", "e1-r1",
                                     "--state", "review_approved")
            self.assertEqual(code, 0, rec)
            self.assertEqual(rec["header"], "## Reviewer - gemini-4.5-neon High")
            self.assertIn("no usage reported", rec["resumo"])
            self.assertIn("t3:t3-task-42", rec["resumo"])

            # Uninstall Gemini extension cleanly
            uninst = run_aidw(root, "uninstall", "--provider", "gemini")
            self.assertEqual(uninst.returncode, 0, uninst.stdout + uninst.stderr)
            self.assertFalse(ext.exists(), "Gemini extension removed cleanly")

    def test_t3_antigravity_options_missing_action_and_autofetch(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            (root / "aidw.config.toml").write_text(
                '[ui]\nlanguage = "en"\n[workspace]\nproject_dirs = []\n'
                '[execution]\nprofile = "work"\nproviders = ["claude", "gemini", "codex"]\n', encoding="utf-8")
            state_dir = root / "contexts" / "exemplo" / "demandas"
            demand = state_dir / "us-99"
            demand.mkdir(parents=True)
            caps_payload = {
                "providers": [
                    {"providerInstanceId": "claudeAgent", "driverKind": "claudeAgent", "canRunChildTask": True,
                     "models": [{"id": "claude-opus-5-5", "options": [{"id": "effort", "values": ["low", "medium", "high", "ultrathink"]}]},
                                {"id": "claude-sonnet-5-5", "options": [{"id": "effort", "values": ["low", "medium", "high"]}]},
                                {"id": "claude-haiku-5-5", "options": [{"id": "effort", "values": ["low", "medium", "high"]}]}]},
                    {"providerInstanceId": "opencode", "driverKind": "opencode", "canRunChildTask": True,
                     "models": [
                         {"id": "opencode-go/deepseek-v4.1-flash", "options": [{"id": "variant", "values": ["high"]}]},
                         {"id": "claude-opus-5-5"},
                         {"id": "claude-sonnet-5-5"},
                     ]},
                ]
            }
            caps_file = state_dir / "t3-capabilities.json"
            caps_file.write_text(json.dumps(caps_payload), encoding="utf-8")
            t3_env_no_bridge = {"T3CODE_THREAD_ID": "t-1", "CLAUDE_CODE_ENTRYPOINT": "t3-code", "CLAUDECODE": "1"}

            # 1. OpenCode Go + Claude T3 options + chat_only + native vs T3: stdout lines
            p_mod = run_aidw(root, "models", "--json", env_extra=t3_env_no_bridge)
            self.assertEqual(p_mod.returncode, 0, p_mod.stdout + p_mod.stderr)
            providers_mod = json.loads(p_mod.stdout)["providers"]
            cl = providers_mod["claude"]
            self.assertEqual((cl["tiers"]["top"]["model_id"], cl["tiers"]["mid"]["model_id"],
                              cl["tiers"]["fast"]["model_id"]),
                             ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"))
            self.assertEqual(cl["unknown_families"], {})
            opencode = providers_mod["opencode"]
            self.assertEqual(opencode["effort_option"], "variant")
            self.assertEqual(opencode["tiers"]["fast"]["model_id"], "opencode-go/deepseek-v4.1-flash")
            self.assertEqual(opencode["tiers"]["fast"].get("variant"), "high")

            # Delegated roles use OpenCode Go Flash High through T3.
            for cl_role, exp_alias in (("qa", "opencode-go/deepseek-v4.1-flash"), ("explorer", "opencode-go/deepseek-v4.1-flash")):
                qa_args = ("--qa-task", "automated") if cl_role == "qa" else ()
                p_cl_j = run_aidw(root, "route", "--role", cl_role, *qa_args, "--demand", str(demand), "--no-save", "--json",
                                  env_extra=t3_env_no_bridge)
                self.assertEqual(p_cl_j.returncode, 0, p_cl_j.stdout + p_cl_j.stderr)
                cl_rt = json.loads(p_cl_j.stdout)
                self.assertEqual((cl_rt["provider"], cl_rt["method"], cl_rt["model"]), ("opencode", "t3", exp_alias))
                p_cl_t = run_aidw(root, "route", "--role", cl_role, *qa_args, "--demand", str(demand), "--no-save",
                                  env_extra=t3_env_no_bridge)
                self.assertEqual(p_cl_t.returncode, 0, p_cl_t.stdout + p_cl_t.stderr)
                self.assertIn(f"opencode {exp_alias}", p_cl_t.stdout)

            for purpose, method in (("plan", "inline"), ("manual", "inline"), ("data", "t3"), ("automated", "t3")):
                proc = run_aidw(root, "route", "--role", "qa", "--qa-task", purpose, "--demand", str(demand), "--json", env_extra=t3_env_no_bridge)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                result = json.loads(proc.stdout)
                self.assertEqual((result["qa_task"], result["method"]), (purpose, method))

            p_res_j = run_aidw(root, "route", "--role", "researcher", "--demand", str(demand), "--no-save", "--json",
                               env_extra=t3_env_no_bridge)
            self.assertEqual(p_res_j.returncode, 0, p_res_j.stdout + p_res_j.stderr)
            res_rt = json.loads(p_res_j.stdout)
            self.assertEqual((res_rt["provider"], res_rt["t3_provider"], res_rt["effort_option"], res_rt["method"]),
                             ("opencode", "opencode", "variant", "t3"))

            p_rt_json = run_aidw(root, "route", "--role", "coder", "--demand", str(demand), "--no-save",
                                 "--json", env_extra=t3_env_no_bridge)
            self.assertEqual(p_rt_json.returncode, 0, p_rt_json.stdout + p_rt_json.stderr)
            rt = json.loads(p_rt_json.stdout)
            self.assertEqual((rt["provider"], rt["t3_provider"], rt["effort_option"], rt["method"], rt["model_id"]),
                             ("opencode", "opencode", "variant", "t3", "opencode-go/deepseek-v4.1-flash"))
            complex_route = run_aidw(root, "route", "--role", "coder", "--signal", "migration",
                                     "--no-save", "--json", env_extra=t3_env_no_bridge)
            self.assertEqual(complex_route.returncode, 0, complex_route.stdout + complex_route.stderr)
            decision = json.loads(complex_route.stdout)
            self.assertEqual((decision["level"], decision["effort"], decision["model_id"]),
                             ("complex", "high", "opencode-go/deepseek-v4.1-flash"))

            p_rt_txt = run_aidw(root, "route", "--role", "coder", "--demand", str(demand), "--no-save",
                                env_extra=t3_env_no_bridge)
            self.assertEqual(p_rt_txt.returncode, 0, p_rt_txt.stdout + p_rt_txt.stderr)
            self.assertIn("T3:", p_rt_txt.stdout)
            self.assertIn("'opencode'", p_rt_txt.stdout)
            self.assertIn("'variant'", p_rt_txt.stdout)

            # 2. Missing capabilities reports an error and an action to obtain them.
            caps_file.unlink()
            p_miss_json = run_aidw(root, "route", "--role", "coder", "--demand", str(demand), "--no-save",
                                   "--json", env_extra=t3_env_no_bridge)
            self.assertEqual(p_miss_json.returncode, 2, p_miss_json.stdout + p_miss_json.stderr)
            miss = json.loads(p_miss_json.stdout)
            self.assertTrue(miss.get("needs_capabilities"), miss)
            self.assertTrue(miss.get("capabilities_path", "").endswith("t3-capabilities.json"), miss)

            p_miss_txt = run_aidw(root, "route", "--role", "coder", "--demand", str(demand), "--no-save",
                                  env_extra=t3_env_no_bridge)
            self.assertEqual(p_miss_txt.returncode, 2, p_miss_txt.stdout + p_miss_txt.stderr)
            self.assertIn("[action] Call orchestrator_capabilities", p_miss_txt.stdout)
            self.assertIn("t3-capabilities.json", p_miss_txt.stdout)

            # 3. Auto-fetch t3-capabilities.json inside T3 Code WITH ACP bridge
            mock_py = Path(tmp).resolve() / "mock_t3_caps.py"
            mock_py.write_text(
                f"#!{sys.executable}\n"
                "import json, sys\n"
                "assert sys.argv[1] == 'orchestrator_capabilities', sys.argv\n"
                f"print(json.dumps({caps_payload!r}))\n",
                encoding="utf-8",
            )
            if os.name == "nt":
                mock_cmd = Path(tmp).resolve() / "mock_t3_caps.cmd"
                mock_cmd.write_text(f'@echo off\r\n"{sys.executable}" "{mock_py}" %*\r\n', encoding="utf-8")
            else:
                mock_cmd = mock_py
                os.chmod(mock_cmd, 0o755)
            p_auto = run_aidw(root, "route", "--role", "coder", "--demand", str(demand), "--no-save", "--json",
                              env_extra={**t3_env_no_bridge, "T3_ACP_MCP_CALL": str(mock_cmd)})
            self.assertEqual(p_auto.returncode, 0, p_auto.stdout + p_auto.stderr)
            auto_out = json.loads(p_auto.stdout)
            self.assertTrue(caps_file.is_file(), "t3-capabilities.json must be auto-saved")
            self.assertEqual((auto_out["provider"], auto_out["t3_provider"], auto_out["effort_option"],
                              auto_out["method"]),
                             ("opencode", "opencode", "variant", "t3"))
