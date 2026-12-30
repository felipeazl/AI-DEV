from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from helpers import REPO, Sandbox, environment, git, make_sandbox, run_aidw

EXAMPLE_WORDS = ("exemplo", "Sistema A", "servidor-exemplo__escrever")


class ContextTest(Sandbox):
    """Contexts: valid, invalid, per session, no private term in tracked files."""

    def setUp(self) -> None:
        self.root = make_sandbox(self.temp())

    def aidw(self, *args: str, session: str | None = None, ok: bool = True) -> dict:
        proc = run_aidw(self.root, *args, "--json", env_extra={"CLAUDE_CODE_SESSION_ID": session})
        self.assertEqual(proc.returncode == 0, ok, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def second_context(self) -> None:
        """A context `outro`, with its own system and a block that `exemplo` does not have."""
        self.aidw("context", "create", "outro")
        toml = self.root / "contexts" / "outro" / "context.toml"
        text = toml.read_text(encoding="utf-8")
        toml.write_text(text + '\n[systems.loja]\nname = "Loja"\nrepos = ["C:/repo-loja"]\nbuild = "make loja"\n\n'
                        '[agents.coder]\ndisallowed_tools = ["WebSearch"]\n', encoding="utf-8")

    def install(self) -> None:
        proc = run_aidw(self.root, "install", "--skip-cli")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def hook(self, event: str, session: str, **data) -> dict:
        out = subprocess.run([sys.executable, str(self.root / "aidw_guard.py")], input=json.dumps(
            {"hook_event_name": event, "session_id": session, "cwd": str(self.root), **data}),
            capture_output=True, text=True, encoding="utf-8", timeout=30).stdout
        return json.loads(out)["hookSpecificOutput"] if out.strip() else {}

    def agent_text(self, session: str, agent: str = "aidw:coder") -> str:
        note = self.hook("SubagentStart", session, agent_type=agent).get("additionalContext", "")
        self.assertLess(len(note), 10_000, "Claude Code cuts a longer additionalContext")
        if "read the whole file `" in note:
            return Path(note.split("read the whole file `", 1)[1].split("`", 1)[0]).read_text(encoding="utf-8")
        return note

    def test_selection(self) -> None:
        self.second_context()
        state = self.root / "state" / "config.json"
        before = state.read_bytes()
        # default, by name (any case, with or without the dash) and none
        self.assertEqual(self.aidw("demand", "set", "us-1")["context"], "exemplo")
        self.assertEqual(self.aidw("demand", "set", "us-2", "--context=-OUTRO")["context"], "outro")
        for n, name in enumerate(("NC", "-nc", "no-context")):
            made = self.aidw("demand", "set", f"feat-free-{n}", f"--context={name}")
            self.assertIsNone(made["context"])
            self.assertEqual(Path(made["folder"]), self.root / "state" / f"feat-free-{n}")
        # the demand's own context, without asking for it
        self.assertEqual(self.aidw("demand", "show", "us-2")["context"], "outro")
        self.assertIsNone(self.aidw("demand", "set", "feat-free-0", "--note", "x")["context"])
        # a demand never changes context
        bad = self.aidw("demand", "set", "us-1", "--context", "nc", ok=False)
        self.assertEqual((bad["demand"], bad["demand_context"]), ("us-1", "exemplo"))
        # the same id in two contexts: the default's, or the question
        (self.root / "state" / "us-2").mkdir(parents=True)
        (self.root / "state" / "us-2" / "demand.json").write_text('{"id": "us-2", "context": null}', encoding="utf-8")
        self.assertIn("more than one context", self.aidw("demand", "show", "us-2", ok=False)["error"])
        self.assertIsNone(self.aidw("demand", "show", "us-2", "--context", "nc")["context"])
        # unknown: nothing is created, and the closest name is suggested
        bad = self.aidw("demand", "set", "us-9", "--context", "exenplo", ok=False)
        self.assertEqual((bad["unknown_context"], bad["suggestion"]), ("exenplo", "exemplo"))
        self.assertIsNone(self.aidw("demand", "set", "us-9", "--context", "zzz", ok=False)["suggestion"])
        for reserved in ("nc", "no-context", "none"):
            self.aidw("context", "create", reserved, ok=False)
        listed = {(d["id"], d["context"]) for d in self.aidw("demand", "list", "--all-contexts")["demands"]}
        self.assertLessEqual({("us-1", "exemplo"), ("us-2", "outro"), ("us-2", None), ("feat-free-1", None)}, listed)
        self.assertEqual({d["context"] for d in self.aidw("demand", "list")["demands"]}, {"exemplo"})
        self.assertEqual(state.read_bytes(), before, "the default context never changes")

    def test_sessions_and_agents(self) -> None:
        self.second_context()
        self.install()
        state = (self.root / "state" / "config.json").read_bytes()
        bound = self.aidw("session", "bind", "--mode", "go", "--context", "nc", "--request", "new thing", session="free")
        self.assertIsNone(bound["context"])
        self.assertTrue(all("/contexts/no-context/" in f for f in bound["rules"]), bound)
        self.aidw("session", "bind", "--mode", "go", "--context", "outro", session="other")
        self.aidw("session", "bind", "--mode", "go", session="plain")
        # each session goes on in its own context, without the option
        for session, name in (("free", None), ("other", "outro"), ("plain", "exemplo")):
            made = self.aidw("demand", "set", f"feat-{session}", session=session)
            self.assertEqual(made["context"], name)
            self.assertEqual((self.aidw("status", session=session)["context"] or {}).get("name"), name)
        # asked for by name: a demand of another context is refused, not followed
        self.aidw("session", "bind", "--demand", "feat-plain", session="free", ok=False)
        named = self.aidw("session", "bind", "--context", "nc", "--request", "feat-plain more", session="free")
        self.assertEqual(named["other_context_demands"], [{"demand": "feat-plain", "context": "exemplo"}])
        # not asked for: the demand of the request, or the bound one, chooses
        self.assertEqual(self.aidw("session", "bind", "--request", "go on with feat-other", session="n1")["context"],
                         "outro")
        # a new demand that repeats a slug of another context never takes the chat there in silence
        self.aidw("demand", "set", "feat-free", "--note", "x", session="plain", ok=False)
        self.assertIsNone(json.loads((self.root / "state/feat-free/demand.json").read_text(encoding="utf-8")).get("note"))
        self.assertIsNone(self.aidw("demand", "show", "feat-free", session="plain")["context"], "reading is free")
        moved = self.aidw("session", "bind", "--demand", "feat-other", session="plain")
        self.assertEqual((moved["context"], moved["demand"]), ("outro", "feat-other"))
        self.aidw("session", "bind", "--mode", "go", "--demand", "feat-plain", session="plain")

        # the agents: the rules of their session's context, only the demand's systems in full
        free, other = self.agent_text("free"), self.agent_text("other")
        for word in (*EXAMPLE_WORDS, "Loja"):
            self.assertNotIn(word, free)
        self.assertIn("never read or write `contexts/`", free)
        self.assertIn("Loja", other)
        self.assertNotIn("Sistema A", other)
        plain = self.agent_text("plain")
        self.assertIn("Sistema A", plain)
        self.assertNotIn("dotnet build", plain, "no repository yet: one line per system")
        demand = self.root / "contexts" / "exemplo" / "demandas" / "feat-plain" / "demand.json"
        data = json.loads(demand.read_text(encoding="utf-8"))
        data["repos"] = [{"repo": "C:\\repo-de-teste-inexistente\\SistemaA" if os.name == "nt"
                          else "C:/repo-de-teste-inexistente/SistemaA", "path": "x"}]
        demand.write_text(json.dumps(data), encoding="utf-8")
        plain = self.agent_text("plain")
        self.assertIn("dotnet build", plain)
        self.assertNotIn("npm run build", plain, "the other systems stay one line each")
        self.assertIn("systems/sistema-b.md", plain)
        self.assertIn("exemplo", self.agent_text("never-bound"), "a session that was not bound: the default")
        self.assertEqual(self.hook("SubagentStart", "free", agent_type="aidw:unknown"), {})

        # a block only one of the contexts has is the guard's, by session
        deny = lambda s: self.hook("PreToolUse", s, agent_type="aidw:coder", tool_name="WebSearch", tool_input={})  # noqa: E731
        self.assertEqual(deny("other").get("permissionDecision"), "deny")
        self.assertEqual((deny("plain"), deny("free")), ({}, {}))
        self.assertEqual((self.root / "state" / "config.json").read_bytes(), state)

        # after a compaction, the rules of the same context
        note = self.hook("SessionStart", "free", source="compact")["additionalContext"]
        self.assertIn("/contexts/no-context/orchestrator.md", note)

    def test_context_cycle(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve())
            wt = self
            code, lst = wt.aidw_json(root, "context", "list", "--json")
            self.assertEqual((lst["active"], [c["name"] for c in lst["contexts"]]), ("exemplo", ["exemplo"]))

            code, made = wt.aidw_json(root, "context", "create", "novo", "--description", "Company — Squad", "--json")
            self.assertEqual(code, 0, made)
            novo = root / "contexts" / "novo"
            self.assertTrue((novo / ".git").exists(), "a new context has its own git repository")
            self.assertIn("[worktree]", (novo / "context.toml").read_text(encoding="utf-8"))
            self.assertIn('language = "en"', (novo / "context.toml").read_text(encoding="utf-8"))
            code, dup = wt.aidw_json(root, "context", "create", "novo", "--json")
            self.assertEqual(code, 1)
            code, chk = wt.aidw_json(root, "context", "check", "novo", "--json")
            self.assertEqual(code, 0, chk)

            code, err = wt.aidw_json(root, "context", "use", "does-not-exist", "--skip-cli", "--json")
            self.assertEqual(code, 1)
            before = (root / "aidw.config.toml").read_text(encoding="utf-8")
            code, used = wt.aidw_json(root, "context", "use", "novo", "--skip-cli", "--json")
            self.assertEqual(code, 0, used)
            state = root / "state" / "config.json"
            self.assertEqual(json.loads(state.read_text(encoding="utf-8"))["context"]["active"], "novo")
            self.assertEqual((root / "aidw.config.toml").read_text(encoding="utf-8"), before,
                             "the active context lives in state/config.json: the config is not touched")
            code, lst = wt.aidw_json(root, "context", "list", "--json")
            self.assertEqual(lst["active"], "novo")
            wt.aidw_json(root, "demand", "set", "us-3", "--status", "active", "--json")
            code, none = wt.aidw_json(root, "context", "use", "", "--skip-cli", "--json")
            self.assertEqual(code, 0, none)
            self.assertEqual(json.loads(state.read_text(encoding="utf-8"))["context"]["active"], "")
            self.assertTrue(any("us-3" in w for w in none["warnings"]), "warns about the active demand that is paused")
            code, back = wt.aidw_json(root, "context", "use", "novo", "--skip-cli", "--json")
            self.assertEqual(code, 0, back)

            toml = novo / "context.toml"
            toml.write_text(toml.read_text(encoding="utf-8").replace(
                'state_dir = "contexts/novo/demandas"', 'state_dir = "contexts/exemplo/demandas"'), encoding="utf-8")
            code, chk = wt.aidw_json(root, "context", "check", "novo", "--json")
            self.assertEqual(code, 1)
            self.assertTrue(any("state_dir" in e for e in chk["errors"]), chk)

    def test_context_outside_step(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve())
            wt = self
            code, err = wt.aidw_json(root, "demand", "set", "us-9", "--step", "UX_VALIDATION", "--json")
            self.assertEqual(code, 1, "unless the context declares it, the step does not exist")
            toml = root / "contexts" / "exemplo" / "context.toml"
            toml.write_text(toml.read_text(encoding="utf-8") + (
                '\n[[workflows.external_steps]]\nstep = "UX_VALIDATION"\nname = "UX validation"\nbefore = "CODE_REVIEW"\n'
                'who = "UX"\nwhen = "the card has a UX Owner"\n'), encoding="utf-8")
            code, d = wt.aidw_json(root, "demand", "set", "us-9", "--extra-step", "UX_VALIDATION", "--json")
            self.assertEqual((code, d["extra_steps"]), (0, ["UX_VALIDATION"]), d)
            code, d = wt.aidw_json(root, "demand", "set", "us-9", "--step", "UX_VALIDATION", "--json")
            self.assertEqual((code, d["step"]), (0, "UX_VALIDATION"), d)
            code, d = wt.aidw_json(root, "demand", "set", "us-9", "--extra-step", "-UX_VALIDATION", "--json")
            self.assertNotIn("extra_steps", d)
            code, err = wt.aidw_json(root, "demand", "set", "us-9", "--extra-step", "QA_TEST", "--json")
            self.assertEqual(code, 1, "only a step the context declares")


    def test_invalid_context_is_reported(self) -> None:
        toml = self.root / "contexts" / "exemplo" / "context.toml"
        toml.write_text(toml.read_text(encoding="utf-8") + (
            '\n[[workflows.external_steps]]\nstep = "REVIEW"\nname = "a"\nbefore = "DONE"\nwhen = "b"\n'
            '\n[[workflows.external_steps]]\nstep = "ux-val"\nname = "a"\nbefore = "CODE_REVIEW"\nwhen = "b"\n'),
            encoding="utf-8")
        code, chk = self.aidw_json(self.root, "context", "check", "exemplo", "--no-fetch", "--json")
        self.assertEqual(code, 1, chk)
        errors = "\n".join(chk["errors"])
        self.assertIn("REVIEW", errors)
        self.assertIn("ux-val", errors)

    def test_old_keys_roles_and_skills_are_ignored_with_a_warning(self) -> None:
        config = self.root / "aidw.config.toml"
        config.write_text(config.read_text(encoding="utf-8") + (
            '\n[execution]\nprofile = "work"\n[review]\nauto_triage = "off"\n[agents.planner]\nname = "p"\n'
            '[agents.api-db]\nenabled = true\n[agents.desenvolvedor]\nenabled = true\n'), encoding="utf-8")
        ctx = self.root / "contexts" / "exemplo"
        toml = ctx / "context.toml"
        toml.write_text(toml.read_text(encoding="utf-8").replace(
            'skills = ["skill-exemplo"]', 'skills = ["skill-exemplo", "to-spec", "preparar-worktree"]')
            + '\n[agents.qa]\ninclude = []\n', encoding="utf-8")
        (ctx / "routing.toml").write_text(
            '[rules]\ntest_plan_ready = "IMPLEMENT"\nreview_approved = "HUMAN_APPROVAL"\n'
            '[routing.workers]\nescalate_after = 3\n[routing.matrix.qa]\nlight = { tier = "mid", effort = "low" }\n'
            '[routing.matrix.coder]\nlight = { tier = "mid", effort = "low" }\n', encoding="utf-8")
        proc = run_aidw(self.root, "apply")
        out = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 0, out)
        for word in ("profile", "auto_triage", "planner", "api-db", "desenvolvedor", "to-spec", "preparar-worktree",
                     "agents.qa", "test_plan_ready", "workers", "matrix.qa", "light"):
            self.assertIn(word, out)
        go = (self.root / ".aidw" / "contexts" / "exemplo" / "modes" / "go.md").read_text(encoding="utf-8")
        self.assertIn("| `review_approved` | `ASK_USER` |", go)

    def test_privacy_check_passes_clean_and_blocks_leaked_term(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve())
            (root / ".gitignore").write_text("contexts/\n.aidw/\naidw.config.toml\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "init"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "t@t.local"], check=True,
                           capture_output=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "T"], check=True, capture_output=True)
            # Clean tracked file with benign substrings (`orbital` has `orb`, `zetabyte` has `zeta`, neither a token)
            (root / "clean.md").write_text("See orbital telemetry and zetabyte metrics — clean.\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "add", ".gitignore", "clean.md"], check=True, capture_output=True)

            ctx_dir = root / "contexts" / "exemplo"
            subprocess.run(["git", "-C", str(ctx_dir), "init"], check=True, capture_output=True)
            (ctx_dir / "context.toml").write_text(
                (ctx_dir / "context.toml").read_text(encoding="utf-8")
                + '\n[privacy]\nterms = ["AcmeCorp", "Zeta", "Orb"]\n', encoding="utf-8")
            # Content inside contexts/ contains the private terms and must NOT fail the guard
            (ctx_dir / "secret-notes.md").write_text("AcmeCorp Zeta Orb internal note.\n", encoding="utf-8")

            check = ("context", "check", "exemplo", "--no-fetch", "--json")
            code, clean = self.aidw_json(root, *check)
            self.assertFalse([e for e in clean["errors"] if "privacy" in e], clean)

            # Leaking sensitive terms into a tracked AiDW file outside contexts/ triggers errors
            (root / "leaked.md").write_text("Bug in inv-zeta-timeout using AcmeCorpClient.\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "add", "leaked.md"], check=True, capture_output=True)
            code, chk = self.aidw_json(root, *check)
            self.assertEqual(code, 1)
            found = [e for e in chk["errors"] if "privacy:" in e and "leaked.md:1" in e]
            self.assertEqual(len(found), 2, chk)
            self.assertTrue(any("Zeta" in e for e in found) and any("AcmeCorp" in e for e in found), found)

            # Adding to [privacy] ignore exempts the path
            (ctx_dir / "context.toml").write_text(
                (ctx_dir / "context.toml").read_text(encoding="utf-8").replace(
                    'terms = ["AcmeCorp", "Zeta", "Orb"]',
                    'terms = ["AcmeCorp", "Zeta", "Orb"]\nignore = ["leaked.md"]'),
                encoding="utf-8")
            code, chk = self.aidw_json(root, *check)
            self.assertFalse([e for e in chk["errors"] if "privacy" in e], chk)

    def test_active_context_privacy_guard_on_real_repo(self) -> None:
        from aidw_core.config.context import privacy_check
        from aidw_core.config.context_data import load_context
        from aidw_core.config.store import load_config
        from aidw_core.infra.report import Report

        cfg = load_config()
        if cfg:  # only on a configured checkout
            result = privacy_check(load_context(cfg, Report(quiet=True)), root=REPO)
            self.assertTrue(result["ok"], result.get("errors"))

if __name__ == "__main__":
    unittest.main()
