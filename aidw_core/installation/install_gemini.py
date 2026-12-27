"""Manage the Antigravity plugin and its agents."""

from __future__ import annotations

import json
import re
from pathlib import Path

from aidw_core.config.base import ui_language
from aidw_core.config.catalog import resolve_provider_models
from aidw_core.config.context_data import plugin_name
from aidw_core.config.defaults import (
    CODEX_NS, PLUGIN_GUARD, PLUGIN_VERSION_BASE, READ_ONLY_ROLES,
)
from aidw_core.config.paths import (
    ANTIGRAVITY_PLUGIN_DIR, GEMINI_EXT_DIR, GEMINI_HOME, INSTALL_MANIFEST, MODE_SOURCES, ROOT,
)
from aidw_core.infra.report import Report, heading
from aidw_core.routing.policy import evaluate_route
from aidw_core.installation.install_manifest import checked_manifest, load_manifest, preflight_files
from aidw_core.installation.render import build
from aidw_core.installation.render_runtime import write_if_changed
from aidw_core.installation.render_skills import (
    aidw_skill, guard_skill, list_skill, mode_file, sha, shipped_skills,
)


SKILL_BODY_LIMIT = 24_000  # Antigravity loads only this many bytes of a SKILL.md body and drops the rest in silence


def split_entry_skill(text: str, rules: Path) -> tuple[str, str]:
    """The `aidw` SKILL.md within Antigravity's limit, and the systems, policies and context text that moves to `rules`."""
    cut = min((i for i in (text.find("\n## Systems\n"), text.find("\n# Policies\n")) if i >= 0), default=-1)
    if cut < 0:
        return text, ""
    head, step = text[:cut], "## 2. Start the mode\n\n"
    note = (f"- **Before any orchestrator mode, and again after a compaction, read `{rules.as_posix()}` to its last line** "
            "(in parts, if the tool shows only a part): the systems, the locked actions and this context's own rules. "
            "Do not start the mode without them.\n")
    return head.replace(step, step + note, 1).rstrip() + "\n", "# Systems, policies and context\n" + text[cut:]


def antigravity_skill_copy(text: str, name: str) -> str:
    """SKILL.md for Antigravity: name `aidw-<name>`, the AiDW notice and {{root}} resolved."""
    text = re.sub(r"(?m)^(disable-model-invocation|user-invocable):.*\n", "", guard_skill(text))
    return re.sub(r"(?m)^name:\s*.*$", f"name: {CODEX_NS}{name}", text, count=1)


def render_antigravity_subagent(role: str, a: dict, meta: dict, prompt: str, tier: str) -> str:
    """Antigravity subagent (.md with frontmatter). `model` only takes a tier there: the exact model of the route goes
    in the `Model` of `invoke_subagent`. A wrong tool name can hang the subagent: only the documented ones."""
    tools = ["read_file", "write_file", "run_command", "manage_task"]
    if role not in READ_ONLY_ROLES:
        tools.append("edit_file")
    if role == "researcher":
        tools.append("search_web")
    desc = f"{PLUGIN_GUARD} {meta['description']}"
    return "\n".join([
        "---", f"name: {CODEX_NS}{a['name']}", f"description: {json.dumps(desc, ensure_ascii=False)}",
        "mainAgent: false", "subagent: true", f"model: {'pro' if tier == 'top' else 'flash'}",
        "tools:", *[f"  - {t}" for t in tools], "---"]) + "\n\n" + prompt


def antigravity_mcp_servers(servers: dict) -> dict:
    """Enabled MCP servers for the plugin's mcp_config.json (`mcpServers`)."""
    out: dict[str, dict] = {}
    for key, s in servers.items():
        if s.get("type") == "stdio":
            entry = {"command": s["command"], "args": list(s.get("args") or [])}
            if s.get("env"):
                entry["env"] = dict(s["env"])
            out[key] = entry
        elif s.get("type") == "http":
            out[key] = {"serverUrl": s["url"]}
    return out


def build_gemini_install(cfg: dict, catalog: dict, rep: Report, capabilities: dict | None = None) -> dict | None:
    """Renders the Antigravity plugin (`~/.gemini/config/plugins/aidw/`): plugin.json, mcp_config.json, subagents and
    skills, with the orchestrator's modes, roles and references inside the `aidw` skill."""
    acfg = json.loads(json.dumps(cfg))
    acfg["provider"].update(name="claude", host="antigravity")  # models come from the route, not from this catalog
    acfg["delegation"]["mode"] = "native"
    skills_dir = ANTIGRAVITY_PLUGIN_DIR / "skills"
    entry = skills_dir / "aidw"
    b = build(acfg, catalog, rep, ns=CODEX_NS, ref_dir=entry / "reference")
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
                               chat_provider="gemini", ctx_signals={}, resolved=resolved, provider_info=gem_models,
                               qa_task="automated")
        if not route["ok"]:
            rep.error(f"Gemini agent {role}: {route['error']}")
            return None
        if route["method"] == "inline" or role == "qa":  # QA plans in the chat and runs the automatic part as an agent
            files[entry / "roles" / f"{a['name']}.md"] = g["prompt"].encode("utf-8")
        if route["method"] == "inline":
            continue
        files[ANTIGRAVITY_PLUGIN_DIR / "agents" / f"{CODEX_NS}{a['name']}.md"] = render_antigravity_subagent(
            role, a, g["meta"], g["prompt"], route["effective_tier"]).encode("utf-8")
    for name, src in shipped_skills(b).items():
        for f in sorted(src.rglob("*")):
            if f.is_file():
                data = f.read_bytes()
                if f.name == "SKILL.md":
                    data = antigravity_skill_copy(data.decode("utf-8"), name).encode("utf-8")
                elif f.suffix == ".md":
                    data = data.replace(b"{{root}}", ROOT.as_posix().encode("utf-8"))
                files[skills_dir / f"{CODEX_NS}{name}" / f.relative_to(src)] = data
    language = ui_language(cfg)
    for mode in MODE_SOURCES:
        if mode not in ("pr-review", "diff"):
            files[entry / "modes" / f"{mode}.md"] = mode_file(
                mode, plugin_name(), b, entry, provider="antigravity", language=language).encode("utf-8")
    for name, r in b["orchestrator_refs"].items():
        files[entry / "reference" / f"{name}.md"] = r["content"].encode("utf-8")
    rules = entry / "reference" / "context-rules.md"
    main, moved = split_entry_skill(aidw_skill(plugin_name(), b, entry, provider="antigravity"), rules)
    files[entry / "SKILL.md"] = main.encode("utf-8")
    if moved:
        files[rules] = moved.encode("utf-8")
    files[skills_dir / f"{CODEX_NS}list" / "SKILL.md"] = list_skill(
        plugin_name(), provider="antigravity", language=language).encode("utf-8")
    files[ANTIGRAVITY_PLUGIN_DIR / "mcp_config.json"] = (
        json.dumps({"mcpServers": antigravity_mcp_servers(servers)}, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    for path, data in files.items():
        if path.name == "SKILL.md" and len(data) > SKILL_BODY_LIMIT:
            rep.warn(f"Antigravity loads only {SKILL_BODY_LIMIT} bytes of a skill: {path.parent.name} has {len(data)}")
    version = f"{PLUGIN_VERSION_BASE}-{sha(b''.join(str(k).encode() + v for k, v in sorted(files.items())))[:10]}"
    files[ANTIGRAVITY_PLUGIN_DIR / "plugin.json"] = (json.dumps({
        "name": "aidw", "version": version, "description": "AiDW: orchestrator and specialized agents",
    }, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    return {"files": files, "version": version, "ctx": ctx, "resolved": resolved, "servers": servers}


def remove_empty_gemini_dirs(paths) -> None:
    for d in sorted({Path(k).parent for k in paths}, key=lambda x: -len(x.parts)):
        while d not in (ANTIGRAVITY_PLUGIN_DIR.parent, GEMINI_EXT_DIR.parent, GEMINI_HOME) and d.is_dir() and not any(d.iterdir()):
            d.rmdir()
            d = d.parent


def install_gemini(cfg: dict, catalog: dict, dry: bool, force: bool) -> bool:
    """Global install in Antigravity: the `aidw` plugin under ~/.gemini/config/plugins/aidw/. The files of the old Gemini
    CLI extension, which Antigravity never read, are removed through the manifest."""
    heading("Global install in Antigravity — plugin" + (" (dry-run)" if dry else ""))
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
    if not preflight_files(files, old.get("files", {}), force, rep, roots=(ANTIGRAVITY_PLUGIN_DIR, GEMINI_EXT_DIR)):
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
    agents = sum(1 for k in files if k.parent == ANTIGRAVITY_PLUGIN_DIR / "agents")
    rep.ok(f"plugin aidw {built['version']} in {ANTIGRAVITY_PLUGIN_DIR}: {agents} agents "
           f"({changed} file(s) {'to change' if dry else 'changed'})")
    if not dry:
        manifest["gemini"] = {"version": built["version"], "files": {str(k): sha(v) for k, v in files.items()}}
        write_if_changed(INSTALL_MANIFEST, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", dry, Report(quiet=True))
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}. In Antigravity, open a new chat and call /aidw <demand or text>.")
    return not rep.errors


def uninstall_gemini(dry: bool) -> bool:
    heading("Global uninstall from Antigravity" + (" (dry-run)" if dry else ""))
    rep = Report()
    manifest = checked_manifest(rep)
    if manifest is None:
        return False
    old = manifest.get("gemini")
    if not preflight_files({}, (old or {}).get("files", {}), True, rep, roots=(ANTIGRAVITY_PLUGIN_DIR, GEMINI_EXT_DIR)):
        return False
    if not old:
        rep.info("nothing installed by AiDW in Antigravity")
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
    heading("Global install (Antigravity — plugin)")
    old = load_manifest().get("gemini")
    if not old:
        rep.info("not installed (optional): `python aidw.py install --provider antigravity`")
        return
    missing = [k for k in old.get("files", {}) if not Path(k).is_file()]
    check = Report(quiet=True)
    built = build_gemini_install(cfg, catalog, check)
    if built is None:
        rep.warn("Cannot verify the Antigravity plugin: " + "; ".join(check.errors))
        return
    stale = [p for p, c in built["files"].items() if not p.is_file() or p.read_bytes() != c]
    if missing:
        rep.warn(f"{len(missing)} AiDW file(s) disappeared from the Antigravity plugin (e.g. {missing[0]}) — run install")
    elif stale:
        rep.warn(f"the Antigravity plugin is out of date ({len(stale)} file(s), e.g. {stale[0].name}): run "
                 "`python aidw.py install --provider antigravity`")
    else:
        rep.ok(f"Antigravity plugin aidw {old.get('version', '?')} ({len(old.get('files', {}))} files), up to date")
