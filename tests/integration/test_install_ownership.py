"""Installation ownership contracts with isolated provider homes."""
import json
import tempfile
import unittest
from pathlib import Path

from support.apply_support import make_sandbox, run_aidw


class InstallOwnershipTest(unittest.TestCase):
    def snapshot(self, base):
        return {p.relative_to(base).as_posix(): p.read_bytes() if p.is_file() else None
                for root in (base / "aidw" / ".aidw", *(d for d in base.iterdir() if d.name != "aidw"))
                for p in (root, *root.rglob("*")) if p.exists()}

    def setup_provider(self, base, provider):
        root = make_sandbox(base, "claude", "native", "exemplo")
        home = base / "gemini-home"
        home.mkdir()
        (home / "models_cache.json").write_text(json.dumps({"models": ["gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen", "gemini-helium"]}), encoding="utf-8")
        args = ("--skip-cli",) if provider == "claude" else ("--provider", provider)
        target = {"claude": root / ".aidw" / "marketplace" / "plugins" / "aidw" / "agents" / "coder.md",
                  "codex": base / "codex-home" / "agents" / "aidw-coder.toml",
                  "gemini": base / "antigravity-plugins" / "aidw" / "skills" / "aidw" / "SKILL.md"}[provider]
        return root, args, target

    def test_manual_file_requires_force_without_partial_writes(self):
        for provider in ("claude", "codex", "gemini"):
            with self.subTest(provider=provider), tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
                base = Path(tmp).resolve()
                root, args, target = self.setup_provider(base, provider)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"manual content\n")
                before = self.snapshot(base)
                for extra in (("--dry-run",), ()):
                    proc = run_aidw(root, "install", *args, *extra)
                    self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                    self.assertEqual(self.snapshot(base), before)
                proc = run_aidw(root, "install", *args, "--force")
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertNotEqual(target.read_bytes(), b"manual content\n")
                proc = run_aidw(root, "uninstall", *args)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertFalse(target.exists())

    def test_all_checks_last_provider_before_writing_first(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            base = Path(tmp).resolve()
            root, _, target = self.setup_provider(base, "gemini")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"manual")
            before = self.snapshot(base)
            proc = run_aidw(root, "install", "--provider", "all", "--skip-cli")
            self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("not managed by AiDW", proc.stdout)
            self.assertEqual(self.snapshot(base), before)

    def test_identical_unowned_files_require_force(self):
        for provider in ("claude", "codex", "gemini"):
            with self.subTest(provider=provider), tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
                base = Path(tmp).resolve()
                root, args, target = self.setup_provider(base, provider)
                proc = run_aidw(root, "install", *args)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                manifest = root / ".aidw" / "install-manifest.json"
                manifest.unlink()
                before = self.snapshot(base)
                proc = run_aidw(root, "install", *args)
                self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertEqual(self.snapshot(base), before)
                proc = run_aidw(root, "install", *args, "--force")
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                proc = run_aidw(root, "uninstall", *args)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertFalse(target.exists())

    def test_unreadable_manifest_blocks_even_force(self):
        for provider in ("claude", "codex", "gemini"):
            with self.subTest(provider=provider), tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
                base = Path(tmp).resolve()
                root, args, _ = self.setup_provider(base, provider)
                manifest = root / ".aidw" / "install-manifest.json"
                manifest.parent.mkdir(parents=True, exist_ok=True)
                manifest.write_text("{invalid", encoding="utf-8")
                before = self.snapshot(base)
                for extra in ((), ("--force",), ("--dry-run",)):
                    proc = run_aidw(root, "install", *args, *extra)
                    self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                    self.assertEqual(self.snapshot(base), before)
