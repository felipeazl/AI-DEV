"""Adopt T3 worktrees and register verified migrations and PR reviews."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import os
import subprocess

from aidw_core.config.defaults import DEMAND_RE
from aidw_core.config.context_data import load_context
from aidw_core.infra.filesystem import norm_path, write_json_atomic
from aidw_core.infra.report import Report
from aidw_core.workspace.demands import demand_path, load_demand, update_demand_file
from aidw_core.workspace.git import default_base, fetch_pr, git_out, git_proc, pr_ref, repo_info
from aidw_core.workspace.registry import load_registry, save_registry
from aidw_core.workspace.t3 import t3_repo_worktrees, t3_task_root, t3_thread_link
from aidw_core.workspace.worktree_backup import _check_migration_removal, migration_restore
from aidw_core.workspace.worktree_layout import link_outside, make_dep_links, system_for
from aidw_core.workspace.worktree_lifecycle import worktree_create, worktree_remove
from aidw_core.workspace.worktree_migration import migration_failed, t3_take_back_branch


def pr_squash(path: Path, main: Path, pr: str) -> tuple[dict | None, str]:
    """Brings the PR into the fresh review worktree as pending changes (`merge --squash --no-commit`), so the panel
    shows exactly its diff. On conflict, the worktree goes back to its base (nothing of the PR stays)."""
    fetched, error = fetch_pr(main, pr)
    if fetched is None:
        return None, error
    proc = git_proc(path, "merge", "--squash", "--no-commit", pr_ref(pr))
    if proc.returncode != 0:
        git_proc(path, "merge", "--abort")
        git_proc(path, "reset", "-q", "--hard", "HEAD")
        return None, f"the PR does not apply cleanly on the review branch ({(proc.stderr or proc.stdout).strip()[-200:]})"
    return fetched, ""


def worktree_adopt(cfg: dict, demand: str, pr: str = "", path: str = "") -> dict:
    """In the demand's T3 thread: registers the worktrees T3 created in its task folder (layout `t3`), with the
    dependency junctions and demand.json as `worktree create` does; re-points a fresh repository to its own base;
    with `pr`, brings the PR in as pending changes. Records the T3 thread. Idempotent."""
    ctx = load_context(cfg, Report(quiet=True))
    demand = demand.strip().lower()
    if not DEMAND_RE.match(demand):
        return {"ok": False, "error": f"invalid demand id {demand!r} (use lowercase letters, numbers and -)"}
    pr = str(pr or "").strip().lstrip("#")
    if pr and not pr.isdigit():
        return {"ok": False, "error": f"invalid PR number {pr!r}"}
    start = Path(path or os.getcwd()).resolve()
    task = t3_task_root(start)
    if task is None:
        return {"ok": False, "error": f"{start.as_posix()} is not inside a T3 task folder (`<worktree location>/"
                                      "workspace/<task>`); run adopt in the demand's T3 thread, or pass --path"}
    data, warning, kind = load_demand(ctx, demand)
    if kind == "context":
        return {"ok": False, "error": warning}
    data = data or {"id": demand, "context": ctx["name"] if ctx else None, "status": "active", "repos": []}
    launch = data.get("t3_launch") or {}
    pr = pr or str(launch.get("pr") or "")
    mig = data.get("t3_migration") if (data.get("t3_migration") or {}).get("status") == "pending" else None
    warnings: list[str] = []
    adopted: list[dict] = []
    fallbacks: list[dict] = []
    migrated: list[str] = []
    for wt in t3_repo_worktrees(task):
        info = repo_info(wt)
        if not info or not info["is_worktree"]:
            continue
        main = Path(info["main"])
        reg = load_registry()
        old = next((e for e in reg["worktrees"] if norm_path(e["path"]) == norm_path(wt)), None)
        if old and old["demand"] != demand:
            warnings.append(f"{wt.as_posix()} is registered to demand {old['demand']}; skipped")
            continue
        planned = next((r for r in launch.get("repos", []) if norm_path(r["repo"]) == norm_path(main)), {})
        base = planned.get("base") or launch.get("base") or default_base(main)
        branch = info["branch"]
        entry_pr: dict = {}
        m = next((x for x in (mig or {}).get("repos", []) if norm_path(x["repo"]) == norm_path(main)
                  and x.get("status") == "pending"), None)
        if m and (branch != m["branch"] or git_out(wt, "rev-parse", "HEAD") != m["head"]):
            branch = t3_take_back_branch(wt, branch, m, mig) or branch
        if m:
            error = migration_restore(wt, m)
            if error:
                return migration_failed(cfg, ctx, demand, m, wt, error, adopted)
            base = m.get("base") or base
        status = git_out(wt, "status", "--porcelain")
        if status is None and m:
            return migration_failed(cfg, ctx, demand, m, wt, "git status failed", adopted)
        clean = status == ""
        if pr:
            if old and old.get("pr") == pr:
                entry_pr = {k: old[k] for k in ("pr", "head", "source") if k in old}
            elif not clean:
                return {"ok": False, "error": f"{wt.as_posix()} has local changes; the PR goes only into a fresh "
                                              "review worktree"}
            else:
                fetched, error = pr_squash(wt, main, pr)
                if fetched is None:
                    fb = worktree_create(cfg, main.as_posix(), demand, pr=pr)
                    warnings.append(f"{main.name}: {error}; fell back to the AiDW PR worktree "
                                    f"{fb.get('path', '')} (detached, not in the T3 panel)" if fb.get("ok") else
                                    f"{main.name}: {error}; the AiDW PR worktree also failed: {fb.get('error')}")
                    fallbacks.append(fb)
                    continue
                entry_pr = {"pr": pr, "head": fetched["head"], "source": fetched["source"]}
                base = base if git_proc(main, "rev-parse", "--verify", "-q", base).returncode == 0 else fetched["base"]
        elif planned.get("repoint") and clean and \
                git_proc(wt, "merge-base", "--is-ancestor", base, "HEAD").returncode != 0:
            # fresh: HEAD has no commit of its own (another branch or a remote ref already contains it)
            refs = (git_out(wt, "for-each-ref", "--contains", "HEAD", "--format=%(refname)", "refs/heads",
                            "refs/remotes") or "").split()
            if not [r for r in refs if r != f"refs/heads/{branch}"]:
                warnings.append(f"{main.name}: has commits of its own; not re-pointed to {base}")
            else:
                proc = git_proc(wt, "checkout", "-q", "-B", branch, base)
                if proc.returncode != 0:
                    warnings.append(f"{main.name}: re-point to {base} failed: {(proc.stderr or proc.stdout).strip()[-200:]}")
        if m:
            error = _check_migration_removal(m, wt, m["links"])
            if error:
                return migration_failed(cfg, ctx, demand, m, wt, error, adopted)
        links = list(old.get("links", [])) if old else []
        try:
            make_dep_links(ctx, main, wt, links)
        except (OSError, subprocess.CalledProcessError) as exc:
            warnings.append(f"{main.name}: failed to create a dependency junction ({exc})")
        system = system_for(ctx, main.as_posix())
        outside = link_outside(cfg, ctx, system, main, wt, warnings)
        entry = {"demand": demand, "repo": main.as_posix(), "path": wt.as_posix(), "branch": branch, "base": base,
                 "links": links, "outside_links": outside, "status": "active",
                 "context": ctx["name"] if ctx else None, "system": system, "layout": "t3",
                 "task_root": task.as_posix(),
                 "created_at": (old or {}).get("created_at") or datetime.now().isoformat(timespec="seconds"),
                 **entry_pr, **({"review": True} if entry_pr else {})}
        reg["worktrees"] = [x for x in reg["worktrees"] if x is not old] + [entry]
        save_registry(reg)
        keys = ("repo", "path", "branch", "base", "system") + (("pr", "head", "source") if entry_pr else ())
        update_demand_file(ctx, demand, {k: entry[k] for k in keys})
        adopted.append(entry)
        if m:  # the changes are safe in the T3 worktree: only now the old worktree goes (junctions first)
            old_e = next((x for x in load_registry()["worktrees"] if norm_path(x["path"]) == norm_path(m["old_path"])),
                         None)
            if not old_e:
                return migration_failed(cfg, ctx, demand, m, wt, "Original worktree is not registered", adopted)
            res = worktree_remove(m["old_path"], cfg=cfg, migrated=True, migration=(m, wt, links))
            if not res["ok"]:
                return migration_failed(cfg, ctx, demand, m, wt, res["error"], adopted)
            m["status"] = "done"
            migrated.append(m["old_path"])
            dm, _, _ = load_demand(ctx, demand)
            dm["t3_migration"] = mig
            write_json_atomic(demand_path(ctx, demand), dm)
    if not adopted and not fallbacks:
        return {"ok": False, "error": f"no repository worktree in the T3 task folder {task.as_posix()}"}
    data, _, _ = load_demand(ctx, demand)
    data = data or {"id": demand, "context": ctx["name"] if ctx else None, "status": "active", "repos": []}
    if mig:
        left = [x["old_path"] for x in mig["repos"] if x.get("status") == "pending"]
        if left:
            warnings.append(f"migration still pending for {', '.join(left)}: add that repository in the T3 panel "
                            "(\"Other repositories…\") and run adopt again")
        else:
            mig["status"] = "done"
        data["t3_migration"] = mig
        write_json_atomic(demand_path(ctx, demand), data)
    thread = os.environ.get("T3CODE_THREAD_ID") or ""
    if thread:
        data["t3_thread"] = {"id": thread, "link": t3_thread_link(thread), "task_root": task.as_posix()}
        write_json_atomic(demand_path(ctx, demand), data)
    return {"ok": True, "task_root": task.as_posix(), "worktrees": adopted, "fallbacks": fallbacks,
            "migrated": migrated, "t3_thread": data.get("t3_thread"), "warnings": warnings}
