"""Installation ownership contracts with isolated homes."""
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

    def setup_claude(self, base):
        root = make_sandbox(base, "claude", "native", "exemplo")
        args = ("--skip-cli",)
        target = root / ".aidw" / "marketplace" / "plugins" / "aidw" / "agents" / "coder.md"
        return root, args, target

    def test_manual_file_requires_force_without_partial_writes(self):
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            base = Path(tmp).resolve()
            root, args, target = self.setup_claude(base)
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

    def test_identical_unowned_files_require_force(self):
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            base = Path(tmp).resolve()
            root, args, target = self.setup_claude(base)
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
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            base = Path(tmp).resolve()
            root, args, _ = self.setup_claude(base)
            manifest = root / ".aidw" / "install-manifest.json"
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text("{invalid", encoding="utf-8")
            before = self.snapshot(base)
            for extra in ((), ("--force",), ("--dry-run",)):
                proc = run_aidw(root, "install", *args, *extra)
                self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertEqual(self.snapshot(base), before)
