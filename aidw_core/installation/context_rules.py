"""Write each context's rules under `.aidw/contexts/<name>/`, chosen per demand; the `aidw` plugin stays neutral.

`no-context/` is the package of a demand without a context: only the run-time lines (state folder, language).
- `orchestrator.md`, `modes/<mode>.md`, `reference/`: what the orchestrator reads (`session bind` prints the paths).
- `agents/<role>.md`: the context's part of the agent, delivered by the SubagentStart hook (`aidw_guard.py`).
- `systems/<key>.md` and `systems.json`: one file per system; the hook adds only the ones of the demand.
- `skills/`: the context's own skills, read by path.
- `workers/` and `claude-agents.json`: whole definitions, for the CLI workers (`aidw.py delegate`).
- `runtime.json`: read by the guard and the mods."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from aidw_core.config.base import ui_language
from aidw_core.config.context_data import list_contexts, load_context
from aidw_core.config.defaults import ORCHESTRATOR
from aidw_core.config.paths import CONTEXT_RULES_DIR, MODE_SOURCES, NO_CONTEXT, ROOT, SKILLS_DIR
from aidw_core.infra.report import Report
from aidw_core.installation.render_agents import claude_agent_entry
from aidw_core.installation.render_sections import system_text
from aidw_core.installation.render_skills import mode_file, skill_modes


def context_folder(name: str | None) -> Path:
    return CONTEXT_RULES_DIR / (name or NO_CONTEXT)


def for_context(cfg: dict, name: str) -> dict:
    chosen = copy.deepcopy(cfg)
    chosen["context"]["active"] = name
    return chosen


def installed_contexts(cfg: dict, rep: Report) -> dict[str, dict | None]:
    """{name: context} of every context that loads, "" (none) first. The default one reports its own errors in the
    build; another one that does not load is only left out, with a warning."""
    found: dict[str, dict | None] = {"": None}
    for name in list_contexts():
        check = Report(quiet=True)
        try:
            ctx = load_context(for_context(cfg, name), check)
        except (OSError, ValueError, SystemExit) as error:
            ctx, check.errors = None, [str(error)]
        if ctx and not check.errors:
            found[name] = ctx
        elif name != cfg["context"]["active"]:
            rep.warn(f"context {name} left out: {check.errors[0]}")
    return found


def neutral_tools(contexts: dict[str, dict | None], roles: list[str]) -> tuple[dict, list[str]]:
    """The tools of the neutral agents. They may use every context's MCPs, and keep in their definition the blocks of
    all the contexts that use that MCP; a block that only some of them have is the guard's (second value), which
    knows the session's context."""
    active = [c for c in contexts.values() if c]
    common: dict[str, dict] = {}
    guarded: set[str] = set()
    for role in roles:
        denied = {c["name"]: set(c.get("agents", {}).get(role, {}).get("disallowed_tools", [])) for c in active}
        keep = []
        for tool in sorted(set().union(*denied.values())):
            server = tool.split("__")[1] if tool.startswith("mcp__") and tool.count("__") >= 2 else ""
            users = [c["name"] for c in active if server and server in c.get("required_mcp", [])]
            if users and all(tool in denied[n] for n in users):
                keep.append(tool)
            else:
                guarded.add(tool)
        common[role] = {"disallowed_tools": keep}
    servers = sorted({s for c in active for s in c.get("required_mcp", [])})
    return {"required_mcp": servers, "agents": common}, sorted(guarded)


def own_skills(b: dict) -> dict[str, Path]:
    """The context's skills (not the core's), by name."""
    return {n: d for n, d in b["skills"].items() if SKILLS_DIR not in d.parents}


def context_rules(cfg: dict, plugin: str, b: dict, workers: dict, runtime: dict) -> dict[str, bytes]:
    """{path inside the context's folder: content}. `b` is the build for the chat (namespaced) and `workers`, the one
    for the CLI workers."""
    ctx = b["ctx"]
    folder = context_folder(ctx["name"] if ctx else None)
    files: dict[str, bytes] = {}

    def put(path: str, text: str) -> None:
        files[path] = text.encode("utf-8")

    put("orchestrator.md", b["common_md"].strip() + "\n")
    for mode in MODE_SOURCES:
        if mode in b["modes"]:
            put(f"modes/{mode}.md", mode_file(mode, plugin, b, folder, language=ui_language(cfg),
                                              shared=folder / "orchestrator.md"))
    for name, r in b["orchestrator_refs"].items():
        put(f"reference/{name}.md", r["content"])
    for role, g in b["agents"].items():
        put(f"agents/{role}.md", g["context_prompt"])
    systems = (ctx or {}).get("systems", {})
    for key in systems:
        put(f"systems/{key}.md", system_text(ctx, key) + "\n")
    put("systems.json", json.dumps({k: {"name": s.get("name", k), "repos": s.get("repos", [])}
                                    for k, s in systems.items()}, indent=2, ensure_ascii=False) + "\n")
    skills = own_skills(b)
    for name, src in skills.items():
        for f in sorted(src.rglob("*")):
            if f.is_file():
                data = f.read_bytes()
                if f.suffix == ".md":
                    data = data.replace(b"{{root}}", ROOT.as_posix().encode("utf-8"))
                files[f"skills/{name}/{f.relative_to(src).as_posix()}"] = data
    resolved = workers["resolved"]
    for role, g in workers["agents"].items():
        put(f"workers/{resolved[role]['name']}.md", g["prompt"])
    put("claude-agents.json", json.dumps(
        {resolved[r]["name"]: claude_agent_entry(r, g["meta"], g["prompt"], ctx, workers["servers"],
                                                 resolved[r]["preload"]) for r, g in workers["agents"].items()},
        indent=2, ensure_ascii=False) + "\n")
    used = {n for r, a in b["resolved"].items() if a["enabled"] or r == ORCHESTRATOR for n in a["skills"]}
    modes = {n: {**m, "path": (folder / "skills" / n / "SKILL.md").as_posix()}
             for n, m in skill_modes({n: d for n, d in skills.items() if n in used}).items()}
    put("runtime.json", json.dumps({
        **runtime, "modes": modes, "systems_by_role": {r: g["systems"] for r, g in b["agents"].items()},
        "disallowed": {r: (ctx or {}).get("agents", {}).get(r, {}).get("disallowed_tools", []) for r in b["agents"]},
    }, indent=2, ensure_ascii=False) + "\n")
    return files


def sync_context_rules(packages: dict[str, dict[str, bytes]], dry: bool, rep: Report) -> None:
    """Writes the packages and removes what is left of older ones (the folder is AiDW's own)."""
    wanted = {CONTEXT_RULES_DIR / (name or NO_CONTEXT) / path: content
              for name, files in packages.items() for path, content in files.items()}
    changed = [p for p, content in wanted.items() if not p.is_file() or p.read_bytes() != content]
    stale = [p for p in CONTEXT_RULES_DIR.rglob("*") if p.is_file() and p not in wanted] \
        if CONTEXT_RULES_DIR.is_dir() else []
    label = ", ".join(name or NO_CONTEXT for name in packages)
    if not changed and not [p for p in stale if "composed" not in p.parts]:
        return
    if dry:
        rep.info(f"(dry-run) update the rules of the contexts: {label}")
        return
    for path in changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(wanted[path])
    for path in stale:  # `composed/` too: the hook writes it again from the new rules
        path.unlink(missing_ok=True)
    for folder in sorted((p for p in CONTEXT_RULES_DIR.rglob("*") if p.is_dir()), reverse=True):
        if not any(folder.iterdir()):
            folder.rmdir()
    rep.ok(f"updated the rules of the contexts: {label}")
