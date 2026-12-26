"""Manage the Gemini CLI extension and its agents."""

from __future__ import annotations

import json
from pathlib import Path

from aidw_core.config.base import ui_language
from aidw_core.config.catalog import resolve_provider_models
from aidw_core.config.context_data import plugin_name
from aidw_core.config.defaults import (
    GENERATED_MARK, PLUGIN_GUARD, PLUGIN_VERSION_BASE, READ_ONLY_ROLES,
)
from aidw_core.config.paths import GEMINI_EXT_DIR, GEMINI_HOME, INSTALL_MANIFEST, MODE_SOURCES, ROOT
from aidw_core.infra.report import Report, heading
from aidw_core.routing.policy import evaluate_route
from aidw_core.installation.install_manifest import checked_manifest, load_manifest, preflight_files
from aidw_core.installation.render import build
from aidw_core.installation.render_agents import claude_agent_entry
from aidw_core.installation.render_mcp import mcp_for_role
from aidw_core.installation.render_runtime import write_if_changed
from aidw_core.installation.render_skills import aidw_skill, mode_file, sha, shipped_skills


def render_gemini_subagent(role: str, a: dict, meta: dict, prompt: str, model_id: str,
                           ctx: dict | None, servers: dict) -> str:
    """Gemini CLI subagent definition (.md with frontmatter: name, description, model, tools, mcpServers)."""
    entry = claude_agent_entry(role, meta, prompt, ctx, servers)
    tools = [t for t in entry.get("tools", []) if not t.startswith("mcp__")]
    if role in READ_ONLY_ROLES:
        tools = [t for t in tools if t not in ("Edit", "Write", "MultiEdit", "NotebookEdit")]
    mcps = sorted(mcp_for_role(servers, role))
    desc = f"{PLUGIN_GUARD} {meta['description']}"
    front = [
        "---",
        f"name: {a['name']}",
        f"description: {json.dumps(desc, ensure_ascii=False)}",
    ]
    if model_id:
        front.append(f"model: {model_id}")
    if tools:
        front.append("tools: " + ", ".join(tools))
    if mcps:
        front.append("mcpServers: " + ", ".join(mcps))
    front.append("---")
    return "\n".join(front) + "\n\n" + prompt


def gemini_mcp_servers(servers: dict) -> dict:
    """Renders enabled MCP servers for gemini-extension.json (`mcpServers`)."""
    out: dict[str, dict] = {}
    for key, s in servers.items():
        if s.get("type") == "stdio":
            entry = {"command": s["command"], "args": list(s.get("args") or [])}
            if s.get("env"):
                entry["env"] = dict(s["env"])
            out[key] = entry
        elif s.get("type") == "http":
            out[key] = {"httpUrl": s["url"]}
    return out


def build_gemini_install(cfg: dict, catalog: dict, rep: Report, capabilities: dict | None = None) -> dict | None:
    """Renders the Gemini CLI extension (`~/.gemini/extensions/aidw/`): gemini-extension.json (with contextFileName
    and mcpServers), GEMINI.md, subagents, modes, references and skills."""
    b = build(cfg, catalog, rep, ns="", ref_dir=GEMINI_EXT_DIR / "reference")
    if b is None:
        return None
    resolved, ctx, servers = b["resolved"], b["ctx"], b["servers"]
    gem_models = resolve_provider_models("gemini", cfg, catalog, capabilities, chat_provider="gemini")
    if not gem_models["available"]:
        rep.error(f"Gemini catalog unavailable: {gem_models['reason']}")
        return None
    files: dict[Path, bytes] = {}
    for role, g in b["agents"].items():
        a = resolved[role]
        route = evaluate_route(cfg=cfg, routing=b["routing"], role=role, host="antigravity",
                               chat_provider="gemini", ctx_signals={}, resolved=resolved, provider_info=gem_models)
        if not route["ok"]:
            rep.error(f"Gemini agent {role}: {route['error']}")
            return None
        if route["method"] == "inline":
            files[GEMINI_EXT_DIR / "roles" / f"{a['name']}.md"] = g["prompt"].encode("utf-8")
            continue
        model_id = route["model_id"]
        files[GEMINI_EXT_DIR / "agents" / f"{a['name']}.md"] = render_gemini_subagent(
            role, a, g["meta"], g["prompt"], model_id, ctx, servers).encode("utf-8")
    for name, src in shipped_skills(b).items():
        for f in sorted(src.rglob("*")):
            if f.is_file():
                data = f.read_bytes()
                if f.suffix == ".md":
                    data = data.replace(b"{{root}}", ROOT.as_posix().encode("utf-8"))
                files[GEMINI_EXT_DIR / "skills" / name / f.relative_to(src)] = data
    for mode in MODE_SOURCES:
        if mode not in ("pr-review", "diff"):
            files[GEMINI_EXT_DIR / "modes" / f"{mode}.md"] = mode_file(
                mode, plugin_name(), b, GEMINI_EXT_DIR, provider="claude",
                language=ui_language(cfg)).encode("utf-8")
    for name, r in b["orchestrator_refs"].items():
        files[GEMINI_EXT_DIR / "reference" / f"{name}.md"] = r["content"].encode("utf-8")
    files[GEMINI_EXT_DIR / "GEMINI.md"] = (
        f"<!-- {GENERATED_MARK} install --provider gemini; do not edit. -->\n\n"
        + aidw_skill(plugin_name(), b, GEMINI_EXT_DIR, provider="claude")
    ).encode("utf-8")
    version = f"{PLUGIN_VERSION_BASE}-{sha(b''.join(str(k).encode() + v for k, v in sorted(files.items())))[:10]}"
    ext_manifest = {
        "name": "aidw",
        "version": version,
        "description": "AiDW — orchestrator and specialized agents",
        "contextFileName": "GEMINI.md",
        "mcpServers": gemini_mcp_servers(servers),
    }
    files[GEMINI_EXT_DIR / "gemini-extension.json"] = (json.dumps(ext_manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    return {"files": files, "version": version, "ctx": ctx, "resolved": resolved, "servers": servers}


def remove_empty_gemini_dirs(paths) -> None:
    for d in sorted({Path(k).parent for k in paths}, key=lambda x: -len(x.parts)):
        while d not in (GEMINI_EXT_DIR.parent, GEMINI_HOME) and d.is_dir() and not any(d.iterdir()):
            d.rmdir()
            d = d.parent


def install_gemini(cfg: dict, catalog: dict, dry: bool, force: bool) -> bool:
    """Global install in Gemini CLI: generates the `aidw` extension under ~/.gemini/extensions/aidw/."""
    heading("Global install in Gemini CLI — extension" + (" (dry-run)" if dry else ""))
    rep = Report()
    built = build_gemini_install(cfg, catalog, rep)
    if built is None:
        print("\nFix the errors above and run again.")
        return False
    manifest = checked_manifest(rep)
    if manifest is None:
        return False
    old = manifest.get("gemini", {})
    files = built["files"]
    if not preflight_files(files, old.get("files", {}), force, rep, roots=(GEMINI_EXT_DIR,)):
        return False
    changed = 0
    for path, content in files.items():
        if path.is_file() and path.read_bytes() == content:
            continue
        changed += 1
        if not dry:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    for k in old.get("files", {}):
        if Path(k) not in files and Path(k).is_file():
            changed += 1
            if not dry:
                Path(k).unlink()
    if not dry:
        remove_empty_gemini_dirs(old.get("files", {}))
    agents = sum(1 for k in files if k.parent == GEMINI_EXT_DIR / "agents")
    rep.ok(f"extension aidw {built['version']} in {GEMINI_EXT_DIR}: {agents} agents "
           f"({changed} file(s) {'to change' if dry else 'changed'})")
    if not dry:
        manifest["gemini"] = {"version": built["version"], "files": {str(k): sha(v) for k, v in files.items()}}
        write_if_changed(INSTALL_MANIFEST, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", dry, Report(quiet=True))
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}. In Gemini CLI, open a new session with the aidw extension.")
    return not rep.errors


def uninstall_gemini(dry: bool) -> bool:
    heading("Global uninstall from Gemini CLI" + (" (dry-run)" if dry else ""))
    rep = Report()
    manifest = checked_manifest(rep)
    if manifest is None:
        return False
    old = manifest.get("gemini")
    if not preflight_files({}, (old or {}).get("files", {}), True, rep, roots=(GEMINI_EXT_DIR,)):
        return False
    if not old:
        rep.info("nothing installed by AiDW in Gemini CLI")
        return True
    for k, h in old.get("files", {}).items():
        path = Path(k)
        if not path.is_file():
            continue
        if sha(path.read_bytes()) != h:
            rep.warn(f"{k} was changed outside AiDW; kept")
        elif not dry:
            path.unlink()
    if not dry:
        remove_empty_gemini_dirs(old.get("files", {}))
        manifest.pop("gemini")
        if manifest.get("plugins") or manifest.get("files") or manifest.get("codex"):
            write_if_changed(INSTALL_MANIFEST, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", dry, rep)
        elif INSTALL_MANIFEST.exists():
            INSTALL_MANIFEST.unlink()
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}.")
    return not rep.errors


def check_gemini_install(rep: Report, cfg: dict, catalog: dict) -> None:
    heading("Global install (Gemini CLI — extension)")
    old = load_manifest().get("gemini")
    if not old:
        rep.info("not installed (optional): `python aidw.py install --provider gemini`")
        return
    missing = [k for k in old.get("files", {}) if not Path(k).is_file()]
    check = Report(quiet=True)
    built = build_gemini_install(cfg, catalog, check)
    if built is None:
        rep.warn("Cannot verify Gemini extension: " + "; ".join(check.errors))
        return
    stale = [p for p, c in built["files"].items() if not p.is_file() or p.read_bytes() != c]
    if missing:
        rep.warn(f"{len(missing)} AiDW file(s) disappeared from Gemini extension (e.g. {missing[0]}) — run install")
    elif stale:
        rep.warn(f"Gemini extension is out of date ({len(stale)} file(s), e.g. {stale[0].name}): run "
                 "`python aidw.py install --provider gemini`")
    else:
        rep.ok(f"Gemini extension aidw {old.get('version', '?')} ({len(old.get('files', {}))} files), up to date")
