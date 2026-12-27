"""Read-only workspace plan for resuming an open demand on a session host."""

from __future__ import annotations

from pathlib import Path

from aidw_core.config.defaults import CLOSED_STATUS
from aidw_core.workspace.registry import load_registry
from aidw_core.workspace.t3 import t3_here


def demand_workspace_plan(cfg: dict, demand: str, data: dict | None, demand_folder: str = "") -> dict | None:
    """Return the concrete, side-effect-free resume plan for the current host.

    A demand's stored T3 link is navigation metadata, not a filesystem location.
    Native clients therefore always receive registered filesystem paths (including
    paths originally created by T3).  T3 deliberately receives an action rather
    than a native worktree-create instruction: it can adopt, continue its thread,
    or ask before the existing migration flow moves native worktrees.
    """
    if not data or data.get("status") in CLOSED_STATUS:
        return None
    # Local import keeps this small helper independent from host detection at import time.
    from aidw_core.routing.complexity import detect_host

    host, provider = detect_host(cfg)
    entries = [e for e in load_registry().get("worktrees", [])
               if e.get("demand") == demand and e.get("status") == "active"]
    folders = [{"path": e["path"], "repository": e.get("repo", ""), "branch": e.get("branch", ""),
                "layout": e.get("layout", "native"), "pr": e.get("pr", "")}
               for e in entries if e.get("path") and Path(e["path"]).is_dir()]
    # A demand can legitimately begin before a worktree is needed.  Its registered
    # repositories are then the concrete native folders; otherwise its state folder
    # remains a valid place to resume planning and read-only work.
    if not folders:
        folders = [{"path": r["path"], "repository": r.get("repo", r["path"]), "branch": r.get("branch", ""),
                    "layout": "repository", "pr": r.get("pr", "")}
                   for r in data.get("repos", []) if isinstance(r, dict) and r.get("path") and Path(r["path"]).is_dir()]
    native = [e for e in entries if e.get("layout") != "t3" and not e.get("pr") and Path(e["path"]).is_dir()]
    t3_entries = [e for e in entries if e.get("layout") == "t3" and Path(e["path"]).is_dir()]
    thread = data.get("t3_thread") or {}

    if host != "t3-code":
        target = folders[0]["path"] if len(folders) == 1 else demand_folder
        where = target or "the demand folder"
        listed = ", ".join(f["path"] for f in folders)
        return {"host": host, "provider": provider, "action": "open_native", "folders": folders,
                "open": {"path": target, "folder": demand_folder}, "t3_link": "",
                "migrate": {"needed": False, "approval_required": False},
                "text": (f"Open natively in {where}" + (f" (real folders: {listed})" if listed else "")
                         + "; reuse the existing files and do not move or create a worktree.")}

    here = t3_here(demand, data)
    mixed = bool(native and t3_entries)
    base = {"host": host, "provider": provider, "folders": folders, "mixed_repositories": mixed,
            "t3_thread": thread or None,
            "tools": ["t3_project_update", "t3_thread_launch", "worktree adopt"]}
    if here and native:
        return {**base, "action": "reconcile_t3_folders", "open": {},
                "migrate": {"needed": True, "approval_required": True},
                "text": "Stay in this T3 thread. Check its project folders and existing native edits. "
                        "Ask before migrating missing repositories. Do not launch a second thread."}
    if here:
        return {**base, "action": "adopt_t3_worktrees", "open": {"path": "", "folder": ""},
                "migrate": {"needed": False, "approval_required": False},
                "text": "This is the demand's T3 workspace; adopt its T3 worktrees and continue here."}
    if thread.get("link"):
        return {**base, "action": "continue_t3_thread", "open": {"link": thread["link"]},
                "migrate": {"needed": False, "approval_required": False},
                "text": f"Continue in the demand's T3 thread: {thread['link']}. Do not create a parallel worktree."}
    if native:
        return {**base, "action": "request_t3_migration", "open": {},
                "migrate": {"needed": True, "approval_required": True,
                            "command": f"worktree t3-migrate --demand {demand}"},
                "text": "Native worktrees already contain this demand. Ask approval before the existing T3 migration; do not create a parallel worktree."}
    if t3_entries:
        return {**base, "action": "adopt_t3_worktrees", "open": {},
                "migrate": {"needed": False, "approval_required": False},
                "text": "Existing T3 worktrees were found. Use the T3 project/thread and worktree adopt flow; do not launch a second thread or parallel worktree."}
    return {**base, "action": "launch_t3_thread", "open": {},
            "migrate": {"needed": False, "approval_required": False},
            "text": "Create the demand through the T3 project/thread flow, then adopt the T3 worktrees; do not create a native parallel worktree."}
