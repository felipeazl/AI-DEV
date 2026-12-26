import unittest
from unittest.mock import patch
import aidw_guard
from aidw_core.installation.install_claude import mcp_add_args, merge_owned


class InstallationPolicyTest(unittest.TestCase):
    def test_merge_preserves_user_entries(self):
        self.assertEqual(merge_owned(['user', 'old'], ['old'], ['user', 'new']),
                         (['user', 'new'], ['new']))
        self.assertEqual(merge_owned(['user'], [], []), (['user'], []))

    def test_mcp_argument_composition_and_missing_url(self):
        self.assertEqual(mcp_add_args('remote', {'type': 'http', 'url': 'https://example.invalid'}),
                         ['mcp', 'add', '--scope', 'user', '--transport', 'http', 'remote', 'https://example.invalid'])
        with self.assertRaises(KeyError):
            mcp_add_args('remote', {'type': 'http'})

    def test_review_branch_denied_and_incomplete_input_allowed(self):
        self.assertIsNotNone(aidw_guard.review_guard('git push origin review/pr-12', {}))
        self.assertIsNone(aidw_guard.commit_guard({}))
        with patch.object(aidw_guard, 'read_json', return_value={'worktrees': []}):
            self.assertIsNone(aidw_guard.review_guard('git status', {}))
