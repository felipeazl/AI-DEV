"""Coordinate backups, branch handoff and recovery for T3 migrations."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re

from aidw_core.config.defaults import DEMAND_RE
from aidw_core.config.paths import MIGRATIONS_DIR
from aidw_core.config.context_data import load_context
from aidw_core.infra.filesystem import write_json_atomic
from aidw_core.infra.report import Report
from aidw_core.workspace.demands import demand_path, load_demand
from aidw_core.workspace.git import common_git_ref, default_base, git_out, git_proc
from aidw_core.workspace.registry import load_registry
from aidw_core.workspace.worktree_backup import migration_backup
from aidw_core.workspace.worktree_launch import t3_launch_payload
from aidw_core.workspace.worktree_layout import wt_folder


def worktree_t3_migrate(cfg: dict, demand: str, mode: str = "go", project_id: str = "") -> dict:
    """T3 Code: moves an in-progress demand (AiDW worktrees) to its own T3 thread without losing anything. Backs up
    each old worktree (uncommitted changes + untracked files, branch and HEAD) in state/migrations/, verifies it,
    detaches the old worktree so its branch is free, and returns the `t3_thread_launch` payload on that branch (when
    repositories have distinct branches, T3 launches from a shared base ref and `adopt` checks out each repository's own
    branch before restoring changes). `worktree adopt` removes old worktrees only after restoring. Idempotent."""
    ctx = load_context(cfg, Report(quiet=True))
    demand = demand.strip().lower()
    if not DEMAND_RE.match(demand):
        return {"ok": False, "error": f"invalid demand id {demand!r} (use lowercase letters, numbers and -)"}
    mode = (mode or "go").strip().lower()
    if mode not in ("go", "fix"):
        return {"ok": False, "error": f"--mode {mode!r}: t3-migrate resumes go or fix"}
    data, warning, kind = load_demand(ctx, demand)
    if kind == "context":
        return {"ok": False, "error": warning}
    if not data:
        return {"ok": False, "error": f"demand {demand!r} has no demand.json"}
    mig = data.get("t3_migration") or {}
    warnings: list[str] = []
    if mig.get("status") == "pending":
        repos = mig["repos"]
    else:
        olds = [e for e in load_registry()["worktrees"] if e["demand"] == demand and e.get("status") == "active"
                and e.get("layout") != "t3" and not e.get("pr") and Path(e["path"]).is_dir()]
        if not olds:
            return {"ok": False, "error": f"demand {demand} has no AiDW worktree to migrate (only `layout: t3` or PR "
                                          "worktrees, or none)"}
        branches = [git_out(e["path"], "rev-parse", "--abbrev-ref", "HEAD") for e in olds]
        if any(not b or b == "HEAD" for b in branches):
            return {"ok": False, "error": f"one or more worktrees of {demand} are detached (not on a branch); check "
                                          "git status before migrating"}
        folder = MIGRATIONS_DIR / demand / datetime.now().strftime("%Y%m%d-%H%M%S")
        repos = []
        for e in olds:
            manifest, error = migration_backup(e, folder / wt_folder(e))
            if manifest is None:
                return {"ok": False, "error": error, "backup": folder.as_posix(), "migrated_so_far": []}
            repos.append(manifest)
        launch_branch = repos[0]["branch"]
        multi_branch = len({m["branch"] for m in repos}) > 1
        mains_list = [Path(m["repo"]) for m in repos]
        if multi_branch:
            base_ref = common_git_ref(
                mains_list,
                [repos[0].get("base") or "", *[m.get("base") or "" for m in repos], default_base(mains_list[0])])
            for m in repos:
                m["had_launch_branch"] = (
                    git_proc(m["repo"], "show-ref", "--verify", "--quiet", f"refs/heads/{launch_branch}").returncode == 0
                )
                m["base_ref_sha"] = git_out(m["repo"], "rev-parse", f"{base_ref}^{{commit}}") or ""
        else:
            base_ref = launch_branch
        for m in repos:  # only after every backup is verified: free the branch
            proc = git_proc(m["old_path"], "checkout", "-q", "--detach")
            if proc.returncode != 0:
                for done in repos:
                    git_proc(done["old_path"], "checkout", "-q", done["branch"])
                return {"ok": False, "error": f"git checkout --detach failed in {m['old_path']}: "
                                              f"{(proc.stderr or proc.stdout).strip()[-200:]}; every old worktree is "
                                              "back on its branch", "backup": folder.as_posix()}
        mig = {"status": "pending", "mode": mode, "branch": launch_branch, "base_ref": base_ref,
               "multi_branch": multi_branch, "backup": folder.as_posix(),
               "repos": repos, "at": datetime.now().isoformat(timespec="seconds")}
        data["t3_migration"] = mig
        data["t3_launch"] = {"mode": mode, "branch": mig["branch"], "base": repos[0].get("base") or "",
                             "repos": [{"repo": m["repo"], "base": m.get("base") or "", "repoint": False}
                                       for m in repos], "at": mig["at"]}
        data["updated"] = mig["at"]
        write_json_atomic(demand_path(ctx, demand), data)
    mains = [Path(m["repo"]) for m in repos]
    base_ref = mig.get("base_ref") or mig["branch"]
    # T3 with an existing branch creates `<branch>-2` on the same commit (verified live); adopt takes the branch back
    out = t3_launch_payload(cfg, ctx, data, mode, mig["branch"], base_ref, False, mains, "", project_id)
    if not out["ok"]:
        return out
    return {**out, "demand": demand, "branch": mig["branch"], "backup": mig["backup"],
            "repos": [{k: m[k] for k in ("repo", "old_path", "branch", "head", "files")} for m in repos],
            "warnings": warnings}


def t3_take_back_branch(wt: Path, branch: str, m: dict, mig: dict | None = None) -> str:
    """T3 never reuses an existing branch: for `feature/x` it creates `feature/x-2` on the same commit (verified
    live), or `launch_branch` when another repository did not have it yet in a multi-branch migration. When the fresh
    T3 worktree is clean on that expected temporary branch with no commits of its own, it switches back to `m['branch']`
    (free, because t3-migrate detached the old worktree) and deletes the temporary copy. Returns `m['branch']` or ""."""
    if git_out(wt, "status", "--porcelain") != "":
        return ""
    multi = bool((mig or {}).get("multi_branch"))
    launch_branch = (mig or {}).get("branch") or m["branch"]
    if multi:
        is_copy = bool(re.fullmatch(re.escape(launch_branch) + r"-\d+", branch or ""))
        is_temp_launch = (branch == launch_branch and not m.get("had_launch_branch"))
        if not (is_copy or is_temp_launch):
            return ""
    elif not re.fullmatch(re.escape(m["branch"]) + r"-\d+", branch or ""):
        return ""
    wt_head = git_out(wt, "rev-parse", "HEAD")
    if not wt_head:
        return ""
    if multi:
        base_sha = m.get("base_ref_sha") or ""
        refs = (git_out(wt, "for-each-ref", "--contains", wt_head, "--format=%(refname)", "refs/heads",
                        "refs/remotes") or "").split()
        known = (wt_head == m["head"] or (base_sha and wt_head == base_sha)
                 or any(r != f"refs/heads/{branch}" for r in refs))
        if not known:
            return ""
    elif wt_head != m["head"]:
        return ""
    if git_out(wt, "rev-parse", f"refs/heads/{m['branch']}^{{commit}}") != m["head"]:
        return ""
    if git_proc(wt, "checkout", "-q", m["branch"]).returncode != 0:
        return ""
    if branch != m["branch"]:
        git_proc(wt, "branch", "-D", branch)  # fresh T3 branch with zero unique commits: nothing is lost
    return m["branch"]


def migration_failed(cfg: dict, ctx: dict | None, demand: str, m: dict, wt: Path, error: str,
                     adopted: list) -> dict:
    """A migration step failed: nothing is removed. The old worktree stays usable — back on its branch when the new
    one never got it — and the backup stays where it is."""
    restored = ""
    if git_out(wt, "rev-parse", "--abbrev-ref", "HEAD") != m["branch"]:
        proc = git_proc(m["old_path"], "checkout", "-q", m["branch"])
        restored = (f"; the old worktree is back on {m['branch']}" if proc.returncode == 0 else
                    f"; re-checkout of {m['branch']} in the old worktree failed: "
                    f"{(proc.stderr or proc.stdout).strip()[-200:]}")
    return {"ok": False, "error": f"migration of {m['old_path']} stopped: {error}{restored}. Nothing was removed; "
                                  f"the backup is in {m['backup']}", "old_path": m["old_path"],
            "backup": m["backup"], "worktrees": adopted}
