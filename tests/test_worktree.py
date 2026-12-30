from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from helpers import REPO, Sandbox, environment, git, make_sandbox, run_aidw
from aidw_core.infra.filesystem import is_link, make_link, remove_link
from aidw_core.workspace import worktree_layout
from unittest.mock import patch


def host_env(env: dict, chat: str) -> dict:
    """Pins the chat host variables read by detect_host: the testing machine can be inside Claude Code or Codex."""
    return {**env, "CLAUDECODE": "1" if chat == "claude" else None,
            "CODEX_THREAD_ID": "thread" if chat == "codex" else None,
            "GEMINI_CLI": None, "GEMINI_SESSION_ID": None, "TERM_PROGRAM": None,
            "CLAUDE_CODE_ENTRYPOINT": None}


class WorktreeTest(Sandbox):
    """Worktrees never lose work: create, reuse, links, remove, T3 launch and adopt."""

    def test_worktree_cycle(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp)
            repo = self.make_repo(tmp)

            code, wt = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-1",
                                      "--slug", "Slug test", "--json")
            self.assertEqual(code, 0, wt)
            path = Path(wt["path"])
            self.assertEqual(path, tmp / "wt" / "us-1" / "Aplicação")
            self.assertEqual(wt["branch"], "feature/1-slug-test")
            self.assertEqual(wt["base"], "main")
            self.assertEqual(wt["links"], ["node_modules"])
            self.assertTrue((path / "node_modules" / "lib" / "index.js").is_file())
            demand = json.loads((root / "contexts" / "exemplo" / "demandas" / "us-1" / "demand.json").read_text(encoding="utf-8"))
            self.assertEqual(demand["repos"][0]["branch"], "feature/1-slug-test")

            code, again = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-1", "--json")
            self.assertEqual((code, again["created"], again["path"]), (0, False, wt["path"]), "create is not idempotent")

            code, det = self.aidw_json(root, "project", "detect", "--path", str(path), "--json")
            self.assertEqual((det["demand"], det["is_worktree"], det["name"]), ("us-1", True, "Aplicação"))

            code, hook = self.aidw_json(root, "worktree", "hook-create",
                                        stdin=json.dumps({"name": "us-1", "cwd": str(tmp)}))
            self.assertEqual((code, hook.strip() if isinstance(hook, str) else hook), (0, str(path)))

            coder = {"hook_event_name": "PreToolUse", "agent_type": "aidw:coder-low", "tool_name": "Write",
                     "cwd": str(repo)}
            self.assertIn('"deny"', self.guard(root, {**coder, "tool_input": {"file_path": str(repo / "app.txt")}}))
            self.assertEqual(self.guard(root, {**coder, "tool_input": {"file_path": str(path / "app.txt")}}), "")
            old_name = {**coder, "agent_type": "aidw:codificador-low"}
            self.assertIn('"deny"', self.guard(root, {**old_name, "tool_input": {"file_path": str(repo / "app.txt")}}),
                          "an agent with the old default name is still an AiDW agent")
            nested = repo / "contexts" / "ctx"
            (nested / ".git").mkdir(parents=True)
            self.assertEqual(self.guard(root, {**coder, "tool_input": {"file_path": str(nested / "demandas" / "x.md")}}), "",
                             "another git repository nested in the repo is not its working copy")
            self.assertIn('"deny"', self.guard(root, {**coder, "tool_input": {"file_path": str(repo / "contexts" / "x.md")}}))
            codex = {"hook_event_name": "PreToolUse", "agent_type": "aidw-coder", "tool_name": "apply_patch",
                     "cwd": str(repo)}
            patch = lambda f: "*** Begin Patch\n*** Update File: " + f + "\n@@\n-v1\n+v2\n*** End Patch"  # noqa: E731
            self.assertIn('"deny"', self.guard(root, {**codex, "tool_input": {"command": patch("app.txt")}}),
                          "the patch's relative path, resolved by the cwd (main working copy)")
            self.assertEqual(self.guard(root, {**codex, "tool_input": {"command": patch(str(path / "app.txt"))}}), "")
            self.assertEqual(self.guard(root, {"hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": str(repo),
                                               "tool_input": {"file_path": str(repo / "app.txt")}}), "",
                             "the main conversation has no rule")
            self.assertEqual(self.guard(root, {"hook_event_name": "PreToolUse", "agent_type": "Explore", "tool_name": "Write",
                                               "tool_input": {"file_path": str(repo / "app.txt")}}), "")

            commit = {"hook_event_name": "PreToolUse", "tool_name": "PowerShell", "cwd": str(tmp),
                      "tool_input": {"command": f'git -C "{path}" add -A && git -C "{path}" commit -m x'}}
            (path / "Mock.cs").write_text("// AIDW-TEST A1\n", encoding="utf-8")
            self.assertIn("AIDW-TEST", self.guard(root, commit), "commit with a test adjustment in the worktree")
            self.assertEqual(self.guard(root, {**commit, "tool_input": {"command": f'git -C "{path}" status'}}), "")
            (path / "Mock.cs").write_text("// AIDW-TESTE A1\n", encoding="utf-8")
            self.assertIn("AIDW-TEST", self.guard(root, commit), "the old mark is still caught")
            (path / "Mock.cs").unlink()
            self.assertEqual(self.guard(root, commit), "", "without the mark, the commit goes to the permission prompt")

            (path / "app.txt").write_text("v2\n", encoding="utf-8")
            code, err = self.aidw_json(root, "worktree", "remove", "us-1", "--json")
            self.assertEqual(code, 1)
            self.assertIn("uncommitted", err["error"])
            git(path, "commit", "-q", "-am", "change")
            code, err = self.aidw_json(root, "worktree", "remove", "us-1", "--json")
            self.assertEqual(code, 1)
            self.assertIn("unpublished", err["error"])
            git(path, "reset", "-q", "--keep", "main")  # drops the test commit (disposable worktree)
            code, done = self.aidw_json(root, "worktree", "remove", "us-1", "--json")
            self.assertEqual(code, 0, done)
            self.assertFalse(path.exists())
            self.assertTrue((repo / "node_modules" / "lib" / "index.js").is_file(), "the junction must not delete the source")
            self.assertIn("feature/1-slug-test", git(repo, "branch"), "the branch is kept")

            code, wt2 = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-2", "--json")
            self.assertEqual(code, 0, wt2)
            if os.name == "nt":
                os.rmdir(Path(wt2["path"]) / "node_modules")  # removes only the junction
            else:
                os.unlink(Path(wt2["path"]) / "node_modules")  # removes only the symlink
            shutil.rmtree(wt2["path"])
            code, gone = self.aidw_json(root, "worktree", "remove", "us-2", "--json")
            self.assertEqual(code, 0, gone)
            self.assertIn("feature/2", git(repo, "branch"), "a gone folder is forgotten, its branch stays")
            code, listed = self.aidw_json(root, "worktree", "list", "--json")
            self.assertEqual(listed["worktrees"], [])

    def test_nothing_is_lost_in_parallel_or_on_a_detached_head(self) -> None:
        tmp = self.temp()
        root = make_sandbox(tmp)
        repos = [tmp / "repos" / name for name in ("a", "b", "c", "d")]
        for repo in repos:
            repo.mkdir(parents=True)
            git(repo, "init", "-q", "-b", "main")
            git(repo, "commit", "-q", "--allow-empty", "-m", "initial")
        with ThreadPoolExecutor() as pool:
            made = list(pool.map(lambda r: self.aidw_json(root, "worktree", "create", "--repo", str(r), "--demand",
                                                          "us-1", "--json"), repos))
        self.assertEqual([code for code, _ in made], [0] * 4, made)
        _, listed = self.aidw_json(root, "worktree", "list", "--json")
        self.assertEqual(len(listed["worktrees"]), 4, "each process keeps what the others registered")

        remote = tmp / "remote.git"
        git(repos[0], "init", "-q", "--bare", str(remote))
        git(repos[0], "remote", "add", "origin", str(remote))
        path = Path(made[0][1]["path"])
        git(path, "push", "-q", "origin", "HEAD")
        git(path, "checkout", "-q", "--detach")
        git(path, "commit", "-q", "--allow-empty", "-m", "on no branch")
        code, err = self.aidw_json(root, "worktree", "remove", str(path), "--json")
        self.assertEqual(code, 1, "the branch is published, this commit is not")
        self.assertIn("unpublished", err["error"])
        git(path, "checkout", "-q", "-")

        self.aidw_json(root, "demand", "set", "us-1", "--pr", "a=77")
        self.assertEqual(self.aidw_json(root, "worktree", "remove", str(path), "--json")[0], 0)
        self.assertEqual(self.aidw_json(root, "worktree", "create", "--repo", str(repos[0]), "--demand", "us-1",
                                        "--json")[0], 0)
        _, demand = self.aidw_json(root, "demand", "show", "us-1", "--json")
        self.assertEqual([str(r["pr"]) for r in demand["repos"] if r.get("pr")], ["77"], "the PR number stays")

        registry = root / "state" / "worktrees.json"
        registry.write_text("{broken", encoding="utf-8")
        self.assertNotEqual(self.aidw_json(root, "worktree", "list", "--json")[0], 0)
        self.assertEqual(registry.read_text(encoding="utf-8"), "{broken", "never read as empty and overwritten")

    def test_worktree_dep_links_excluded_outside_windows(self) -> None:
        """Outside Windows the dependency links go into the worktree's info/exclude (shared by the main working copy
        and every worktree), once, keeping the previous content; on Windows nothing is written."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            repo = tmp / "repos" / "Aplicação"
            repo.mkdir(parents=True)
            git(repo, "init", "-q", "-b", "main")
            (repo / "app.txt").write_text("v1\n", encoding="utf-8")
            git(repo, "add", ".")
            git(repo, "commit", "-q", "-m", "initial")
            (repo / "node_modules" / "lib").mkdir(parents=True)
            wt = tmp / "wt" / "us-1" / "Aplicação"
            git(repo, "worktree", "add", "-q", "-b", "feature/1", str(wt), "main")
            make_link(wt / "node_modules", repo / "node_modules")
            exclude = Path(git(wt, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude").strip())
            previous = "# keep this comment\n/other\r\nlast line without a newline"
            exclude.write_bytes(previous.encode("utf-8"))

            made: list[str] = []
            if os.name == "nt":
                worktree_layout.make_dep_links(None, repo, wt, made)
                self.assertEqual(exclude.read_bytes().decode("utf-8"), previous, "on Windows nothing is written")

            with patch.object(worktree_layout, "IS_WINDOWS", False):
                worktree_layout.make_dep_links(None, repo, wt, made)
                worktree_layout.make_dep_links(None, repo, wt, made)
            content = exclude.read_bytes().decode("utf-8")
            self.assertEqual(made, [])
            self.assertTrue(content.startswith(previous), "the previous content stays")
            self.assertEqual(content, previous + "\n/node_modules\n")
            self.assertEqual(git(wt, "status", "--porcelain"), "", "the link no longer shows as untracked")

    def test_pr_worktree(self) -> None:
        """`worktree create --pr`: worktree detached at the PR merged into the target (refs/pull/<n>/merge), diff in
        the demand folder, update when the author changes the PR (only what changed) and removal without a branch."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp)
            origin = tmp / "origin"
            origin.mkdir()
            git(origin, "init", "-q", "-b", "main")
            (origin / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
            (origin / "app.txt").write_text("v1\n", encoding="utf-8")
            git(origin, "add", ".")
            git(origin, "commit", "-q", "-m", "initial")

            def publish_pr(content: str) -> None:  # the server builds the PR's merge with the target
                git(origin, "checkout", "-q", "-B", "feature/author")
                (origin / "app.txt").write_text(content, encoding="utf-8")
                git(origin, "commit", "-q", "-am", f"author: {content.strip()}")
                git(origin, "checkout", "-q", "--detach", "main")
                git(origin, "merge", "-q", "--no-ff", "-m", "PR merge", "feature/author")
                git(origin, "update-ref", "refs/pull/1/merge", "HEAD")
                git(origin, "checkout", "-q", "main")

            publish_pr("v2\n")
            repo = tmp / "repos" / "Aplicação"
            repo.parent.mkdir(parents=True)
            subprocess.run(["git", "clone", "--no-hardlinks", "-q", str(origin), str(repo)], check=True)
            (repo / "node_modules" / "lib").mkdir(parents=True)
            (repo / "node_modules" / "lib" / "index.js").write_text("// dependency\n", encoding="utf-8")
            folder = root / "contexts" / "exemplo" / "demandas" / "us-7"

            code, err = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-7",
                                       "--pr", "9", "--json")
            self.assertEqual(code, 1)
            self.assertIn("refs/pull/9/merge", err["error"])

            code, wt = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-7",
                                      "--pr", "1", "--json")
            self.assertEqual(code, 0, wt)
            path = Path(wt["path"])
            self.assertEqual((wt["branch"], wt["pr"]), ("pr/1", "1"))
            self.assertEqual(git(path, "rev-parse", "--abbrev-ref", "HEAD").strip(), "HEAD", "detached, no branch")
            self.assertEqual((path / "app.txt").read_text(encoding="utf-8"), "v2\n")
            self.assertTrue((path / "node_modules" / "lib" / "index.js").is_file())
            self.assertNotIn("feature/", git(repo, "branch"), "no local branch is created")
            diff = (folder / "diff-pr1-Aplicação.patch").read_text(encoding="utf-8")
            self.assertIn("+v2", diff)
            self.assertEqual(json.loads((folder / "demand.json").read_text(encoding="utf-8"))["repos"][0]["pr"], "1")

            code, same = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-7",
                                        "--pr", "1", "--json")
            self.assertEqual((code, same["updated"]), (0, False))
            code, other = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-7", "--json")
            self.assertEqual(code, 1, "the demand already has the PR in that repository")

            publish_pr("v3\n")
            code, upd = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-7",
                                       "--pr", "1", "--json")
            self.assertEqual((code, upd["updated"], upd["round"]), (0, True, 2), upd)
            self.assertEqual((path / "app.txt").read_text(encoding="utf-8"), "v3\n")
            incremental = (folder / "diff-pr1-Aplicação-r2.patch").read_text(encoding="utf-8")
            self.assertIn("-v2", incremental)
            self.assertIn("+v3", incremental)
            self.assertIn("+v3", (folder / "diff-pr1-Aplicação.patch").read_text(encoding="utf-8"))

            code, done = self.aidw_json(root, "worktree", "remove", "us-7", "--json")
            self.assertEqual(code, 0, done)
            self.assertFalse(path.exists())
            self.assertTrue((repo / "node_modules" / "lib" / "index.js").is_file(), "the junction must not delete the source")
            self.assertEqual(git(repo, "for-each-ref", "refs/aidw").strip(), "", "the PR ref goes too")

    def test_worktree_link_of_neighbor_folders(self) -> None:
        """The system's `worktree_link`: the relative path the code uses (HintPath `..\\..\\X`) becomes a junction
        next to the worktree; outside the worktree root it is refused; remove does not delete the shared junction."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp)
            repo = self.make_repo(tmp)
            (tmp / "repos" / "Vizinho" / "bin").mkdir(parents=True)
            (tmp / "repos" / "Vizinho" / "bin" / "lib.dll").write_text("dll\n", encoding="utf-8")
            with open(root / "contexts" / "exemplo" / "context.toml", "a", encoding="utf-8") as f:
                f.write(f'\n[systems.app]\nname = "App"\nrepos = ["{repo.as_posix()}"]\n'
                        'worktree_link = ["../Vizinho", "../../fora", "../../../escapa"]\n')
            code, wt = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-5", "--json")
            self.assertEqual(code, 0, wt)
            self.assertEqual(wt["system"], "app")
            self.assertEqual(wt["outside_links"], ["../Vizinho"])
            neighbor = tmp / "wt" / "us-5" / "Vizinho"
            self.assertTrue((neighbor / "bin" / "lib.dll").is_file(), "the HintPath ..\\Vizinho resolves from the worktree")
            self.assertTrue(any("does not exist" in w for w in wt["warnings"]), wt["warnings"])
            self.assertTrue(any("ignored" in w for w in wt["warnings"]), wt["warnings"])
            self.assertFalse((tmp / "escapa").exists(), "never creates a junction outside the worktree root")
            code, wt2 = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-6", "--json")
            self.assertEqual(wt2["outside_links"], ["../Vizinho"], "each demand has its own, in its folder")
            self.assertTrue((tmp / "wt" / "us-6" / "Vizinho" / "bin" / "lib.dll").is_file())
            (tmp / "outra").mkdir()
            (tmp / "wt" / "us-7").mkdir()
            make_link(tmp / "wt" / "us-7" / "Vizinho", tmp / "outra")
            code, wt3 = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-7", "--json")
            self.assertEqual(wt3["outside_links"], [], "a junction to somewhere else is not reused")
            self.assertTrue(any("somewhere else" in w for w in wt3["warnings"]), wt3["warnings"])

            namesake = tmp / "outros" / "Aplicação"  # same name, another repository (e.g. New/App x Legacy/App)
            namesake.mkdir(parents=True)
            git(namesake, "init", "-q", "-b", "main")
            (namesake / "b.txt").write_text("b\n", encoding="utf-8")
            git(namesake, "add", ".")
            git(namesake, "commit", "-q", "-m", "initial")
            code, wt4 = self.aidw_json(root, "worktree", "create", "--repo", str(namesake), "--demand", "us-5", "--json")
            self.assertEqual(code, 0, wt4)
            self.assertEqual(Path(wt4["path"]), tmp / "wt" / "us-5" / "Aplicação.outros", "does not take the namesake's folder")
            code, done = self.aidw_json(root, "worktree", "remove", "us-5", "--repo", str(repo), "--json")
            self.assertEqual(code, 0, done)
            self.assertTrue((neighbor / "bin" / "lib.dll").is_file(), "the demand still has a worktree: the junction stays")
            code, done = self.aidw_json(root, "worktree", "remove", "us-5", "--repo", str(namesake), "--json")
            self.assertEqual(code, 0, done)
            self.assertFalse((tmp / "wt" / "us-5").exists(), "without worktrees, the demand folder goes with the junctions")
            self.assertTrue((tmp / "repos" / "Vizinho" / "bin" / "lib.dll").is_file(), "never deletes through the junction")

            # the demand also changes the neighbor: its junction becomes the demand's worktree
            
            viz = tmp / "repos" / "Vizinho"
            git(viz, "init", "-q", "-b", "main")
            git(viz, "add", ".")
            git(viz, "commit", "-q", "-m", "initial")
            code, w8 = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-8", "--json")
            self.assertEqual(code, 0, w8)
            junction = tmp / "wt" / "us-8" / "Vizinho"
            self.assertTrue(is_link(junction))
            code, err = self.aidw_json(root, "worktree", "create", "--repo", str(viz), "--demand", "us-8",
                                       "--base", "does-not-exist", "--json")
            self.assertEqual(code, 1, err)
            self.assertTrue(is_link(junction), "an error in create does not remove the junction the build needs")
            code, w8v = self.aidw_json(root, "worktree", "create", "--repo", str(viz), "--demand", "us-8", "--json")
            self.assertEqual((code, Path(w8v["path"])), (0, junction), w8v)
            self.assertFalse(is_link(junction))
            self.assertTrue(any("was a junction" in w for w in w8v["warnings"]), w8v["warnings"])
            self.assertTrue((viz / "bin" / "lib.dll").is_file())
            (tmp / "wt" / "us-8" / "notes.txt").write_text("x\n", encoding="utf-8")
            for r in (repo, viz):
                code, rm = self.aidw_json(root, "worktree", "remove", "us-8", "--repo", str(r), "--json")
                self.assertEqual(code, 0, rm)
            self.assertTrue((tmp / "wt" / "us-8" / "notes.txt").is_file(), "with another file, the demand folder stays")

    def test_context_refuses_code_in_demand_folder(self) -> None:
        """`context check` (and so `/aidw:done`) refuses a .git, a gitlink or a junction under the context's
        demand folder."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp)
            ctx = root / "contexts" / "exemplo"
            demands = ctx / "demandas"
            git(ctx, "init", "-q", "-b", "main")

            def errors() -> list[str]:
                code, chk = self.aidw_json(root, "context", "check", "exemplo", "--no-fetch", "--json")
                return [e for e in chk["errors"] if "demand folder" in e or "gitlink" in e]

            self.assertEqual(errors(), [])
            (demands / "us-1" / "code" / ".git").mkdir(parents=True)
            self.assertTrue(any("Git repository" in e for e in errors()))
            shutil.rmtree(demands / "us-1" / "code")
            (tmp / "elsewhere").mkdir()
            (tmp / "elsewhere" / "keep.txt").write_text("keep\n", encoding="utf-8")
            make_link(demands / "us-1" / "link", tmp / "elsewhere")
            self.assertTrue(any("junction/symlink" in e for e in errors()))
            remove_link(demands / "us-1" / "link")
            self.assertTrue((tmp / "elsewhere" / "keep.txt").is_file())
            sha = "1" * 40
            git(ctx, "update-index", "--add", "--cacheinfo", f"160000,{sha},demandas/us-2/sub")
            self.assertTrue(any("gitlink" in e for e in errors()))

    def test_t3_launch_adopt_and_remove(self) -> None:
        """`t3-launch` payload (branch/base as `create`, one baseRef, the explicit first steps), `adopt` in the T3
        task folder (registration, junctions, re-point to its own base, thread link, idempotent), `session bind`
        and `demand list` pointing to the thread, and the removal that keeps what the junctions reach."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp)
            origin = self.make_repo(tmp)
            repo = tmp / "clones" / "Aplicação"
            repo.parent.mkdir(parents=True)
            subprocess.run(["git", "clone", "--no-hardlinks", "-q", str(origin), str(repo)], check=True)
            (repo / "node_modules" / "lib").mkdir(parents=True)
            (repo / "node_modules" / "lib" / "index.js").write_text("// dependency\n", encoding="utf-8")
            front = tmp / "repos" / "Front"
            front.mkdir(parents=True)
            git(front, "init", "-q", "-b", "main")
            (front / "a.txt").write_text("a\n", encoding="utf-8")
            git(front, "add", ".")
            git(front, "commit", "-q", "-m", "initial")
            git(front, "checkout", "-q", "-b", "dep")
            (front / "dep.txt").write_text("dep\n", encoding="utf-8")
            git(front, "add", ".")
            git(front, "commit", "-q", "-m", "dependency")
            git(front, "checkout", "-q", "main")
            dep_sha = git(front, "rev-parse", "dep")
            self.add_system(root, repo, front)
            mock, _ = self.t3_mock(tmp, [])
            env = self.t3_env(tmp, mock)
            self.aidw_json(root, "demand", "set", "us-12", "--status", "active", "--title", "Short title", "--json")

            aidw_abs = (root / "aidw.py").as_posix()
            code, claude = self.aidw_json(root, "worktree", "t3-launch", "--demand", "us-12", "--repo", str(repo),
                                          "--repo", str(front), "--slug", "slug", "--base-for", "Front=dep",
                                          "--json", env_extra=host_env({**env, "T3CODE_THREAD_ID": "th-0"}, "claude"))
            self.assertEqual(code, 0, claude)
            message = claude["launch"]["message"]
            self.assertIn(f'1) run `python "{aidw_abs}" session bind --demand us-12 --mode go`', message)
            self.assertIn(f'2) run `python "{aidw_abs}" worktree adopt --demand us-12`', message)
            self.assertIn("3) continue `/aidw go us-12`", message)

            code, res = self.aidw_json(root, "worktree", "t3-launch", "--demand", "us-12", "--repo", str(repo),
                                       "--repo", str(front), "--slug", "slug", "--base-for", "Front=dep",
                                       "--json", env_extra=host_env({**env, "T3CODE_THREAD_ID": "th-0"}, "codex"))
            self.assertEqual(code, 0, res)
            launch = res["launch"]
            self.assertEqual(launch["title"], "us-12 · Short title")
            self.assertTrue(launch["projectId"].startswith("proj-"), launch)
            self.assertEqual(launch["workspaceStrategy"], {
                "type": "worktree", "branch": "feature/12-slug", "baseRef": "origin/main", "startFromOrigin": True,
                "repositories": [{"path": os.path.normpath(str(repo))}, {"path": os.path.normpath(str(front))}]})
            self.assertNotIn("modelSelection", launch, "the model is inherited")
            self.assertIn(f'1) run `python "{aidw_abs}" worktree adopt --demand us-12`', launch["message"])
            self.assertIn("2) continue `/aidw go us-12`", launch["message"])
            self.assertEqual([r["repoint"] for r in res["repos"]], [False, True])
            self.assertFalse(res["already_here"])

            # T3 creates the task folder: a mirror of each repository path plus an empty anchor folder
            task = tmp / "t3wt" / "workspace" / "feature-12-slug-ab12"
            wt_app, wt_front = task / "clones" / "Aplicação", task / "repos" / "Front"
            git(repo, "worktree", "add", "-q", "-b", "feature/12-slug", str(wt_app), "origin/main")
            git(front, "worktree", "add", "-q", "-b", "feature/12-slug", str(wt_front), "main")
            (task / "wt" / ".t3-exemplo").mkdir(parents=True)
            code, ad = self.aidw_json(root, "worktree", "adopt", "--demand", "us-12", "--path", str(wt_app), "--json",
                                      env_extra=env)
            self.assertEqual(code, 0, ad)
            self.assertEqual(sorted(Path(e["path"]).name for e in ad["worktrees"]), ["Aplicação", "Front"])
            self.assertTrue(all(e["layout"] == "t3" and e["task_root"] == task.as_posix() for e in ad["worktrees"]))
            self.assertTrue((wt_app / "node_modules" / "lib" / "index.js").is_file(), "dependency junction")
            self.assertEqual(git(wt_front, "rev-parse", "HEAD"), dep_sha, "re-pointed to its own base")
            self.assertEqual(ad["t3_thread"]["link"], "t3-thread://v2/env-1/th-1")
            demand = json.loads((root / "contexts" / "exemplo" / "demandas" / "us-12" / "demand.json")
                                .read_text(encoding="utf-8"))
            self.assertEqual(sorted(Path(r["path"]).name for r in demand["repos"]), ["Aplicação", "Front"])
            code, again = self.aidw_json(root, "worktree", "adopt", "--demand", "us-12", "--path", str(wt_app),
                                         "--json", env_extra=env)
            self.assertEqual(code, 0, again)
            code, lst = self.aidw_json(root, "worktree", "list", "--json")
            self.assertEqual(len(lst["worktrees"]), 2, "adopt is idempotent")
            self.assertEqual({w["folder"] for w in lst["worktrees"]}, {"Aplicação", "Front"})

            code, here = self.aidw_json(root, "session", "bind", "--demand", "us-12", "--session", "s1", "--json",
                                        env_extra=env)
            self.assertTrue(here["in_workspace"], here)
            proc = run_aidw(root, "session", "bind", "--demand", "us-12", "--session", "s2",
                            env_extra={**env, "T3CODE_THREAD_ID": "th-2"})
            self.assertIn("continue in t3-thread://v2/env-1/th-1", proc.stdout)
            proc = run_aidw(root, "demand", "list", "--active", env_extra={"T3CODE_THREAD_ID": "th-1"})
            self.assertIn("continue in t3-thread://v2/env-1/th-1", proc.stdout)
            code, res = self.aidw_json(root, "worktree", "t3-launch", "--demand", "us-12", "--repo", str(repo),
                                       "--json", env_extra=env)
            self.assertTrue(res["already_here"], "the demand's own thread does not launch another")
            code, res = self.aidw_json(root, "worktree", "t3-launch", "--demand", "us-12", "--repo", str(repo),
                                       "--json", env_extra={**env, "T3CODE_THREAD_ID": "th-2"})
            self.assertEqual(res["existing_thread"], "t3-thread://v2/env-1/th-1", "another chat gets the link")
            self.assertNotIn("launch", res)

            for r in (repo, front):
                code, rm = self.aidw_json(root, "worktree", "remove", "us-12", "--repo", str(r), "--json")
                self.assertEqual(code, 0, rm)
            self.assertFalse(task.exists(), "the empty task folders (anchor included) go with the last worktree")
            self.assertTrue((repo / "node_modules" / "lib" / "index.js").is_file(), "never deletes through a junction")
            self.assertIn("feature/12-slug", git(repo, "branch"), "a development branch is kept")

    def test_t3_migrate(self) -> None:
        """`t3-migrate`: backup (changes + untracked files, branch, HEAD), detach, launch on the same branch;
        `adopt` restores, checks and only then removes the old worktree; idempotent; on failure the old worktree
        stays usable and the backup stays."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp)
            repo = self.make_repo(tmp)
            self.add_system(root, repo)
            mock, _ = self.t3_mock(tmp, [])
            env = self.t3_env(tmp, mock)
            old = self.make_old_demand(root, repo, "us-30")
            git(old, "commit", "-q", "-m", "local commit", "--", "staged.txt")
            (old / "staged.txt").write_text("staged v2\n", encoding="utf-8")
            git(old, "add", "staged.txt")
            (old / "staged.txt").write_text("unstaged v3\n", encoding="utf-8")
            staged_diff = git(old, "diff", "--cached", "--", "staged.txt")
            unstaged_diff = git(old, "diff", "--", "staged.txt")
            self.assertEqual(git(old, "show", ":staged.txt"), "staged v2")
            self.assertTrue(staged_diff)
            self.assertTrue(unstaged_diff)
            head = git(old, "rev-parse", "HEAD")
            code, bind = self.aidw_json(root, "session", "bind", "--demand", "us-30", "--session", "s1", "--json",
                                        env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            self.assertTrue(bind["t3_migrate"], bind)
            code, res = self.aidw_json(root, "worktree", "t3-launch", "--demand", "us-30", "--repo", str(repo),
                                       "--json", env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            self.assertTrue(res["t3_migrate"], res)

            code, mig = self.aidw_json(root, "worktree", "t3-migrate", "--demand", "us-30", "--json",
                                       env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            self.assertEqual(code, 0, mig)
            backup = Path(mig["backup"])
            self.assertTrue(str(backup).startswith(str(root / "state" / "migrations")), backup)
            self.assertTrue((backup / "Aplicação" / "changes.patch").stat().st_size > 0)
            self.assertTrue((backup / "Aplicação" / "untracked" / "notes" / "u.txt").is_file())
            manifest = json.loads((backup / "Aplicação" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual((manifest["branch"], manifest["head"]), ("feature/30", head))
            self.assertEqual(manifest["files"], ["app.txt", "notes/u.txt", "staged.txt"])
            self.assertEqual(git(old, "rev-parse", "--abbrev-ref", "HEAD"), "HEAD", "the old worktree is detached")
            self.assertEqual((old / "app.txt").read_text(encoding="utf-8"), "changed\n", "nothing lost there")
            ws = mig["launch"]["workspaceStrategy"]
            self.assertEqual((ws["branch"], ws["baseRef"], ws["startFromOrigin"]), ("feature/30", "feature/30", False))
            code, mig2 = self.aidw_json(root, "worktree", "t3-migrate", "--demand", "us-30", "--json",
                                        env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            self.assertEqual((code, mig2["backup"]), (0, mig["backup"]), "idempotent: the same backup")

            task = tmp / "t3wt" / "workspace" / "feature-30-x"
            new = task / "repos" / "Aplicação"
            # like T3: an existing branch is never reused, it creates `feature/30-2` on the same commit
            git(repo, "worktree", "add", "-q", "-b", "feature/30-2", str(new), "feature/30")
            code, ad = self.aidw_json(root, "worktree", "adopt", "--demand", "us-30", "--path", str(new), "--json",
                                      env_extra=env)
            self.assertEqual(code, 0, ad)
            self.assertEqual(ad["migrated"], [old.as_posix()])
            self.assertEqual(git(new, "rev-parse", "--abbrev-ref", "HEAD"), "feature/30", "back on its own branch")
            self.assertEqual(git(repo, "branch", "--list", "feature/30-2"), "", "the T3 copy is deleted")
            self.assertEqual(ad["worktrees"][0]["branch"], "feature/30")
            self.assertEqual((new / "app.txt").read_text(encoding="utf-8"), "changed\n")
            self.assertEqual((new / "staged.txt").read_text(encoding="utf-8"), "unstaged v3\n")
            self.assertEqual(git(new, "show", ":staged.txt"), "staged v2")
            self.assertEqual(git(new, "diff", "--cached", "--", "staged.txt"), staged_diff)
            self.assertEqual(git(new, "diff", "--", "staged.txt"), unstaged_diff)
            self.assertEqual((new / "notes" / "u.txt").read_text(encoding="utf-8"), "untracked\n")
            self.assertEqual(git(new, "rev-parse", "HEAD"), head, "the local commit came along")
            self.assertFalse(old.exists(), "the old worktree goes only after the restore is checked")
            self.assertTrue((repo / "node_modules" / "lib" / "index.js").is_file(), "never deletes through a junction")
            self.assertTrue(backup.is_dir(), "the backup is never deleted automatically")
            demand = json.loads((root / "contexts" / "exemplo" / "demandas" / "us-30" / "demand.json")
                                .read_text(encoding="utf-8"))
            self.assertEqual(demand["t3_migration"]["status"], "done")
            code, again = self.aidw_json(root, "worktree", "adopt", "--demand", "us-30", "--path", str(new), "--json",
                                         env_extra=env)
            self.assertEqual((code, again["migrated"]), (0, []), again)
            self.assertEqual((new / "app.txt").read_text(encoding="utf-8"), "changed\n")

            # failure: T3 put the new worktree on another branch -> stop, keep the old one on its branch
            old31 = self.make_old_demand(root, repo, "us-31")
            code, mig = self.aidw_json(root, "worktree", "t3-migrate", "--demand", "us-31", "--json",
                                       env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            self.assertEqual(code, 0, mig)
            task31 = tmp / "t3wt" / "workspace" / "other-x"
            wrong = task31 / "repos" / "Aplicação"
            git(repo, "worktree", "add", "-q", "-b", "other", str(wrong), "main")
            code, err = self.aidw_json(root, "worktree", "adopt", "--demand", "us-31", "--path", str(wrong), "--json",
                                       env_extra={**env, "T3CODE_THREAD_ID": "th-31"})
            self.assertEqual(code, 1, err)
            self.assertIn("Nothing was removed", err["error"])
            self.assertTrue(old31.is_dir())
            self.assertEqual(git(old31, "rev-parse", "--abbrev-ref", "HEAD"), "feature/31", "back on its branch")
            self.assertEqual((old31 / "app.txt").read_text(encoding="utf-8"), "changed\n")
            self.assertTrue((old31 / "notes" / "u.txt").is_file())
            self.assertTrue(Path(mig["backup"]).is_dir())
            code, lst = self.aidw_json(root, "worktree", "list", "--json")
            self.assertIn(old31.as_posix(), [w["path"] for w in lst["worktrees"]], "still registered")

    def test_t3_migrate_refuses_changed_source_or_divergent_destination(self) -> None:
        for changed in ("source", "destination", "source_index", "destination_index"):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory(
                    prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
                tmp = Path(tmp).resolve()
                root = make_sandbox(tmp)
                repo = self.make_repo(tmp)
                self.add_system(root, repo)
                mock, _ = self.t3_mock(tmp, [])
                env = self.t3_env(tmp, mock)
                old = self.make_old_demand(root, repo, "us-42")
                code, mig = self.aidw_json(root, "worktree", "t3-migrate", "--demand", "us-42", "--json",
                                           env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
                self.assertEqual(code, 0, mig)
                backup = Path(mig["backup"])
                patch = (backup / repo.name / "changes.patch").read_bytes()
                new = tmp / "t3wt" / "workspace" / "feature-42-x" / "repos" / repo.name
                git(repo, "worktree", "add", "-q", str(new), "feature/42")
                if changed == "source_index":
                    original_index = git(old, "show", ":staged.txt")
                    original_disk = (old / "staged.txt").read_bytes()
                    (old / "staged.txt").write_text("different index\n", encoding="utf-8")
                    git(old, "add", "staged.txt")
                    (old / "staged.txt").write_bytes(original_disk)
                elif changed == "destination_index":
                    original_disk = (old / "staged.txt").read_bytes()
                    (new / "app.txt").write_bytes((old / "app.txt").read_bytes())
                    shutil.copytree(old / "notes", new / "notes")
                    (new / "staged.txt").write_text("different index\n", encoding="utf-8")
                    git(new, "add", "staged.txt")
                    (new / "staged.txt").write_bytes(original_disk)
                elif changed == "source":
                    (old / "app.txt").write_text("new source work\n", encoding="utf-8")
                    (old / "new-untracked.bin").write_bytes(b"\x00new")
                else:
                    (new / "app.txt").write_text("different destination\n", encoding="utf-8")
                    (new / "staged.txt").write_text("different staged\n", encoding="utf-8")
                    (new / "notes").mkdir()
                    (new / "notes" / "u.txt").write_text("different untracked\n", encoding="utf-8")
                code, result = self.aidw_json(root, "worktree", "adopt", "--demand", "us-42", "--path", str(new),
                                              "--json", env_extra=env)
                self.assertEqual(code, 1, result)
                self.assertTrue(old.is_dir())
                self.assertEqual((backup / repo.name / "changes.patch").read_bytes(), patch)
                demand_file = root / "contexts" / "exemplo" / "demandas" / "us-42" / "demand.json"
                demand = json.loads(demand_file.read_text(encoding="utf-8"))
                self.assertNotEqual(demand["t3_migration"]["status"], "done")
                if changed == "source_index":
                    self.assertEqual(git(old, "show", ":staged.txt"), "different index")
                    self.assertEqual((old / "staged.txt").read_bytes(), original_disk)
                    (old / "staged.txt").write_text(original_index + "\n", encoding="utf-8")
                    git(old, "add", "staged.txt")
                    (old / "staged.txt").write_bytes(original_disk)
                    code, resumed = self.aidw_json(root, "worktree", "adopt", "--demand", "us-42", "--path", str(new),
                                                   "--json", env_extra=env)
                    self.assertEqual(code, 0, resumed)
                    self.assertFalse(old.exists())
                    self.assertEqual(git(new, "show", ":staged.txt"), original_index)
                elif changed == "destination_index":
                    self.assertEqual(git(new, "show", ":staged.txt"), "different index")
                    self.assertEqual((new / "staged.txt").read_bytes(), original_disk)
                    self.assertTrue(old.is_dir())
                elif changed == "source":
                    self.assertEqual((old / "new-untracked.bin").read_bytes(), b"\x00new")
                    self.assertEqual((old / "app.txt").read_text(encoding="utf-8"), "new source work\n")
                    (old / "app.txt").write_text("changed\n", encoding="utf-8")
                    (old / "new-untracked.bin").unlink()
                    code, resumed = self.aidw_json(root, "worktree", "adopt", "--demand", "us-42", "--path", str(new),
                                                   "--json", env_extra=env)
                    self.assertEqual(code, 0, resumed)
                    self.assertFalse(old.exists())
                    self.assertEqual((new / "app.txt").read_text(encoding="utf-8"), "changed\n")
                    self.assertTrue(backup.is_dir())
                else:
                    self.assertEqual((new / "app.txt").read_text(encoding="utf-8"), "different destination\n")
                    self.assertEqual((old / "app.txt").read_text(encoding="utf-8"), "changed\n")


if __name__ == "__main__":
    unittest.main()
