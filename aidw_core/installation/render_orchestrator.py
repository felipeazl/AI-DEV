"""Assemble orchestrator references, shared instructions and mode prompts."""

from __future__ import annotations

import re
from pathlib import Path

from aidw_core.config.defaults import CODEX_SUBAGENT_GUARD, GENERATED_MARK, ORCHESTRATOR
from aidw_core.config.paths import GEN_AGENTS_DIR, MODE_SOURCES, ORCH_REF_DIR
from aidw_core.config.base import prompt_host
from aidw_core.config.context_data import (
    context_files, csv_field, orchestrator_policy_refs, policy_files, read_frontmatter,
)
from aidw_core.routing.config import routing_rules_table
from aidw_core.infra.report import model_label, model_tag, rel
from aidw_core.installation.render_delegation import delegation_section, effort_table
from aidw_core.installation.render_mcp import mcp_orchestrator_section
from aidw_core.installation.render_sections import (
    GEN_REF_DIR, Templater, aidw_command, runtime_lines, skills_section, systems_section, workflows_section,
)


AUTO_TRIAGE_MARKER = "{{review_auto_triage}}"
AUTO_TRIAGE_BLOCK = (
    "\n   **Automatic triage** (`[review] auto_triage = \"suggestions\"`): CRITICO and IMPORTANTE always go to the\n"
    "   user. Decide a SUGESTAO without asking only when the reviewer recommends the same as you; if you disagree, it\n"
    "   goes to the user. A DUVIDA always goes to the user. When this chat is the reviewer (inline route), the\n"
    "   recommendation is yours: decide only `discard`, or a `keep` that changes no behavior; the rest goes to the\n"
    "   user. Record the automatic decision in `triage-<id>-r<N>.md` with the reason ending in `Decided by: auto`,\n"
    "   and list every one of them in `USER_REVIEW`, where the user can reverse it (reversed → `CODER_FIX`)."
)


def orchestrator_references(ctx: dict | None, tpl: Templater) -> dict[str, dict]:
    """{name: {when, source, content}}: the generic ones (orchestrator/reference, `when` in the frontmatter) and
    the context's ([agents.orchestrator] reference). Read only at the step that needs them, outside CLAUDE.md."""
    refs: dict[str, dict] = {}
    sources = [(f, read_frontmatter(f)[0].get("when", "")) for f in sorted(ORCH_REF_DIR.glob("*.md"))] \
        if ORCH_REF_DIR.is_dir() else []
    if ctx:
        sources += [(ctx["dir"] / r["path"], r.get("when", ""))
                    for r in ctx.get("agents", {}).get(ORCHESTRATOR, {}).get("reference", [])]
    sources += orchestrator_policy_refs(ctx)
    cmd = "install" if tpl.ns else "apply"
    for path, when in sources:
        if path.stem in refs:
            tpl.rep.error(f"duplicate orchestrator reference name {path.stem!r}: {rel(refs[path.stem]['source'])} "
                          f"and {rel(path)} (rename one of them)")
            continue
        body = tpl.render(read_frontmatter(path)[1].strip(), path)
        header = (f"<!-- {GENERATED_MARK} {cmd} from {rel(path)}; do not edit: change the source and run "
                  f"`python aidw.py {cmd}`. -->")
        refs[path.stem] = {"when": when, "source": path, "body": body, "content": header + "\n\n" + body + "\n"}
    return refs


def orchestrator_reference_section(refs: dict[str, dict], ref_dir: Path = GEN_REF_DIR) -> str:
    if not refs:
        return ""
    rows = ["## Reference (read on demand)", "",
            "Not in your context until you read it. Read a file when its moment comes (the workflow names "
            "it) — and again after a context compaction, if you are in that step.", ""]
    rows += [f"- *{name}* `{(ref_dir / (name + '.md')).as_posix()}` — {r['when']}" for name, r in refs.items()]
    return "\n".join(rows)


def mode_source(path: Path) -> tuple[dict[str, str], str, str]:
    """A mode's source: its frontmatter, the intro (the text before the first heading) and the rest."""
    meta, text = read_frontmatter(path)
    m = re.search(r"(?m)^# ", text)
    return meta, (text[:m.start()] if m else text).strip(), (text[m.start():] if m else "").strip()


def team_section(resolved: dict, cfg: dict, ns: str) -> str:
    provider, mode = prompt_host(cfg), cfg["delegation"]["mode"]
    if provider == "antigravity":  # the model comes from `route`; planner and reviewer are this chat's
        rows = [f"| `{ns}{a['name']}` | {a['display']} | {role} | "
                + ("this chat" if role in ("planner", "reviewer") else "chosen by `route`")
                + f" | {'enabled' if a['enabled'] else 'disabled — do not delegate'} |"
                for role, a in resolved.items() if role != ORCHESTRATOR]
        return "\n".join(["## Team", "", "| Agent | Display name | Role | Model | Status |", "|---|---|---|---|---|",
                          *rows])
    first_col = {"headless": "Agent (`--agent`)", "native": "Agent"}[mode]
    with_definition = not (provider == "claude" and mode == "native")
    team = [f"| {first_col} | Display name | Role | Model | Default effort |"
            + (" Definition |" if with_definition else "") + " Status |",
            "|---|---|---|---|---|" + ("---|" if with_definition else "") + "---|"]
    for role, a in resolved.items():
        if role == ORCHESTRATOR:
            continue
        status = "enabled" if a["enabled"] else "disabled — do not delegate"
        eff = a["effort"] if a["model"].get("efforts") else "—"
        definition = f"`{(GEN_AGENTS_DIR / (a['name'] + '.md')).as_posix()}`" if a["enabled"] else "—"
        team.append(f"| `{ns}{a['name']}` | {a['display']} | {role} | {a['model']['name']} "
                    f"(`{model_tag(a['model'])}`) | {eff} |" + (f" {definition} |" if with_definition else "")
                    + f" {status} |")
    return "\n".join(["## Team", "", *team])


def render_orchestrator_common(resolved: dict, cfg: dict, ctx: dict | None, tpl: Templater, skills: dict,
                               refs: dict[str, dict], ns: str = "", rules_dir: Path | None = None) -> str:
    """What every orchestrator mode shares, written once in the `aidw` skill (and, without a plugin, at the end of
    `orchestrator_md`): runtime, how to delegate, skills, systems, policies and the context's own text."""
    orch = resolved[ORCHESTRATOR]
    provider, mode = prompt_host(cfg), cfg["delegation"]["mode"]
    parts = [
        CODEX_SUBAGENT_GUARD if provider == "codex" and mode == "native" else "",
        "\n".join(["## Runtime", "",
                   f"- You are `{orch['name']}` — {orch['display']} (role `orchestrator`), the main chat.",
                   ("- Your model: the one selected in this chat" if provider == "antigravity" else
                    f"- Your model: the one selected in this chat (recommended: {model_label(orch)})"
                    if provider == "claude" else f"- Your model: {model_label(orch)}"),
                   f"- Delegation mode: **{mode}**",
                   *runtime_lines(cfg, ctx, orchestrator=True),
                   *([f"- This chat may be in any folder: run the AiDW commands by absolute path "
                      f"(`{aidw_command(True)} ...`)."] if ns else [])]),
        delegation_section(cfg, resolved, global_mode=bool(ns)),
        """## SDD delivery contract

Assume the worker has no chat history. For implementation, identify one approved delivery and its CA/RN IDs,
the absolute plan or fix-task path, worktree, base revision and output path. Verify the referenced files are
accessible to the worker. The delivery must specify expected behavior, interfaces, architectural decisions,
write scope and exclusions, inputs and outputs, invariants, rule precedence and a boundary example with its
expected result. Name exact verification commands and observable outcomes. Mark irrelevant fields with a reason.
Use the approved plan directly. The chat owns architectural decisions and resolves conflicts before dispatch.
Leave local implementation details to the coder.

On resume, check the current diff and recorded decisions before assigning remaining work. If code contradicts
the plan, require `implementation_has_open_questions` with the conflicting CA/RN, file and evidence. Resolve
factual gaps through exploration. Return scope or contract changes for approval before resuming.

Review the actual diff against each assigned criterion, including new files and regression risks. Distinguish
verified, failed and untested criteria. Check the boundary example and preserved behavior against actual
evidence. Missing evidence is unverified. A successful build alone cannot prove behavior. For a correction, pass
the retained finding or failed step, reproduction, expected result and evidence. Recheck the fix and affected
behavior. For another author's PR, use the PR review workflow without creating a delivery or assigning fixes.""",
        skills_section(orch["skills"], skills, provider, ns=ns, rules_dir=rules_dir),
        systems_section(ctx, detailed=False),
        "# Policies",
        *[tpl.include(p) for p in policy_files(ctx, ORCHESTRATOR) if p not in {r["source"] for r in refs.values()}],
    ]
    parts = [x for x in parts if x]
    if context_files(ctx, ORCHESTRATOR):
        parts.append(f"# Context: {ctx['description']}")
        parts += [tpl.include(p) for p in context_files(ctx, ORCHESTRATOR)]
    return "\n\n".join(parts) + "\n"


def render_mode(mode: str, resolved: dict, cfg: dict, ctx: dict | None, tpl: Templater, servers: dict,
                routing: dict, refs: dict[str, dict] | None = None, ns: str = "", ref_dir: Path = GEN_REF_DIR) -> str:
    """The instructions of one orchestrator mode with a source (`go`, `survey` and the lean ones), without its intro:
    the mode's text, its team, efforts, MCPs and references. A lean mode (`roles` in the frontmatter) sees only the
    roles it delegates to, no workflows, its references inline (survey: the procedure and the estimation scale) and
    nothing else to read on demand but the policies."""
    path = MODE_SOURCES[mode]
    meta, _, body = mode_source(path)
    refs = refs or {}
    roles = csv_field(meta.get("roles", ""))
    if roles:
        resolved = {r: a for r, a in resolved.items() if r == ORCHESTRATOR or r in roles}
        servers = {k: v for k, v in servers.items() if not v.get("agents") or any(r in v["agents"] for r in roles)}
        policies = set(policy_files(ctx))
        inline = [refs[n]["body"] for n in csv_field(meta.get("inline", "")) if n in refs]
        listed = {n: r for n, r in refs.items() if r["source"] in policies}
    else:
        inline, listed = [], refs
    cmd = "install" if ns else "apply"
    parts = [
        f"<!-- {GENERATED_MARK} {cmd} — mode {mode}; do not edit. Sources: orchestrator/{path.name}, "
        f"orchestrator/policies/ and the active context; run `python aidw.py {cmd}` after changing them. -->",
        f"<!-- source: {rel(path)} -->\n\n" + tpl.render(body, path).replace(
            "{{routing_rules}}", routing_rules_table(routing, ctx)).replace(
            AUTO_TRIAGE_MARKER, AUTO_TRIAGE_BLOCK if cfg.get("review", {}).get("auto_triage") == "suggestions" else ""),
        *inline,
        team_section(resolved, cfg, ns),
        effort_table(resolved, routing, cfg, ns),
        "" if roles else workflows_section(ctx),
        mcp_orchestrator_section(servers, resolved),
        orchestrator_reference_section(listed, ref_dir),
    ]
    return "\n\n".join(x for x in parts if x) + "\n"
