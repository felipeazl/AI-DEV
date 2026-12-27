from __future__ import annotations
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime
from datetime import timedelta
from unittest.mock import patch
from support.apply_support import WorktreeSupport, git, load_aidw, make_sandbox, run_aidw
from support.fixtures import seed_demand

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from aidw_core.infra.filesystem import make_link
from aidw_core.workspace import worktree_layout


def host_env(env: dict, chat: str) -> dict:
    """Pins the chat host variables read by detect_host: the testing machine can be inside Claude Code or Codex."""
    return {**env, "CLAUDECODE": "1" if chat == "claude" else None,
            "CODEX_THREAD_ID": "thread" if chat == "codex" else None,
            "GEMINI_CLI": None, "GEMINI_SESSION_ID": None, "TERM_PROGRAM": None,
            "CLAUDE_CODE_ENTRYPOINT": None}


class WorktreeTest(WorktreeSupport, unittest.TestCase):
    """worktree create/list/inspect/remove/cleanup, project detect, the WorktreeCreate hook and the guard."""


    def test_worktree_cycle(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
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
            code, clean = self.aidw_json(root, "worktree", "cleanup", "--json")
            self.assertEqual(clean["removed_from_registry"], [wt2["path"]])
            code, listed = self.aidw_json(root, "worktree", "list", "--json")
            self.assertEqual(listed["worktrees"], [])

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
            root = make_sandbox(tmp, "claude", "native", "exemplo", minimal=True)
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

    def test_guard_mcp_per_agent(self) -> None:
        """Codex does not limit MCP per agent: the guard refuses a server outside the role and a tool blocked by the
        context; the CLI's own MCP and the main conversation pass."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "codex", "native", "exemplo")
            proc = run_aidw(root, "apply")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            def call(agent: str | None, tool: str) -> str:
                return self.guard(root, {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {},
                                         **({"agent_type": agent} if agent else {})})

            self.assertIn('"deny"', call("aidw-coder", "mcp__servidor-exemplo__escrever"), "blocked by the context")
            self.assertIn('"deny"', call("aidw:coder-high", "mcp__servidor-exemplo__escrever"), "a Claude variant")
            self.assertEqual(call("aidw-coder", "mcp__servidor-exemplo__ler"), "")
            self.assertIn('"deny"', call("aidw-explorer", "mcp__playwright__browser_click"), "not the role's")
            self.assertEqual(call("aidw-qa", "mcp__playwright__browser_click"), "")
            self.assertEqual(call("aidw-explorer", "mcp__node_repl__js"), "", "Codex's own MCP")
            self.assertEqual(call(None, "mcp__servidor-exemplo__escrever"), "", "the main conversation")

    def test_worktree_link_of_neighbor_folders(self) -> None:
        """The system's `worktree_link`: the relative path the code uses (HintPath `..\\..\\X`) becomes a junction
        next to the worktree; outside the worktree root it is refused; remove does not delete the shared junction."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo", minimal=True)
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
            load_aidw(root).make_link(tmp / "wt" / "us-7" / "Vizinho", tmp / "outra")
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
            aidw = load_aidw(root)
            viz = tmp / "repos" / "Vizinho"
            git(viz, "init", "-q", "-b", "main")
            git(viz, "add", ".")
            git(viz, "commit", "-q", "-m", "initial")
            code, w8 = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-8", "--json")
            self.assertEqual(code, 0, w8)
            junction = tmp / "wt" / "us-8" / "Vizinho"
            self.assertTrue(aidw.is_link(junction))
            code, err = self.aidw_json(root, "worktree", "create", "--repo", str(viz), "--demand", "us-8",
                                       "--base", "does-not-exist", "--json")
            self.assertEqual(code, 1, err)
            self.assertTrue(aidw.is_link(junction), "an error in create does not remove the junction the build needs")
            code, w8v = self.aidw_json(root, "worktree", "create", "--repo", str(viz), "--demand", "us-8", "--json")
            self.assertEqual((code, Path(w8v["path"])), (0, junction), w8v)
            self.assertFalse(aidw.is_link(junction))
            self.assertTrue(any("was a junction" in w for w in w8v["warnings"]), w8v["warnings"])
            self.assertTrue((viz / "bin" / "lib.dll").is_file())
            (tmp / "wt" / "us-8" / "notes.txt").write_text("x\n", encoding="utf-8")
            for r in (repo, viz):
                code, rm = self.aidw_json(root, "worktree", "remove", "us-8", "--repo", str(r), "--json")
                self.assertEqual(code, 0, rm)
            self.assertTrue((tmp / "wt" / "us-8" / "notes.txt").is_file(), "with another file, the demand folder stays")

    def test_worktree_in_the_old_layout(self) -> None:
        """Worktrees created before the per-demand folder (`<root>/<repo>/<demand>`, no `layout` in the registry)
        still work: list, the `<demand>/<folder>` hook, open and remove."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            repo = self.make_repo(tmp)
            old = tmp / "wt" / repo.name / "us-40"
            git(repo, "worktree", "add", "-q", "-b", "feature/40", str(old), "main")
            reg = root / "state" / "worktrees.json"
            reg.parent.mkdir(parents=True, exist_ok=True)
            reg.write_text(json.dumps({"worktrees": [
                {"demand": "us-40", "repo": repo.as_posix(), "path": old.as_posix(), "branch": "feature/40",
                 "base": "main", "links": [], "status": "active", "context": "exemplo"}]}), encoding="utf-8")
            code, lst = self.aidw_json(root, "worktree", "list", "--json")
            self.assertEqual(lst["worktrees"][0]["folder"], repo.name)
            code, hook = self.aidw_json(root, "worktree", "hook-create",
                                        stdin=json.dumps({"name": f"us-40/{repo.name}", "cwd": str(tmp)}))
            self.assertEqual((code, Path(hook.strip())), (0, old))
            code, out = self.aidw_json(root, "open", "--demand", "us-40", "--print")
            self.assertIn(f"Opening claude in {old}", out)
            code, rm = self.aidw_json(root, "worktree", "remove", "us-40", "--json")
            self.assertEqual(code, 0, rm)
            self.assertFalse(old.exists())

    def test_status_and_open(self) -> None:
        """F7: `status` joins active demand and worktree and points out what needs attention; `open --demand` opens
        in the worktree calling the orchestrator (only if AiDW is installed in that provider)."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            repo = self.make_repo(tmp)
            code, wt = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-1", "--json")
            self.assertEqual(code, 0, wt)
            seed_demand(root, "us-1", step="IMPLEMENT", title="Test")
            code, st = self.aidw_json(root, "status", "--json")
            self.assertEqual(code, 0, st)
            self.assertEqual([(d["id"], d["step"]) for d in st["demands"]], [("us-1", "IMPLEMENT")])
            w = st["demands"][0]["worktrees"][0]
            self.assertEqual((w["path"], w["dirty"], w["ahead"]), (wt["path"], False, 0))
            self.assertFalse(st["claude"]["installed"])
            self.assertEqual(st["attention"], [])

            code, out = self.aidw_json(root, "open", "--demand", "1", "--print")
            self.assertEqual(code, 0, out)
            self.assertIn(f"Opening claude in {Path(wt['path'])}", out)
            self.assertIn("not installed", out)
            self.assertNotRegex(out.strip().splitlines()[-1], r"(:|aidw-)go\b", "without the plugin, the command does not exist")
            manifest = root / ".aidw" / "install-manifest.json"
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text(json.dumps({"plugins": ["aidw@aidw-local"], "context": "exemplo", "codex": {"files": {}}}),
                                encoding="utf-8")
            code, st = self.aidw_json(root, "status", "--json")
            self.assertTrue([a for a in st["attention"] if "no rules generated for exemplo" in a], st["attention"])
            rules = root / ".aidw" / "contexts" / "exemplo" / "runtime.json"
            rules.parent.mkdir(parents=True)
            rules.write_text("{}", encoding="utf-8")
            code, out = self.aidw_json(root, "open", "--demand", "us-1", "--print")
            self.assertIn('"/aidw:aidw go us-1"', out)
            self.assertIn("--add-dir", out)
            code, out = self.aidw_json(root, "open", "--demand", "us-1", "--provider", "codex", "--print")
            self.assertIn("--enable multi_agent_v2", out)
            self.assertNotIn("--profile", out, "on Codex AiDW installs no profile")
            self.assertIn('"$aidw go us-1"', out)
            code, out = self.aidw_json(root, "open", "--demand", "us-1", "--no-orchestrate", "--print")
            self.assertNotRegex(out, r"(:|aidw-)go\b")
            code, out = self.aidw_json(root, "open", "--demand", "us-9", "--print")
            self.assertEqual(code, 1)

            # back and front in the same demand: opens in the demand folder; --repo opens in one, the other by --add-dir
            front = tmp / "repos" / "Front"
            front.mkdir(parents=True)
            git(front, "init", "-q", "-b", "main")
            (front / "a.txt").write_text("a\n", encoding="utf-8")
            git(front, "add", ".")
            git(front, "commit", "-q", "-m", "initial")
            code, wtf = self.aidw_json(root, "worktree", "create", "--repo", str(front), "--demand", "us-1", "--json")
            self.assertEqual(code, 0, wtf)
            code, out = self.aidw_json(root, "open", "--demand", "us-1", "--print")
            self.assertEqual(code, 0, out)
            self.assertIn(f"Opening claude in {Path(wt['path']).parent}", out, "opens in the demand folder")
            self.assertNotIn(f"--add-dir {Path(wtf['path'])}", out, "the worktrees are already inside it")
            code, out = self.aidw_json(root, "open", "--demand", "us-1", "--repo", "Front", "--print")
            self.assertIn(f"Opening claude in {Path(wtf['path'])}", out)
            self.assertIn(f"--add-dir {Path(wt['path'])}", out)
            code, out = self.aidw_json(root, "open", "--demand", "us-1", "--repo", "None", "--print")
            self.assertEqual(code, 1, out)
            code, wtb = self.aidw_json(root, "worktree", "create", "--repo", str(front), "--demand", "bug-1",
                                       "--slug", "other", "--json")
            self.assertEqual(code, 0, wtb)
            code, out = self.aidw_json(root, "open", "--demand", "1", "--print")
            self.assertEqual(code, 1, "1 matches us-1 and bug-1: it does not choose")
            self.assertIn("more than one demand", out)
            for demand in ("us-1", "bug-1"):
                code, rm = self.aidw_json(root, "worktree", "remove", demand, "--repo", str(front), "--json")
                self.assertEqual(code, 0, rm)
            seed_demand(root, "bug-1", status="done")

            seed_demand(root, "us-1", status="done")
            (Path(wt["path"]) / "app.txt").write_text("v2\n", encoding="utf-8")
            code, st = self.aidw_json(root, "status", "--json")
            self.assertEqual(st["demands"], [])
            self.assertEqual(len(st["attention"]), 1, st["attention"])
            self.assertIn("uncommitted", st["attention"][0])
            git(Path(wt["path"]), "checkout", "--", "app.txt")
            code, st = self.aidw_json(root, "status", "--json")
            self.assertIn("worktree remove us-1", st["attention"][0])
            code, text = self.aidw_json(root, "status")
            self.assertEqual(code, 0, text)
            self.assertIn("Active demands (0)", text)
            (root / "contexts" / "exemplo" / "demandas" / "us-1" / "demand.json").unlink()
            code, st = self.aidw_json(root, "status", "--json")
            self.assertIn("without demand.json", st["attention"][0], "a worktree without demand.json must not vanish")
            manifest.write_text(json.dumps({"plugins": ["aidw@aidw-local"], "context": "exemplo", "cli_done": False}),
                                encoding="utf-8")
            code, text = self.aidw_json(root, "status")
            self.assertIn("the last install stopped", text, "an incomplete install is not 'up to date'")

    def test_creation_and_detection_scenarios(self) -> None:
        """F4 exit criteria: subfolder, outside git, existing branch, branch used by another worktree, git failure on
        remove (fail-safe) and the hook filtering by repository."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            repo = self.make_repo(tmp)
            (repo / "src").mkdir()
            code, det = self.aidw_json(root, "project", "detect", "--path", str(repo / "src"), "--json")
            self.assertEqual((det["git"], det["main"], det["is_worktree"]), (True, repo.as_posix(), False))
            code, det = self.aidw_json(root, "project", "detect", "--path", str(tmp), "--json")
            self.assertFalse(det["git"])

            git(repo, "branch", "feature/7-existing")
            code, wt = self.aidw_json(root, "worktree", "create", "--repo", str(repo / "src"), "--demand", "us-7",
                                      "--slug", "existing", "--json")
            self.assertEqual((code, wt["branch"]), (0, "feature/7-existing"), wt)
            git(repo, "branch", "feature/8")
            git(repo, "worktree", "add", str(tmp / "manual"), "feature/8")
            code, err = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-8", "--json")
            self.assertEqual(code, 1)
            self.assertIn("git worktree add failed", err["error"])

            other = tmp / "repos" / "Outro"
            other.mkdir(parents=True)
            git(other, "init", "-q", "-b", "main")
            (other / "a.txt").write_text("a\n", encoding="utf-8")
            git(other, "add", ".")
            git(other, "commit", "-q", "-m", "initial")
            code, hook = self.aidw_json(root, "worktree", "hook-create", stdin=json.dumps({"name": "us-7", "cwd": str(other)}))
            self.assertEqual(code, 0, hook)
            self.assertEqual(Path(hook.strip()), tmp / "wt" / "us-7" / "Outro", "the hook must not lead to another repository")

            # chat opened at the AiDW root (also a repository): enters the worktree the demand already has
            git(root, "init", "-q", "-b", "main")
            code, hook = self.aidw_json(root, "worktree", "hook-create", stdin=json.dumps({"name": "us-7", "cwd": str(root)}))
            self.assertEqual((code, Path(hook.strip())), (0, Path(wt["path"])),
                             "us-7 has worktrees in two repositories: the root enters the first one created")
            # diff skill: `<demand>/<folder>` leads to that repository's worktree, from any folder
            code, hook = self.aidw_json(root, "worktree", "hook-create",
                                        stdin=json.dumps({"name": "us-7/outro", "cwd": str(repo)}))
            self.assertEqual((code, Path(hook.strip())), (0, tmp / "wt" / "us-7" / "Outro"))
            code, det = self.aidw_json(root, "project", "detect", "--path", str(tmp / "wt" / "us-7"), "--json")
            self.assertEqual((det["demand"], [w["folder"] for w in det["worktrees"]]), ("us-7", ["Aplicação", "Outro"]),
                             "the demand folder (not git) is recognized")
            code, err = self.aidw_json(root, "worktree", "hook-create",
                                       stdin=json.dumps({"name": "us-7/None", "cwd": str(repo)}))
            self.assertEqual(code, 1, err)
            code, wt9 = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-9", "--json")
            self.assertEqual(code, 0, wt9)
            code, hook = self.aidw_json(root, "worktree", "hook-create", stdin=json.dumps({"name": "us-9", "cwd": str(root)}))
            self.assertEqual((code, Path(hook.strip())), (0, Path(wt9["path"])), "no worktree of AiDW itself")
            self.assertFalse((tmp / "wt" / "us-9" / root.name).exists())
            seed_demand(root, "us-10", status="active")
            code, err = self.aidw_json(root, "worktree", "hook-create", stdin=json.dumps({"name": "us-10", "cwd": str(root)}))
            self.assertEqual(code, 1, "demand without a worktree: the AiDW root does not become its worktree")
            self.assertIn("worktree create --repo", err)
            self.assertFalse((tmp / "wt" / "us-10").exists())

            path = Path(wt["path"])
            (path / "new.txt").write_text("x\n", encoding="utf-8")
            git(path, "add", ".")
            git(path, "commit", "-q", "-m", "unpublished")
            git(repo, "branch", "-m", "main", "principal")  # the base is gone: git fails to count the commits
            code, err = self.aidw_json(root, "worktree", "remove", "us-7", "--repo", str(repo), "--json")
            self.assertEqual(code, 1, err)
            self.assertIn("could not check", err["error"])
            self.assertTrue(path.is_dir(), "a git failure never removes the worktree")

    def test_worktree_list_handles_broken_worktree_error(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo", minimal=True)
            broken_dir = tmp / "wt" / "us-broken" / "App"
            broken_dir.mkdir(parents=True)
            reg_file = root / "contexts" / "exemplo" / "demandas"
            # state/worktrees.json lives under ROOT / state / worktrees.json
            state_dir = root / "state"
            state_dir.mkdir(parents=True, exist_ok=True)
            (state_dir / "worktrees.json").write_text(json.dumps({
                "worktrees": [{
                    "demand": "us-broken", "repo": str(tmp / "repos" / "App"),
                    "path": broken_dir.as_posix(), "branch": "feature/broken",
                    "base": "origin/main", "links": [], "outside_links": [],
                    "status": "active", "context": "exemplo", "layout": "demanda",
                }]
            }), encoding="utf-8")
            proc = run_aidw(root, "worktree", "list")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("us-broken", proc.stdout)
            self.assertIn("could not check", proc.stdout)

    def test_worktree_cleanup_closed_and_dry_run(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo", minimal=True)
            repo = self.make_repo(tmp)
            old_ts = (datetime.now() - timedelta(days=20)).isoformat(timespec="seconds")
            recent_ts = (datetime.now() - timedelta(days=2)).isoformat(timespec="seconds")

            created = {}
            for did, status, ts in (
                ("us-10", "done", old_ts),
                ("us-11", "done", recent_ts),
                ("us-12", "dropped", old_ts),
                ("us-13", "active", old_ts),
            ):
                code, wt = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", did, "--json")
                self.assertEqual(code, 0, wt)
                created[did] = Path(wt["path"])
                self.assertEqual(self.aidw_json(root, "demand", "set", did, "--status", status, "--json")[0], 0)
                df = root / "contexts" / "exemplo" / "demandas" / did / "demand.json"
                data = json.loads(df.read_text(encoding="utf-8"))
                data["updated"] = ts
                df.write_text(json.dumps(data, indent=2), encoding="utf-8")

            (created["us-12"] / "dirty.txt").write_text("wip\n", encoding="utf-8")

            code, err = self.aidw_json(root, "worktree", "cleanup", "--older-than", "14", "--json")
            self.assertEqual(code, 1, err)

            code, dry = self.aidw_json(root, "worktree", "cleanup", "--closed", "--older-than", "14", "--dry-run", "--json")
            self.assertEqual(code, 0, dry)
            self.assertTrue(dry["dry_run"])
            self.assertEqual([x["demand"] for x in dry["removed_closed"]], ["us-10"])
            self.assertEqual({x["demand"] for x in dry["skipped_closed"]}, {"us-11", "us-12"})
            self.assertGreater(dry["freed_bytes"], 0)
            self.assertTrue(created["us-10"].is_dir(), "dry-run must not delete")

            code, real = self.aidw_json(root, "worktree", "cleanup", "--closed", "--older-than", "14", "--json")
            self.assertEqual(code, 0, real)
            self.assertFalse(real["dry_run"])
            self.assertEqual([x["demand"] for x in real["removed_closed"]], ["us-10"])
            self.assertFalse(created["us-10"].exists())
            self.assertTrue(created["us-11"].is_dir())
            self.assertTrue(created["us-12"].is_dir())
            self.assertTrue(created["us-13"].is_dir())
            self.assertTrue((repo / "node_modules" / "lib" / "index.js").is_file())

    def test_worktree_cleanup_prune_build(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo", minimal=True)
            repo = self.make_repo(tmp)
            (repo / ".gitignore").write_text("src/bin/\nsrc/obj/\n", encoding="utf-8")
            (repo / "Legacy" / "bin").mkdir(parents=True)
            (repo / "Legacy" / "bin" / "vendor.dll").write_bytes(b"dll")
            git(repo, "add", ".gitignore", "Legacy/bin/vendor.dll")
            git(repo, "commit", "-q", "-m", "gitignore and tracked vendor dll")

            code, wt = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-20", "--json")
            self.assertEqual(code, 0, wt)
            path = Path(wt["path"])
            (path / "src" / "bin" / "Debug").mkdir(parents=True)
            (path / "src" / "bin" / "Debug" / "app.dll").write_bytes(b"x" * 2048)
            (path / "src" / "obj" / "Debug").mkdir(parents=True)
            (path / "src" / "obj" / "Debug" / "app.pdb").write_bytes(b"y" * 1024)
            (path / "Extra" / "bin").mkdir(parents=True)
            (path / "Extra" / "bin" / "keep.txt").write_text("keep\n", encoding="utf-8")

            code, dry = self.aidw_json(root, "worktree", "cleanup", "--prune-build", "--dry-run", "--json")
            self.assertEqual(code, 0, dry)
            self.assertEqual(dry["pruned_build"][0]["dirs"], ["src/bin", "src/obj"])
            self.assertEqual(dry["freed_bytes"], 3072)
            self.assertTrue((path / "src" / "bin" / "Debug" / "app.dll").is_file())

            code, real = self.aidw_json(root, "worktree", "cleanup", "--prune-build", "--json")
            self.assertEqual(code, 0, real)
            self.assertEqual(real["pruned_build"][0]["dirs"], ["src/bin", "src/obj"])
            self.assertEqual(real["freed_bytes"], 3072)
            self.assertFalse((path / "src" / "bin").exists())
            self.assertFalse((path / "src" / "obj").exists())
            self.assertTrue((path / "Legacy" / "bin" / "vendor.dll").is_file(), "tracked files in bin/ must stay")
            self.assertTrue((path / "Extra" / "bin" / "keep.txt").is_file(), "unignored files in bin/ must stay")
            self.assertTrue((repo / "node_modules" / "lib" / "index.js").is_file())


    def test_t3_context_project(self) -> None:
        """`t3 project`: creates the context project (plain root, repositories + demand folder, never the context
        root), updates it preserving the user's entries, prunes the old demand worktrees from the current project and,
        without the ACP bridge, prints the exact MCP action."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo", minimal=True)
            repo = self.make_repo(tmp)
            self.add_system(root, repo)
            ctx_dir = root / "contexts" / "exemplo"
            demands = ctx_dir / "demandas"
            stale = tmp / "wt" / "us-1" / "Aplicação"
            mock, state = self.t3_mock(tmp, [{"id": "proj-aidw", "title": "AiDW", "workspaceRoot": str(root),
                                              "trackedFolders": [{"path": str(stale), "name": "us-1/Aplicação"},
                                                                 {"path": str(tmp / "mine"), "name": "mine"}]}])
            env = self.t3_env(tmp, mock)
            code, res = self.aidw_json(root, "t3", "project", "--json", env_extra=env)
            self.assertEqual(code, 0, res)
            self.assertTrue(res["created"], res)
            projects = json.loads(state.read_text(encoding="utf-8"))["projects"]
            ctx_proj = projects[1]
            self.assertEqual((ctx_proj["title"], ctx_proj["workspaceRoot"]),
                             ("exemplo", os.path.normpath(str(tmp / "wt" / ".t3-exemplo"))))
            self.assertTrue((tmp / "wt" / ".t3-exemplo").is_dir(), "the plain root folder is created")
            self.assertEqual(ctx_proj["trackedFolders"], [{"path": os.path.normpath(str(repo)), "name": "Aplicação"},
                                                          {"path": os.path.normpath(str(demands)), "name": "demandas"}])
            self.assertEqual(projects[0]["trackedFolders"], [{"path": str(tmp / "mine"), "name": "mine"}],
                             "the old demand worktree leaves the current project; the user's entry stays")
            saved = json.loads((root / "state" / "t3-projects.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["exemplo"]["id"], ctx_proj["id"])

            data = json.loads(state.read_text(encoding="utf-8"))
            data["projects"][1]["trackedFolders"] = [
                {"path": str(tmp / "extra"), "name": "extra", "discovered": True},
                {"path": str(ctx_dir), "name": "exemplo"}]
            state.write_text(json.dumps(data), encoding="utf-8")
            code, res = self.aidw_json(root, "t3", "project", "--json", env_extra=env)
            self.assertEqual((code, res["created"]), (0, False), res)
            folders = json.loads(state.read_text(encoding="utf-8"))["projects"][1]["trackedFolders"]
            self.assertEqual([f["name"] for f in folders], ["extra", "Aplicação", "demandas"],
                             "keeps the user's entry, drops the context root, adds what is missing")
            self.assertNotIn(os.path.normpath(str(ctx_dir)), [os.path.normpath(f["path"]) for f in folders])
            self.assertEqual(folders[0], {"path": str(tmp / "extra"), "name": "extra"})
            code, res = self.aidw_json(root, "t3", "project", "--json", env_extra=env)
            self.assertEqual((res["added"], res["removed"]), ([], []), "idempotent")

            proc = run_aidw(root, "t3", "project", env_extra={**env, "T3_ACP_MCP_CALL": None})
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("[action] T3 Code:", proc.stdout)
            self.assertIn("mcp__t3-code__t3_project_create", proc.stdout)
            self.assertIn(json.dumps(os.path.normpath(str(demands)))[1:-1], proc.stdout)

    def test_t3_launch_adopt_and_remove(self) -> None:
        """`t3-launch` payload (branch/base as `create`, one baseRef, the explicit first steps), `adopt` in the T3
        task folder (registration, junctions, re-point to its own base, thread link, idempotent), `session bind`
        and `demand list` pointing to the thread, and the removal that keeps what the junctions reach."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo", minimal=True)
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
            seed_demand(root, "us-12", status="active", title="Short title")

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
            self.assertIn("2) continue `$aidw go us-12`", launch["message"])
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

    def test_t3_pr_review(self) -> None:
        """pr-review in T3: `review/pr-<n>` from the target, adopt brings the PR as pending changes, commit/push are
        blocked, remove deletes the review branch; on conflict it falls back to the detached PR worktree."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            origin = tmp / "origin"
            origin.mkdir()
            git(origin, "init", "-q", "-b", "main")
            (origin / "app.txt").write_text("v1\n", encoding="utf-8")
            git(origin, "add", ".")
            git(origin, "commit", "-q", "-m", "initial")
            git(origin, "checkout", "-q", "-B", "feature/author")
            (origin / "app.txt").write_text("v2\n", encoding="utf-8")
            git(origin, "commit", "-q", "-am", "author")
            git(origin, "checkout", "-q", "--detach", "main")
            git(origin, "merge", "-q", "--no-ff", "-m", "PR merge", "feature/author")
            git(origin, "update-ref", "refs/pull/1/merge", "HEAD")
            git(origin, "checkout", "-q", "main")
            repo = tmp / "repos" / "Aplicação"
            repo.parent.mkdir(parents=True)
            subprocess.run(["git", "clone", "--no-hardlinks", "-q", str(origin), str(repo)], check=True)
            self.add_system(root, repo)
            mock, _ = self.t3_mock(tmp, [])
            env = self.t3_env(tmp, mock)
            seed_demand(root, "us-7", status="active")
            aidw_abs = (root / "aidw.py").as_posix()
            code, claude = self.aidw_json(root, "worktree", "t3-launch", "--demand", "us-7", "--repo", str(repo),
                                          "--pr", "1", "--json",
                                          env_extra=host_env({**env, "T3CODE_THREAD_ID": "th-0"}, "claude"))
            self.assertEqual(code, 0, claude)
            message = claude["launch"]["message"]
            self.assertIn(f'1) run `python "{aidw_abs}" session bind --demand us-7 --mode pr-review`', message)
            self.assertIn(f'2) run `python "{aidw_abs}" worktree adopt --demand us-7 --pr 1`', message)
            self.assertIn("3) continue `/aidw pr-review us-7`", message)

            code, res = self.aidw_json(root, "worktree", "t3-launch", "--demand", "us-7", "--repo", str(repo),
                                       "--pr", "1", "--json", env_extra=host_env({**env, "T3CODE_THREAD_ID": "th-0"}, "codex"))
            self.assertEqual(code, 0, res)
            ws = res["launch"]["workspaceStrategy"]
            self.assertEqual((ws["branch"], ws["baseRef"]), ("review/pr-1", "origin/main"))
            self.assertIn("continue `$aidw pr-review us-7`", res["launch"]["message"])
            self.assertIn("worktree adopt --demand us-7 --pr 1", res["launch"]["message"])

            task = tmp / "t3wt" / "workspace" / "review-pr-1-x"
            wt = task / "repos" / "Aplicação"
            git(repo, "worktree", "add", "-q", "-b", "review/pr-1", str(wt), "origin/main")
            code, ad = self.aidw_json(root, "worktree", "adopt", "--demand", "us-7", "--path", str(wt), "--json",
                                      env_extra=env)
            self.assertEqual(code, 0, ad)
            self.assertEqual((ad["worktrees"][0]["pr"], ad["worktrees"][0]["review"]), ("1", True))
            self.assertEqual((wt / "app.txt").read_text(encoding="utf-8"), "v2\n", "the PR as pending changes")
            self.assertIn("app.txt", git(wt, "diff", "--cached", "--name-only"))
            code, again = self.aidw_json(root, "worktree", "adopt", "--demand", "us-7", "--path", str(wt), "--json",
                                         env_extra=env)
            self.assertEqual(code, 0, again)

            for cmd in (f'git -C "{wt}" commit -m x', f'git -C "{wt}" push origin HEAD', "git push origin review/pr-1"):
                out = self.guard(root, {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(tmp),
                                        "tool_input": {"command": cmd}})
                self.assertIn('"deny"', out, cmd)
                self.assertIn("review", out)
            self.assertEqual(self.guard(root, {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(tmp),
                                               "tool_input": {"command": f'git -C "{wt}" status'}}), "")

            code, rm = self.aidw_json(root, "worktree", "remove", "us-7", "--json")
            self.assertEqual(code, 0, rm)
            self.assertFalse(wt.exists())
            self.assertNotIn("review/pr-1", git(repo, "branch"), "the review branch had no commits of its own")

            # conflict: the review branch already changed app.txt; adopt falls back to the AiDW PR worktree
            seed_demand(root, "us-8", status="active")
            self.aidw_json(root, "worktree", "t3-launch", "--demand", "us-8", "--repo", str(repo), "--pr", "1",
                           "--json", env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            task2 = tmp / "t3wt" / "workspace" / "review-pr-1-y"
            wt2 = task2 / "repos" / "Aplicação"
            git(repo, "worktree", "add", "-q", "-b", "review/pr-1", str(wt2), "origin/main")
            (wt2 / "app.txt").write_text("local\n", encoding="utf-8")
            git(wt2, "commit", "-q", "-am", "local change")
            code, ad = self.aidw_json(root, "worktree", "adopt", "--demand", "us-8", "--path", str(wt2), "--json",
                                      env_extra={**env, "T3CODE_THREAD_ID": "th-8"})
            self.assertEqual(code, 0, ad)
            self.assertEqual(ad["worktrees"], [])
            self.assertTrue(any("fell back" in w for w in ad["warnings"]), ad["warnings"])
            self.assertEqual(git(wt2, "status", "--porcelain"), "", "the conflicted merge was undone")
            self.assertEqual(Path(ad["fallbacks"][0]["path"]), tmp / "wt" / "us-8" / "Aplicação")


    def test_t3_migrate(self) -> None:
        """`t3-migrate`: backup (changes + untracked files, branch, HEAD), detach, launch on the same branch;
        `adopt` restores, checks and only then removes the old worktree; idempotent; on failure the old worktree
        stays usable and the backup stays."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo", minimal=True)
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
                root = make_sandbox(tmp, "claude", "native", "exemplo")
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

    def test_t3_migrate_multi_repo_distinct_branches(self) -> None:
        """`t3-migrate` + `adopt` when a demand has multiple repositories on different branches."""
        self._migrate_two_repos(interrupt=False)

    def test_t3_migrate_resume_after_partial_adoption(self) -> None:
        self._migrate_two_repos(interrupt=True)

    def _migrate_two_repos(self, interrupt: bool) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo", minimal=True)
            portal = self.make_repo(tmp)
            api_origin = tmp / "api-origin"
            api_origin.mkdir()
            git(api_origin, "init", "-q", "-b", "main")
            (api_origin / "api.txt").write_text("base\n", encoding="utf-8")
            git(api_origin, "add", ".")
            git(api_origin, "commit", "-q", "-m", "initial")
            api = tmp / "repos" / "Api"
            api.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "clone", "--no-hardlinks", "-q", str(api_origin), str(api)], check=True)
            self.add_system(root, portal, api)
            mock, _ = self.t3_mock(tmp, [])
            env = self.t3_env(tmp, mock)

            code, w0 = self.aidw_json(root, "worktree", "create", "--repo", str(portal), "--demand", "m-32",
                                      "--slug", "portal", "--json")
            self.assertEqual(code, 0, w0)
            old_portal = Path(w0["path"])
            (old_portal / "app.txt").write_text("portal commit\n", encoding="utf-8")
            git(old_portal, "commit", "-q", "-am", "portal local")
            (old_portal / "app.txt").write_text("portal dirty\n", encoding="utf-8")
            (old_portal / "portal-extra.txt").write_text("untracked portal\n", encoding="utf-8")
            head_portal = git(old_portal, "rev-parse", "HEAD")

            code, w1 = self.aidw_json(root, "worktree", "create", "--repo", str(api), "--demand", "m-32",
                                      "--slug", "api", "--json")
            self.assertEqual(code, 0, w1)
            old_api = Path(w1["path"])
            (old_api / "api.txt").write_text("api commit\n", encoding="utf-8")
            git(old_api, "commit", "-q", "-am", "api local")
            (old_api / "api.txt").write_text("api dirty\n", encoding="utf-8")
            (old_api / "api-extra.txt").write_text("untracked api\n", encoding="utf-8")
            head_api = git(old_api, "rev-parse", "HEAD")

            code, mig = self.aidw_json(root, "worktree", "t3-migrate", "--demand", "m-32", "--json",
                                       env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            self.assertEqual(code, 0, mig)
            ws = mig["launch"]["workspaceStrategy"]
            self.assertEqual((ws["branch"], ws["baseRef"], ws["startFromOrigin"]),
                             ("feature/32-portal", "main", False))
            self.assertEqual(len(ws["repositories"]), 2)
            self.assertEqual(git(old_portal, "rev-parse", "--abbrev-ref", "HEAD"), "HEAD")
            self.assertEqual(git(old_api, "rev-parse", "--abbrev-ref", "HEAD"), "HEAD")

            # Idempotent second call keeps the same shared baseRef and backup
            code, mig2 = self.aidw_json(root, "worktree", "t3-migrate", "--demand", "m-32", "--json",
                                        env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            self.assertEqual((code, mig2["backup"]), (0, mig["backup"]))
            self.assertEqual(mig2["launch"]["workspaceStrategy"]["baseRef"], "main")

            # T3 creates `<launch_branch>-2` in portal (since branch already exists) and `<launch_branch>` in api
            task = tmp / "t3wt" / "workspace" / "feature-32-portal-x"
            new_portal, new_api = task / "repos" / "Aplicação", task / "repos" / "Api"
            git(portal, "worktree", "add", "-q", "-b", "feature/32-portal-2", str(new_portal), "main")
            git(api, "worktree", "add", "-q", "-b", "feature/32-portal", str(new_api), "main")

            completed = []
            if interrupt:
                # Api sorts first. A late edit must keep only the portal migration pending.
                extra = old_portal / "late.txt"
                extra.write_bytes(b"after backup")
                code, failure = self.aidw_json(root, "worktree", "adopt", "--demand", "m-32",
                                               "--path", str(new_portal), "--json", env_extra=env)
                self.assertEqual(code, 1, failure)
                self.assertEqual(extra.read_bytes(), b"after backup")
                self.assertFalse(old_api.exists())
                record = root / "contexts" / "exemplo" / "demandas" / "m-32" / "demand.json"
                pending = json.loads(record.read_text(encoding="utf-8"))["t3_migration"]
                self.assertEqual(pending["status"], "pending")
                self.assertEqual({r["old_path"]: r["status"] for r in pending["repos"]},
                                 {old_api.as_posix(): "done", old_portal.as_posix(): "pending"})
                completed.append(old_api.as_posix())
                extra.unlink()
            code, ad = self.aidw_json(root, "worktree", "adopt", "--demand", "m-32", "--path", str(new_portal),
                                      "--json", env_extra=env)
            self.assertEqual(code, 0, ad)
            self.assertEqual(sorted(completed + ad["migrated"]), sorted([old_portal.as_posix(), old_api.as_posix()]))
            self.assertEqual(git(new_portal, "rev-parse", "--abbrev-ref", "HEAD"), "feature/32-portal")
            self.assertEqual(git(new_api, "rev-parse", "--abbrev-ref", "HEAD"), "feature/32-api")
            self.assertEqual(git(portal, "branch", "--list", "feature/32-portal-2"), "")
            self.assertEqual(git(api, "branch", "--list", "feature/32-portal"), "")
            self.assertEqual(git(new_portal, "rev-parse", "HEAD"), head_portal)
            self.assertEqual(git(new_api, "rev-parse", "HEAD"), head_api)
            self.assertEqual((new_portal / "app.txt").read_text(encoding="utf-8"), "portal dirty\n")
            self.assertEqual((new_portal / "portal-extra.txt").read_text(encoding="utf-8"), "untracked portal\n")
            self.assertEqual((new_api / "api.txt").read_text(encoding="utf-8"), "api dirty\n")
            self.assertEqual((new_api / "api-extra.txt").read_text(encoding="utf-8"), "untracked api\n")
            self.assertFalse(old_portal.exists())
            self.assertFalse(old_api.exists())
            demand = json.loads((root / "contexts" / "exemplo" / "demandas" / "m-32" / "demand.json")
                                .read_text(encoding="utf-8"))
            self.assertEqual(demand["t3_migration"]["status"], "done")

    def test_context_refuses_code_in_demand_folder(self) -> None:
        """`context check` (and so `/aidw:done`) refuses a .git, a gitlink or a junction under the context's
        demand folder."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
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
            load_aidw(root).make_link(demands / "us-1" / "link", tmp / "elsewhere")
            self.assertTrue(any("junction/symlink" in e for e in errors()))
            load_aidw(root).remove_link(demands / "us-1" / "link")
            self.assertTrue((tmp / "elsewhere" / "keep.txt").is_file())
            sha = "1" * 40
            git(ctx, "update-index", "--add", "--cacheinfo", f"160000,{sha},demandas/us-2/sub")
            self.assertTrue(any("gitlink" in e for e in errors()))
