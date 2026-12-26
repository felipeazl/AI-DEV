"""AiDW t3."""

from __future__ import annotations

import subprocess
import os
import json
import argparse
from pathlib import Path

from aidw_core.config.context_data import load_context, state_dir, worktree_root
from aidw_core.infra.filesystem import is_link, norm_path, path_inside, write_json_atomic
from aidw_core.config.paths import (
    ROOT,
    T3_PROJECTS_FILE,
)
from aidw_core.config.defaults import (
    T3_PROJECT_TOOLS,
)
from aidw_core.workspace.registry import load_registry
from aidw_core.infra.report import Report


def t3_mcp_call(tool_name: str, arguments: dict, *, direct: bool = False) -> tuple[dict | None, str | None]:
    """Calls a T3 Code MCP tool via T3_ACP_MCP_CALL (Windows) or T3_ACP_MCP_NODE. Best-effort."""
    if os.environ.get("AIDW_SKIP_T3_SYNC") == "1":
        return None, "skipped"
    call_name = tool_name if direct else "tool_call"
    body = arguments if direct else {"name": tool_name, "arguments": arguments}
    payload = json.dumps(body, ensure_ascii=True)
    call_bin = os.environ.get("T3_ACP_MCP_CALL")
    node_bin = os.environ.get("T3_ACP_MCP_NODE")
    try:
        if call_bin:
            proc = subprocess.run([call_bin, call_name, "-"], input=payload, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=15)
        elif node_bin:
            entry = os.environ.get("T3_ACP_MCP_ENTRYPOINT")
            cmd = [node_bin, *([entry] if entry else []), "acp-mcp-call", call_name, payload]
            proc = subprocess.run(cmd, env={**os.environ, "ELECTRON_RUN_AS_NODE": "1"}, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=15)
        else:
            return None, "no_acp_bridge"
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, str(exc)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()[-300:] or f"exit {proc.returncode}"
        return None, err
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        return None, f"invalid T3 MCP JSON: {exc}"
    if not isinstance(data, dict):
        return None, "unexpected T3 MCP response"
    if data.get("isError"):
        parts = [c.get("text", "") for c in (data.get("content") or []) if isinstance(c, dict)]
        return None, "\n".join(parts).strip() or "T3 MCP tool error"
    sc = data.get("structuredContent")
    if isinstance(sc, dict):
        return sc, None
    for item in data.get("content") or []:
        if isinstance(item, dict) and isinstance(item.get("text"), str):
            try:
                parsed = json.loads(item["text"])
                if isinstance(parsed, dict):
                    return parsed, None
            except json.JSONDecodeError:
                pass
    return data, None


def t3_find_project(projects: list[dict], target_roots: list[Path]) -> dict | None:
    """Finds the non-deleted T3 project matching one of `target_roots` by exact workspaceRoot."""
    seen: list[str] = []
    for root in target_roots:
        key = norm_path(root)
        if key not in seen:
            seen.append(key)
    for key in seen:
        for proj in projects:
            if not isinstance(proj, dict) or proj.get("deletedAt"):
                continue
            ws = proj.get("workspaceRoot")
            if ws and norm_path(ws) == key:
                return proj
    return None


def t3_userdata() -> Path:
    return Path(os.environ.get("AIDW_T3_USERDATA") or Path.home() / ".t3" / "userdata")


def t3_worktrees_dir() -> Path | None:
    """T3's "Worktree location" (settings.json `worktreesDirectory`): its task folders live in `<dir>/workspace`."""
    try:
        data = json.loads((t3_userdata() / "settings.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    value = data.get("worktreesDirectory") if isinstance(data, dict) else None
    return Path(os.path.expanduser(value)) if isinstance(value, str) and value.strip() else None


def t3_thread_link(thread: str) -> str:
    """`t3-thread://v2/<environmentId>/<threadId>`; empty when the environment id is unknown."""
    try:
        env_id = (t3_userdata() / "environment-id").read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return f"t3-thread://v2/{env_id}/{thread}" if env_id and thread else ""


def t3_saved_projects() -> dict:
    try:
        data = json.loads(T3_PROJECTS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def t3_save_project(ctx_name: str, project_id: str, workspace_root: str) -> None:
    data = t3_saved_projects()
    data[ctx_name] = {"id": project_id, "workspaceRoot": workspace_root}
    write_json_atomic(T3_PROJECTS_FILE, data)


def t3_folder(path: Path | str, name: str) -> dict:
    return {"path": os.path.normpath(str(path)), "name": name}


def t3_context_folders(ctx: dict, extra: list[Path] | None = None) -> tuple[list[dict], list[str]]:
    """trackedFolders the context project needs: every repository the context declares (plus `extra`) and the
    demand folder (`demandas`), never the context repository root."""
    warnings: list[str] = []
    repos: list[Path] = []
    for sysdef in ctx.get("systems", {}).values():
        repos += [Path(r) for r in sysdef.get("repos", [])]
    repos += list(extra or [])
    folders: list[dict] = []
    seen: set[str] = set()
    names: set[str] = set()
    for repo in repos:
        key = norm_path(repo)
        if key in seen:
            continue
        seen.add(key)
        if not repo.is_dir():
            warnings.append(f"repository {repo.as_posix()} does not exist; not tracked")
            continue
        name = repo.name if repo.name.lower() not in names else f"{repo.name} ({repo.parent.name})"
        names.add(name.lower())
        folders.append(t3_folder(repo, name))
    demands = state_dir(ctx)
    if norm_path(demands) == norm_path(ctx["dir"]):
        warnings.append("the context's state_dir is the context root itself: the demand folder is not tracked "
                        "(the context root is never a T3 trackedFolder)")
    else:
        demands.mkdir(parents=True, exist_ok=True)
        folders.append(t3_folder(demands, "demandas"))
    return folders, warnings


def t3_merge_folders(current: list, wanted: list[dict], drop: list[Path]) -> tuple[list[dict], list[str], list[str]]:
    """Keeps what the user added (only path and name), adds what is missing and drops `drop` (the context root)."""
    drop_keys = {norm_path(p) for p in drop}
    out: list[dict] = []
    keys: set[str] = set()
    removed: list[str] = []
    for f in current or []:
        if not isinstance(f, dict) or not f.get("path") or not f.get("name"):
            continue
        k = norm_path(f["path"])
        if k in drop_keys:
            removed.append(str(f["path"]))
            continue
        if k not in keys:
            keys.add(k)
            out.append({"path": str(f["path"]), "name": str(f["name"])})
    added: list[str] = []
    for f in wanted:
        if norm_path(f["path"]) not in keys:
            keys.add(norm_path(f["path"]))
            out.append(f)
            added.append(f["name"])
    return out, added, removed


def t3_context_project(cfg: dict, ctx: dict | None = None, extra: list[Path] | None = None) -> dict:
    """Ensures the active context's T3 project: title `<ctx>`, root `<worktree_root>/.t3-<ctx>` (a plain folder),
    trackedFolders = the context's repositories + its demand folder. Saves the project id in state/."""
    ctx = ctx or load_context(cfg, Report(quiet=True))
    if not ctx:
        return {"ok": False, "error": "no active context: the T3 project is per context"}
    root = worktree_root(cfg) / f".t3-{ctx['name']}"
    root.mkdir(parents=True, exist_ok=True)
    wanted, warnings = t3_context_folders(ctx, extra)
    ws = os.path.normpath(str(root))
    base = {"title": ctx["name"], "workspaceRoot": ws, "warnings": warnings}
    listed, err = t3_mcp_call("t3_project_list", {})
    if listed is None:
        if err in ("no_acp_bridge", "skipped"):
            saved = t3_saved_projects().get(ctx["name"], {})
            return {"ok": True, "synced": False, "needs_mcp": True, **base,
                    "project_id": saved.get("id") if norm_path(saved.get("workspaceRoot") or "") == norm_path(ws)
                    else None, "tracked_folders": wanted, "never": os.path.normpath(str(ctx["dir"]))}
        return {"ok": False, "error": err or "t3_project_list failed", **base}
    proj = t3_find_project(listed.get("projects") or [], [root])
    if proj is None:
        res, err = t3_mcp_call("t3_project_create", {"title": ctx["name"], "workspaceRoot": ws,
                                                     "createWorkspaceRootIfMissing": True, "trackedFolders": wanted})
        pid = (res or {}).get("projectId") or (res or {}).get("id") or ((res or {}).get("project") or {}).get("id")
        if res is None or not pid:
            return {"ok": False, "error": err or "t3_project_create returned no project id", **base}
        t3_save_project(ctx["name"], pid, ws)
        return {"ok": True, "synced": True, "created": True, "project_id": pid, **base,
                "added": [f["name"] for f in wanted], "removed": [], "tracked_folders": wanted}
    folders, added, removed = t3_merge_folders(proj.get("trackedFolders"), wanted, [ctx["dir"]])
    t3_save_project(ctx["name"], proj["id"], ws)
    out = {"ok": True, "synced": True, "created": False, "project_id": proj["id"], **base, "added": added,
           "removed": removed, "tracked_folders": folders}
    if added or removed:
        res, err = t3_mcp_call("t3_project_update", {"projectId": proj["id"], "trackedFolders": folders})
        if res is None:
            return {"ok": False, "error": err or "t3_project_update failed", **base, "project_id": proj["id"]}
    return out


def t3_prune_current_project(cfg: dict) -> dict:
    """One-shot cleanup of the old approach: drops the `<worktree_root>/...` entries AiDW added to the current
    project's trackedFolders (the project whose root is the current folder or the AiDW root)."""
    wt_root = worktree_root(cfg)
    listed, err = t3_mcp_call("t3_project_list", {})
    if listed is None:
        if err in ("no_acp_bridge", "skipped"):
            return {"ok": True, "needs_mcp": True, "remove_under": os.path.normpath(str(wt_root))}
        return {"ok": False, "error": err or "t3_project_list failed"}
    proj = t3_find_project(listed.get("projects") or [], [Path.cwd(), ROOT])
    if proj is None or path_inside(proj.get("workspaceRoot") or "", wt_root):
        return {"ok": True, "removed": []}
    stale = [str(f["path"]) for f in proj.get("trackedFolders") or []
             if isinstance(f, dict) and f.get("path") and path_inside(f["path"], wt_root)]
    if not stale:
        return {"ok": True, "removed": [], "project": proj.get("title")}
    folders, _, removed = t3_merge_folders(proj.get("trackedFolders"), [], [Path(p) for p in stale])
    res, err = t3_mcp_call("t3_project_update", {"projectId": proj["id"], "trackedFolders": folders})
    if res is None:
        return {"ok": False, "error": err or "t3_project_update failed"}
    return {"ok": True, "removed": removed, "project": proj.get("title")}


def t3_project_action(res: dict) -> str:
    """The exact MCP instruction when the shell has no ACP bridge."""
    if not res.get("needs_mcp"):
        return ""
    payload = {"title": res["title"], "workspaceRoot": res["workspaceRoot"], "createWorkspaceRootIfMissing": True,
               "trackedFolders": res["tracked_folders"]}
    return (f"[action] T3 Code: ensure the context project via {T3_PROJECT_TOOLS}. Find the project whose "
            f"workspaceRoot is {json.dumps(res['workspaceRoot'], ensure_ascii=False)}; if none, call "
            f"t3_project_create with {json.dumps(payload, ensure_ascii=False)}; if it exists, call t3_project_update "
            "with its projectId and trackedFolders = its current entries (only path and name) plus the missing ones of "
            f"{json.dumps(res['tracked_folders'], ensure_ascii=False)}, without the context root "
            f"{json.dumps(res['never'], ensure_ascii=False)}. Then pass the project id to `worktree t3-launch "
            "--project-id <id>`.")


def t3_command(cfg: dict, args: argparse.Namespace) -> int:
    result = t3_context_project(cfg)
    prune = t3_prune_current_project(cfg) if result.get("ok") else {}
    if prune:
        result["current_project_cleanup"] = prune
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    if not result["ok"]:
        print(f"[error] {result['error']}")
        return 1
    if result.get("needs_mcp"):
        print(t3_project_action(result))
        if prune.get("needs_mcp"):
            print(f"[action] T3 Code: in the current project, drop the trackedFolders under {prune['remove_under']} "
                  "(demand worktrees attached by an older AiDW), keeping the others.")
    else:
        verb = "created" if result.get("created") else "up to date" if not (result["added"] or result["removed"]) \
            else "updated"
        print(f"[ok]    T3 project {result['title']!r} ({result['project_id']}) {verb}: "
              f"{', '.join(f['name'] for f in result['tracked_folders'])}")
        if prune.get("removed"):
            print(f"[ok]    removed {len(prune['removed'])} stale worktree folder(s) from the current project")
    for w in result.get("warnings", []):
        print(f"[warn]  {w}")
    return 0


def t3_task_root(start: Path) -> Path | None:
    """The T3 task folder that contains `start`: `<worktreesDirectory>/workspace/<branch-slug>-<hash>`."""
    wdir = os.environ.get("AIDW_T3_WORKTREES") or t3_worktrees_dir()
    bases = [Path(wdir) / "workspace"] if wdir else []
    for base in bases:
        if path_inside(start, base) and norm_path(start) != norm_path(base):
            rel_parts = Path(os.path.relpath(os.path.abspath(start), os.path.abspath(base))).parts
            return base / rel_parts[0]
    for d in [start, *start.parents]:  # T3 default location unknown: the folder right under a `workspace`
        if d.parent.name.lower() == "workspace" and not (d / ".git").exists():
            return d
    return None


def t3_repo_worktrees(task_root: Path, depth: int = 10) -> list[Path]:
    """Git worktrees (a `.git` file) inside the task folder; never walks through a link."""
    found: list[Path] = []

    def walk(d: Path, level: int) -> None:
        if level > depth or is_link(d):
            return
        if (d / ".git").is_file():
            found.append(d)
            return
        try:
            children = sorted(c for c in d.iterdir() if c.is_dir())
        except OSError:
            return
        for c in children:
            walk(c, level + 1)

    walk(task_root, 0)
    return found


def t3_here(demand: str, data: dict | None) -> bool:
    """This thread is the demand's T3 thread, or its cwd is inside one of the demand's task folders."""
    thread = os.environ.get("T3CODE_THREAD_ID")
    if thread and (data or {}).get("t3_thread", {}).get("id") == thread:
        return True
    return any(e["demand"] == demand and e.get("task_root") and path_inside(os.getcwd(), e["task_root"])
               for e in load_registry()["worktrees"] if e.get("status") == "active")
