"""Regression contracts for core/context skills in the installed plugin."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from support.apply_support import load_aidw, make_sandbox, run_aidw


CORE_SKILLS = {
    "code-review",
    "context",
    "database-safe",
    "done",
    "knowledge",
    "prepare-worktree",
    "providers",
    "to-spec",
    "verify-premise",
}
CONTEXT_SKILLS = {"skill-exemplo", "suporte-exemplo"}
EXPECTED_SKILLS = CORE_SKILLS | CONTEXT_SKILLS


class SkillContractTest(unittest.TestCase):
    def sandbox(self) -> tuple[Path, Path]:
        tmp = Path(self.tmpdir.name).resolve()
        root = make_sandbox(tmp, "claude", "native", "exemplo")
        return root, tmp

    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory(prefix="aidw-skills-", ignore_cleanup_errors=True)
        self.addCleanup(self.tmpdir.cleanup)

    def test_core_and_context_skills_are_discovered_without_private_context(self) -> None:
        root, _ = self.sandbox()
        aidw = load_aidw(root)
        rep = aidw.Report(quiet=True)
        ctx = aidw.load_context(aidw.load_config(), rep)
        skills = aidw.available_skills(ctx, rep)

        self.assertEqual(rep.errors, [])
        self.assertTrue(EXPECTED_SKILLS <= set(skills), sorted(set(EXPECTED_SKILLS) - set(skills)))
        for name in EXPECTED_SKILLS:
            self.assertTrue((skills[name] / "SKILL.md").is_file(), name)

    def test_installed_skills_references_and_invocation_policy(self) -> None:
        root, _ = self.sandbox()
        proc = run_aidw(root, "install", "--provider", "all", "--skip-cli")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        claude = root / ".aidw" / "marketplace" / "plugins" / "aidw"
        for name in EXPECTED_SKILLS:
            base = claude / "skills"
            if name in CONTEXT_SKILLS:  # the plugin is neutral
                base = root / ".aidw" / "contexts" / "exemplo" / "skills"
            skill = base / name / "SKILL.md"
            self.assertTrue(skill.is_file(), f"{skill} was not installed")

        # Context references are copied into the managed tree.
        ref = root / ".aidw" / "contexts" / "exemplo" / "reference" / "etapa.md"
        self.assertTrue(ref.is_file(), ref)
        self.assertIn("TEXTO-REFERENCIA-ORQUESTRADOR", ref.read_text(encoding="utf-8"))

        # Check invocation policy on the same installation.
        done = (claude / "skills" / "done" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("disable-model-invocation: true", done)


if __name__ == "__main__":
    unittest.main()
