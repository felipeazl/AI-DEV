from __future__ import annotations
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from support.apply_support import REPO, WorktreeSupport, load_aidw, make_sandbox, run_aidw


class SessionModeTest(WorktreeSupport, unittest.TestCase):
    """F5: demand set/show/list, `session bind --mode` and the session hooks (UserPromptSubmit ends the mode;
    SessionStart reminds it)."""

    def test_demand_and_orchestrator_mode(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            wt = self
            code, d = wt.aidw_json(root, "demand", "set", "us-5", "--status", "active", "--step", "UNDERSTAND",
                                   "--title", "Test", "--json")
            self.assertEqual((code, d["step"], d["status"]), (0, "UNDERSTAND", "active"), d)
            code, d = wt.aidw_json(root, "demand", "set", "us-5", "--step", "IMPLEMENT", "--json")
            self.assertEqual([h["step"] for h in d["history"]], ["UNDERSTAND", "IMPLEMENT"])
            code, bad = wt.aidw_json(root, "demand", "set", "us-5", "--step", "ANYTHING", "--json")
            self.assertEqual(code, 1)
            wt.aidw_json(root, "demand", "set", "us-6", "--status", "done", "--json")
            code, lst = wt.aidw_json(root, "demand", "list", "--active", "--json")
            self.assertEqual([x["id"] for x in lst["demands"]], ["us-5"])
            code, show = wt.aidw_json(root, "demand", "show", "us-5")
            self.assertEqual(show["title"], "Test")
            self.assertNotIn("mode", lst["demands"][0], "the session mode left in flow v3")
            proc = run_aidw(root, "demand", "set", "us-5", "--note", "waiting")
            self.assertEqual((proc.returncode, proc.stdout.strip()), (0, "us-5: IMPLEMENT (active)"),
                             "without --json, one line: the whole demand.json would only weigh on the orchestrator chat")
            proc = run_aidw(root, "demand", "set", "us-5", "--step", "ANYTHING")
            self.assertEqual(proc.returncode, 1)
            self.assertTrue(proc.stdout.startswith("error: unknown step"), proc.stdout)
            # panel V2: summary, steps outside AiDW and PR per repository
            code, d = wt.aidw_json(root, "demand", "set", "us-5", "--summary", "Line 1\nLine 2", "--step",
                                   "CODE_REVIEW", "--json")
            self.assertEqual((code, d["summary"], d["step"]), (0, "Line 1\nLine 2", "CODE_REVIEW"), d)
            code, bad = wt.aidw_json(root, "demand", "set", "us-5", "--summary", "1\n2\n3\n4\n5", "--json")
            self.assertEqual(code, 1, "summary over 4 lines")
            code, bad = wt.aidw_json(root, "demand", "set", "us-5", "--pr", "Front=7789", "--json")
            self.assertEqual(code, 1, "a repository the demand does not have")
            code, bad = wt.aidw_json(root, "demand", "set", "us-5", "--pr", "Front", "--json")
            self.assertEqual(code, 1, "--pr without a number")
            code, d = wt.aidw_json(root, "demand", "set", "us-5", "--step", "QA_TEST", "--json")
            self.assertEqual(d["history"][-1]["step"], "QA_TEST")
            demand_file = Path(d["folder"]) / "demand.json"
            data = json.loads(demand_file.read_text(encoding="utf-8"))
            data["repos"] = [{"repo": "C:/p/App.Front", "path": "C:/wt/us-5/App.Front", "branch": "b"}]
            demand_file.write_text(json.dumps(data), encoding="utf-8")
            code, d = wt.aidw_json(root, "demand", "set", "us-5", "--pr", "app.front=7789", "--json")
            self.assertEqual((code, d["repos"][0]["pr"]), (0, "7789"), d)
            # /aidw:list: dropped closes like done; --active groups by whose turn it is, with idle days and PRs
            code, lst = wt.aidw_json(root, "demand", "list", "--active", "--json")
            self.assertEqual((lst["demands"][0]["group"], lst["demands"][0]["prs"], lst["demands"][0]["idle_days"]),
                             ("outside", ["App.Front=7789"], 0), "QA_TEST waits outside AiDW")
            wt.aidw_json(root, "demand", "set", "us-8", "--status", "paused", "--json")
            code, d = wt.aidw_json(root, "demand", "set", "us-9", "--status", "active", "--step", "PLAN", "--json")
            old = json.loads((Path(d["folder"]) / "demand.json").read_text(encoding="utf-8"))
            old["updated"] = "2020-01-01T00:00:00"
            (Path(d["folder"]) / "demand.json").write_text(json.dumps(old), encoding="utf-8")
            wt.aidw_json(root, "demand", "set", "us-10", "--status", "active", "--step", "PLAN", "--json")
            code, d = wt.aidw_json(root, "demand", "set", "us-10", "--status", "dropped", "--json")
            self.assertEqual((code, d["status"]), (0, "dropped"), d)
            code, lst = wt.aidw_json(root, "demand", "list", "--active", "--json")
            self.assertEqual({x["id"]: x["group"] for x in lst["demands"]},
                             {"us-5": "outside", "us-8": "paused", "us-9": "stale"}, "dropped and done are closed")
            code, all_ = wt.aidw_json(root, "demand", "list", "--json")
            self.assertNotIn("group", next(x for x in all_["demands"] if x["id"] == "us-10"))
            proc = run_aidw(root, "demand", "list", "--active")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertLess(proc.stdout.index("Waiting outside AiDW"), proc.stdout.index("Paused"))
            self.assertLess(proc.stdout.index("Paused"), proc.stdout.index("Idle for more than 14 days"))
            self.assertIn("PR App.Front=7789", proc.stdout)
            self.assertNotIn("us-10", proc.stdout)
            self.assertIn("Idle for more than 30 days",
                          run_aidw(root, "demand", "list", "--active", "--stale-days", "30").stdout)

            hook = lambda payload: subprocess.run([sys.executable, str(root / "aidw_guard.py")],  # noqa: E731
                                                  input=json.dumps(payload), capture_output=True, text=True,
                                                  encoding="utf-8", timeout=30).stdout
            base = {"session_id": "s1", "cwd": str(tmp)}
            self.assertEqual(hook({**base, "hook_event_name": "UserPromptSubmit", "prompt": "hi, how are you?"}), "")
            self.assertFalse((root / "state" / "sessions.json").exists(), "a plain message writes nothing")
            self.assertEqual(hook({**base, "hook_event_name": "SessionStart", "source": "compact"}), "")
            sessions = lambda: json.loads((root / "state" / "sessions.json").read_text(encoding="utf-8"))  # noqa: E731
            bind = lambda sid, *a: wt.aidw_json(root, "session", "bind", "--session", sid, *a, "--json")  # noqa: E731
            # `/aidw <text>` does not turn the mode on by itself: the router does, once the mode is chosen
            hook({**base, "hook_event_name": "UserPromptSubmit", "prompt": "/aidw go us-5 continue"})
            self.assertEqual(hook({**base, "hook_event_name": "SessionStart", "source": "compact"}), "")
            code, d = bind("s1", "--mode", "go", "--request", "us-5 continue")
            self.assertEqual((code, d["mode"], d["argument"]), (0, "go", "us-5 continue"), d)
            out = json.loads(hook({**base, "hook_event_name": "SessionStart", "source": "compact"}))
            ctx = out["hookSpecificOutput"]["additionalContext"]
            self.assertIn("orchestrator mode", ctx)
            self.assertIn(".aidw/contexts/exemplo/orchestrator.md and ", ctx)
            self.assertIn(".aidw/contexts/exemplo/modes/go.md", ctx)
            self.assertIn("us-5 continue", ctx)
            self.assertIn("/aidw exit", ctx)
            self.assertLess(len(ctx.encode()), 2000, "the hook only injects ~2 KB")
            self.assertEqual(hook({"session_id": "s2", "hook_event_name": "SessionStart", "source": "compact"}), "")
            code, d = bind("s1", "--mode", "diff")
            self.assertEqual(code, 1, "diff, exit and the skills are not orchestrator modes")
            hook({**base, "hook_event_name": "UserPromptSubmit", "prompt": "/aidw exit"})
            self.assertNotIn("s1", sessions(), "/aidw exit leaves the mode")
            for n, leave in enumerate(("/aidw:aidw exit", "/aidw:done", "/aidw:exit", "$aidw exit", "$aidw-done")):
                sx = f"x{n}"
                bind(sx, "--mode", "survey")
                hook({"session_id": sx, "cwd": str(tmp), "hook_event_name": "UserPromptSubmit", "prompt": leave})
                self.assertNotIn(sx, sessions(), leave)
            for keep in ("/aidw exited the room", "/aidw diff", "/aidw:list", "$aidw go 5"):
                bind("k1", "--mode", "go")
                hook({"session_id": "k1", "cwd": str(tmp), "hook_event_name": "UserPromptSubmit", "prompt": keep})
                self.assertIn("k1", sessions(), keep)
            # each mode resumes with its own file; a Codex session with the Codex skill
            for n, mode in enumerate(("survey", "ask", "fix", "kb-review")):
                bind(f"m{n}", "--mode", mode)
                out = json.loads(hook({"session_id": f"m{n}", "hook_event_name": "SessionStart", "source": "compact"}))
                self.assertIn(f"contexts/exemplo/modes/{mode}.md", out["hookSpecificOutput"]["additionalContext"])
            registry = sessions()
            registry["c1"] = {**registry["m0"], "provider": "codex", "mode": "investigate"}
            (root / "state" / "sessions.json").write_text(json.dumps(registry), encoding="utf-8")
            ctx_codex = json.loads(hook({"session_id": "c1", "hook_event_name": "SessionStart", "source": "compact"}))[
                "hookSpecificOutput"]["additionalContext"]
            self.assertIn("/aidw/modes/investigate.md", ctx_codex)
            self.assertNotIn("marketplace", ctx_codex)
            self.assertIn("$aidw exit", ctx_codex)
            code, d = wt.aidw_json(root, "demand", "set", "us-8", "--step", "ESTIMATE", "--json")
            self.assertEqual((code, d["step"]), (0, "ESTIMATE"), d)

            # session bind: the demand comes from the registry, with context and folder, for any id (a free demand
            # without a number)
            with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "t1"}):
                code, d = wt.aidw_json(root, "session", "bind", "--json")
                self.assertEqual((code, d.get("demand")), (0, None), d)
                code, d = wt.aidw_json(root, "session", "bind", "--demand", "feat-does-not-exist", "--json")
                self.assertEqual(code, 1, "a demand without demand.json does not bind")
                code, d = wt.aidw_json(root, "demand", "set", "feat-panel-v5", "--status", "active", "--json")
                self.assertEqual(code, 0, d)
                entry = sessions()["t1"]
                self.assertEqual((entry["demand"], entry["context"]), ("feat-panel-v5", d["context"]))
                self.assertTrue(entry["folder"].endswith("/feat-panel-v5"), entry)
                code, d = wt.aidw_json(root, "session", "bind", "--demand", "us-8", "--json")
                self.assertEqual((code, sessions()["t1"]["demand"]), (0, "us-8"), d)
            out = json.loads(hook({"session_id": "t1", "hook_event_name": "SessionStart", "source": "compact"}))
            self.assertIn("on demand us-8", out["hookSpecificOutput"]["additionalContext"])
            with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "t3"}):
                wt.aidw_json(root, "session", "bind", "--json")
                code, d = wt.aidw_json(root, "demand", "set", "inv-api-timeout", "--step", "ANSWER", "--json")
                self.assertEqual((code, d["step"]), (0, "ANSWER"), d)
            out = json.loads(hook({"session_id": "t3", "hook_event_name": "SessionStart", "source": "compact"}))
            self.assertIn("contexts/exemplo/modes/investigate.md", out["hookSpecificOutput"]["additionalContext"],
                          "bound without --mode (an older bind): the demand's prefix gives the mode")
            with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "t2"}):
                wt.aidw_json(root, "demand", "set", "us-8", "--step", "DONE", "--json")
            self.assertNotIn("t2", sessions(), "demand set outside orchestrator mode does not bind the session")
            code, d = wt.aidw_json(root, "session", "unbind", "--session", "t1", "--json")
            self.assertNotIn("t1", sessions())

    def test_open_demand_adapts_workspace_to_host_without_mutating_it(self) -> None:
        """Open/resume describes the safe host action; it never creates or relocates a worktree."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo", minimal=True)
            native = tmp / "native-wt"
            t3 = tmp / "t3-wt"
            native.mkdir()
            t3.mkdir()
            code, demand = self.aidw_json(root, "demand", "set", "us-adapt", "--status", "active", "--json")
            self.assertEqual(code, 0, demand)
            demand_file = Path(demand["folder"]) / "demand.json"
            data = json.loads(demand_file.read_text(encoding="utf-8"))
            data["t3_thread"] = {"id": "thread-1", "link": "https://t3.invalid/thread-1"}
            demand_file.write_text(json.dumps(data), encoding="utf-8")
            registry = root / "state" / "worktrees.json"
            registry.write_text(json.dumps({"worktrees": [
                {"demand": "us-adapt", "status": "active", "path": native.as_posix(), "repo": "native", "branch": "f"},
                {"demand": "us-adapt", "status": "active", "layout": "t3", "path": t3.as_posix(), "repo": "t3", "branch": "f"},
            ]}), encoding="utf-8")

            code, shown = self.aidw_json(root, "demand", "show", "us-adapt", "--json")
            self.assertEqual(code, 0, shown)
            self.assertEqual(shown["workspace"]["action"], "open_native")
            self.assertEqual({x["path"] for x in shown["workspace"]["folders"]}, {native.as_posix(), t3.as_posix()})
            self.assertEqual(shown["workspace"]["t3_link"], "", "T3 links are not native destinations")
            self.assertTrue(native.is_dir() and t3.is_dir())
            native_bind = run_aidw(root, "session", "bind", "--session", "s-native", "--demand", "us-adapt")
            self.assertEqual(native_bind.returncode, 0, native_bind.stderr)
            self.assertNotIn("continue in https://t3.invalid", native_bind.stdout,
                             "a native resume never follows a stale T3 link")
            self.assertIn("Open natively", native_bind.stdout)

            code, bound = self.aidw_json(root, "session", "bind", "--session", "s-adapt", "--demand", "us-adapt", "--json",
                                          env_extra={"T3CODE_THREAD_ID": "other"})
            self.assertEqual(code, 0, bound)
            plan = bound["workspace"]
            self.assertEqual(plan["action"], "continue_t3_thread")
            self.assertTrue(plan["mixed_repositories"])
            self.assertFalse(plan["migrate"]["needed"])
            self.assertIn("parallel", plan["text"])

            data["status"] = "done"
            demand_file.write_text(json.dumps(data), encoding="utf-8")
            code, closed = self.aidw_json(root, "demand", "show", "us-adapt", "--json")
            self.assertNotIn("workspace", closed, "closed demands have no host adaptation")

    def test_context_and_corrupt_file(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo", minimal=True)
            wt = self
            folder = root / "contexts" / "exemplo" / "demandas"
            (folder / "us-8").mkdir(parents=True)
            (folder / "us-8" / "demand.json").write_text(json.dumps({"id": "us-8", "context": "other"}), encoding="utf-8")
            code, lst = wt.aidw_json(root, "demand", "list", "--json")
            self.assertEqual(lst["demands"], [], "a demand of another context does not show")
            code, err = wt.aidw_json(root, "demand", "set", "us-8", "--step", "IMPLEMENT", "--json")
            self.assertEqual(code, 1)
            self.assertIn("context", err["error"])
            (folder / "us-9").mkdir()
            (folder / "us-9" / "demand.json").write_text("{broken", encoding="utf-8")
            code, d = wt.aidw_json(root, "demand", "set", "us-9", "--step", "IMPLEMENT", "--json")
            self.assertEqual(code, 0, d)
            self.assertIn("unreadable", d["warning"])
            self.assertTrue(list((folder / "us-9").glob("demand.json.*.bak")), "the unreadable file is kept")

    def test_plugin_carries_hooks_and_protocol(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            aidw = load_aidw(root)
            plug = aidw.build_plugin(aidw.load_config(), aidw.load_catalog(), aidw.Report(quiet=True))
            files = plug["files"]
            hooks = json.loads(files["plugins/aidw/hooks/hooks.json"])["hooks"]
            self.assertEqual(set(hooks), {"PreToolUse", "UserPromptSubmit", "SessionStart", "StopFailure",
                                          "PreCompact", "WorktreeCreate", "WorktreeRemove", "SubagentStart"})
            self.assertEqual(hooks["SubagentStart"][0]["matcher"], "^aidw:.*$")
            rules = aidw.build_context_rules(aidw.load_config(), aidw.load_catalog(), aidw.Report(quiet=True))["exemplo"]
            self.assertEqual(hooks["SessionStart"][0]["matcher"], "startup|compact|resume")
            self.assertIn("aidw_guard.py", hooks["UserPromptSubmit"][0]["hooks"][0]["command"])
            market = json.loads(files[".claude-plugin/marketplace.json"])
            self.assertEqual([p["name"] for p in market["plugins"]], ["aidw-mods", "aidw"])
            # Claude Code mods: their own plugin in the marketplace, without the tests, with this machine's AiDW root
            self.assertIn("plugins/aidw-mods/hooks/register.tsx", files)
            self.assertFalse([k for k in files if k.startswith("plugins/aidw-mods/tests/")], "the tests do not go")
            mods_meta = json.loads(files["plugins/aidw-mods/.claude-plugin/plugin.json"])
            self.assertEqual(mods_meta["userConfig"]["aidwRoot"]["default"], root.as_posix())
            self.assertEqual(mods_meta["version"], plug["mods"]["version"])
            skill = files["plugins/aidw/skills/aidw/SKILL.md"].decode("utf-8")
            mode = lambda m: (files.get(f"plugins/aidw/skills/aidw/modes/{m}.md")  # noqa: E731
                              or rules[f"modes/{m}.md"]).decode("utf-8")
            shared_part = rules["orchestrator.md"].decode("utf-8")
            orq = mode("go")
            self.assertIn("| `plan_ready` | `PLAN_APPROVAL` |", orq, "the go mode carries the routing rules")
            for step in ("project detect --json", "demand list --active --json", "do not start over",
                         "demand set <id> --step <ACTION>", "EnterWorktree"):
                self.assertIn(step, orq)
            self.assertLess(orq.index("When called"), orq.index("# ROLE"), "the protocol comes before the rest")
            # the router: the context, the modes, the suggestion, the question and the bind; no context text in it
            for part in ("name: aidw", "disable-model-invocation: true", "$ARGUMENTS", "**The first word is a mode**",
                         "AskUserQuestion", "session bind --mode <mode>", "`pr-review` is `go` with the request",
                         "Skill tool", "`/aidw diff [repo\\|exit]`", "-NC", "--context <name>", "`unknown_context`",
                         "session rules --request"):
                self.assertIn(part, skill)
            for part in ("## Runtime", "## How to delegate", "## Skills", "# Policies"):
                self.assertIn(part, shared_part)
                self.assertNotIn(part, skill)
            for m in ("go", "fix", "survey", "ask", "investigate", "card", "kb-review", "refine", "explain", "exit",
                      "diff"):
                for shared in ("\n## Runtime\n", "\n## How to delegate\n", "\n# Policies\n", "\n## Systems\n"):
                    self.assertNotIn(shared, mode(m), f"{m}: the shared part is only in SKILL.md")
                self.assertNotIn("---\nname:", mode(m), "a mode file is not a skill")
            listing = files["plugins/aidw/skills/list/SKILL.md"].decode("utf-8")
            for part in ("name: list", "disable-model-invocation: true", "demand list --active", "--status dropped",
                         "/aidw go <id>", "/aidw:done", "Never close on your own"):
                self.assertIn(part, listing)
            diff = mode("diff")
            for step in ("ExitWorktree", 'action: "keep"', 'name: "<demand>/<folder>"', "worktree list --json",
                         "**after**", "`exit`: the demand folder"):
                self.assertIn(step, diff)
            self.assertIn("/aidw diff exit", orq)
            self.assertIn("workflow `survey`", orq)
            survey = mode("survey")
            self.assertIn("**Survey:**", survey)
            # the survey's lean orchestrator: only the explorer, the procedure inside, without development
            self.assertLess(survey.index("**Survey:**"), survey.index("# ROLE"))
            for part in ("# STEPS", "`UNDERSTAND` → `EXPLORE` → `ESTIMATE` → `FINAL_REVIEW`", "## 4. Estimate",
                         "/aidw go <id>", "`aidw:explorer`", "`aidw:researcher`"):
                self.assertIn(part, survey)
            for gone in ("# WORKFLOW", "## Workflows", "**Panel**", "`aidw:coder`", "EnterWorktree",
                         "*survey* `"):
                self.assertNotIn(gone, survey)
            self.assertLess(len(survey), len(orq), "smaller than the go mode, even with the procedure inside")
            # the other lean modes: their own prompt, only the roles they delegate to, no workflows
            lean = {"ask": ("`ask-<slug>`", "answer-<id>.md", ("`aidw:researcher`",)),
                    "investigate": ("`inv-<slug>`", "investigation-<id>.md", ("`aidw:researcher`", "`aidw:documenter`")),
                    "card": ("`card-<slug>`", "workitem-<id>.md", ("`aidw:documenter`",)),
                    "kb-review": ("`kb-review-<YYYY-MM-DD>`", "kb-review-<id>.md", ()),
                    "refine": ("`ref-<slug>`", "refine-<card>.md", ("`aidw:researcher`",)),
                    "explain": ("`exp-<slug>`", "explain-<topic>.md", ("`aidw:researcher`",))}
            for m, (demand_id, artifact, roles) in lean.items():
                text = mode(m)
                for part in (demand_id, artifact, "`UNDERSTAND` → `EXPLORE`", "`ANSWER`", "`aidw:explorer`", *roles):
                    self.assertIn(part, text, m)
                for gone in ("# WORKFLOW", "## Workflows", "`aidw:coder`", "`aidw:reviewer`", "EnterWorktree"):
                    self.assertNotIn(gone, text, m)
                self.assertLess(len(text), len(orq), m)
            self.assertNotIn("`aidw:documenter`", mode("ask"))
            fix = mode("fix")
            for part in ("**Fix (short path):**", "*short-path*", "suggest `/aidw go <id>`",
                         "contexts/exemplo/modes/go.md` and follow it"):
                self.assertIn(part, fix)
            self.assertNotIn("# WORKFLOW", fix, "fix reads go's file instead of a copy of it")
            self.assertIn("reference/survey.md", rules)
            for ref in ("short-path", "testing", "pr-triage", "pr-review", "ui-options"):
                self.assertIn(f"reference/{ref}.md", rules)
            for old in ("caminho-curto", "testes", "triagem-pr", "levantamento"):
                self.assertNotIn(f"reference/{old}.md", rules, "old reference names are not generated")
            self.assertIn("--status paused", mode("exit"))
            self.assertIn("session unbind", mode("exit"))
            for old in ("lev", "sair", "conhecimento", "contexto-usar", "preparar-worktree", "verificar-premissa"):
                self.assertNotIn(f"plugins/aidw/skills/{old}/SKILL.md", files, "old names are not generated")


class RouterTest(WorktreeSupport, unittest.TestCase):
    """Plan v4 F3: the single entry `/aidw <text>` — the router's suggestion, the first-word shortcut, one file per
    mode and the same instructions per mode as the old commands had (only deduplicated)."""

    def test_suggestion_and_shortcut(self) -> None:
        aidw = load_aidw(REPO)
        modes = (*aidw.MODE_SOURCES, "knowledge", "context", "providers", "suporte-exemplo")
        cases = {
            # first word: straight to the mode (any case), the request is the rest
            "survey 1234": ("survey", True), "FIX us-1 bug 5": ("fix", True), "context use x": ("context", True),
            "pr-review 77": ("pr-review", True), "suporte-exemplo 991": ("suporte-exemplo", True),
            "exit": ("exit", True), "diff front": ("diff", True), "": ("go", True), "   ": ("go", True),
            # otherwise: the suggestion the router asks about
            "estimar o card 1234": ("survey", False), "how many points is us-1234?": ("survey", False),
            "https://dev.azure.com/org/p/_git/repo/pullrequest/5678": ("pr-review", False),
            "https://github.com/o/r/pull/12": ("pr-review", False), "1234 pr 5678": ("pr-review", False),
            "revisa a PR do João": ("pr-review", False),
            "how does the token expire?": ("ask", False), "como funciona o login": ("ask", False),
            "onde é decidido o frete": ("ask", False),
            "1234": ("go", False), "us-1234": ("go", False), "https://dev.azure.com/o/p/_workitems/edit/1234": ("go", False),
            "add a dark mode to the settings screen": ("go", False),
            "us-1234 bug 5678 returned by QA": ("fix", False), "ajustar o texto do botão na us-77": ("fix", False),
            "NullReferenceException in the log of the import job": ("investigate", False),
            "erro 500 ao emitir o pedido": ("investigate", False),
            "refinamento da sprint 48": ("refine", False), "explica o card 1234": ("explain", False),
            "criar uma dívida técnica para o retry": ("card", False),
            "revisar as notas da base de conhecimento do sistema A": ("kb-review", False),
            "o que sabemos do sistema A": ("knowledge", False), "trocar de contexto": ("context", False),
            "ligar o codex nos provedores": ("providers", False), "providers on codex": ("providers", True),
            "analisar o suporte-exemplo 55": ("suporte-exemplo", False),
        }
        for text, expected in cases.items():
            self.assertEqual(aidw.suggest_mode(text, modes), expected, text)
        # a mode that is not installed is never suggested (knowledge without the skill → the next rule)
        self.assertEqual(aidw.suggest_mode("o que sabemos do sistema A?", tuple(aidw.MODE_SOURCES)), ("ask", False))
        self.assertEqual(aidw.suggest_mode("knowledge x", tuple(aidw.MODE_SOURCES))[1], False)
        for mode, _, why in aidw.ROUTER_RULES:
            self.assertIn(mode, modes, f"rule for an unknown mode: {mode}")
            self.assertTrue(why, mode)

    def test_every_mode_has_its_file_and_its_instructions(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            aidw = load_aidw(root)
            plug = aidw.build_plugin(aidw.load_config(), aidw.load_catalog(), aidw.Report(quiet=True))
            files, b = plug["files"], plug["build"]
            skill = files["plugins/aidw/skills/aidw/SKILL.md"].decode("utf-8")
            rules = aidw.build_context_rules(aidw.load_config(), aidw.load_catalog(), aidw.Report(quiet=True))["exemplo"]
            mode_file = lambda m: rules[f"modes/{m}.md"].decode("utf-8")  # noqa: E731
            written = sorted(k.rsplit("/", 1)[1][:-3] for k in (*files, *rules)
                             if k.startswith(("plugins/aidw/skills/aidw/modes/", "modes/")))
            self.assertEqual(written, sorted(m for m in aidw.MODE_SOURCES if m != "pr-review"),
                             "one file per mode (pr-review is go with `pr <n>`)")
            for m in aidw.MODE_SOURCES:
                self.assertIn(f"| `{m}` | `/aidw {m}", skill, f"{m} in the router table")
                if aidw.MODE_SOURCES[m]:
                    self.assertTrue(aidw.MODE_SOURCES[m].is_file(), m)
            for name in ("knowledge", "context", "providers"):
                self.assertIn(f"| `{name}` | `/aidw {name}", skill, f"the skill mode {name} is offered")
            self.assertNotIn("| `done` |", skill, "done stays a command of its own")
            # the shared part is written once, in orchestrator.md; each mode keeps exactly its own text
            shared = rules["orchestrator.md"].decode("utf-8")
            for part in ("## Runtime", "# Policies", "# Context: "):
                self.assertEqual((shared.count("\n" + part) + shared.startswith(part), skill.count("\n" + part)), (1, 0), part)
            for m, data in b["modes"].items():
                text = mode_file(m)
                if data["intro"]:
                    self.assertIn(data["intro"], text, m)
                self.assertIn(f"# {data['title']}", text, m)
                if data.get("base"):  # fix: go's file, after its own intro
                    self.assertIn(f"contexts/exemplo/modes/{data['base']}.md` and follow it", text)
                    continue
                self.assertIn(data["md"].strip(), text, m)
                self.assertNotIn(b["common_md"].strip()[:400], text, f"{m}: no copy of the shared part")
                roles = aidw.csv_field(data.get("roles", ""))
                team = text.split("## Team", 1)[1].split("##", 1)[0]
                for role, a in b["resolved"].items():
                    if role != aidw.ORCHESTRATOR and a["enabled"]:
                        self.assertEqual(f"`aidw:{a['name']}`" in team, not roles or role in roles, f"{m}: {role}")
            # go gets the whole orchestrator (routing rules, workflows) and the survey its procedure inline
            go = mode_file("go")
            self.assertIn("## Routing rules", go)
            self.assertIn("## Workflows", go)
            self.assertIn(b["orchestrator_refs"]["survey"]["body"][:300], mode_file("survey"))
            self.assertEqual(b["orchestrator_md"], b["modes"]["go"]["md"] + "\n" + b["common_md"])

    def test_docs_list_the_entry_and_not_the_old_commands(self) -> None:
        aidw = load_aidw(REPO)
        docs = [REPO / "docs" / "commands.md", REPO / "docs" / "pt-BR" / "commands.md"]
        for doc in docs:
            text = doc.read_text(encoding="utf-8")
            for m in (*aidw.MODE_SOURCES, "knowledge", "context", "providers"):
                self.assertIn(f"`/aidw {m}", text, f"{doc.name}: {m}")
            for cmd in ("`/aidw:list", "`/aidw:done`", "`/aidw <"):
                self.assertIn(cmd, text, doc)
        old = re.compile(r"/aidw:(?:go|survey|fix|ask|investigate|card|kb-review|refine|explain|knowledge|context|"
                         r"exit|diff)\b|\$aidw-(?:go|survey|fix|ask|investigate|card|kb-review|refine|explain|exit)\b")
        sources = [REPO / "README.md", REPO / "README.pt-BR.md", *sorted((REPO / "docs").rglob("*.md")),
                   *sorted((REPO / "orchestrator").rglob("*.md")), *sorted((REPO / "skills").rglob("*.md")),
                   REPO / "aidw.py", *sorted((REPO / "mods" / "aidw-mods" / "hooks").glob("*.ts*"))]
        for path in sources:
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if old.search(line):
                    self.assertRegex(line, r"\b(?:now|agora)\b", f"{path.relative_to(REPO)}:{n}: an old command "
                                     "only as \"now `/aidw ...`\"")
