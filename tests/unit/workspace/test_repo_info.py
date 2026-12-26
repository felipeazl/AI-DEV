import unittest
from pathlib import Path
from unittest.mock import patch

from aidw_core.workspace.git import repo_info


class RepoInfoTest(unittest.TestCase):
    def test_combines_queries(self):
        root = Path.cwd() / "repo com acento"
        with patch("aidw_core.workspace.git.git_out", return_value=f"{root}\n{root / '.git'}\nmain") as git:
            result = repo_info(root / "sub")
        self.assertEqual(git.call_count, 1)
        self.assertEqual(result["root"], root.as_posix())
        self.assertEqual(result["branch"], "main")
        self.assertFalse(result["is_worktree"])

    def test_ambiguous_output_falls_back(self):
        root = Path.cwd() / "repo"
        with patch("aidw_core.workspace.git.git_out", side_effect=["extra\nlines\nare\nhere", str(root),
                                                                  str(root / ".git"), "HEAD"]) as git:
            self.assertEqual(repo_info(root)["branch"], "HEAD")
        self.assertEqual(git.call_count, 4)

    def test_missing_root_stops_fallback(self):
        with patch("aidw_core.workspace.git.git_out", side_effect=[None, None]) as git:
            self.assertIsNone(repo_info("missing"))
        self.assertEqual(git.call_count, 2)
