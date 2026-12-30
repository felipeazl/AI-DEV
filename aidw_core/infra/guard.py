"""Worktree snapshots for read-only execution."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

from aidw_core.infra.filesystem import write_json_atomic
from aidw_core.workspace.git import git_proc
from aidw_core.config.defaults import GUARD_SNAPSHOT_FILE


def worktree_fingerprint(worktree: Path) -> dict:
    """Deterministic fingerprint of a worktree's working tree and index (`git status`, `git diff`, `git diff --cached`)."""
    wt = worktree.resolve()
    status_p = git_proc(wt, "status", "--porcelain=v1", "-uall")
    if status_p.returncode != 0:
        return {"ok": False, "error": f"not a git worktree: {wt.as_posix()} ({status_p.stderr.strip()})"}
    diff_p = git_proc(wt, "diff", "--no-color")
    staged_p = git_proc(wt, "diff", "--cached", "--no-color")
    stat_p = git_proc(wt, "diff", "--stat")
    status_lines = [ln for ln in status_p.stdout.splitlines() if ln.strip()]
    h = hashlib.sha256()
    h.update(git_proc(wt, "rev-parse", "HEAD").stdout.encode())  # a commit leaves status and diff clean
    h.update(status_p.stdout.encode("utf-8", errors="replace"))
    h.update(b"\x00DIFF\x00")
    h.update(diff_p.stdout.encode("utf-8", errors="replace"))
    h.update(b"\x00STAGED\x00")
    h.update(staged_p.stdout.encode("utf-8", errors="replace"))
    # Include untracked file contents so a read-only agent adding or editing an untracked file is also caught.
    for ln in status_lines:
        if ln.startswith("?? "):
            rel_f = ln[3:].strip().strip('"')
            fp = wt / rel_f
            h.update(b"\x00UNTRACKED\x00" + rel_f.encode("utf-8", errors="replace") + b"\x00")
            if fp.is_file():
                h.update(fp.read_bytes())
    return {"ok": True, "worktree": wt.as_posix(), "hash": h.hexdigest(), "status": status_lines,
            "diff_stat": stat_p.stdout.strip()}


def snapshot_file(demand_dir: Path, label: str, worktree: Path) -> Path:
    """One file per label and worktree: two snapshots starting together cannot overwrite each other."""
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", label).strip("._")[:60] or "default"
    digest = hashlib.sha256(str(worktree.resolve()).lower().encode("utf-8", errors="replace")).hexdigest()[:12]
    stem = GUARD_SNAPSHOT_FILE[:-5] if GUARD_SNAPSHOT_FILE.endswith(".json") else GUARD_SNAPSHOT_FILE
    return demand_dir / f"{stem}-{safe}-{digest}.json"


def guard_snapshot(worktree: Path, demand_dir: Path, label: str = "default") -> dict:
    """Records the pre-delegation fingerprint of a worktree before a read-only cross-provider agent runs."""
    fp = worktree_fingerprint(worktree)
    if not fp.get("ok"):
        return fp
    demand_dir.mkdir(parents=True, exist_ok=True)
    entry = {"at": datetime.now().isoformat(timespec="seconds"), "label": label,
             "worktree": fp["worktree"], "hash": fp["hash"], "status": fp["status"]}
    snap_file = snapshot_file(demand_dir, label, worktree)
    write_json_atomic(snap_file, entry)
    return {"ok": True, "action": "snapshot", "file": snap_file.as_posix(), **entry}


def guard_check(worktree: Path, demand_dir: Path, label: str = "default") -> dict:
    """Compares the current worktree state against the saved snapshot. If anything changed, returns `state: agent_wrote`."""
    fp = worktree_fingerprint(worktree)
    if not fp.get("ok"):
        return fp
    snap_file = snapshot_file(demand_dir, label, worktree)
    try:
        before = json.loads(snap_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"ok": False, "error": f"no guard snapshot found for label {label!r} in {snap_file.as_posix()} "
                                      "(run `guard snapshot` first)"}
    if not isinstance(before, dict) or before.get("worktree") != fp["worktree"]:
        return {"ok": False, "error": f"no guard snapshot for label {label!r} in {snap_file.as_posix()}"}
    changed = before.get("hash") != fp["hash"]
    if not changed:
        return {"ok": True, "changed": False, "state": None, "worktree": fp["worktree"], "hash": fp["hash"]}
    added_status = [ln for ln in fp["status"] if ln not in set(before.get("status") or [])]
    return {"ok": False, "changed": True, "state": "agent_wrote", "worktree": fp["worktree"],
            "before_hash": before.get("hash"), "after_hash": fp["hash"],
            "status": fp["status"], "new_status": added_status, "diff_stat": fp["diff_stat"]}


