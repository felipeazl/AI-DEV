"""Merge and validate routing rules and per-context overrides."""

from __future__ import annotations

from pathlib import Path

from aidw_core.config.base import load_toml
from aidw_core.config.defaults import ACTIONS, REMOVED_ROLES, STEP_ALIASES, TIERS
from aidw_core.config.paths import ROUTING_FILE
from aidw_core.infra.report import Report
from aidw_core.routing.models import EFFORTS


MATRIX_ROWS = {"explorer": ("default",), "coder": ("default", "after_1_failure", "after_2_failures"),
               "reviewer": ("default", "risk", "recheck")}
V5_MATRIX_ROWS = ("light", "standard", "complex", "floor")


def deep_merge(base: dict, over: dict) -> dict:
    """`over` on top of `base`: tables merge, the rest (values and lists) replaces."""
    out = dict(base)
    for key, value in over.items():
        out[key] = deep_merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def context_routing_file(ctx: dict | None) -> Path | None:
    path = ctx["dir"] / "routing.toml" if ctx else None
    return path if path and path.is_file() else None


def routing_rules_table(routing: dict) -> str:
    """The merged `[rules]` (core + the active context's) as a table, so the orchestrator applies them without
    opening a file."""
    rules = routing.get("rules", {})
    if not rules:
        return ""
    return "\n".join(["| Agent returns | Next |", "|---|---|",
                      *[f"| `{state}` | `{action}` |" for state, action in rules.items()]])


def load_routing(rep: Report, ctx: dict | None = None) -> dict:
    """The core routing.toml with the active context's on top (only what it redefines: rules and routing.matrix).
    What a v5 context still declares is warned and ignored."""
    routing = load_toml(ROUTING_FILE) if ROUTING_FILE.exists() else {}
    if path := context_routing_file(ctx):
        over = load_toml(path)
        rules = over.get("rules", {})
        for state in list(rules):
            if routing.get("rules") and state not in routing["rules"]:
                rep.warn(f"routing.toml of the context: the rule {state!r} is for a removed state and is ignored")
                del rules[state]
            elif rules[state] == "HUMAN_APPROVAL":
                rules[state] = "ASK_USER"
            else:
                rules[state] = STEP_ALIASES.get(rules[state], rules[state])
        routing = deep_merge(routing, over)
    for state, action in routing.get("rules", {}).items():
        if action not in ACTIONS:
            rep.error(f"routing.toml: unknown action {action!r} in {state!r} (valid: {', '.join(ACTIONS)})")
    tables = routing.get("routing", {})
    for key in ("t3_effort", "providers", "workers"):
        if tables.pop(key, None) is not None:
            rep.warn(f"routing.toml: [routing.{key}] is no longer used and is ignored")
    if routing.pop("effort", None) is not None:
        rep.warn("routing.toml: [effort] is no longer used and is ignored; use [routing.matrix]")
    matrix = tables.get("matrix", {})
    for role in list(matrix):
        if role in (*REMOVED_ROLES, "reviewer_fix"):
            rep.warn(f"routing.toml: [routing.matrix.{role}] is for a removed role and is ignored")
            del matrix[role]
            continue
        if role not in MATRIX_ROWS:
            rep.error(f"routing.toml: [routing.matrix] names an unknown role {role!r}")
            continue
        row = matrix[role]
        if not isinstance(row, dict):
            rep.error(f"routing.toml: [routing.matrix.{role}] must be a table")
            continue
        if old := [key for key in V5_MATRIX_ROWS if key in row]:
            rep.warn(f"routing.toml: [routing.matrix.{role}] {', '.join(old)} are no longer used and are ignored")
            for key in old:
                del row[key]
        for key, spec in row.items():
            where = f"routing.toml: [routing.matrix.{role}.{key}]"
            if key not in MATRIX_ROWS[role]:
                rep.error(f"routing.toml: [routing.matrix.{role}] unknown key {key!r}")
            elif not isinstance(spec, dict):
                rep.error(f"{where} must be a table with tier and effort")
            else:
                if spec.get("tier") not in TIERS:
                    rep.error(f"{where} invalid tier {spec.get('tier')!r}")
                if spec.get("effort") not in EFFORTS:
                    rep.error(f"{where} invalid effort {spec.get('effort')!r}")
    return routing
