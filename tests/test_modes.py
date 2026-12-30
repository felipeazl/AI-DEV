from __future__ import annotations

import json
import unittest

from helpers import REPO, Sandbox, make_sandbox, run_aidw
from aidw_core.config.defaults import MODE_ALIASES
from aidw_core.config.paths import MODE_SOURCES
from aidw_core.installation.render_skills import suggest_mode


class ModesTest(Sandbox):
    """The `/aidw` modes, their old names and the size of what the models read."""

    def setUp(self) -> None:
        self.root = make_sandbox(self.temp(), context="")

    def install(self) -> None:
        proc = run_aidw(self.root, "install", "--skip-cli")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_old_names_are_accepted_as_modes(self) -> None:
        self.install()
        for old, mode in (*MODE_ALIASES.items(), ("go", "go")):
            with self.subTest(old=old):
                code, d = self.aidw_json(self.root, "session", "bind", "--session", "s1", "--mode", old, "--json")
                self.assertEqual(code, 0, d)
                if mode == "knowledge":
                    self.assertIn("aidw:knowledge", d["note"])
                else:
                    self.assertEqual(d["mode"], mode, d)
                    self.assertTrue(any(f.endswith(f"/modes/{mode}.md") for f in d["rules"]), d)

    def test_router_suggests_the_mode(self) -> None:
        modes = (*MODE_SOURCES, "knowledge", "context", "providers")
        cases = {
            "survey 1234": "plan", "FIX us-1 bug 5": "go", "pr-review 77": "review", "": "go",
            "how many points is us-1234?": "plan", "https://github.com/o/r/pull/12": "review",
            "how does the token expire?": "ask", "us-1234": "go", "o que sabemos do sistema A": "knowledge",
        }
        for text, mode in cases.items():
            self.assertEqual(suggest_mode(text, modes)[0], mode, text)
        self.assertIn("estimate", (self.root / "aidw_core" / "installation" / "render_skills.py").read_text("utf-8"))

    def test_every_mode_has_its_instructions(self) -> None:
        self.install()
        skill = (self.root / ".aidw" / "marketplace" / "plugins" / "aidw" / "skills" / "aidw" / "SKILL.md"
                 ).read_text(encoding="utf-8")
        rules = self.root / ".aidw" / "contexts" / "no-context"
        for mode, source in MODE_SOURCES.items():
            self.assertIn(f"| `{mode}` | `/aidw {mode}", skill)
            if source:
                self.assertIn(f"# AiDW {mode}", (rules / "modes" / f"{mode}.md").read_text(encoding="utf-8"))
        runtime = json.loads((rules / "runtime.json").read_text(encoding="utf-8"))
        self.assertEqual(set(runtime["variants"]), {"explorer", "coder", "reviewer"})

    def test_prompts_stay_short(self) -> None:
        self.install()
        rules = self.root / ".aidw" / "contexts" / "no-context"
        words = lambda *paths: sum(len(p.read_text(encoding="utf-8").split()) for p in paths)  # noqa: E731
        shared = rules / "orchestrator.md"
        for mode, source in MODE_SOURCES.items():
            if source:
                with self.subTest(mode=mode):
                    self.assertLessEqual(words(shared, rules / "modes" / f"{mode}.md"), 2500 if mode == "go" else 1900)
        agents = sorted(REPO.glob("agents/*/AGENT.md"))
        self.assertEqual([a.parent.name for a in agents], ["coder", "explorer", "reviewer"])
        for agent in agents:
            self.assertLessEqual(words(agent), 600, agent.parent.name)


if __name__ == "__main__":
    unittest.main()
