"""Regression contracts for core/context skills across the supported providers."""

from __future__ import annotations

import json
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
        gemini_home = tmp / "gemini-home"
        gemini_home.mkdir()
        # The test is hermetic: Gemini discovery uses only this local cache.
        (gemini_home / "models_cache.json").write_text(
            json.dumps({"models": ["gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen", "gemini-helium"]}),
            encoding="utf-8",
        )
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
        root, tmp = self.sandbox()
        proc = run_aidw(root, "install", "--provider", "all", "--skip-cli")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        claude = root / ".aidw" / "marketplace" / "plugins" / "aidw"
        codex = tmp / "agents-skills"
        gemini = tmp / "antigravity-plugins" / "aidw"
        for base, prefix in ((claude / "skills", ""), (codex, "aidw-"), (gemini / "skills", "aidw-")):
            for name in EXPECTED_SKILLS:
                if base == claude / "skills" and name in CONTEXT_SKILLS:  # the plugin is neutral
                    base_dir = root / ".aidw" / "contexts" / "exemplo" / "skills"
                else:
                    base_dir = base
                skill = base_dir / f"{prefix}{name}" / "SKILL.md"
                self.assertTrue(skill.is_file(), f"{skill} was not installed")

        # Context references are copied into each provider's own managed tree.
        for ref in (
            root / ".aidw" / "contexts" / "exemplo" / "reference" / "etapa.md",
            codex / "aidw" / "reference" / "etapa.md",
            gemini / "skills" / "aidw" / "reference" / "etapa.md",
        ):
            self.assertTrue(ref.is_file(), ref)
            self.assertIn("TEXTO-REFERENCIA-ORQUESTRADOR", ref.read_text(encoding="utf-8"))

        # Check invocation policy on the same installation.
        claude_done = (claude / "skills" / "done" / "SKILL.md").read_text(encoding="utf-8")
        gemini_done = (gemini / "skills" / "aidw-done" / "SKILL.md").read_text(encoding="utf-8")
        codex_done = (codex / "aidw-done" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("disable-model-invocation: true", claude_done)
        self.assertNotIn("disable-model-invocation:", gemini_done)
        self.assertNotIn("disable-model-invocation:", codex_done)
        policy = codex / "aidw-done" / "agents" / "openai.yaml"
        self.assertTrue(policy.is_file())
        self.assertIn("allow_implicit_invocation: false", policy.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
