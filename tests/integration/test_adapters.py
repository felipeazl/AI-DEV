from __future__ import annotations
from support.apply_support import WorktreeSupport
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from support.apply_support import load_aidw, make_sandbox, run_aidw


class Phase5AdaptersAndT3Test(WorktreeSupport, unittest.TestCase):
    """Plan v4 (F5): host detection, SessionStart T3 hook, worktree guard (snapshot/check), t3-capabilities.json
    autoload and record --host t3 --t3-task."""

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

    def test_t3_capabilities_autoload_and_record(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            wt = self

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
