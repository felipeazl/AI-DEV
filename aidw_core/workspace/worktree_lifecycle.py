"""Create, inspect, refresh and safely remove worktrees."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import os
import re
import subprocess

from aidw_core.config.defaults import DEMAND_RE, T3_REVIEW_PREFIX
from aidw_core.config.base import slugify
from aidw_core.config.context_data import in_cloud, load_context, worktree_root
from aidw_core.infra.filesystem import is_link, make_link, norm_path, path_inside, remove_link
from aidw_core.infra.report import Report
from aidw_core.workspace.demands import load_demand, update_demand_file
from aidw_core.workspace.git import (
    default_base, fetch_pr, fresh_base, git_out, git_proc, pr_ref, repo_info, write_pr_diff,
)
from aidw_core.workspace.registry import load_registry, register
from aidw_core.workspace.worktree_backup import _check_migration_removal
from aidw_core.workspace.worktree_layout import (
    find_worktree, in_demand_folder, link_outside, make_dep_links, system_for, wt_folder,
)


def pr_refresh(ctx: dict | None, e: dict) -> dict:
    """Same PR again: did the author update it? Moves the worktree (detached, no local changes) to the new version
    and writes the diff of what changed since the reviewed version, only in the PR's files."""
    main, path, pr = Path(e["repo"]), Path(e["path"]), e["pr"]
    if git_out(path, "status", "--porcelain"):
        return {"ok": False, "error": f"{e['path']} has local changes; the PR worktree is read-only (discard them)"}
    new, error = fetch_pr(main, pr)
    if new is None:
        return {"ok": False, "error": error}
    if new["head"] == e["head"]:
        return {"ok": True, "created": False, "updated": False, **e}
    proc = git_proc(path, "checkout", "-q", "--detach", new["head"])
    if proc.returncode != 0:
        return {"ok": False, "error": f"could not update the worktree: {(proc.stderr or proc.stdout).strip()[-300:]}"}
    files = set()
    for v in (e, new):
        files |= set((git_out(main, "diff", "--name-only", v["base"], v["head"]) or "").splitlines())
    rnd = len(e.get("versions", [e["head"]])) + 1
    folder = wt_folder(e)
    incremental = write_pr_diff(ctx, e["demand"], main, f"diff-pr{pr}-{folder}-r{rnd}.patch",
                                [e["head"], new["head"], "--", *sorted(files)])
    full = write_pr_diff(ctx, e["demand"], main, f"diff-pr{pr}-{folder}.patch", [new["base"], new["head"]])
    previous = e["head"]
    e.update(new, versions=[*e.get("versions", [previous]), new["head"]])
    register(e["path"], e)
    update_demand_file(ctx, e["demand"], {k: e[k] for k in ("repo", "path", "branch", "base", "system", "pr", "head",
                                                            "source")})
    return {"ok": True, "created": False, "updated": True, "previous": previous, "round": rnd, "diff": full,
            "incremental_diff": incremental, **e}


def worktree_create(cfg: dict, repo: str, demand: str, slug: str = "", base: str = "", pr: str = "") -> dict:
    """Creates (or returns, if it exists) the demand's worktree. {ok, path, branch, base, ...} or {ok: False, error}.
    With `pr`: a detached, read-only worktree on the PR already merged into the target, to review someone else's PR."""
    ctx = load_context(cfg, Report(quiet=True))
    demand = demand.strip().lower()
    if not DEMAND_RE.match(demand):
        return {"ok": False, "error": f"invalid demand id {demand!r} (use lowercase letters, numbers and -)"}
    pr = str(pr or "").strip().lstrip("#")
    if pr and not pr.isdigit():
        return {"ok": False, "error": f"invalid PR number {pr!r}"}
    info = repo_info(repo)
    if info is None:
        return {"ok": False, "error": f"{repo} is not a Git repository"}
    main = Path(info["main"])
    reg = load_registry()
    for e in reg["worktrees"]:
        if e["demand"] == demand and norm_path(e["repo"]) == norm_path(main) and Path(e["path"]).is_dir():
            if pr and e.get("pr") == pr:
                return pr_refresh(ctx, e)
            if pr or e.get("pr"):
                return {"ok": False, "error": f"demand {demand} already has a {main.name} worktree at {e['path']} "
                                              f"({'PR ' + e['pr'] if e.get('pr') else 'branch ' + e['branch']}); "
                                              "one repository per demand: use another demand for this PR"}
            return {"ok": True, "created": False, **e}
    folder = main.name
    if any(e["demand"] == demand and Path(e["repo"]).name.lower() == folder.lower()
           and norm_path(e["repo"]) != norm_path(main)
           for e in reg["worktrees"]):  # e.g. C:/Repos/Legacy/App and C:/Repos/New/App in the same demand
        folder = f"{main.name}.{main.parent.name}"
    path = worktree_root(cfg) / demand / folder  # the demand folder gathers the worktrees of all its repositories
    warnings = []
    # another demand repository's worktree_link (e.g. ../eCommerce) becomes the demand's worktree; the junction is
    # removed only right before `git worktree add` and comes back if it fails
    was_link = is_link(path) and norm_path(os.path.realpath(path)) == norm_path(os.path.realpath(main))
    if path.exists() and not was_link:
        return {"ok": False, "error": f"{path.as_posix()} already exists and is not in the AiDW registry; check and "
                                      "remove it by hand"}
    pr_info: dict = {}
    main_dirty = False
    if pr:  # no branch: `pr/<n>` is only the registry label
        branch = f"pr/{pr}"
        fetched, error = fetch_pr(main, pr)
        if fetched is None:
            return {"ok": False, "error": error}
        pr_info, base = fetched, fetched["base"]
    else:
        branch, base, error = plan_branch_base(ctx, main, demand, slug, base, warnings)
        if error:
            return {"ok": False, "error": error}
        if in_cloud():  # another thread may have started it: its branch, whatever the slug asked for now
            recorded = load_demand(ctx, demand)[0] or {}
            branch = next((r["branch"] for r in recorded.get("repos", []) if r.get("branch") and not r.get("pr")
                           and Path(str(r.get("path") or "")).name == main.name
                           and has_ref(main, f"refs/remotes/origin/{r['branch']}")), branch)
        main_dirty = bool(git_out(main, "status", "--porcelain"))
        if main_dirty:
            warnings.append("the main working copy has local changes; they do NOT go into the worktree")
    path.parent.mkdir(parents=True, exist_ok=True)
    if was_link:
        remove_link(path)
    if pr:
        proc = git_proc(main, "worktree", "add", "--detach", str(path), pr_info["head"])
    elif has_ref(main, f"refs/heads/{branch}"):
        proc = git_proc(main, "worktree", "add", str(path), branch)  # the branch already exists: reuse it
    elif has_ref(main, f"refs/remotes/origin/{branch}"):  # started on another machine
        proc = git_proc(main, "worktree", "add", "--track", "-b", branch, str(path), f"origin/{branch}")
    else:
        proc = git_proc(main, "worktree", "add", "-b", branch, str(path), base)
    if proc.returncode != 0:
        if was_link and not path.exists():
            make_link(path, main)  # the build of the demand's other repositories still finds the dependency
        return {"ok": False, "error": f"git worktree add failed: {(proc.stderr or proc.stdout).strip()[-400:]}"}
    if was_link:
        warnings.append(f"{path.as_posix()} was a junction to {main.as_posix()}; it is now the demand's worktree, "
                        "and the build of the demand's other repositories now uses this version")
    links: list[str] = []
    try:
        make_dep_links(ctx, main, path, links)
    except (OSError, subprocess.CalledProcessError) as exc:
        for name in links:
            if is_link(path / name):
                remove_link(path / name)
        undone = git_proc(main, "worktree", "remove", "--force", str(path)).returncode == 0
        return {"ok": False, "error": f"failed to create the dependency junction ({exc}); " + (
            "the just-created worktree was undone" + ("" if pr else f" (branch {branch} remains, with no new commits)")
            if undone else
            f"and the worktree {path.as_posix()} could not be undone: remove it by hand (git worktree remove)")}
    system = system_for(ctx, main.as_posix())
    outside = link_outside(cfg, ctx, system, main, path, warnings)
    entry = {"demand": demand, "repo": main.as_posix(), "path": path.as_posix(), "branch": branch, "base": base,
             "links": links, "outside_links": outside, "status": "active", "context": ctx["name"] if ctx else None,
             "system": system, "layout": "demanda", "created_at": datetime.now().isoformat(timespec="seconds")}
    extra = {}
    if pr:
        entry.update(pr=pr, head=pr_info["head"], source=pr_info["source"], versions=[pr_info["head"]])
        extra["diff"] = write_pr_diff(ctx, demand, main, f"diff-pr{pr}-{path.name}.patch", [base, pr_info["head"]])
    register(entry["path"], entry)
    keys = ("repo", "path", "branch", "base", "system") + (("pr", "head", "source") if pr else ())
    demand_file = update_demand_file(ctx, demand, {k: entry[k] for k in keys})
    return {"ok": True, "created": True, "main_dirty": main_dirty, "warnings": warnings,
            "demand_file": demand_file.as_posix(), **extra, **entry}


def has_ref(repo: Path, ref: str) -> bool:
    return git_proc(repo, "rev-parse", "--verify", "-q", ref).returncode == 0


def plan_branch_base(ctx: dict | None, main: Path, demand: str, slug: str, base: str,
                     warnings: list) -> tuple[str, str, str]:
    """(branch, base, error) of a demand's worktree: `<branch_prefix><number>[-<slug>]` from the fetched base (default:
    origin's default branch; a stale local base becomes `origin/<base>`). Used by `create` and by `t3-launch`."""
    wt_cfg = ctx.get("worktree", {}) if ctx else {}
    number = re.sub(r"^[a-z]+-", "", demand)
    branch = f"{wt_cfg.get('branch_prefix', 'aidw/')}{number}" + (f"-{slugify(slug)[:40].strip('-')}" if slug else "")
    if git_proc(main, "check-ref-format", "--branch", branch).returncode != 0:
        return branch, base, f"invalid branch name: {branch}"
    if git_out(main, "remote"):
        if git_proc(main, "fetch", "-q", "origin").returncode != 0:
            warnings.append("git fetch origin failed; the base may be outdated")
    base = base or default_base(main)
    if git_proc(main, "rev-parse", "--verify", "-q", f"{base}^{{commit}}").returncode != 0:
        return branch, base, f"base {base!r} does not exist in {main.as_posix()}"
    base, note = fresh_base(main, base)
    if note:
        warnings.append(note)
    return branch, base, ""


def worktree_state(e: dict) -> dict:
    """Current state: exists, uncommitted changes, commits ahead of/behind the base, published."""
    path = Path(e["path"])
    if not path.is_dir():
        return {"exists": False}
    status = git_proc(path, "status", "--porcelain")
    counts = git_proc(path, "rev-list", "--left-right", "--count", f"{e['base']}...HEAD")
    parts = counts.stdout.split()
    if status.returncode != 0 or counts.returncode != 0 or len(parts) != 2:
        failed = status if status.returncode != 0 else counts
        return {"exists": True, "error": f"could not check the worktree (git: "
                                         f"{(failed.stderr or failed.stdout).strip()[-200:] or 'unexpected output'})"}
    # what is checked out, not the branch: a commit on a detached HEAD belongs to no branch and would be lost
    if e.get("pr"):  # the PR's version is on the server; a review branch is kept when it has commits of its own
        published = (git_out(path, "rev-parse", "HEAD") in (e.get("head"), *e.get("versions", [])) or
                     bool(e.get("review")) and git_out(path, "rev-parse", "--abbrev-ref", "HEAD") == e["branch"])
    else:
        published = bool(git_out(path, "branch", "-r", "--contains", "HEAD"))
    return {"exists": True, "dirty": bool(status.stdout.strip()), "ahead": int(parts[1]), "behind": int(parts[0]),
            "published": published}


def review_clean(e: dict) -> bool:
    """A T3 review worktree (`review/pr-<n>`) holds the PR as pending changes: it counts as clean while its files are
    exactly the PR's version (nothing changed beyond the PR, nothing untracked)."""
    path = e["path"]
    if git_proc(path, "diff", "--quiet", e["head"]).returncode != 0:
        return False
    return not (git_out(path, "ls-files", "--others", "--exclude-standard") or "").strip()


def prune_empty_dirs(folder: Path) -> None:
    """Removes the empty folders under (and including) `folder`, bottom-up; never enters or deletes a link."""
    if not folder.is_dir() or is_link(folder):
        return
    for child in list(folder.iterdir()):
        if child.is_dir() and not is_link(child):
            prune_empty_dirs(child)
    try:
        if not any(folder.iterdir()):
            folder.rmdir()
    except OSError:
        pass


def worktree_remove(target: str, repo: str | None = None, cfg: dict | None = None, migrated: bool = False,
                    migration: tuple | None = None) -> dict:
    """Removes only a clean, integrated worktree (no local changes; commits published or none ahead). `migrated`
    (internal, `worktree adopt`): its changes and commits already live, verified, in the demand's T3 worktree."""
    reg = load_registry()
    hits = find_worktree(reg, target, repo)
    if len(hits) != 1:
        return {"ok": False, "error": ("no AiDW worktree with that path or demand" if not hits else
                                       "more than one worktree for that demand; pass --repo")}
    e = hits[0]
    review = bool(e.get("review"))
    st = worktree_state(e)
    if migrated:
        if not migration or not st.get("exists") or norm_path(e["path"]) != norm_path(migration[0]["old_path"]):
            return {"ok": False, "error": "Cannot verify the original worktree"}
        error = _check_migration_removal(*migration)
        if error:
            return {"ok": False, "error": error}
    if st.get("exists"):
        if st.get("error"):
            return {"ok": False, "error": f"{st['error']}; nothing was removed (check by hand with git status/log)"}
        if st["dirty"] and not migrated and not (review and review_clean(e)):
            return {"ok": False, "error": f"{e['path']} has uncommitted changes" + (
                " beyond the PR" if review else "") + "; commit or discard them first"}
        if st["ahead"] and not st["published"] and not migrated:
            return {"ok": False, "error": f"{e['path']} has {st['ahead']} unpublished commit(s); "
                                          "push (or discard) them before removing"}
        for name in e.get("links", []):  # junctions first: never delete recursively through one
            link = Path(e["path"]) / name
            if is_link(link):
                remove_link(link)
        args = ["worktree", "remove", *(["--force"] if (review or migrated) and st["dirty"] else []), e["path"]]
        proc = git_proc(e["repo"], *args)
        if proc.returncode != 0:
            return {"ok": False, "error": f"git worktree remove failed: {(proc.stderr or proc.stdout).strip()[-400:]}"}
    else:
        git_proc(e["repo"], "worktree", "prune")
    if e.get("pr"):
        git_proc(e["repo"], "update-ref", "-d", pr_ref(e["pr"]))
    note = ("PR worktree, no local branch" if e.get("pr") and not review else
            f"branch {e['branch']} was kept (deleting a branch is a locked action)")
    if review and e["branch"].startswith(T3_REVIEW_PREFIX):
        ahead = git_out(e["repo"], "rev-list", "--count", f"{e['base']}..{e['branch']}")
        if ahead == "0" and git_proc(e["repo"], "branch", "-D", e["branch"]).returncode == 0:
            note = f"review branch {e['branch']} deleted (no commits of its own)"
        else:
            note = f"review branch {e['branch']} was kept (it has commits of its own, or git refused)"
    reg = register(e["path"], None)
    folder = Path(e["path"]).parent
    if in_demand_folder(e) and folder.is_dir() and not any(path_inside(x["path"], folder) for x in reg["worktrees"]):
        children = list(folder.iterdir())
        if all(is_link(c) for c in children):  # only the worktree_link junctions are left: the demand folder goes
            for child in children:
                remove_link(child)  # removes the junction, never deletes through it
            folder.rmdir()
    task = Path(e["task_root"]) if e.get("layout") == "t3" and e.get("task_root") else None
    if task and task.is_dir() and not any(x.get("task_root") and norm_path(x["task_root"]) == norm_path(task)
                                          for x in reg["worktrees"]):
        for rel_link in e.get("outside_links", []):  # the task folder's worktree_link junctions, never through them
            link = Path(os.path.normpath(Path(e["path"]) / rel_link))
            if is_link(link) and path_inside(link, task):
                remove_link(link)
        prune_empty_dirs(task)  # T3's mirror folders and anchor, only the empty ones
    return {"ok": True, "path": e["path"], "branch": e["branch"], "note": note}
