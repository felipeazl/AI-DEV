"""Git-backed migration backup integrity checks."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from support.apply_support import REPO, git, load_aidw

worktrees = load_aidw(REPO)


class MigrationIntegrityTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        git(self.repo, 'init', '-q', '-b', 'main')
        (self.repo / 'binary').write_bytes(b'\x00before')
        (self.repo / 'deleted').write_text('before', encoding='utf-8')
        git(self.repo, 'add', '.')
        git(self.repo, 'commit', '-q', '-m', 'initial')
        self.entry = {'path': str(self.repo), 'repo': str(self.repo), 'links': []}
        self.backup = self.root / 'backup'

    def changes(self):
        (self.repo / 'binary').write_bytes(b'\x00after\xff')
        (self.repo / 'deleted').unlink()
        (self.repo / 'new').write_bytes(b'\x00untracked')

    def test_round_trip_and_idempotence(self):
        self.changes()
        manifest, error = worktrees.migration_backup(self.entry, self.backup)
        self.assertFalse(error)
        self.assertIsNotNone(manifest)
        git(self.repo, 'reset', '--hard', 'HEAD')
        (self.repo / 'new').unlink()
        self.assertEqual(worktrees.migration_restore(self.repo, manifest), '')
        self.assertEqual((self.repo / 'binary').read_bytes(), b'\x00after\xff')
        self.assertFalse((self.repo / 'deleted').exists())
        self.assertEqual((self.repo / 'new').read_bytes(), b'\x00untracked')
        self.assertEqual(worktrees.migration_restore(self.repo, manifest), '')

    def test_backup_rejects_git_read_failure(self):
        self.changes()
        original = subprocess.run
        for operation in ('status', 'ls-files'):
            def fail(command, *args, **kwargs):
                if operation in command:
                    return subprocess.CompletedProcess(command, 1, stdout=b'', stderr=b'failed')
                return original(command, *args, **kwargs)
            with self.subTest(operation=operation), patch.object(subprocess, 'run', side_effect=fail):
                manifest, error = worktrees.migration_backup(self.entry, self.backup / operation)
                self.assertIsNone(manifest)
                self.assertTrue(error)

    def test_tampered_backup_rejected(self):
        self.changes()
        manifest, error = worktrees.migration_backup(self.entry, self.backup)
        self.assertFalse(error)
        git(self.repo, 'reset', '--hard', 'HEAD')
        (self.repo / 'new').unlink()
        (self.backup / 'untracked' / 'new').write_bytes(b'altered')
        self.assertTrue(worktrees.migration_restore(self.repo, manifest))

    def test_legacy_manifest_is_rejected_without_changes(self):
        self.changes()
        manifest, error = worktrees.migration_backup(self.entry, self.backup)
        self.assertFalse(error)
        for key in ('version', 'hashes', 'integrity'):
            manifest.pop(key, None)
        git(self.repo, 'reset', '--hard', 'HEAD')
        (self.repo / 'new').unlink()
        self.assertTrue(worktrees.migration_restore(self.repo, manifest))
        self.assertEqual(git(self.repo, 'status', '--porcelain'), '')
        self.assertEqual((self.repo / 'binary').read_bytes(), b'\x00before')
        self.assertTrue((self.repo / 'deleted').exists())
        self.assertFalse((self.repo / 'new').exists())


    def test_tampered_patch_rejected_without_changes(self):
        self.changes()
        manifest, error = worktrees.migration_backup(self.entry, self.backup)
        self.assertFalse(error)
        git(self.repo, 'reset', '--hard', 'HEAD')
        (self.repo / 'new').unlink()
        (self.backup / 'changes.patch').write_bytes(b'tampered')
        self.assertTrue(worktrees.migration_restore(self.repo, manifest))
        self.assertEqual(git(self.repo, 'status', '--porcelain'), '')
        self.assertEqual((self.repo / 'binary').read_bytes(), b'\x00before')

    def test_rename_round_trip(self):
        git(self.repo, 'mv', 'deleted', 'renamed')
        manifest, error = worktrees.migration_backup(self.entry, self.backup)
        self.assertFalse(error)
        git(self.repo, 'reset', '--hard', 'HEAD')
        self.assertEqual(worktrees.migration_restore(self.repo, manifest), '')
        self.assertFalse((self.repo / 'deleted').exists())
        self.assertEqual((self.repo / 'renamed').read_text(encoding='utf-8'), 'before')
        self.assertEqual(worktrees.migration_restore(self.repo, manifest), '')

    def test_staged_patch_required_before_restoring(self):
        self.changes()
        git(self.repo, 'add', 'binary')
        manifest, error = worktrees.migration_backup(self.entry, self.backup)
        self.assertFalse(error)
        git(self.repo, 'reset', '--hard', 'HEAD')
        (self.repo / 'new').unlink()
        staged = self.backup / 'staged.patch'
        staged.write_bytes(b'corrupted')
        self.assertIn('Staged', worktrees.migration_restore(self.repo, manifest))
        staged.unlink()
        self.assertTrue(worktrees.migration_restore(self.repo, manifest))
        manifest['integrity'].pop('staged_patch_sha256')
        self.assertIn('integrity', worktrees.migration_restore(self.repo, manifest))
        self.assertEqual(git(self.repo, 'status', '--porcelain'), '')

    def test_intent_to_add_stops_before_backup(self):
        (self.repo / 'intent').write_text('draft', encoding='utf-8')
        git(self.repo, 'add', '-N', 'intent')
        manifest, error = worktrees.migration_backup(self.entry, self.backup)
        self.assertIsNone(manifest)
        self.assertIn('intent-to-add', error)
        self.assertFalse(self.backup.exists())

    def git_bytes(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), *args], check=True,
                              capture_output=True).stdout

    def test_preserves_index_and_worktree_independently(self):
        (self.repo / 'three').write_text('head\n', encoding='utf-8')
        (self.repo / 'reverted').write_text('head\n', encoding='utf-8')
        (self.repo / 'rename-source').write_text('rename\n', encoding='utf-8')
        git(self.repo, 'add', '.')
        git(self.repo, 'commit', '-q', '-m', 'fixtures')
        (self.repo / 'three').write_text('index\n', encoding='utf-8')
        (self.repo / 'reverted').write_text('index\n', encoding='utf-8')
        (self.repo / 'binary').write_bytes(b'\x00index\xff')
        (self.repo / 'added').write_text('index\n', encoding='utf-8')
        git(self.repo, 'add', 'three', 'reverted', 'binary', 'added')
        git(self.repo, 'rm', '-q', 'deleted')
        git(self.repo, 'mv', 'rename-source', 'rename-target')
        (self.repo / 'three').write_text('worktree\n', encoding='utf-8')
        (self.repo / 'reverted').write_text('head\n', encoding='utf-8')
        (self.repo / 'binary').write_bytes(b'\x00worktree\xfe')
        (self.repo / 'added').write_text('worktree\n', encoding='utf-8')
        expected = (self.git_bytes('diff', '--cached', '--binary'),
                    self.git_bytes('diff', '--binary'),
                    *(self.git_bytes('show', ':' + name) for name in ('three', 'reverted', 'binary', 'added')))
        manifest, error = worktrees.migration_backup(self.entry, self.backup)
        self.assertFalse(error)
        git(self.repo, 'reset', '--hard', 'HEAD')
        self.assertEqual(worktrees.migration_restore(self.repo, manifest), '')
        def state():
            return (self.git_bytes('diff', '--cached', '--binary'),
                    self.git_bytes('diff', '--binary'),
                    *(self.git_bytes('show', ':' + name) for name in ('three', 'reverted', 'binary', 'added')))
        self.assertEqual(state(), expected)
        self.assertEqual(worktrees.migration_restore(self.repo, manifest), '')
        self.assertEqual(state(), expected)
        git(self.repo, 'add', 'three')
        before = state()
        self.assertTrue(worktrees.migration_restore(self.repo, manifest))
        self.assertEqual(state(), before)
