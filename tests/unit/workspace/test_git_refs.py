import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from aidw_core.workspace.git import fetch_pr, fresh_base


class GitRefsTest(unittest.TestCase):
    def test_missing_qualified_ref_stops_lookup(self):
        for output in ("", "a" * 40):
            with self.subTest(output=output), patch("aidw_core.workspace.git.git_out", return_value=output) as git:
                self.assertEqual(fresh_base(Path("repo"), "main"), ("main", ""))
                self.assertEqual(git.call_count, 1)

    def test_equal_short_refs_use_one_query(self):
        sha = "a" * 40
        with patch("aidw_core.workspace.git.git_out", return_value="\n".join([sha] * 4)) as git:
            self.assertEqual(fresh_base(Path("repo"), "main"), ("main", ""))
        self.assertEqual(git.call_count, 1)

    def test_fetch_reads_commit_and_parents_together(self):
        with patch("aidw_core.workspace.git.git_proc", return_value=subprocess.CompletedProcess([], 0)), \
             patch("aidw_core.workspace.git.git_out", return_value="head base source") as git:
            self.assertEqual(fetch_pr(Path("repo"), "1"), ({"head": "head", "base": "base", "source": "source"}, ""))
        self.assertEqual(git.call_count, 1)
