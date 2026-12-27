import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from aidw_core.workspace import worktree_cleanup, worktree_lifecycle


class BranchCleanupTest(unittest.TestCase):
    def test_branch_invalid_and_base_missing(self):
        fail = SimpleNamespace(returncode=1)
        ok = SimpleNamespace(returncode=0)
        with patch.object(worktree_lifecycle, 'git_proc', return_value=fail):
            branch, base, error = worktree_lifecycle.plan_branch_base(None, Path('repo'), 'us-42', 'Feature', 'main', [])
        self.assertEqual(branch, 'aidw/42-feature')
        self.assertIn('invalid branch', error)
        with patch.object(worktree_lifecycle, 'git_proc', side_effect=[ok, fail]), patch.object(worktree_lifecycle, 'git_out', return_value=''):
            _, _, error = worktree_lifecycle.plan_branch_base(None, Path('repo'), 'us-42', '', 'missing', [])
        self.assertIn('does not exist', error)

    def test_cleanup_age_boundary_and_dirty_conflict(self):
        entries = [{'path': 'one', 'repo': 'repo', 'demand': '1', 'branch': 'a', 'context': 'ctx'},
                   {'path': 'two', 'repo': 'repo', 'demand': '2', 'branch': 'b', 'context': 'ctx'},
                   {'path': 'three', 'repo': 'repo', 'demand': '3', 'branch': 'c', 'context': 'ctx'}]
        demands = [{'id': str(i), 'status': 'done', 'idle_days': age} for i, age in [(1, 29), (2, 30), (3, 30)]]
        def state(entry):
            return {'dirty': entry['demand'] == '3', 'ahead': 0}
        with patch.object(worktree_cleanup, 'load_registry', return_value={'worktrees': entries}), \
             patch.object(Path, 'is_dir', return_value=True), \
             patch.object(worktree_cleanup, 'load_context', return_value={'name': 'ctx'}), \
             patch.object(worktree_cleanup, 'demand_list', return_value=demands), \
             patch.object(worktree_cleanup, 'worktree_state', side_effect=state), \
             patch.object(worktree_cleanup, 'dir_size_bytes', return_value=10):
            result = worktree_cleanup.worktree_cleanup(cfg={'synthetic': True}, closed=True, older_than=30, dry_run=True)
        self.assertEqual([item['demand'] for item in result['removed_closed']], ['2'])
        self.assertEqual([item['demand'] for item in result['skipped_closed']], ['1', '3'])
        self.assertIn('uncommitted', result['skipped_closed'][1]['reason'])

    def test_cleanup_rejects_invalid_age_without_io(self):
        self.assertFalse(worktree_cleanup.worktree_cleanup(older_than=-1)['ok'])
        self.assertFalse(worktree_cleanup.worktree_cleanup(older_than=1)['ok'])
