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


class InstallTest(Sandbox):
    """Install and uninstall keep what the user has."""

    USER_SETTINGS = {"theme": "dark", "permissions": {"allow": ["Bash(git *)", "Bash(ls *)"]},
                     "env": {"MCP_TIMEOUT": "123"}}

    def marketplace(self, root: Path) -> dict[str, bytes]:
        base = root / ".aidw" / "marketplace"
        return {p.relative_to(base).as_posix(): p.read_bytes() for p in base.rglob("*") if p.is_file()}

    def sandbox_with_settings(self, tmp: str) -> tuple[Path, Path]:
        root = make_sandbox(Path(tmp).resolve())
        settings = root.parent / "claude-home" / "settings.json"
        settings.parent.mkdir()
        settings.write_text(json.dumps(self.USER_SETTINGS, indent=2) + "\n", encoding="utf-8")
        return root, settings

    def test_install_uninstall(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve())
            settings = root.parent / "claude-home" / "settings.json"
            settings.parent.mkdir()
            original = json.dumps(self.USER_SETTINGS, indent=2) + "\n"
            settings.write_text(original, encoding="utf-8")

            proc = run_aidw(root, "install", "--skip-cli")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            files = self.marketplace(root)
            base = "plugins/aidw"
            self.assertIn(".claude-plugin/marketplace.json", files)
            self.assertIn(f"{base}/agents/coder.md", files)
            rules = root / ".aidw" / "contexts" / "exemplo"
            self.assertTrue((rules / "skills" / "skill-exemplo" / "SKILL.md").is_file(), "a context's skill is its own")
            self.assertNotIn(f"{base}/skills/skill-exemplo/SKILL.md", files, "the plugin is neutral")
            shared = (rules / "orchestrator.md").read_text(encoding="utf-8")
            orq = files[f"{base}/skills/aidw/SKILL.md"].decode("utf-8")
            go = (rules / "modes" / "go.md").read_text(encoding="utf-8")
            self.assertIn("disable-model-invocation: true", orq)
            self.assertIn("aidw:coder", go, "the agents with the plugin name")
            self.assertIn(f'python "{root.as_posix()}/aidw.py" record', shared, "aidw.py by absolute path")
            self.assertIn(f"{(rules / 'reference').as_posix()}/etapa.md", go)
            self.assertIn("[AiDW]", files[f"{base}/agents/coder.md"].decode("utf-8"))
            done = files[f"{base}/skills/done/SKILL.md"].decode("utf-8")
            self.assertIn("disable-model-invocation: true", done, "/aidw:done only when the user calls it")
            self.assertNotIn("user-invocable", done, "a command of its own: stays in the / menu")
            for mode_skill in ("knowledge", "context", "providers"):  # modes of /aidw, out of the / menu
                self.assertIn("\nuser-invocable: false\n", files[f"{base}/skills/{mode_skill}/SKILL.md"].decode("utf-8"))
            self.assertEqual(sorted(k.split("/")[3] for k in files if k.startswith(f"{base}/skills/")
                                    and k.endswith("/SKILL.md") and "user-invocable: false"
                                    not in files[k].decode("utf-8")), ["aidw", "done", "list"],
                             "the / menu: /aidw, /aidw:list and /aidw:done")
            self.assertIn("session unbind", done, "done takes the session out of the mode without the hook")
            self.assertIn("session unbind", files[f"{base}/skills/aidw/modes/exit.md"].decode("utf-8"))
            self.assertNotIn("user-invocable", orq)
            self.assertIn("session bind --mode <mode>", orq, "the router turns the mode on without the hook")
            modes = json.loads((rules / "runtime.json").read_text(encoding="utf-8"))["modes"]
            self.assertEqual((list(modes), modes["suporte-exemplo"]["args"]), (["suporte-exemplo"], "<número do chamado>"),
                             "a context's mode comes from its package")
            self.assertNotIn("aidw: admin", done)
            data = json.loads(settings.read_text(encoding="utf-8"))
            self.assertEqual(data["theme"], "dark")
            self.assertIn("Bash(rm -rf *)", data["permissions"]["deny"])
            self.assertIn("Bash(git commit *)", data["permissions"]["ask"])
            for sub in ("record *", "demand *", "worktree *", "project *", "context *"):
                self.assertIn(f'PowerShell(python "{root.as_posix()}/aidw.py" {sub})', data["permissions"]["allow"])
            self.assertEqual(data["env"]["MCP_TIMEOUT"], "123", "the user's value wins")

            before = (self.marketplace(root), settings.read_text(encoding="utf-8"))
            again = run_aidw(root, "install", "--skip-cli")
            self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
            self.assertEqual((self.marketplace(root), settings.read_text(encoding="utf-8")), before,
                             "install is not idempotent")

            edited = root / ".aidw" / "marketplace" / base / "agents" / "coder.md"
            edited.write_text("edited by hand\n", encoding="utf-8")
            conflict = run_aidw(root, "install", "--skip-cli")
            self.assertEqual(conflict.returncode, 1)
            self.assertIn("changed outside AiDW", conflict.stdout)
            self.assertEqual(run_aidw(root, "install", "--skip-cli", "--force").returncode, 0)

            gone = run_aidw(root, "uninstall", "--skip-cli")
            self.assertEqual(gone.returncode, 0, gone.stdout + gone.stderr)
            self.assertEqual(json.loads(settings.read_text(encoding="utf-8")), self.USER_SETTINGS,
                             "uninstall must give the user's settings back as they were")
            self.assertFalse((root / ".aidw" / "marketplace").exists())
            self.assertFalse((root / ".aidw" / "install-manifest.json").exists())

    def test_install_of_an_older_version_is_left_untouched(self) -> None:
        """Codex and Antigravity left the main line: install says so once and neither touches nor forgets them."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root, _ = self.sandbox_with_settings(tmp)
            old = root.parent / "codex-home" / "agents" / "aidw-coder.toml"
            old.parent.mkdir(parents=True, exist_ok=True)
            old.write_text("old\n", encoding="utf-8")
            entry = {"files": {str(old): "0" * 64}}
            manifest = root / ".aidw" / "install-manifest.json"
            manifest.parent.mkdir(exist_ok=True)
            manifest.write_text(json.dumps({"codex": entry, "gemini": {"files": {}}}), encoding="utf-8")
            proc = run_aidw(root, "install", "--skip-cli")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            for host in ("codex", "gemini"):
                self.assertIn(f"run `python aidw.py uninstall --provider {host}` with the previous AiDW version",
                              proc.stdout)
            gone = run_aidw(root, "uninstall", "--skip-cli")
            self.assertEqual(gone.returncode, 0, gone.stdout + gone.stderr)
            self.assertEqual(old.read_text(encoding="utf-8"), "old\n")
            self.assertEqual(json.loads(manifest.read_text(encoding="utf-8"))["codex"], entry)

    def test_uninstall_without_manifest_warns(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root, _ = self.sandbox_with_settings(tmp)
            self.assertEqual(run_aidw(root, "install", "--skip-cli").returncode, 0)
            (root / ".aidw" / "install-manifest.json").unlink()
            proc = run_aidw(root, "uninstall", "--skip-cli")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("manifest missing", proc.stdout)

    def snapshot(self, base):
        return {p.relative_to(base).as_posix(): p.read_bytes() if p.is_file() else None
                for root in (base / "aidw" / ".aidw", *(d for d in base.iterdir() if d.name != "aidw"))
                for p in (root, *root.rglob("*")) if p.exists()}

    def setup_claude(self, base):
        root = make_sandbox(base)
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


if __name__ == "__main__":
    unittest.main()
