"""Prepare the T3 project and launch one thread per demand.

T3 shows diffs for worktrees it creates in the task folder. Track the context's
projects and demand folder, excluding the context repository root so T3 does
not create a worktree for the context itself. Adoption registers the result."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import os

from aidw_core.config.defaults import DEMAND_RE, T3_REVIEW_PREFIX
from aidw_core.config.paths import ROOT
from aidw_core.config.context_data import load_context, plugin_name
from aidw_core.infra.filesystem import norm_path, write_json_atomic
from aidw_core.infra.report import Report
from aidw_core.installation.t3_state import T3_PROFILE_DIR, t3_installed, t3_present
from aidw_core.routing.complexity import detect_host
from aidw_core.workspace.demands import demand_path, load_demand, short
from aidw_core.workspace.git import default_base, git_out, git_proc, repo_info
from aidw_core.workspace.registry import load_registry
from aidw_core.workspace.t3 import t3_context_project, t3_here
from aidw_core.workspace.worktree_lifecycle import plan_branch_base


def worktree_t3_launch(cfg: dict, demand: str, repos: list[str], mode: str = "", slug: str = "", base: str = "",
                       base_for: list[str] | None = None, pr: str = "", project_id: str = "") -> dict:
    """T3 Code: the `t3_thread_launch` payload that opens the demand in its own thread, on worktrees T3 creates (they
    show in its diff panel). Branch and base come from the same rules as `worktree create`; T3 takes one baseRef per
    launch, so a repository with another base (`--base-for <repo>=<base>`) is re-pointed by `worktree adopt`."""
    ctx = load_context(cfg, Report(quiet=True))
    demand = demand.strip().lower()
    if not DEMAND_RE.match(demand):
        return {"ok": False, "error": f"invalid demand id {demand!r} (use lowercase letters, numbers and -)"}
    pr = str(pr or "").strip().lstrip("#")
    if pr and not pr.isdigit():
        return {"ok": False, "error": f"invalid PR number {pr!r}"}
    mode = (mode or ("pr-review" if pr else "go")).strip().lower()
    if mode not in ("go", "fix", "pr-review"):
        return {"ok": False, "error": f"--mode {mode!r}: t3-launch is for the code modes (go, fix, pr-review)"}
    overrides: dict[str, str] = {}
    for item in base_for or []:
        name, sep, value = item.partition("=")
        if not sep or not name.strip() or not value.strip():
            return {"ok": False, "error": f"invalid --base-for {item!r} (use <repository folder>=<base>)"}
        overrides[name.strip().lower()] = value.strip()
    data, warning, kind = load_demand(ctx, demand)
    if kind == "context":
        return {"ok": False, "error": warning}
    data = data or {"id": demand, "context": ctx["name"] if ctx else None, "status": "active", "repos": []}
    if t3_here(demand, data):
        return {"ok": True, "demand": demand, "already_here": True}
    thread = data.get("t3_thread") or {}
    if thread.get("link") and thread.get("id") != os.environ.get("T3CODE_THREAD_ID"):
        return {"ok": True, "demand": demand, "already_here": False, "existing_thread": thread["link"]}
    if mode != "pr-review" and any(e["demand"] == demand and e.get("status") == "active" and e.get("layout") != "t3"
                                   and not e.get("pr") and Path(e["path"]).is_dir()
                                   for e in load_registry()["worktrees"]):
        return {"ok": True, "demand": demand, "already_here": False, "t3_migrate": True}
    mains: list[Path] = []
    for r in repos:
        info = repo_info(r)
        if info is None:
            return {"ok": False, "error": f"{r} is not a Git repository"}
        if norm_path(info["main"]) not in {norm_path(m) for m in mains}:
            mains.append(Path(info["main"]))
    if not mains:
        return {"ok": False, "error": "pass at least one --repo"}
    warnings: list[str] = []
    planned: list[dict] = []
    branch = f"{T3_REVIEW_PREFIX}pr-{pr}" if pr else ""
    for main in mains:
        wanted = overrides.get(main.name.lower(), base)
        if pr:
            if git_out(main, "remote") and git_proc(main, "fetch", "-q", "origin").returncode != 0:
                warnings.append(f"{main.name}: git fetch origin failed; the base may be outdated")
            rbase = wanted or default_base(main)
            if git_proc(main, "rev-parse", "--verify", "-q", f"{rbase}^{{commit}}").returncode != 0:
                return {"ok": False, "error": f"base {rbase!r} does not exist in {main.as_posix()}"}
        else:
            branch, rbase, error = plan_branch_base(ctx, main, demand, slug, wanted, warnings)
            if error:
                return {"ok": False, "error": error}
        planned.append({"repo": main.as_posix(), "base": rbase})
    launch_base = planned[0]["base"]
    for item in planned:
        item["repoint"] = item["base"] != launch_base
    out = t3_launch_payload(cfg, ctx, data, mode, branch, launch_base, launch_base.startswith("origin/"), mains, pr,
                            project_id)
    if not out["ok"]:
        return out
    data["t3_launch"] = {"mode": mode, "branch": branch, "base": launch_base, "repos": planned,
                         **({"pr": pr} if pr else {}), "at": datetime.now().isoformat(timespec="seconds")}
    data["updated"] = data["t3_launch"]["at"]
    write_json_atomic(demand_path(ctx, demand), data)
    return {**out, "demand": demand, "branch": branch, "base": launch_base, "repos": planned, "warnings": warnings}


def t3_launch_payload(cfg: dict, ctx: dict | None, data: dict, mode: str, branch: str, base_ref: str,
                      from_origin: bool, mains: list[Path], pr: str = "", project_id: str = "") -> dict:
    """The `t3_thread_launch` JSON: the context project, the demand's title, one worktree per repository on `branch`
    from `base_ref`, and a first message whose steps bind the session and adopt the worktrees (a slash command inside
    a launched message arrives as plain text)."""
    demand = data["id"]
    project = t3_context_project(cfg, ctx, extra=mains) if ctx else {"ok": True, "needs_mcp": True}
    if not project.get("ok"):
        return {"ok": False, "error": f"T3 project: {project.get('error')}"}
    pid = project_id or project.get("project_id") or ""
    title = data.get("title") or ""
    aidw = f'python "{(ROOT / "aidw.py").as_posix()}"'
    chat = detect_host(cfg)[1]
    steps = []
    if t3_present():
        if not t3_installed():
            return {"ok": False, "error": "Incomplete or modified T3 profile. Check aidw.py install --profile t3 --dry-run"}
        entry = (T3_PROFILE_DIR / "AGENTS.md").as_posix()
        steps.append(f"read `{entry}` and load its instructions for mode `{mode}` before taking action")
        command = f"mode {mode} for demand {demand}"
    else:
        command = f"$aidw {mode} {demand}" if chat == "codex" else f"/{plugin_name(ctx)} {mode} {demand}"
    if chat != "codex":
        steps.append(f"run `{aidw} session bind --demand {demand} --mode {mode}`")
    steps += [
        f"run `{aidw} worktree adopt --demand {demand}" + (f" --pr {pr}" if pr else "") + "`",
        f"continue `{command}` from the current step recorded in the demand folder "
        f"({demand_path(ctx, demand).parent.as_posix()})."]
    message = "\n".join([
        f"AiDW demand {demand}" + (f" ({title})" if title else "") + ", continued in this thread on its own T3 "
        "worktrees. A slash command inside this first message arrives as plain text, so do these steps first:",
        *(f"{i}) {s}" for i, s in enumerate(steps, 1))])
    payload = {"projectId": pid or "<projectId of the context project>",
               "title": f"{demand} · {short(title, 60)}" if title else demand,
               "workspaceStrategy": {"type": "worktree", "branch": branch, "baseRef": base_ref,
                                     "startFromOrigin": from_origin,
                                     "repositories": [{"path": os.path.normpath(str(m))} for m in mains]},
               "message": message}
    return {"ok": True, "already_here": t3_here(demand, data), "project": project, "needs_project_id": not pid,
            "tool": "mcp__t3-code__t3_thread_launch", "launch": payload}
