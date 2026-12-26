from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from support.apply_support import load_aidw, make_sandbox, run_aidw


class AutoTriageTest(unittest.TestCase):
    def add_review(self, root: Path, value: str) -> None:
        cfg = root / "aidw.config.toml"
        cfg.write_text(cfg.read_text(encoding="utf-8") + f'\n[review]\nauto_triage = "{value}"\n',
                       encoding="utf-8")

    def render(self, root: Path) -> str:
        aidw = load_aidw(root)
        rep = aidw.Report(quiet=True)
        built = aidw.build(aidw.load_config(), aidw.load_catalog(), rep)
        self.assertEqual(rep.errors, [])
        return built["orchestrator_md"]

    def test_off_hides_the_block_and_keeps_resume_and_task_rules(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-auto-triage-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            text = self.render(root)
            self.assertNotIn("Automatic triage", text)
            self.assertNotIn("Decided by: auto", text)
            self.assertIn("demand show <id>", text)
            self.assertIn("--dead-end", text)
            self.assertIn("--open-question", text)
            self.assertIn("--answered", text)
            self.assertIn("docs/PRODUCT.md", text)
            self.assertIn("docs/DESIGN.md", text)
            self.assertIn("docs/SECURITY.md", text)
            self.assertIn("validation.verify", text)

            self.add_review(root, "off")
            self.assertNotIn("Decided by: auto", self.render(root))

    def test_suggestions_shows_the_automatic_triage_block(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-auto-triage-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            self.add_review(root, "suggestions")
            text = self.render(root)
            for phrase in ("Automatic triage", "CRITICO", "IMPORTANTE", "SUGESTAO", "DUVIDA",
                           "Decided by: auto", "USER_REVIEW", "CODER_FIX"):
                self.assertIn(phrase, text)

    def test_configure_keeps_the_choice(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-auto-triage-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo", minimal=True)
            self.add_review(root, "suggestions")
            aidw = load_aidw(root)
            self.assertIn('[review]\nauto_triage = "suggestions"', aidw.render_config(aidw.load_config()))

    def test_invalid_value_fails_with_a_clear_error(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-auto-triage-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            self.add_review(root, "sometimes")
            proc = run_aidw(root, "apply", "--dry-run")
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("[review] auto_triage = 'sometimes' is unknown (use one of: off, suggestions)",
                          proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
