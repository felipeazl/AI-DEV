"""Codex installation must not follow redirected destination directories."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from support.apply_support import make_sandbox, run_aidw


class CodexInstallLinksTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmpdir.cleanup)
        self.tmp = Path(self.tmpdir.name).resolve()
        self.root = make_sandbox(self.tmp, 'claude', 'native', '')
        self.outside = self.tmp / 'outside'
        self.outside.mkdir()
        self.marker = self.outside / 'aidw-coder.toml'
        self.marker.write_text('user data', encoding='utf-8')

    def link_agents(self):
        home = self.tmp / 'codex-home'
        home.mkdir(exist_ok=True)
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(self.outside), str(home / 'agents'))
        else:
            os.symlink(self.outside, home / 'agents', target_is_directory=True)

    def test_install_rejects_link_even_with_force(self):
        self.link_agents()
        for extra in ((), ('--force',)):
            with self.subTest(extra=extra):
                proc = run_aidw(self.root, 'install', '--provider', 'codex', *extra)
                self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertEqual(self.marker.read_text(encoding='utf-8'), 'user data')
                self.assertEqual(sorted(p.name for p in self.outside.iterdir()), ['aidw-coder.toml'])

    def test_uninstall_does_not_follow_link(self):
        proc = run_aidw(self.root, 'install', '--provider', 'codex')
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        agents = self.tmp / 'codex-home' / 'agents'
        agents.rename(self.tmp / 'saved-agents')
        self.link_agents()
        proc = run_aidw(self.root, 'uninstall', '--provider', 'codex')
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.marker.read_text(encoding='utf-8'), 'user data')

    def test_update_preserves_unrecorded_file(self):
        proc = run_aidw(self.root, 'install', '--provider', 'codex')
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        manifest = self.root / '.aidw' / 'install-manifest.json'
        data = json.loads(manifest.read_text(encoding='utf-8'))
        target = self.tmp / 'codex-home' / 'agents' / 'aidw-coder.toml'
        data['codex']['files'].pop(str(target))
        manifest.write_text(json.dumps(data), encoding='utf-8')
        target.write_text('new user file', encoding='utf-8')
        proc = run_aidw(self.root, 'install', '--provider', 'codex')
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(target.read_text(encoding='utf-8'), 'new user file')
