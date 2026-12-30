"""Validate agent definitions and resolve models, efforts and variants."""

from __future__ import annotations

from aidw_core.config.base import agent_names
from aidw_core.config.catalog import equivalent_model, tier_model
from aidw_core.config.defaults import (
    DEFAULT_AGENTS, DELEGATION_MODES, EXECUTION_PROVIDERS, MIGRATE_REMOVED_ROLES, MIGRATE_SKILLS, ORCHESTRATOR,
    PROVIDERS, RESERVED_NAMES, SLUG_RE,
)
from aidw_core.config.paths import AGENTS_DIR
from aidw_core.infra.report import Report
from aidw_core.routing.models import EFFORTS


def resolve(cfg: dict, catalog: dict, ctx: dict | None, skills: dict, rep: Report) -> dict[str, dict]:
    """Validates the config and returns {role: {name, display, model, effort, skills, enabled…}}."""
    provider = cfg["provider"]["name"]
    if provider not in PROVIDERS:
        rep.error(f"provider.name must be {' or '.join(PROVIDERS)} (current: {provider!r})")
        return {}
    for key, m in catalog.items():
        if m.get("provider") not in EXECUTION_PROVIDERS:
            rep.error(f"config/models.toml: {key} with invalid provider {m.get('provider')!r}")
        for e in m.get("efforts", []):
            if e not in EFFORTS:
                rep.error(f"config/models.toml: invalid effort in {key}: {e!r}")

    if cfg["delegation"]["mode"] not in DELEGATION_MODES:
        rep.error(f"delegation.mode must be {' or '.join(DELEGATION_MODES)} "
                  f"(current: {cfg['delegation']['mode']!r})")
    agents = cfg["agents"]
    if ORCHESTRATOR not in agents or not agents[ORCHESTRATOR].get("enabled", True):
        rep.error("the orchestrator agent is required and must be enabled")

    resolved = {}
    for role, a in agents.items():
        key = a.get("model")
        if key and key not in catalog:
            rep.error(f"agent {role}: model {key!r} does not exist in config/models.toml")
            continue
        if key and catalog[key]["provider"] != provider:
            key = equivalent_model(catalog, key, provider,  # e.g. `opus` on Codex → Codex's top
                                   DEFAULT_AGENTS.get(role, {}).get("tier", "mid"))
        if not key:
            key = tier_model(catalog, provider, DEFAULT_AGENTS.get(role, {}).get("tier", "mid"))
        if not key:
            rep.error(f"agent {role}: no model of provider {provider} in config/models.toml")
            continue
        model = {**catalog[key], "key": key}
        effort = a.get("effort") or ""
        if effort and effort not in EFFORTS:
            rep.error(f"agent {role}: invalid effort {effort!r} (valid: {', '.join(EFFORTS)})")
        if not model.get("efforts"):
            effort = ""
        elif effort and effort not in model["efforts"]:
            rep.error(f"agent {role}: {model['name']} does not accept effort {effort!r}")
        if a.get("enabled", True) and role != ORCHESTRATOR and not (AGENTS_DIR / role / "AGENT.md").exists():
            rep.error(f"agent {role}: agents/{role}/AGENT.md does not exist"
                      + (" (a role removed in flow v3: run `python aidw.py migrate`)"
                         if role in MIGRATE_REMOVED_ROLES else ""))
        ctx_agent = ctx.get("agents", {}).get(role, {}) if ctx else {}
        all_skills = list(dict.fromkeys([*a.get("skills", []), *ctx_agent.get("skills", [])]))
        preload = list(dict.fromkeys([*a.get("preload", []), *ctx_agent.get("preload", [])]))
        for s in all_skills:
            if s not in skills:
                rep.error(f"agent {role}: skill {s!r} not found"
                          + (" (an old name: run `python aidw.py migrate`)" if s in MIGRATE_SKILLS else ""))
        for s in preload:
            if s not in all_skills:
                rep.error(f"agent {role}: preload {s!r} must also be in skills")
        slug, display = agent_names(role, a)
        resolved[role] = {"role": role, "enabled": a.get("enabled", True), "name": slug,
                          "display": display, "skills": all_skills, "preload": preload, "model": model,
                          "effort": effort}

    seen: dict[str, str] = {}
    for role, a in resolved.items():
        if not SLUG_RE.match(a["name"]):
            rep.error(f"agent {role}: invalid name {a['name']!r} (must start with a letter)")
        elif a["name"] in RESERVED_NAMES:
            rep.error(f"agent {role}: name {a['name']!r} is reserved by the CLI")
        elif a["name"] in seen:
            rep.error(f"agents {seen[a['name']]} and {role} have the same name {a['name']!r}")
        seen.setdefault(a["name"], role)
    return resolved


def attach_variants(resolved: dict, routing: dict, catalog: dict, rep: Report) -> None:
    """Resolves, per role, the variants (`a["variants"]`: name → model, effort and when to use): the agent's default
    and the exceptions in [effort.variants.<role>] (another effort and, sometimes, another model). The default keeps
    the base name; another effort becomes `<name>-<effort>` and another model `<name>-<alias>-<effort>` (Claude pins
    model and effort in the subagent file)."""
    specs = routing.get("effort", {}).get("variants", {})
    for role, a in resolved.items():
        if role == ORCHESTRATOR:
            continue
        base = a["model"]
        base_effort = a["effort"] if base.get("efforts") else ""
        variants: dict[str, dict] = {a["name"]: {"model": base, "effort": base_effort, "when": ""}}
        for spec in specs.get(role, []) if isinstance(specs.get(role), list) else []:
            model = base
            if key := spec.get("model"):
                if key not in catalog:
                    rep.error(f"routing.toml: variant of {role}: model {key!r} does not exist in config/models.toml")
                    continue
                eq = equivalent_model(catalog, key, base["provider"])  # from another provider: the equivalent
                model = {**catalog[eq], "key": eq} if eq else base
            effort = (spec.get("effort") or base_effort) if model.get("efforts") else ""
            if effort and effort not in model["efforts"]:
                rep.error(f"routing.toml: variant of {role}: {model['name']} does not accept effort {effort!r}")
                continue
            if model["key"] == base["key"] and effort == base_effort:
                name = a["name"]
            elif model["key"] == base["key"]:
                name = f"{a['name']}-{effort}"
            else:
                name = "-".join(x for x in (a["name"], model.get("alias") or model["key"], effort) if x)
            variants.setdefault(name, {"model": model, "effort": effort, "when": spec.get("when", "")})
        a["variants"] = variants
