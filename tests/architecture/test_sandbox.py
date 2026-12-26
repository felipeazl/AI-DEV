"""Isolation and resource selection for disposable test sandboxes."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from support.apply_support import CORE_SOURCES, SOURCES, load_aidw, make_sandbox


class SandboxTest(unittest.TestCase):
    def test_minimal_roots_are_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            first, second = base / "first", base / "second"
            first.mkdir()
            second.mkdir()
            a = make_sandbox(first, "claude", "native", "exemplo", minimal=True)
            b = make_sandbox(second, "codex", "headless", "exemplo", minimal=True)
            for name in CORE_SOURCES:
                self.assertTrue((a / name).exists(), name)
            for name in set(SOURCES) - set(CORE_SOURCES):
                self.assertFalse((a / name).exists(), name)
            config = b / "aidw.config.toml"
            before = config.read_bytes()
            (a / "aidw.config.toml").write_text("changed", encoding="utf-8")
            self.assertEqual(config.read_bytes(), before)
            self.assertEqual(load_aidw(b).load_config()["worktree"]["root"], (second / "wt").as_posix())
            self.assertTrue((b / "contexts" / "exemplo").is_dir())

    def test_imports_restored_when_loading_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "aidw.py").write_text("import aidw_core\nraise RuntimeError('failure')\n", encoding="utf-8")
            (root / "aidw_core").mkdir()
            (root / "aidw_core" / "__init__.py").write_text("", encoding="utf-8")
            old_path = sys.path[:]
            old_modules = {k: v for k, v in sys.modules.items() if k == "aidw_core" or k.startswith("aidw_core.") or k == "aidw_guard"}
            with self.assertRaisesRegex(RuntimeError, "failure"):
                load_aidw(root)
            self.assertEqual(sys.path, old_path)
            self.assertEqual({k: v for k, v in sys.modules.items() if k == "aidw_core" or k.startswith("aidw_core.") or k == "aidw_guard"}, old_modules)

    def test_preparation_failure_does_not_change_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_path = sys.path[:]
            old_modules = dict(sys.modules)
            with patch("support.apply_support.shutil.copy2", side_effect=OSError("copy failure")):
                with self.assertRaisesRegex(OSError, "copy failure"):
                    make_sandbox(Path(tmp), "claude", "native", "exemplo", minimal=True)
            self.assertEqual(sys.path, old_path)
            self.assertEqual(sys.modules, old_modules)
