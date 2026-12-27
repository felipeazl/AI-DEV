"""Render agent prompts, tool policies and provider-specific agent definitions."""

from __future__ import annotations

import json
import re
from pathlib import Path

from aidw_core.config.defaults import GENERATED_MARK, ORCHESTRATOR, PLUGIN_GUARD
from aidw_core.config.paths import AGENTS_DIR, ROOT, SKILLS_DIR
from aidw_core.config.base import prompt_host
from aidw_core.config.context_data import context_files, csv_field, policy_files, read_frontmatter, systems_mode
from aidw_core.config.serialization import toml_value
from aidw_core.infra.report import model_tag, rel
from aidw_core.installation.render_mcp import mcp_agent_section, mcp_for_role
from aidw_core.installation.render_sections import (
    Templater, aidw_command, context_runtime_lines, language_lines, reference_section, runtime_lines, skills_section,
    systems_section,
)


def final_message_reminder(body: str) -> str:
    """Closing of the definition: the output JSON sits hundreds of lines before the end (policies, context) and the
    smaller model forgets the format; repeating it at the end, with the role's states, holds the last message
    (smoke test of 2026-11-04)."""
    m = re.search(r'"state":\s*"([^"]+)"', body)
    states = ", ".join(f"`{s.strip()}`" for s in m.group(1).split("|")) if m else ""
    which = f", with `state` one of {states}" if states else ", with its `state`"
    return ("# FINAL MESSAGE\n\nEnd with the JSON block of your OUTPUT and nothing else — no text before or after "
            f"it{which}. A final message without that JSON is a failed run.")


def render_agent(role: str, a: dict, cfg: dict, ctx: dict | None, tpl: Templater, servers: dict,
                 skills: dict, routing: dict, ns: str = "", part: str = "") -> tuple[dict, str]:
    """(frontmatter, markdown) of the agent's definition — the same for Claude and Codex. `part="core"`: the neutral
    agent of the Claude plugin, whose context comes from the SubagentStart hook (`render_agent_context`)."""
    core = part == "core"
    source = AGENTS_DIR / role / "AGENT.md"
    meta, body = read_frontmatter(source)
    provider = prompt_host(cfg)
    orch = tpl.names[ORCHESTRATOR]
    sources = [source, *policy_files(ctx, role), *context_files(ctx, role)]
    cmd = "install" if ns else "apply"
    mode = systems_mode(ctx, role)
    parts = [
        f"<!-- {GENERATED_MARK} {cmd} from: {', '.join(rel(s) for s in sources)}.\n"
        f"     Do not edit: change the sources and run `python aidw.py {cmd}`. -->",
        tpl.render(body.strip(), source),
        "\n".join(["## Runtime", "",
                   f"- You are `{a['name']}` — {a['display']} (role `{role}`), a sub-agent of "
                   f"`{orch}`: one task per run, and you cannot talk to the user. Questions and approvals "
                   "go back to the orchestrator in your final JSON.",
                   ("- Model and effort: the ones the orchestrator chose for this task."
                    if provider == "antigravity" else
                    f"- Model: {a['model']['name']} (`{model_tag(a['model'])}`). The orchestrator chose "
                    "the effort of this task."),
                   *(["- Max retries: 3 attempts at the same failing step (a build, a test); then stop and report "
                      "the failure `state` of your OUTPUT"] if role in ("coder", "qa") else []),
                   "- Your final message is the JSON block of your OUTPUT and nothing else: the orchestrator "
                   "only receives that; the details go in the report or the files the JSON names.",
                   *([f"- **Context rules:** the project folders, the state folder, the language, the systems and the "
                      f"team's rules come at the start of your conversation (*AiDW context rules*), as text or as a "
                      f"file to read whole before anything else. They are part of this definition and win over it "
                      f"when they are stricter. If they did not come, run `{aidw_command(True)} session rules --role "
                      f"{role}` and follow what it prints.",
                      f"- AiDW root: `{ROOT.as_posix()}`"] if core else runtime_lines(cfg, ctx))]),
        skills_section(a["skills"], skills, provider, a["preload"], ns),
        mcp_agent_section(servers, role),
        systems_section(ctx, detailed=mode == "full") if mode != "none" else "",
        reference_section(ctx, role),
        "# POLICIES",
        *[tpl.include(p) for p in policy_files(ctx, role)],
    ]
    parts = [x for x in parts if x]
    if context_files(ctx, role):
        parts.append(f"# CONTEXT: {ctx['description']}")
        parts += [tpl.include(p) for p in context_files(ctx, role)]
    parts.append(final_message_reminder(body))
    description = tpl.render(meta.get("description", a["display"]), source)
    return {**meta, "description": description}, "\n\n".join(parts) + "\n"


def render_agent_context(role: str, a: dict, cfg: dict, ctx: dict | None, tpl: Templater, skills: dict,
                         ns: str, rules_dir: Path) -> str:
    """The context's part of a neutral agent: run-time lines, the context's skills, references, policies and rules.
    The systems come last, added by the hook: only the demand's."""
    own = {n: d for n, d in skills.items() if SKILLS_DIR not in d.parents}
    parts = ["\n".join(["## Runtime (context)", "", *context_runtime_lines(cfg, ctx), *language_lines(cfg, ctx)]),
             skills_section([n for n in a["skills"] if n in own], own, prompt_host(cfg), ns=ns, rules_dir=rules_dir)]
    if ctx:
        policies = [p for p in policy_files(ctx, role) if ctx["dir"] in p.parents]
        parts += [reference_section(ctx, role), *(["# CONTEXT POLICIES"] if policies else []),
                  *[tpl.include(p) for p in policies]]
        if context_files(ctx, role):
            parts += [f"# CONTEXT: {ctx['description']}", *[tpl.include(p) for p in context_files(ctx, role)]]
        for name in a["preload"]:
            if name in own:
                parts.append(tpl.include(own[name] / "SKILL.md"))
        if systems_mode(ctx, role) != "none":
            parts.append(systems_section(ctx, detailed="intro"))
    return "\n\n".join(x for x in parts if x) + "\n"


def claude_agent_entry(role: str, meta: dict, prompt: str, ctx: dict | None, servers: dict,
                       preload: list[str] | None = None) -> dict:
    entry: dict = {"description": meta["description"], "prompt": prompt}
    if preload:
        entry["skills"] = list(preload)  # --agents accepts the same field as the frontmatter
    tools = csv_field(meta.get("tools", ""))
    if tools:
        mcp = [*mcp_for_role(servers, role), *(ctx.get("required_mcp", []) if ctx else [])]
        entry["tools"] = list(dict.fromkeys([*tools, *[f"mcp__{k}" for k in mcp]]))
    disallowed = csv_field(meta.get("disallowedTools", ""))
    ctx_agent = ctx.get("agents", {}).get(role, {}) if ctx else {}
    disallowed += [t for t in ctx_agent.get("disallowed_tools", []) if t not in disallowed]
    if disallowed:
        entry["disallowedTools"] = disallowed
    return entry


def agent_tool_policy(role: str, meta: dict, prompt: str, ctx: dict | None, servers: dict) -> dict:
    """MCPs the agent may use (None = no list: all) and blocked MCP tools. Claude enforces this through the
    subagent's `tools`/`disallowedTools` and the guard (hook of the `aidw` plugin) checks again. On Codex there is
    no per-agent MCP limit nor guard: the install there is agents and skills only (docs/claude-and-codex.md)."""
    entry = claude_agent_entry(role, meta, prompt, ctx, servers)
    mcp = sorted({t[5:].split("__")[0] for t in entry.get("tools", []) if t.startswith("mcp__")})
    return {"mcp": mcp if entry.get("tools") else None,
            "deny_tools": [t for t in entry.get("disallowedTools", []) if t.startswith("mcp__")]}


def render_claude_subagent(role: str, a: dict, meta: dict, prompt: str, effort: str, name: str,
                           ctx: dict | None, servers: dict, model: dict | None = None, ns: str = "",
                           guard: str = "") -> str:
    model = model or a["model"]
    entry = claude_agent_entry(role, meta, prompt, ctx, servers)
    description = meta["description"]
    # Variants: one-line description. The orchestrator picks them from the Agents and effort table, and the list
    # of agents with their descriptions goes into every session (the full description stays only on the base agent).
    if model["key"] != a["model"]["key"]:
        description = (f"{a['display']} with {model['name']}, effort {effort or '—'}: same role as "
                       f"{ns}{a['name']}. Only for the exception in the Agents and effort table.")
        prompt = prompt.replace(f"- Model: {a['model']['name']} (`{model_tag(a['model'])}`).",
                                f"- Model: {model['name']} (`{model_tag(model)}`).")
    elif name != a["name"]:
        description = (f"{a['display']}, effort {effort}: same role as {ns}{a['name']}. "
                       "Only for the exception in the Agents and effort table.")
    if guard:
        description = f"{guard} {description}"
    front = ["---", f"name: {name}", f"description: {json.dumps(description, ensure_ascii=False)}",
             f"model: {model.get('alias') or model['model_id']}"]
    if effort:
        front.append(f"effort: {effort}")
    front.append("omitClaudeMd: true")
    if a["preload"]:
        front += ["skills:", *[f"  - {ns}{x}" for x in a["preload"]]]
    if entry.get("tools"):
        front.append("tools: " + ", ".join(entry["tools"]))
    if entry.get("disallowedTools"):
        front.append("disallowedTools: " + ", ".join(entry["disallowedTools"]))
    reserved = {"name", "description", "model", "effort", "skills", "omitClaudeMd", "tools", "disallowedTools"}
    front += [f"{k}: {v}" for k, v in meta.items() if k not in reserved]
    front.append("---")
    return "\n".join(front) + "\n\n" + prompt


def render_codex_role(a: dict, meta: dict, prompt: str, name: str = "", model: dict | None = None,
                      effort: str | None = None, ns: str = "") -> str:
    """Render the model and supported effort for a native Codex role."""
    name = name or a["name"]
    model = model or a["model"]
    effort = a["effort"] if effort is None else effort
    description = meta["description"]
    if name != a["name"]:
        guard = f"{PLUGIN_GUARD} " if description.startswith(PLUGIN_GUARD) else ""
        description = (f"{guard}{a['display']} with {model['name']}, effort {effort or '—'}: same role as "
                       f"{ns}{a['name']}. Only for the exception in the Agents and effort table.")
    lines = [f"# {GENERATED_MARK} apply — do not edit; change the sources and run `python aidw.py apply`.",
             f"name = {toml_value(ns + name)}",
             f"description = {toml_value(description)}",
             f"model = {toml_value(model['model_id'])}"]
    if effort:
        lines.append(f"model_reasoning_effort = {toml_value(effort)}")
    lines.append("developer_instructions = " + toml_value(prompt))
    return "\n".join(lines) + "\n"
