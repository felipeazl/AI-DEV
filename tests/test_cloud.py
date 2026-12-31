from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path

from helpers import Sandbox, git, make_sandbox

CLOUD = {"CLAUDE_CODE_REMOTE": "true"}


class CloudTest(Sandbox):
    """A thread of Claude Code Projects: fresh clones side by side, no plugin, and a disk that may go away."""

    def setUp(self) -> None:
        self.tmp = self.temp()
        for name in ("App", "team-context"):
            seed = self.tmp / "seed" / name
            seed.mkdir(parents=True)
            git(seed, "init", "-q", "-b", "main")
            (seed / "a.txt").write_text("1\n", encoding="utf-8")
            if name == "team-context":  # its paths are the ones of the user's machine
                (seed / ".gitignore").write_text("demandas/\n", encoding="utf-8")
                (seed / "context.toml").write_text(
                    'name = "team"\nstate_dir = "contexts/team/demandas"\n[systems.app]\nname = "App"\n'
                    'stack = "x"\nrepos = ["C:/Repos/App"]\ntest = "echo ok"\n', encoding="utf-8")
            git(seed, "add", ".")
            git(seed, "commit", "-q", "-m", "initial")
            git(self.tmp, "clone", "-q", "--bare", str(seed), str(self.tmp / f"{name}.git"))

    def thread(self, name: str) -> Path:
        home = self.tmp / name
        home.mkdir()
        root = make_sandbox(home, context="")
        shutil.rmtree(root / "contexts" / "exemplo")
        (root / "aidw.config.toml").unlink()
        for repo in ("App", "team-context"):
            git(home, "clone", "-q", str(self.tmp / f"{repo}.git"), str(home / repo))
        code, out = self.aidw(root, "cloud", "start", "--language", "pt-BR")
        self.assertEqual((code, out["context"], out["missing_repos"]), (0, "team", []), out)
        (root / "aidw.config.toml").write_text((root / "aidw.config.toml").read_text(encoding="utf-8")
                                               + f"\n[worktree]\nroot = {json.dumps((home / 'wt').as_posix())}\n",
                                               encoding="utf-8")
        return root

    def aidw(self, root: Path, *args: str) -> tuple[int, dict]:
        return self.aidw_json(root, *args, env_extra=CLOUD)

    def test_a_demand_continues_in_another_thread(self) -> None:
        first = self.thread("one")
        profile = first / ".aidw" / "cloud"
        for file in ("AGENTS.md", "common.md", "modes/go.md", "modes/ask.md", "agents/coder.md", "skills/done/SKILL.md"):
            self.assertTrue((profile / file).is_file(), file)
        self.aidw(first, "demand", "set", "us-1", "--status", "active", "--step", "UNDERSTAND", "--json")
        folder = first / "contexts" / "team" / "demandas" / "us-1"
        (folder / "plan-us-1.md").write_text("the plan\n", encoding="utf-8")
        (folder / "log.md").write_text("pass" + "word: " + "Zk3!vq9" + "Lw2xT\n", encoding="utf-8")
        code, wt = self.aidw(first, "worktree", "create", "--repo", str(first.parent / "App"), "--demand", "us-1",
                             "--slug", "first", "--json")
        self.assertEqual(code, 0, wt)
        self.assertEqual(self.aidw(first, "verify", "us-1", "--json")[0], 0)
        git(Path(wt["path"]), "commit", "-q", "--allow-empty", "-m", "work")
        git(Path(wt["path"]), "push", "-q", "origin", "HEAD")
        code, done = self.aidw(first, "demand", "set", "us-1", "--step", "REVIEW", "--json")
        self.assertIn("saved to aidw-state; left out", done["cloud"])
        self.assertIn("log.md", done["cloud"])
        context = self.tmp / "team-context.git"
        self.assertEqual(git(context, "ls-tree", "--name-only", "main"), ".gitignore\na.txt\ncontext.toml",
                         "the state never goes to the main branch")

        second = self.thread("two")
        code, demand = self.aidw(second, "demand", "show", "us-1", "--json")
        self.assertEqual((code, demand["step"]), (0, "REVIEW"), demand)
        restored = second / "contexts" / "team" / "demandas" / "us-1"
        self.assertTrue((restored / "plan-us-1.md").is_file())
        self.assertFalse((restored / "log.md").exists())
        code, again = self.aidw(second, "worktree", "create", "--repo", str(second.parent / "App"), "--demand", "us-1",
                                "--slug", "other", "--json")
        self.assertEqual((code, again["branch"]), (0, wt["branch"]), again)
        self.assertEqual(git(Path(again["path"]), "log", "-1", "--format=%s"), "work")

        # both threads save different demands; an old thread never overwrites a newer state
        for root, demand_id in ((first, "us-2"), (second, "us-3")):
            code, out = self.aidw(root, "demand", "set", demand_id, "--status", "active", "--json")
            self.assertEqual(out["cloud"], "saved to aidw-state")
        self.assertEqual(git(context, "ls-tree", "--name-only", "aidw-state"), "us-1\nus-2\nus-3")
        newer = json.loads((restored / "demand.json").read_text(encoding="utf-8")) | {"updated": "2999-01-01T00:00:00"}
        (restored / "demand.json").write_text(json.dumps(newer), encoding="utf-8")
        self.assertEqual(self.aidw(second, "cloud", "save", "us-1")[0], 0)
        code, refused = self.aidw(first, "cloud", "save", "us-1")
        self.assertEqual(code, 1)
        self.assertIn("newer", refused["error"])

    def test_only_in_the_cloud_and_with_a_context(self) -> None:
        root = make_sandbox(self.temp(), context="")
        code, out = self.aidw_json(root, "cloud", "start", env_extra={"CLAUDE_CODE_REMOTE": None})
        self.assertEqual(code, 1)
        self.assertIn("not a Claude Code cloud session", out["error"])
        shutil.rmtree(root / "contexts" / "exemplo")
        code, out = self.aidw(root, "cloud", "start")
        self.assertEqual(code, 1)
        self.assertIn("private repository", out["error"])


if __name__ == "__main__":
    unittest.main()
