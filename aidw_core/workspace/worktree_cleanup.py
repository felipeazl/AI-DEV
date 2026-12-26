"""Select stale worktrees and prune build artifacts without following links."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import os

from aidw_core.config.defaults import BUILD_PRUNE_DIRS, CLOSED_STATUS
from aidw_core.config.base import default_config
from aidw_core.config.context_data import load_context
from aidw_core.config.store import load_config
from aidw_core.infra.filesystem import is_link, norm_path, remove_link
from aidw_core.infra.report import Report
from aidw_core.workspace.demands import demand_list
from aidw_core.workspace.git import git_proc
from aidw_core.workspace.registry import load_registry, save_registry
from aidw_core.workspace.worktree_lifecycle import review_clean, worktree_remove, worktree_state


def _entry_is_link(entry: os.DirEntry) -> bool:
    """True when `entry` is a symlink or Windows junction (never traverse or delete through it)."""
    if entry.is_symlink() or (hasattr(entry, "is_junction") and entry.is_junction()):
        return True
    try:
        st = entry.stat(follow_symlinks=False)
        return bool(getattr(st, "st_file_attributes", 0) & 0x400)
    except OSError:
        return True


def dir_size_bytes(folder: Path) -> int:
    """Real disk usage in bytes under `folder`, skipping symlinks and NTFS junctions."""
    if not folder.is_dir() or is_link(folder):
        return 0
    total = 0
    stack = [folder]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    if _entry_is_link(entry):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total


def rmtree_no_links(folder: Path) -> None:
    """Recursively deletes `folder` without ever following or deleting through symlinks or junctions."""
    if is_link(folder):
        remove_link(folder)
        return
    if not folder.is_dir():
        return
    with os.scandir(folder) as it:
        for entry in it:
            p = Path(entry.path)
            if _entry_is_link(entry):
                remove_link(p)
            elif entry.is_dir(follow_symlinks=False):
                rmtree_no_links(p)
            else:
                try:
                    p.unlink()
                except PermissionError:
                    os.chmod(p, 0o666)
                    p.unlink()
    folder.rmdir()


def format_bytes(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} B" if unit == "B" else f"{value:.2f} {unit}"
        value /= 1024
    return f"{size} B"


def demand_age_days(demand_info: dict | None, entry: dict, now: datetime) -> int | None:
    if demand_info and demand_info.get("idle_days") is not None:
        return demand_info["idle_days"]
    raw = (demand_info or {}).get("updated") or entry.get("created_at")
    if not raw:
        return None
    try:
        return max(0, (now - datetime.fromisoformat(raw)).days)
    except (TypeError, ValueError):
        return None


def prune_build_artifacts(entry: dict, dry_run: bool = False) -> dict:
    """Removes untracked, gitignored `bin/` and `obj/` folders inside a worktree without crossing junctions."""
    wt = Path(entry["path"])
    if not wt.is_dir():
        return {"pruned_dirs": [], "freed_bytes": 0}
    pruned_dirs: list[str] = []
    freed_bytes = 0
    stack = [wt]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                entries = list(it)
        except OSError:
            continue
        for sub in entries:
            if _entry_is_link(sub) or not sub.is_dir(follow_symlinks=False):
                continue
            if sub.name == ".git":
                continue
            d = Path(sub.path)
            if sub.name.lower() in BUILD_PRUNE_DIRS:
                rel_dir = d.relative_to(wt).as_posix()
                tracked = git_proc(wt, "ls-files", "-z", "--", rel_dir)
                status = git_proc(wt, "status", "--porcelain", "--untracked-files=all", "--", rel_dir)
                if (tracked.returncode == 0 and not tracked.stdout
                        and status.returncode == 0 and not status.stdout.strip()):
                    sz = dir_size_bytes(d)
                    if not dry_run:
                        rmtree_no_links(d)
                    pruned_dirs.append(rel_dir)
                    freed_bytes += sz
            else:
                stack.append(d)
    return {"pruned_dirs": sorted(pruned_dirs), "freed_bytes": freed_bytes}


def worktree_cleanup(cfg: dict | None = None, closed: bool = False, older_than: int | None = None,
                     prune_build: bool = False, dry_run: bool = False) -> dict:
    """Drops orphan registry entries (folder gone) and, optionally, removes clean worktrees of closed demands
    (`closed=True`) or prunes untracked/gitignored build folders (`prune_build=True`)."""
    if older_than is not None and older_than < 0:
        return {"ok": False, "error": "--older-than must be >= 0"}
    if older_than is not None and not closed and not prune_build:
        return {"ok": False, "error": "--older-than requires --closed or --prune-build"}

    reg = load_registry()
    gone = [e for e in reg["worktrees"] if not Path(e["path"]).is_dir()]
    if not dry_run and gone:
        for repo in {e["repo"] for e in gone}:
            git_proc(repo, "worktree", "prune")
        reg["worktrees"] = [e for e in reg["worktrees"] if Path(e["path"]).is_dir()]
        save_registry(reg)

    removed_closed: list[dict] = []
    skipped_closed: list[dict] = []
    pruned_build: list[dict] = []

    if closed or prune_build:
        cfg = cfg or load_config() or default_config()
        ctx = load_context(cfg, Report(quiet=True))
        ctx_name = ctx["name"] if ctx else None
        demands_by_id = {d["id"]: d for d in demand_list(cfg)}
        min_days = 0 if older_than is None else older_than
        now = datetime.now()

        if closed:
            for e in list(reg["worktrees"]):
                if e.get("status", "active") != "active" or not Path(e["path"]).is_dir():
                    continue
                if e.get("context") != ctx_name:
                    continue
                d = demands_by_id.get(e["demand"])
                if not d or d.get("status") not in CLOSED_STATUS:
                    continue
                age = demand_age_days(d, e, now)
                if min_days > 0 and (age is None or age < min_days):
                    reason = (f"closed {age} day(s) ago (< {min_days})"
                              if age is not None else f"unknown close age (< {min_days} days)")
                    skipped_closed.append({"demand": e["demand"], "path": e["path"], "status": d.get("status"),
                                           "age_days": age, "reason": reason})
                    continue
                st = worktree_state(e)
                review = bool(e.get("review"))
                reason = ""
                if st.get("error"):
                    reason = st["error"]
                elif st.get("dirty") and not (review and review_clean(e)):
                    reason = "has uncommitted changes" + (" beyond the PR" if review else "")
                elif st.get("ahead") and not st.get("published"):
                    reason = f"branch {e['branch']} has {st['ahead']} unpublished commit(s)"
                if reason:
                    skipped_closed.append({"demand": e["demand"], "path": e["path"], "status": d.get("status"),
                                           "age_days": age, "reason": reason})
                    continue
                size = dir_size_bytes(Path(e["path"]))
                if dry_run:
                    removed_closed.append({"demand": e["demand"], "path": e["path"], "branch": e["branch"],
                                           "status": d.get("status"), "age_days": age, "bytes": size,
                                           "note": "would remove"})
                else:
                    res = worktree_remove(e["path"], cfg=cfg)
                    if res["ok"]:
                        removed_closed.append({"demand": e["demand"], "path": e["path"], "branch": e["branch"],
                                               "status": d.get("status"), "age_days": age, "bytes": size,
                                               "note": res["note"]})
                    else:
                        skipped_closed.append({"demand": e["demand"], "path": e["path"], "status": d.get("status"),
                                               "age_days": age, "reason": res["error"]})

        if prune_build:
            reg_now = reg if dry_run else load_registry()
            removed_paths = {norm_path(x["path"]) for x in removed_closed}
            for e in reg_now["worktrees"]:
                if e.get("status", "active") != "active" or not Path(e["path"]).is_dir():
                    continue
                if e.get("context") != ctx_name or norm_path(e["path"]) in removed_paths:
                    continue
                d = demands_by_id.get(e["demand"])
                age = demand_age_days(d, e, now)
                if min_days > 0 and (age is None or age < min_days):
                    continue
                pr = prune_build_artifacts(e, dry_run=dry_run)
                if pr["pruned_dirs"]:
                    pruned_build.append({"demand": e["demand"], "path": e["path"],
                                         "dirs": pr["pruned_dirs"], "bytes": pr["freed_bytes"]})

    freed_bytes = sum(x["bytes"] for x in removed_closed) + sum(x["bytes"] for x in pruned_build)
    return {"ok": True, "dry_run": dry_run, "removed_from_registry": [e["path"] for e in gone],
            "removed_closed": removed_closed, "skipped_closed": skipped_closed,
            "pruned_build": pruned_build, "freed_bytes": freed_bytes}
