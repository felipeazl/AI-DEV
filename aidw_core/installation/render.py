"""Coordinate in-memory builds, plugin assembly and runtime updates. Preserve existing imports."""

from __future__ import annotations

import json
from pathlib import Path

from aidw_core.config.defaults import (
    MARKETPLACE_NAME, MODS_PLUGIN, ORCHESTRATOR, PLUGIN_GUARD, PLUGIN_VERSION_BASE,
)
from aidw_core.config.paths import CONFIG_STATE_FILE, GUARD_SCRIPT, MARKETPLACE_DIR, MODE_SOURCES, MODS_DIR, ROOT
from aidw_core.config.agents import attach_variants, resolve
from aidw_core.config.base import check_execution, check_review, check_verify, ui_language
from aidw_core.config.context_data import available_skills, load_context, plugin_name, systems_mode
from aidw_core.config.store import config_hints, save_config_state, state_active_context
from aidw_core.routing.config import load_routing
from aidw_core.infra.report import Report, heading, rel
from aidw_core.installation.render_agents import (
    agent_tool_policy, claude_agent_entry, final_message_reminder, render_agent, render_agent_context,
    render_claude_subagent, render_codex_role,
)
from aidw_core.installation.context_rules import (
    context_folder, context_rules, for_context, installed_contexts, neutral_tools, sync_context_rules,
)
from aidw_core.installation.render_delegation import (
    cross_provider_delegation_section, delegation_section, effort_table, explore_line,
    headless_delegation_section, record_hint, t3_demand_steps, variant_cells,
)
from aidw_core.installation.render_mcp import (
    codex_mcp_table, mcp_agent_section, mcp_for_role, mcp_orchestrator_section, resolve_mcp,
)
from aidw_core.installation.render_orchestrator import (
    mode_source, orchestrator_reference_section, orchestrator_references, render_mode,
    render_orchestrator_common, team_section,
)
from aidw_core.installation.render_runtime import (
    expand_git_ask, merge_list, previous_runtime, remove_generated, remove_mcp_json_entries,
    remove_project_mode, sync_claude_settings, runtime_data, sync_generated_dir, sync_skill_links, write_if_changed,
    write_runtime,
)
from aidw_core.installation.render_sections import (
    GEN_REF_DIR, Templater, aidw_command, check_external_steps, check_votes, check_workflows,
    language_lines, reference_section, runtime_lines, skills_section, systems_section, workflow_files,
    workflows_section,
)
from aidw_core.installation.render_skills import (
    aidw_skill, diff_mode, entry_commands, guard_skill, host_commands, is_admin_skill, list_skill,
    mode_file, mode_rows, sha, shipped_skills, skill_modes, suggest_mode,
)


def build(cfg: dict, catalog: dict, rep: Report, ns: str = "", ref_dir: Path = GEN_REF_DIR, rules_dir: Path | None = None,
          part: str = "") -> dict | None:
    """Validates and renders everything in memory (nothing is written). `rules_dir`: the context's package, for a chat
    on the neutral plugin; `part="core"`: the plugin's own agents, without a context."""
    ctx = load_context(cfg, rep)
    skills = available_skills(ctx, rep)
    resolved = resolve(cfg, catalog, ctx, skills, rep)
    routing = load_routing(rep, ctx)
    check_execution(cfg, rep)
    check_review(cfg, rep)
    check_verify(cfg, rep)
    if not resolved:
        return None
    attach_variants(resolved, routing, catalog, rep)
    check_workflows(resolved, skills, ctx, rep)
    servers = resolve_mcp(cfg, rep)
    if rep.errors:
        return None
    tpl = Templater(resolved, ctx, rep, ns)
    agents = {}
    for role, a in resolved.items():
        if role != ORCHESTRATOR and a["enabled"]:
            meta, prompt = render_agent(role, a, cfg, ctx, tpl, servers, skills, routing, ns, part)
            agents[role] = {"meta": meta, "prompt": prompt}
            if rules_dir:
                agents[role] |= {"systems": systems_mode(ctx, role) if ctx else "none",
                                 "context_prompt": render_agent_context(role, a, cfg, ctx, tpl, skills, ns, rules_dir)}
    refs = orchestrator_references(ctx, tpl)
    common_md = render_orchestrator_common(resolved, cfg, ctx, tpl, skills, refs, ns, rules_dir)
    modes = {}
    for m, path in MODE_SOURCES.items():
        if path is not None:
            meta, intro, _ = mode_source(path)
            modes[m] = {**meta, "intro": tpl.render(intro, path),
                        "md": "" if meta.get("base") else
                        render_mode(m, resolved, cfg, ctx, tpl, servers, routing, refs, ns, ref_dir)}
    if rep.errors:
        return None
    # `orchestrator_md`: all that `go` gets (its mode and the shared part), in one text
    return {"ctx": ctx, "skills": skills, "resolved": resolved, "routing": routing, "servers": servers,
            "agents": agents, "common_md": common_md, "modes": modes,
            "orchestrator_md": modes["go"]["md"] + "\n" + common_md, "orchestrator_refs": refs}


def native_plugin(cfg: dict) -> bool:
    return cfg["provider"]["name"] == "claude" and cfg["delegation"]["mode"] == "native"


def build_context_rules(cfg: dict, catalog: dict, rep: Report) -> dict[str, dict[str, bytes]] | None:
    """{context ("" = none): its package}, for every context of this machine. An error in the default one stops the
    install; another one is only left out, with a warning."""
    packages = {}
    for name in installed_contexts(cfg, rep):
        default = name == cfg["context"]["active"]
        chosen, folder = for_context(cfg, name), context_folder(name)
        check = rep if default else Report(quiet=True)
        chat = build(chosen, catalog, check, ns=f"{plugin_name()}:", ref_dir=folder / "reference", rules_dir=folder)
        workers = build(chosen, catalog, Report(quiet=True))
        if chat is None or workers is None:
            if default:
                return None
            rep.warn(f"context {name or 'none'} left out: {'; '.join(check.errors[:2])}")
            continue
        packages[name] = context_rules(chosen, plugin_name(), chat, workers, runtime_data(chosen, workers))
    return packages


def sync_runtime(cfg: dict, catalog: dict, dry: bool, rep: Report) -> bool:
    """Validates the configuration and writes the run-time state (write_runtime); also cleans up the old project
    mode and records the active context in state/config.json when an older config still held it."""
    for hint in config_hints(catalog):
        rep.info(f"config: {hint}")
    prev = previous_runtime()
    b = build(cfg, catalog, rep)
    if b is None:
        return False
    ctx = b["ctx"]
    rep.ok(f"valid configuration · provider {cfg['provider']['name']} · delegation {cfg['delegation']['mode']} · "
           f"profile {cfg['execution']['profile']}" + (f" · context {ctx['name']}" if ctx else ""))
    if native_plugin(cfg):
        packages = build_context_rules(cfg, catalog, rep)
        if packages is None:
            return False
        sync_context_rules(packages, dry, rep)
    write_runtime(cfg, b, dry, rep)
    remove_project_mode(prev, dry, rep)
    if state_active_context() is None:
        if dry:
            rep.info(f"(dry-run) record the active context ({cfg['context']['active'] or 'none'}) in "
                     f"{rel(CONFIG_STATE_FILE)}")
        else:
            save_config_state(cfg)
            rep.ok(f"active context ({cfg['context']['active'] or 'none'}) recorded in {rel(CONFIG_STATE_FILE)}")
    return True


def apply(cfg: dict, catalog: dict, dry: bool, next_hint: bool = True) -> bool:
    """Validates aidw.config.toml, the context and every prompt, and writes only the run-time state under .aidw/
    (sync_runtime). It no longer generates a chat environment at the root: the product is the plugin (`install`)
    and the Codex global install (`install --provider codex`)."""
    heading("Validating configuration" + (" (dry-run)" if dry else ""))
    rep = Report()
    if not sync_runtime(cfg, catalog, dry, rep):
        print("\nFix the errors above and run again.")
        return False
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}"
          f"{f' with {len(rep.warnings)} warning(s)' if rep.warnings else ''}."
          + (" Next: `python aidw.py install` (and `--provider codex` for Codex), then a new chat." if next_hint else ""))
    return True


def build_plugin(cfg: dict, catalog: dict, rep: Report) -> dict | None:
    """Renders the local marketplace with the `aidw` plugin: {relative path: bytes}. The plugin is neutral: the rules
    of each context are in `.aidw/contexts/` (`sync_runtime`), chosen per demand."""
    if cfg["provider"]["name"] != "claude":
        rep.error("the plugin install is Claude's; for Codex use `install --provider codex` (agents and skills)")
        return None
    if cfg["delegation"]["mode"] != "native":
        rep.error('the global install uses native subagents: use [delegation] mode = "native" (headless stays '
                  "only as the executor, `aidw.py delegate`, whose inputs `apply` writes under .aidw/)")
        return None
    ctx = load_context(cfg, rep)
    plugin = plugin_name(ctx)
    base = f"plugins/{plugin}"
    plugin_dir = MARKETPLACE_DIR / base
    default = build(cfg, catalog, rep, ns=f"{plugin}:", ref_dir=context_folder(cfg["context"]["active"]) / "reference")
    b = build(for_context(cfg, ""), catalog, rep, ns=f"{plugin}:", part="core") if default else None
    if b is None:
        return None
    resolved, ctx = b["resolved"], default["ctx"]
    contexts = installed_contexts(cfg, Report(quiet=True))
    tools, guarded = neutral_tools(contexts, [r for r in resolved if r != ORCHESTRATOR])
    files: dict[str, bytes] = {}

    def put(rel_path: str, text: str) -> None:
        files[rel_path] = text.encode("utf-8")

    for role, g in b["agents"].items():
        a = resolved[role]
        put(f"{base}/agents/{a['name']}.md",
            render_claude_subagent(role, a, g["meta"], g["prompt"], a["effort"], a["name"], tools, b["servers"],
                                   a["model"], ns=f"{plugin}:", guard=PLUGIN_GUARD))
    for name, src in shipped_skills(b).items():
        for f in sorted(src.rglob("*")):
            if f.is_file():
                data = f.read_bytes()
                if f.name == "SKILL.md":
                    data = guard_skill(data.decode("utf-8")).encode("utf-8")
                elif f.suffix == ".md":  # skill references (e.g. context/references/*.md) also use {{root}}
                    data = data.replace(b"{{root}}", ROOT.as_posix().encode("utf-8"))
                files[f"{base}/skills/{name}/{f.relative_to(src).as_posix()}"] = data
    skill_dir = plugin_dir / "skills" / "aidw"
    put(f"{base}/skills/aidw/SKILL.md", aidw_skill(plugin, b, skill_dir))
    for mode in ("exit", "diff"):  # the orchestrator modes come from the context's package
        put(f"{base}/skills/aidw/modes/{mode}.md", mode_file(mode, plugin, b, skill_dir, language=ui_language(cfg)))
    put(f"{base}/skills/list/SKILL.md", list_skill(plugin, language=ui_language(cfg)))
    py = f'python "{ROOT.as_posix()}/aidw.py"'
    put(f"{base}/hooks/hooks.json", json.dumps({"hooks": {
        "PreToolUse": [{"matcher": "|".join(["Edit|Write|MultiEdit|NotebookEdit|Bash|PowerShell", *guarded]),
                        "hooks": [{"type": "command", "command": f'python "{GUARD_SCRIPT.as_posix()}"'}]}],
        "SubagentStart": [{"matcher": f"^{plugin}:.*$",
                           "hooks": [{"type": "command", "command": f'python "{GUARD_SCRIPT.as_posix()}"'}]}],
        "UserPromptSubmit": [{"hooks": [{"type": "command", "command": f'python "{GUARD_SCRIPT.as_posix()}"'}]}],
        "SessionStart": [{"matcher": "startup|compact|resume",
                          "hooks": [{"type": "command", "command": f'python "{GUARD_SCRIPT.as_posix()}"'}]}],
        "StopFailure": [{"matcher": "rate_limit|billing_error|server_error",
                         "hooks": [{"type": "command", "command": f'python "{GUARD_SCRIPT.as_posix()}"'}]}],
        "PreCompact": [{"hooks": [{"type": "command", "command": f'python "{GUARD_SCRIPT.as_posix()}"'}]}],
        "WorktreeCreate": [{"hooks": [{"type": "command", "command": f"{py} worktree hook-create"}]}],
        "WorktreeRemove": [{"hooks": [{"type": "command", "command": f"{py} worktree hook-remove"}]}],
    }}, indent=2, ensure_ascii=False) + "\n")
    version = f"{PLUGIN_VERSION_BASE}-{sha(b''.join(k.encode() + v for k, v in sorted(files.items())))[:10]}"
    description = "AiDW — orchestrator and specialized agents"
    put(f"{base}/.claude-plugin/plugin.json", json.dumps(
        {"name": plugin, "version": version, "description": description, "author": {"name": "AiDW"}},
        indent=2, ensure_ascii=False) + "\n")
    entries = [{"name": plugin, "source": f"./{base}", "description": description}]
    mods = build_mods(files)
    if mods:
        entries.insert(0, {"name": MODS_PLUGIN, "source": f"./plugins/{MODS_PLUGIN}",
                           "description": mods["description"]})
    put(".claude-plugin/marketplace.json", json.dumps(
        {"name": MARKETPLACE_NAME, "owner": {"name": "AiDW"},
         "description": "Plugins generated by AiDW on this machine (python aidw.py install).",
         "plugins": entries},
        indent=2, ensure_ascii=False) + "\n")
    return {"plugin": plugin, "version": version, "files": files, "ctx": ctx, "contexts": contexts,
            "build": default, "mods": mods}


def build_mods(files: dict[str, bytes]) -> dict | None:
    """Copies the mods plugin (`mods/aidw-mods`, Claude Code only) to the marketplace: the code as is, without the
    tests, and plugin.json with a content-based version and this machine's AiDW root. None when there are no mods."""
    src = MODS_DIR / MODS_PLUGIN
    manifest_file = src / ".claude-plugin" / "plugin.json"
    if not manifest_file.is_file():
        return None
    base = f"plugins/{MODS_PLUGIN}"
    own: dict[str, bytes] = {}
    for f in sorted(src.rglob("*")):
        rel_path = f.relative_to(src).as_posix()
        if (not f.is_file() or rel_path.startswith(("tests/", ".claude-plugin/")) or "node_modules" in f.parts
                or f.name == "tsconfig.json"):
            continue
        own[f"{base}/{rel_path}"] = f.read_bytes()
    meta = json.loads(manifest_file.read_text(encoding="utf-8"))
    meta.setdefault("userConfig", {}).setdefault("aidwRoot", {"type": "string", "title": "AiDW root"})
    meta["userConfig"]["aidwRoot"]["default"] = ROOT.as_posix()
    content = b"".join(k.encode() + v for k, v in sorted(own.items())) + json.dumps(meta, sort_keys=True).encode()
    meta["version"] = f"{meta.get('version', '0.1.0')}-{sha(content)[:10]}"
    own[f"{base}/.claude-plugin/plugin.json"] = (json.dumps(meta, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    files.update(own)
    return {"plugin": MODS_PLUGIN, "version": meta["version"], "description": meta.get("description", "")}
