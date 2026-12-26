import os
import unittest
from unittest.mock import patch
from aidw_core.workspace import worktree_launch as launch
from datetime import datetime
from pathlib import Path
from aidw_core.workspace.t3 import t3_find_project
from aidw_core.workspace.worktree_cleanup import demand_age_days
from aidw_core.workspace.worktree_layout import find_worktree


class WorkspaceDecisionsTest(unittest.TestCase):
    def test_native_sessions_keep_their_host_alongside_t3(self):
        for env, host in [({"CLAUDECODE": "1"}, "claude-code"), ({"CODEX_THREAD_ID": "session"}, "codex"),
                          ({"TERM_PROGRAM": "antigravity"}, "antigravity"),
                          ({"ANTIGRAVITY_AGENT": "1"}, "antigravity"),
                          ({"CLAUDECODE": "1", "TERM_PROGRAM": "antigravity"}, "claude-code"),
                          ({"CODEX_THREAD_ID": "session", "TERM_PROGRAM": "antigravity"}, "codex")]:
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True):
                self.assertEqual(launch.detect_host({})[0], host)
                os.environ["T3CODE_THREAD_ID"] = "thread"
                self.assertEqual(launch.detect_host({})[0], "t3-code")

    def test_portable_t3_launch_reads_profile_before_adoption(self):
        for chat in ("claude", "codex", "gemini"):
            with self.subTest(chat=chat), patch.object(launch, "detect_host", return_value=("t3-code", chat)), \
                    patch.object(launch, "t3_present", return_value=True), \
                    patch.object(launch, "t3_installed", return_value=True), patch.object(launch, "t3_here", return_value=False):
                payload = launch.t3_launch_payload({}, None, {"id": "us-1"}, "fix", "feature/x", "main", True, [])
                message = payload["launch"]["message"]
                self.assertLess(message.index(".aidw/t3/AGENTS.md"), message.index("worktree adopt"))
                self.assertIn("mode `fix`", message)
                self.assertNotIn("worktree create", message)
                self.assertNotIn("$aidw", message)
                self.assertEqual(payload["launch"]["workspaceStrategy"]["type"], "worktree")

    def test_t3_exact_root_and_deleted_project(self):
        root = Path('synthetic') / 'repo'
        projects = [{'workspaceRoot': str(root), 'deletedAt': 'deleted'},
                    {'workspaceRoot': str(root) + '-sibling'},
                    {'workspaceRoot': str(root), 'id': 'live'}]
        self.assertEqual(t3_find_project(projects, [root])['id'], 'live')
        self.assertIsNone(t3_find_project(projects[:2], [root]))

    def test_age_boundary_and_invalid_date(self):
        now = datetime(2026, 1, 31)
        self.assertEqual(demand_age_days(None, {'created_at': '2026-01-01'}, now), 30)
        self.assertEqual(demand_age_days({'idle_days': 0}, {}, now), 0)
        self.assertEqual(demand_age_days(None, {'created_at': '2026-02-01'}, now), 0)
        self.assertIsNone(demand_age_days(None, {'created_at': 'bad'}, now))

    def test_demand_can_match_multiple_repositories(self):
        entries = [{'path': 'wt-a', 'demand': '42', 'repo': 'a'},
                   {'path': 'wt-b', 'demand': '42', 'repo': 'b'}]
        self.assertEqual(find_worktree({'worktrees': entries}, '42'), entries)
        self.assertEqual(find_worktree({'worktrees': entries}, 'missing'), [])
