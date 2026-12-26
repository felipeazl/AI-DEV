"""Integration contract for the named installation profiles (stage 4.1).

These tests deliberately exercise the command line rather than installation
internals: a profile is a user-facing selection, and its ownership must remain
observable in the manifest and in the files left in a sandbox.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from support.apply_support import make_sandbox, run_aidw, snapshot


class ProfilesIntegrationTest(unittest.TestCase):
    def _root(self, tmp: str, context: str = "exemplo") -> Path:
        return make_sandbox(Path(tmp).resolve(), "claude", "native", context)

    def test_cli_worker_mode_is_per_host_and_reversible(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = self._root(tmp)
            for mode, expected in (("deepseek", "inline"), ("native", "native")):
                result = run_aidw(root, "install", "--profile", "claude", "--skip-cli", "--workers", mode)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                for host, method in (("claude-code", expected), ("t3-code", "inline")):
                    route = run_aidw(root, "route", "--host", host, "--role", "reviewer", "--json", "--no-save")
                    self.assertEqual(json.loads(route.stdout)["method"], method)
                self.assertFalse((root / ".aidw/workers-codex.txt").exists())

    def test_install_accepts_repeated_profiles_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-profiles-") as tmp:
            root = self._root(tmp)
            first = run_aidw(root, "install", "--skip-cli", "--profile", "claude",
                              "--profile", "claude")
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            manifest = root / ".aidw" / "install-manifest.json"
            self.assertTrue(manifest.is_file())
            before = snapshot(root, ("claude-home/settings.json",))
            second = run_aidw(root, "install", "--skip-cli", "--profile", "claude",
                               "--profile", "claude")
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            self.assertEqual(snapshot(root, ("claude-home/settings.json",)), before)

    def test_antigravity_and_t3_do_not_install_claude(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-profiles-") as tmp:
            root = self._root(tmp)
            cache = Path(tmp) / "gemini-home" / "models_cache.json"
            cache.parent.mkdir(exist_ok=True)
            cache.write_text(json.dumps({"models": ["gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen", "gemini-helium"]}))
            proc = run_aidw(root, "install", "--skip-cli", "--profile", "antigravity",
                             "--profile", "t3")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue((root / ".aidw" / "t3" / "AGENTS.md").is_file())
            self.assertFalse((root / ".aidw" / "marketplace").exists(),
                             "selecting antigravity+t3 must not implicitly install Claude")
            self.assertTrue((Path(tmp) / "antigravity-plugins" / "aidw").is_dir())

    def test_t3_isolated_refresh_is_discoverable_from_a_new_session(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-profiles-") as tmp:
            root = self._root(tmp)
            proc = run_aidw(root, "install", "--profile", "t3")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            instructions = root / ".aidw" / "t3" / "AGENTS.md"
            self.assertTrue(instructions.is_file())
            text = instructions.read_text(encoding="utf-8")
            self.assertIn("AiDW", text)
            self.assertTrue(any(token in text.lower() for token in ("session", "chat", "read")), text)
            before = instructions.read_bytes()
            refresh = run_aidw(root, "install")
            self.assertFalse((root / ".aidw" / "marketplace").exists())
            self.assertEqual(refresh.returncode, 0, refresh.stdout + refresh.stderr)
            self.assertEqual(instructions.read_bytes(), before, "isolated refresh is idempotent")
            self.assertFalse((root / "AGENTS.md").exists(), "T3 instructions have one owned, discoverable location")

    def test_provider_and_profile_cannot_be_mixed_before_any_write(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-profiles-") as tmp:
            root = self._root(tmp)
            before = snapshot(root, ("claude-home/settings.json",))
            proc = run_aidw(root, "install", "--skip-cli", "--provider", "claude", "--profile", "t3")
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("provider", (proc.stdout + proc.stderr).lower())
            self.assertEqual(snapshot(root, ("claude-home/settings.json",)), before)
            proc = run_aidw(root, "uninstall", "--skip-cli", "--provider", "claude", "--profile", "t3")
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(snapshot(root, ("claude-home/settings.json",)), before)

    def test_dry_run_does_not_change_runtime_manifest_hooks_or_profile_files(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-profiles-") as tmp:
            root = self._root(tmp)
            settings = root.parent / "claude-home" / "settings.json"
            settings.parent.mkdir(parents=True, exist_ok=True)
            settings.write_text(json.dumps({"hooks": {"Stop": [{"command": "user-hook"}]}}, indent=2),
                                encoding="utf-8")
            before = snapshot(root, ("claude-home/settings.json",))
            proc = run_aidw(root, "install", "--dry-run", "--skip-cli", "--profile", "claude",
                             "--profile", "t3")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(snapshot(root, ("claude-home/settings.json",)), before)
            self.assertFalse((root / ".aidw" / "runtime.json").exists())
            self.assertFalse((root / ".aidw" / "t3" / "AGENTS.md").exists())

    def test_claude_and_t3_can_be_removed_in_either_order_without_losing_user_files(self) -> None:
        for order in (("claude", "t3"), ("t3", "claude")):
            with self.subTest(order=order), tempfile.TemporaryDirectory(prefix="aidw-profiles-") as tmp:
                root = self._root(tmp)
                settings = root.parent / "claude-home" / "settings.json"
                settings.parent.mkdir(parents=True, exist_ok=True)
                original = '{"theme":"user", "hooks":{"Stop":[{"command":"user-hook"} ]}}\n'
                settings.write_text(original, encoding="utf-8")
                installed = run_aidw(root, "install", "--skip-cli", "--profile", "claude",
                                      "--profile", "t3")
                self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)
                for profile in order:
                    removed = run_aidw(root, "uninstall", "--skip-cli", "--profile", profile)
                    self.assertEqual(removed.returncode, 0, removed.stdout + removed.stderr)
                    current = json.loads(settings.read_text(encoding="utf-8"))
                    self.assertEqual(current["theme"], "user")
                    self.assertIn({"command": "user-hook"}, current["hooks"]["Stop"])
                    if profile == order[0]:
                        survivor = "install-manifest.json" if profile == "t3" else "t3/AGENTS.md"
                        self.assertTrue((root / ".aidw" / survivor).is_file())
                    if profile == "claude":
                        self.assertFalse((root / ".aidw" / "marketplace").exists())
                    else:
                        self.assertFalse((root / ".aidw" / "t3").exists())
                self.assertFalse((root / ".aidw" / "install-manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
