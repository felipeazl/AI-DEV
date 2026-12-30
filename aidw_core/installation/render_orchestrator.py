"""Assemble orchestrator references, shared instructions and mode prompts."""

from __future__ import annotations

import re
from pathlib import Path

from aidw_core.config.defaults import GENERATED_MARK, ORCHESTRATOR
from aidw_core.config.paths import MODE_SOURCES, ORCH_REF_DIR
from aidw_core.config.context_data import (
    context_files, csv_field, orchestrator_policy_refs, policy_files, read_frontmatter,
)
from aidw_core.routing.config import routing_rules_table
from aidw_core.infra.report import rel
from aidw_core.installation.render_delegation import delegation_section
from aidw_core.installation.render_mcp import mcp_orchestrator_section
from aidw_core.installation.render_sections import (
    GEN_REF_DIR, Templater, aidw_command, external_steps_section, runtime_lines, skills_section, systems_section,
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
    rows = ["## Reference", "", "Read a file only when its moment comes.", ""]
    rows += [f"- *{name}* `{(ref_dir / (name + '.md')).as_posix()}`: {r['when']}" for name, r in refs.items()]
    return "\n".join(rows)


def mode_source(path: Path) -> tuple[dict[str, str], str, str]:
    """A mode's source: its frontmatter, the intro (the text before the first heading) and the rest."""
    meta, text = read_frontmatter(path)
    m = re.search(r"(?m)^# ", text)
    return meta, (text[:m.start()] if m else text).strip(), (text[m.start():] if m else "").strip()


def render_orchestrator_common(resolved: dict, cfg: dict, ctx: dict | None, tpl: Templater, skills: dict,
                               refs: dict[str, dict], ns: str = "", rules_dir: Path | None = None) -> str:
    """What every orchestrator mode shares: runtime, how to delegate, skills, systems, policies and the context's own
    text."""
    orch = resolved[ORCHESTRATOR]
    parts = [
        "\n".join(["## Runtime", "",
                   f"- You are `{orch['name']}` ({orch['display']}), the main chat.",
                   *runtime_lines(cfg, ctx, orchestrator=True),
                   *([f"- This chat may be in any folder: run the AiDW commands by absolute path "
                      f"(`{aidw_command(True)} ...`)."] if ns else [])]),
        delegation_section(resolved, ns),
        external_steps_section(ctx),
        skills_section(orch["skills"], skills, ns=ns, rules_dir=rules_dir),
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
    """The instructions of one orchestrator mode, without its intro: the mode's text, its MCPs and references.
    `roles` in the frontmatter: the agents the mode may call."""
    path = MODE_SOURCES[mode]
    meta, _, body = mode_source(path)
    if roles := csv_field(meta.get("roles", "")):
        resolved = {r: a for r, a in resolved.items() if r == ORCHESTRATOR or r in roles}
        servers = {k: v for k, v in servers.items() if not v.get("agents") or any(r in v["agents"] for r in roles)}
    cmd = "install" if ns else "apply"
    parts = [
        f"<!-- {GENERATED_MARK} {cmd}, mode {mode}; do not edit. -->",
        f"<!-- source: {rel(path)} -->\n\n" + tpl.render(body, path).replace(
            "{{routing_rules}}", routing_rules_table(routing)),
        mcp_orchestrator_section(servers, resolved),
        orchestrator_reference_section(refs or {}, ref_dir),
    ]
    return "\n\n".join(x for x in parts if x) + "\n"
