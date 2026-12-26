"""Git query contracts against real temporary repositories."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from support.apply_support import REPO, load_aidw


class GitQueriesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="git-query-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.repo = self.base / "repositório com espaços"
        self.repo.mkdir()
        self.git(self.repo, "init", "-q", "-b", "main")
        self.git(self.repo, "config", "user.name", "Test")
        self.git(self.repo, "config", "user.email", "test@example.invalid")
        self.aidw = load_aidw(REPO)

    def git(self, path, *args):
        return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True,
                              text=True, encoding="utf-8").stdout.strip()

    def commit(self, name):
        (self.repo / name).write_text(name, encoding="utf-8")
        self.git(self.repo, "add", name)
        self.git(self.repo, "commit", "-qm", name)
        return self.git(self.repo, "rev-parse", "HEAD")

    def test_repo_info_tracks_worktrees_and_mutations(self):
        empty = self.aidw.repo_info(self.repo)
        self.assertEqual((empty["root"], empty["main"], empty["branch"]),
                         (self.repo.as_posix(), self.repo.as_posix(), ""))
        self.commit("first")
        nested = self.repo / "nested"
        nested.mkdir()
        info = self.aidw.repo_info(nested)
        self.assertEqual((info["name"], info["branch"], info["is_worktree"]), (self.repo.name, "main", False))
        linked = self.base / "linked worktree"
        self.git(self.repo, "worktree", "add", "-qb", "feature", str(linked))
        info = self.aidw.repo_info(linked)
        self.assertEqual((info["root"], info["main"], info["branch"], info["is_worktree"]),
                         (linked.as_posix(), self.repo.as_posix(), "feature", True))
        self.git(linked, "checkout", "--detach", "-q")
        self.assertEqual(self.aidw.repo_info(linked)["branch"], "HEAD")
        self.assertEqual(self.aidw.repo_info(self.repo)["branch"], "main")
        self.assertIsNone(self.aidw.repo_info(self.base))
        self.assertIsNone(self.aidw.repo_info(self.base / "missing"))
        bare = self.base / "bare.git"
        self.git(self.base, "init", "--bare", "-q", str(bare))
        self.assertIsNone(self.aidw.repo_info(bare))

    def test_fresh_base_refs_and_ambiguous_tag(self):
        first = self.commit("first")
        self.git(self.repo, "branch", "team/base")
        self.git(self.repo, "update-ref", "refs/remotes/origin/team/base", first)
        self.assertEqual(self.aidw.fresh_base(self.repo, "team/base"), ("team/base", ""))
        self.assertEqual(self.aidw.fresh_base(self.repo, "origin/team/base"), ("origin/team/base", ""))
        self.assertEqual(self.aidw.fresh_base(self.repo, "missing"), ("missing", ""))
        second = self.commit("second")
        self.git(self.repo, "update-ref", "refs/remotes/origin/team/base", second)
        base, warning = self.aidw.fresh_base(self.repo, "team/base")
        self.assertEqual(base, "origin/team/base")
        self.assertIn("behind", warning)
        self.git(self.repo, "tag", "team/base", second)
        # Git resolves an ambiguous short name to the tag; preserve that behavior.
        self.assertEqual(self.aidw.fresh_base(self.repo, "team/base"), ("team/base", ""))
        self.git(self.repo, "tag", "-d", "team/base")
        self.git(self.repo, "update-ref", "refs/heads/team/base", second)
        self.git(self.repo, "update-ref", "refs/remotes/origin/team/base", first)
        base, warning = self.aidw.fresh_base(self.repo, "team/base")
        self.assertEqual(base, "team/base")
        self.assertIn("not in", warning)
        self.git(self.repo, "checkout", "-qb", "other", first)
        divergent = self.commit("other")
        self.git(self.repo, "update-ref", "refs/remotes/origin/team/base", divergent)
        base, warning = self.aidw.fresh_base(self.repo, "team/base")
        self.assertEqual(base, "team/base")
        self.assertIn("not in", warning)

    def test_fetch_pr_root_and_missing_ref(self):
        first = self.commit("first")
        remote = self.base / "origin.git"
        self.git(self.base, "init", "--bare", "-q", str(remote))
        self.git(self.repo, "remote", "add", "origin", str(remote))
        self.git(self.repo, "push", "-q", "origin", "HEAD:refs/pull/1/merge")
        result, error = self.aidw.fetch_pr(self.repo, "1")
        self.assertEqual(error, "")
        self.assertEqual(result, {"head": first, "base": first, "source": first})
        second = self.commit("second")
        self.git(self.repo, "push", "-q", "origin", "HEAD:refs/pull/1/merge")
        self.assertEqual(self.aidw.fetch_pr(self.repo, "1"),
                         ({"head": second, "base": first, "source": second}, ""))
        result, error = self.aidw.fetch_pr(self.repo, "2")
        self.assertIsNone(result)
        self.assertIn("refs/pull/2/merge", error)
