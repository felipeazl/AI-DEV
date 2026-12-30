"""Merge and validate routing rules and per-context overrides."""

from __future__ import annotations

import re
from pathlib import Path

from aidw_core.config.base import load_toml
from aidw_core.config.defaults import (
    ACTIONS, COMPLEXITY_LEVELS, DEFAULT_AGENTS, DELEGATED_ROLES, ORCHESTRATOR, TIERS,
)
from aidw_core.config.paths import ROUTING_FILE
from aidw_core.infra.report import Report
from aidw_core.routing.complexity import DEFAULT_ROUTING_MATRIX
from aidw_core.routing.models import EFFORTS


RULE_LINE_RE = re.compile(r'^\s*([\w-]+)\s*=\s*"([^"]*)"\s*(?:#\s*(.*?))?\s*$')
DEFAULT_ESCALATE_AFTER = 2
DEFAULT_T3_EFFORT = {
    role: dict.fromkeys(("light", "standard", "complex"), "high")
    for role in ("coder", "explorer", "researcher", "documenter", "qa_data", "qa_automated")
}
REMOVED_PROVIDER_ROUTING = ("codex",)  # was the second opinion's: a context may still declare it
DEFAULT_PROVIDER_ROUTING = {
    "antigravity": {"tier": "mid", "effort": "medium"},
}


def deep_merge(base: dict, over: dict) -> dict:
    """`over` on top of `base`: tables merge, the rest (values and lists) replaces."""
    out = dict(base)
    for key, value in over.items():
        out[key] = deep_merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def context_routing_file(ctx: dict | None) -> Path | None:
    path = ctx["dir"] / "routing.toml" if ctx else None
    return path if path and path.is_file() else None


def rule_comments(path: Path) -> dict[str, str]:
    """The trailing `# comment` of each line of `[rules]` (tomllib drops comments): the short reason the
    orchestrator sees next to each rule."""
    notes, inside = {}, False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("["):
            inside = line.strip() == "[rules]"
        elif inside and (m := RULE_LINE_RE.match(line)):
            notes[m.group(1)] = m.group(3) or ""
    return notes


def routing_rules_table(routing: dict, ctx: dict | None) -> str:
    """The merged `[rules]` (core + the active context's) as one table line per rule, so the orchestrator applies
    them without opening a file (a relative path does not resolve from a chat opened elsewhere). A rule the context
    redefines takes the context's comment."""
    notes = rule_comments(ROUTING_FILE) if ROUTING_FILE.exists() else {}
    if over := context_routing_file(ctx):
        notes.update(rule_comments(over))
    rules = routing.get("rules", {})
    if not rules:
        return ""
    rows = ["## Routing rules", "", "`state` the agent returned → the next action"
            + (" (the core rules with the active context's on top)." if over else "."), "",
            "| state | Action | When |", "|---|---|---|"]
    cell = {st: notes.get(st, "").replace("|", "\\|") for st in rules}
    rows += [f"| `{st}` | `{action}` | {cell[st]} |" for st, action in rules.items()]
    return "\n".join(rows)


def routing_matrix(routing: dict) -> dict[str, dict]:
    """Per-delegation tier/effort matrix: core defaults with [routing.matrix] (and any context override) on top."""
    return deep_merge(DEFAULT_ROUTING_MATRIX, (routing or {}).get("routing", {}).get("matrix", {}))


def t3_effort_matrix(routing: dict) -> dict[str, dict[str, str]]:
    """T3-only effort policy, with defaults for older fixtures and partial context overrides."""
    return deep_merge(DEFAULT_T3_EFFORT, (routing or {}).get("routing", {}).get("t3_effort", {}))


def provider_routing(routing: dict, provider: str) -> dict:
    """Tier and effort of a provider used by one role (T3 research on Antigravity)."""
    row = (routing or {}).get("routing", {}).get("providers", {}).get(provider, {})
    return deep_merge(DEFAULT_PROVIDER_ROUTING.get(provider, {}), row if isinstance(row, dict) else {})


def escalate_after(routing: dict) -> int:
    """Consecutive failures of a T3 worker on a delivery before Flash goes from High to Max ([routing.workers])."""
    return (routing or {}).get("routing", {}).get("workers", {}).get("escalate_after", DEFAULT_ESCALATE_AFTER)


def load_routing(rep: Report, ctx: dict | None = None) -> dict:
    """The core routing.toml with the active context's on top (only what it redefines: rules and routing.matrix)."""
    routing = load_toml(ROUTING_FILE) if ROUTING_FILE.exists() else {}
    if over := context_routing_file(ctx):
        routing = deep_merge(routing, load_toml(over))
    for st, action in routing.get("rules", {}).items():
        if action not in ACTIONS:
            rep.error(f"routing.toml: unknown action {action!r} in {st!r} "
                      f"(valid: {', '.join(sorted(ACTIONS))})")
    valid_matrix_keys = (*DELEGATED_ROLES, "reviewer_fix")
    for role, row in routing.get("routing", {}).get("matrix", {}).items():
        if role not in valid_matrix_keys:
            rep.error(f"routing.toml: [routing.matrix] names an unknown role {role!r}")
            continue
        if not isinstance(row, dict):
            rep.error(f"routing.toml: [routing.matrix.{role}] must be a table")
            continue
        for lvl, spec in row.items():
            if lvl not in (*COMPLEXITY_LEVELS, "floor"):
                rep.error(f"routing.toml: [routing.matrix.{role}] unknown key {lvl!r}")
                continue
            if not isinstance(spec, dict):
                rep.error(f"routing.toml: [routing.matrix.{role}.{lvl}] must be a table with tier and effort")
                continue
            if spec.get("tier") not in TIERS:
                rep.error(f"routing.toml: [routing.matrix.{role}.{lvl}] invalid tier {spec.get('tier')!r}")
            if spec.get("effort") not in EFFORTS:
                rep.error(f"routing.toml: [routing.matrix.{role}.{lvl}] invalid effort {spec.get('effort')!r}")
    t3_effort = routing.get("routing", {}).get("t3_effort", {})
    if not isinstance(t3_effort, dict):
        rep.error("routing.toml: [routing.t3_effort] must be a table")
    else:
        for key, row in t3_effort.items():
            if key not in DEFAULT_T3_EFFORT:
                rep.error(f"routing.toml: [routing.t3_effort] names an unknown task {key!r}")
                continue
            if not isinstance(row, dict):
                rep.error(f"routing.toml: [routing.t3_effort.{key}] must be a table")
                continue
            for lvl, effort in row.items():
                if lvl not in COMPLEXITY_LEVELS:
                    rep.error(f"routing.toml: [routing.t3_effort.{key}] unknown key {lvl!r}")
                elif effort not in EFFORTS:
                    rep.error(f"routing.toml: [routing.t3_effort.{key}.{lvl}] invalid effort {effort!r}")
    providers = routing.get("routing", {}).get("providers", {})
    if not isinstance(providers, dict):
        rep.error("routing.toml: [routing.providers] must be a table")
    else:
        for name, row in providers.items():
            if name in REMOVED_PROVIDER_ROUTING:
                rep.warn(f"routing.toml: [routing.providers.{name}] is no longer used and is ignored")
                continue
            if name not in DEFAULT_PROVIDER_ROUTING:
                rep.error(f"routing.toml: [routing.providers] names an unknown provider {name!r}")
                continue
            if not isinstance(row, dict):
                rep.error(f"routing.toml: [routing.providers.{name}] must be a table")
                continue
            for key in row:
                if key not in ("tier", "effort"):
                    rep.error(f"routing.toml: [routing.providers.{name}] unknown key {key!r}")
            if "tier" in row and row["tier"] not in TIERS:
                rep.error(f"routing.toml: [routing.providers.{name}] invalid tier {row['tier']!r}")
            if "effort" in row and row["effort"] not in EFFORTS:
                rep.error(f"routing.toml: [routing.providers.{name}] invalid effort {row['effort']!r}")
    limit = escalate_after(routing)
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        rep.error(f"routing.toml: [routing.workers] escalate_after must be an integer >= 1 (current: {limit!r})")
    eff = routing.get("effort", {})
    if "levels" in eff:
        rep.warn("routing.toml: [effort.levels] was removed in flow v3 and is ignored; use [routing.matrix]")
    for role, variants in eff.get("variants", {}).items():
        if role not in DEFAULT_AGENTS or role == ORCHESTRATOR:
            rep.error(f"routing.toml: [effort.variants] names an unknown role {role!r}")
            continue
        if not isinstance(variants, list):
            rep.error(f"routing.toml: [effort.variants.{role}] must be a list ([[effort.variants.{role}]])")
            continue
        for v in variants:
            if not v.get("when"):
                rep.error(f"routing.toml: variant of {role} without `when` (the reason that allows using it)")
            if v.get("effort") and v["effort"] not in EFFORTS:
                rep.error(f"routing.toml: variant of {role}: invalid effort {v['effort']!r}")
    return routing
