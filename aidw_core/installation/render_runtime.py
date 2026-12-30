"""Synchronize generated files, links and runtime settings on disk."""

from __future__ import annotations

import json
import os
from pathlib import Path

from aidw_core.config.defaults import is_generated
from aidw_core.config.paths import (
    AGENTS_MD, CLAUDE_AGENTS_JSON, CLAUDE_MD, CLAUDE_SETTINGS, CLAUDE_SKILLS, CLAUDE_SUBAGENTS,
    CODEX_CONFIG, CODEX_RULES, CODEX_SKILLS, CODEX_SUBAGENTS, GEN_AGENTS_DIR, MCP_JSON, ROOT, RUNTIME_FILE,
)
from aidw_core.config.base import execution_providers
from aidw_core.config.context_data import context_external_steps, state_dir
from aidw_core.routing.config import routing_matrix
from aidw_core.infra.filesystem import is_link, make_link, remove_link
from aidw_core.infra.report import Report, rel
from aidw_core.installation.render_agents import agent_tool_policy, claude_agent_entry
from aidw_core.installation.render_delegation import variant_cells
from aidw_core.installation.render_sections import GEN_REF_DIR


def expand_git_ask(subcommands: list[str]) -> list[str]:
    """`commit` → ask for `git commit ...` and `git -C <folder> commit ...`, in Bash and PowerShell."""
    rules = []
    for tool in ("Bash", "PowerShell"):
        for sub in subcommands:
            rules += [f"{tool}(git {sub})", f"{tool}(git {sub} *)", f"{tool}(git -C * {sub})",
                      f"{tool}(git -C * {sub} *)"]
    return rules


def write_if_changed(path: Path, content: str, dry: bool, rep: Report) -> None:
    old = path.read_text(encoding="utf-8") if path.exists() else None
    if old == content:
        return
    if dry:
        rep.info(f"(dry-run) {'create' if old is None else 'update'} {rel(path)}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    rep.ok(f"{'created' if old is None else 'updated'} {rel(path)}")


def remove_generated(path: Path, dry: bool, rep: Report, why: str) -> None:
    if not path.exists():
        return
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return
    if not is_generated(text) and '"generated_by": "aidw.py' not in text:
        return
    if dry:
        rep.info(f"(dry-run) remove {rel(path)}")
    else:
        path.unlink()
        rep.ok(f"removed {rel(path)} ({why})")


def sync_skill_links(folder: Path, desired: dict[str, Path], dry: bool, rep: Report) -> None:
    desired = dict(desired)
    if folder.is_dir():
        for entry in folder.iterdir():
            if not is_link(entry):
                if entry.name in desired:
                    rep.warn(f"{rel(entry)} is a real directory; it will not be replaced by a link")
                    desired.pop(entry.name)
                continue
            target = desired.get(entry.name)
            if target and Path(os.path.realpath(entry)) == target.resolve():
                desired.pop(entry.name)
                continue
            if dry:
                rep.info(f"(dry-run) remove link {rel(entry)}")
            else:
                remove_link(entry)
                rep.ok(f"removed link {rel(entry)}")
    for name, target in desired.items():
        if dry:
            rep.info(f"(dry-run) link {rel(folder / name)} -> {rel(target)}")
        else:
            make_link(folder / name, target)
            rep.ok(f"linked {rel(folder / name)} -> {rel(target)}")


def merge_list(existing: list, previously_managed: list, managed: list) -> list:
    kept = [x for x in existing if x not in previously_managed]
    return kept + [x for x in managed if x not in kept]


def sync_claude_settings(managed: dict, previous: dict, dry: bool, rep: Report) -> None:
    """Updates only the keys apply manages; the rest of the file is preserved."""
    try:
        data = json.loads(CLAUDE_SETTINGS.read_text(encoding="utf-8")) if CLAUDE_SETTINGS.exists() else {}
    except json.JSONDecodeError:
        rep.error(f"{rel(CLAUDE_SETTINGS)} is not valid JSON; fix or delete the file")
        return
    # the orchestrator's model and effort are the chat's: AiDW no longer pins them, and removes only what it wrote
    for key in ("model", "effortLevel"):
        if previous.get(key) and data.get(key) == previous[key]:
            data.pop(key)
    perms = data.setdefault("permissions", {})
    for key in ("allow", "ask", "deny", "additionalDirectories"):
        merged = merge_list(perms.get(key, []), previous.get(key, []), managed[key])
        if merged:
            perms[key] = merged
        else:
            perms.pop(key, None)
    if not perms:
        data.pop("permissions")
    approved = merge_list(data.get("enabledMcpjsonServers", []), previous.get("enabledMcpjsonServers", []),
                          managed["enabledMcpjsonServers"])
    if approved:
        data["enabledMcpjsonServers"] = approved
    else:
        data.pop("enabledMcpjsonServers", None)
    env = data.setdefault("env", {})
    for k, v in previous.get("env", {}).items():
        if k not in managed["env"] and env.get(k) == v:
            env.pop(k)
    env.update(managed["env"])
    if not env:
        data.pop("env")
    write_if_changed(CLAUDE_SETTINGS, json.dumps(data, indent=2, ensure_ascii=False) + "\n", dry, rep)


def remove_mcp_json_entries(previous: list, dry: bool, rep: Report) -> None:
    """Removes from the root .mcp.json the servers the old project mode put there (the user's own stay)."""
    try:
        data = json.loads(MCP_JSON.read_text(encoding="utf-8")) if MCP_JSON.exists() else {}
    except json.JSONDecodeError:
        rep.warn(f"{rel(MCP_JSON)} is not valid JSON; remove the AiDW servers by hand, if any")
        return
    entries = data.setdefault("mcpServers", {})
    for key in previous:
        entries.pop(key, None)
    write_if_changed(MCP_JSON, json.dumps(data, indent=2, ensure_ascii=False) + "\n", dry, rep)


def sync_generated_dir(folder: Path, files: dict[str, str], ext: str, dry: bool, rep: Report) -> None:
    """Writes {name: content} to folder/<name><ext> and removes leftover generated files."""
    for name, content in files.items():
        write_if_changed(folder / f"{name}{ext}", content, dry, rep)
    if folder.is_dir():
        for f in folder.glob(f"*{ext}"):
            if f.stem not in files:
                remove_generated(f, dry, rep, "no longer part of the config")


def previous_runtime() -> dict:
    try:
        return json.loads(RUNTIME_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def runtime_data(cfg: dict, b: dict) -> dict:
    """runtime.json of a build: what the guard and the mods need to know about the agents, the routes and the context."""
    ctx, resolved, servers = b["ctx"], b["resolved"], b["servers"]
    provider, mode = cfg["provider"]["name"], cfg["delegation"]["mode"]
    return {
        "generated_by": "aidw.py apply",
        "root": ROOT.as_posix(),
        "provider": provider,
        "delegation": mode,
        "context": ctx["name"] if ctx else None,
        "state_dir": state_dir(ctx).as_posix(),
        "agents": {role: {"name": a["name"], "display": a["display"], "enabled": a["enabled"],
                          "model": a["model"]["key"], "model_id": a["model"]["model_id"],
                          "effort": a["effort"], "skills": a["skills"], "preload": a["preload"],
                          **({"tools": agent_tool_policy(role, b["agents"][role]["meta"], b["agents"][role]["prompt"],
                                                         ctx, servers)} if role in b["agents"] else {})}
                   for role, a in resolved.items()},
        "mcp": list(servers),
        # read by the guard; written only when turned off (absent = on)
        **({} if cfg.get("verify", {}).get("commit_gate", True) else {"commit_gate": False}),
        # for the Claude mods (delegation locks): the base agents and the route-based validation
        "variants": variant_cells(resolved),
        "route_mode": True,
        "execution": {"profile": cfg["execution"]["profile"], "providers": execution_providers(cfg)},
        "routing_matrix": routing_matrix(b["routing"]),
        # the mods' side panel: on, unless the context turns it off ([mods] panel = false)
        "panel": bool(ctx.get("mods", {}).get("panel", True)) if ctx else True,
        "external_steps": [{k: s.get(k, "") for k in ("step", "name", "before", "who")}
                           for s in context_external_steps(ctx)],
    }


def write_runtime(cfg: dict, b: dict, dry: bool, rep: Report) -> None:
    """The run-time state under .aidw/ (no chat environment): runtime.json (read by the guard and the mods), each
    agent's definition in .aidw/agents/ (the headless executor, `aidw.py delegate`) and, on Claude,
    .aidw/claude-agents.json (`claude -p --agents`). Also creates the state folder."""
    ctx, resolved, servers = b["ctx"], b["resolved"], b["servers"]
    provider, mode = cfg["provider"]["name"], cfg["delegation"]["mode"]
    sdir = state_dir(ctx)
    if not sdir.is_dir():
        if dry:
            rep.info(f"(dry-run) create {rel(sdir)}/")
        else:
            sdir.mkdir(parents=True)
            rep.ok(f"created {rel(sdir)}/")
    files = {resolved[role]["name"]: g["prompt"] for role, g in b["agents"].items()}
    sync_generated_dir(GEN_AGENTS_DIR, files, ".md", dry, rep)
    if provider == "claude":
        agents_json = {resolved[r]["name"]: claude_agent_entry(r, g["meta"], g["prompt"], ctx, servers,
                                                               resolved[r]["preload"])
                       for r, g in b["agents"].items()}
        write_if_changed(CLAUDE_AGENTS_JSON, json.dumps(agents_json, indent=2, ensure_ascii=False) + "\n", dry, rep)
    else:
        remove_generated(CLAUDE_AGENTS_JSON, dry, rep, "codex provider")
    runtime = runtime_data(cfg, b)
    write_if_changed(RUNTIME_FILE, json.dumps(runtime, indent=2, ensure_ascii=False) + "\n", dry, rep)


def remove_project_mode(prev: dict, dry: bool, rep: Report) -> None:
    """Removes what the old project mode generated at the AiDW root: CLAUDE.md, AGENTS.md, the
    subagents and skill links of .claude/ and .codex/.agents, the Codex project config and rules, the rendered
    references, and AiDW's own entries in .claude/settings.local.json and .mcp.json. Only files AiDW marked as
    generated, and only the keys it recorded as its own: whatever the user wrote stays."""
    for path in (CLAUDE_MD, AGENTS_MD, CODEX_CONFIG, CODEX_RULES):
        remove_generated(path, dry, rep, "project mode removed: the product is the installed plugin")
    for folder, ext in ((CLAUDE_SUBAGENTS, ".md"), (CODEX_SUBAGENTS, ".toml")):
        sync_generated_dir(folder, {}, ext, dry, rep)
    for folder in (CLAUDE_SKILLS, CODEX_SKILLS):
        if folder.is_dir():
            sync_skill_links(folder, {}, dry, rep)
    if GEN_REF_DIR.is_dir():  # the rendered references carry no mark: the folder is AiDW's own
        for f in GEN_REF_DIR.glob("*.md"):
            if dry:
                rep.info(f"(dry-run) remove {rel(f)}")
            else:
                f.unlink()
                rep.ok(f"removed {rel(f)} (project mode removed)")
    managed = prev.get("claude_settings") or {}
    if managed and CLAUDE_SETTINGS.exists():
        sync_claude_settings({"allow": [], "ask": [], "deny": [], "additionalDirectories": [],
                              "enabledMcpjsonServers": [], "env": {}}, managed, dry, rep)
    if managed.get("enabledMcpjsonServers") and MCP_JSON.exists():
        remove_mcp_json_entries(managed["enabledMcpjsonServers"], dry, rep)
    if dry:
        return
    for path, empty in ((CLAUDE_SETTINGS, {}), (MCP_JSON, {"mcpServers": {}})):
        try:
            if path.is_file() and json.loads(path.read_text(encoding="utf-8")) == empty:
                path.unlink()
                rep.ok(f"removed {rel(path)} (nothing of the user's left in it)")
        except (OSError, json.JSONDecodeError):
            pass
    for folder in (CLAUDE_SUBAGENTS, CLAUDE_SKILLS, CODEX_SUBAGENTS, CODEX_RULES.parent, CODEX_CONFIG.parent,
                   CODEX_SKILLS, CODEX_SKILLS.parent, GEN_REF_DIR):
        if folder.is_dir() and not is_link(folder) and not any(folder.iterdir()):
            folder.rmdir()
