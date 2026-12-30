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

from aidw_guard import tree_id


class VerifyTest(Sandbox):
    """`aidw.py verify` records the result for the current content; the commit guard requires it."""

    def setUp(self) -> None:
        self.tmp = self.temp()
        self.root = make_sandbox(self.tmp)
        self.repo = self.make_repo(self.tmp)

    def add_commands(self, **commands: str) -> None:
        self.add_system(self.root, self.repo)
        with open(self.root / "contexts" / "exemplo" / "context.toml", "a", encoding="utf-8") as f:
            f.write("".join(f"{kind} = {json.dumps(command)}\n" for kind, command in commands.items()))

    def worktree(self) -> Path:
        code, wt = self.aidw_json(self.root, "worktree", "create", "--repo", str(self.repo), "--demand", "us-1",
                                  "--json")
        self.assertEqual(code, 0, wt)
        return Path(wt["path"])

    def commit_answer(self, path: Path) -> str:
        return self.guard(self.root, {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(path),
                                      "tool_input": {"command": "git commit -m x"}})

    def test_tree_id_follows_the_content_not_the_index(self) -> None:
        
        repo = self.repo
        (repo / "app.txt").write_text("v2\n", encoding="utf-8")
        (repo / "new.txt").write_text("new\n", encoding="utf-8")
        index = (repo / ".git" / "index").read_bytes()
        edited = tree_id(repo)
        self.assertEqual((repo / ".git" / "index").read_bytes(), index, "the user's index is not touched")
        git(repo, "add", "-A")
        self.assertEqual(tree_id(repo), edited)
        git(repo, "commit", "-q", "-m", "change")
        self.assertEqual(tree_id(repo), edited)
        self.assertEqual(git(repo, "rev-parse", "HEAD^{tree}"), edited)
        (repo / "node_modules" / "lib" / "index.js").write_text("// ignored\n", encoding="utf-8")
        self.assertEqual(tree_id(repo), edited, "ignored files do not count")
        (repo / "app.txt").write_text("v3\n", encoding="utf-8")
        self.assertNotEqual(tree_id(repo), edited)

    def test_pass_allows_the_commit_until_the_next_edit(self) -> None:
        self.add_commands(build="echo built '<repo>'", test="echo password=hunter2secret")
        path = self.worktree()
        (path / "app.txt").write_text("v2\n", encoding="utf-8")
        self.assertIn("verify us-1", self.commit_answer(path), "no proof yet")

        code, data = self.aidw_json(self.root, "verify", "us-1", "--json")
        self.assertEqual(code, 0, data)
        folder = self.root / "contexts" / "exemplo" / "demandas" / "us-1"
        self.assertEqual(json.loads((folder / "verification.json").read_text(encoding="utf-8")), data)
        [w] = data["worktrees"]
        self.assertEqual((data["ok"], w["result"], [c["kind"] for c in w["commands"]]),
                         (True, "passed", ["build", "test"]))
        self.assertIn(str(path), Path(w["commands"][0]["log"]).read_text(encoding="utf-8"))
        self.assertNotIn("hunter2secret", json.dumps(data) + Path(w["commands"][1]["log"]).read_text(encoding="utf-8"))

        self.assertEqual(self.commit_answer(path), "")
        git(path, "add", "-A")
        self.assertEqual(self.commit_answer(path), "")
        (path / "app.txt").write_text("v3\n", encoding="utf-8")
        self.assertIn("verify us-1", self.commit_answer(path), "edited after the proof")

        config = self.root / "aidw.config.toml"
        config.write_text(config.read_text(encoding="utf-8") + "\n[verify]\ncommit_gate = false\n", encoding="utf-8")
        code, out = self.aidw_json(self.root, "apply")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.commit_answer(path), "", "gate turned off")

    def test_failure_timeout_and_changed_content(self) -> None:
        self.add_commands(build="echo broken; exit 3", test="echo never")
        path = self.worktree()
        code, out = self.aidw_json(self.root, "verify", "us-1")
        self.assertEqual(code, 1, out)
        self.assertIn("broken", out)
        data = json.loads((self.root / "contexts" / "exemplo" / "demandas" / "us-1" / "verification.json")
                          .read_text(encoding="utf-8"))
        [w] = data["worktrees"]
        self.assertEqual((data["ok"], w["result"], [c["exit_code"] for c in w["commands"]]), (False, "failed", [3]))
        self.assertIn("verify us-1", self.commit_answer(path))

        toml = self.root / "contexts" / "exemplo" / "context.toml"
        original = toml.read_text(encoding="utf-8")
        toml.write_text(original.replace('"echo broken; exit 3"', '"sleep 30"'), encoding="utf-8")
        code, data = self.aidw_json(self.root, "verify", "us-1", "--timeout", "1", "--json")
        self.assertEqual(code, 1, data)
        self.assertIn("timed out", data["worktrees"][0]["reason"])

        toml.write_text(original.replace('"echo broken; exit 3"', '"echo x >> app.txt"'), encoding="utf-8")
        code, data = self.aidw_json(self.root, "verify", "us-1", "--json")
        self.assertEqual(code, 1, data)
        self.assertIn("app.txt", data["worktrees"][0]["reason"], "the tested content is not the one left")

        # a report the commands write each time does not lock the commit
        toml.write_text(original.replace('"echo broken; exit 3"', '"date >> report.txt"'), encoding="utf-8")
        for _ in range(2):
            code, data = self.aidw_json(self.root, "verify", "us-1", "--json")
            self.assertEqual((code, data["worktrees"][0]["generated"]), (0, ["report.txt"]), data)
        self.assertEqual(self.commit_answer(path), "")

    def test_a_command_to_fill_in_is_reported_and_never_run(self) -> None:
        self.add_commands(build="exit 3 '<repo>/<project>.csproj'")
        path = self.worktree()
        code, data = self.aidw_json(self.root, "verify", "us-1", "--json")
        [w] = data["worktrees"]
        self.assertEqual((code, w["result"], w["commands"], len(w["by_hand"])), (0, "unverified", [], 1), data)
        self.assertEqual(self.commit_answer(path), "", "nothing it could prove: the commit goes on")

        with open(self.root / "contexts" / "exemplo" / "context.toml", "a", encoding="utf-8") as f:
            f.write('test = "echo ok 2>&1"\n')
        self.assertIn("verify us-1", self.commit_answer(path), "the other command still has to pass")
        code, data = self.aidw_json(self.root, "verify", "us-1", "--json")
        [w] = data["worktrees"]
        self.assertEqual((code, w["result"], [c["kind"] for c in w["commands"]], len(w["by_hand"])),
                         (0, "passed", ["test"], 1), data)
        self.assertEqual(self.commit_answer(path), "")

    def test_gate_finds_the_folder_of_the_commit(self) -> None:
        self.add_commands(test="echo ok")
        path = self.worktree()

        def answer(command: str) -> str:
            return self.guard(self.root, {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(self.tmp),
                                          "tool_input": {"command": command}})

        for command in (f'cd "{path}" && git commit -m x', f"Set-Location '{path}'; git commit -m x",
                        f"cd '{path.parent}' && cd '{path.name}' && git commit -m x",
                        f'git --no-pager -C "{path}" commit -m x', f'git.exe -C "{path}" commit -m x'):
            self.assertIn("verify us-1", answer(command), command)
        self.assertIn("in full", answer(f'W="{path}"; git -C "$W" commit -m x'))
        for command in ("git commit -m x", f'cd "{path}" && cd "{self.repo}" && git commit -m x',
                        f'cd "{path}" && git log --grep commit'):
            self.assertEqual(answer(command), "", command)

    def test_a_new_file_changed_during_the_run_is_not_proven(self) -> None:
        self.add_commands(test="echo bad > new.txt")
        path = self.worktree()
        (path / "new.txt").write_text("good\n", encoding="utf-8")  # the coder's, not added to git yet
        code, data = self.aidw_json(self.root, "verify", "us-1", "--json")
        self.assertEqual(code, 1, data)
        self.assertIn("new.txt", data["worktrees"][0]["reason"])

    def test_without_commands_nothing_blocks(self) -> None:
        self.add_commands()
        path = self.worktree()
        code, data = self.aidw_json(self.root, "verify", "us-1", "--json")
        self.assertEqual((code, data["ok"], data["worktrees"][0]["result"]), (0, True, "unverified"), data)
        self.assertEqual(self.commit_answer(path), "")
        code, _ = self.aidw_json(self.root, "verify", "us-2", "--json")
        self.assertEqual(code, 2)


    def test_guard_check_catches_a_write_by_a_read_only_agent(self) -> None:
        demand = self.tmp / "demand"
        args = ("--worktree", str(self.repo), "--demand", str(demand))
        self.assertEqual(self.aidw_json(self.root, "guard", "snapshot", *args)[0], 0)
        self.assertEqual(self.aidw_json(self.root, "guard", "check", *args)[0], 0)
        (self.repo / "app.txt").write_text("written by the reviewer\n", encoding="utf-8")
        code, out = self.aidw_json(self.root, "guard", "check", *args)
        self.assertNotEqual(code, 0, out)
        self.assertIn("app.txt", str(out))


if __name__ == "__main__":
    unittest.main()
