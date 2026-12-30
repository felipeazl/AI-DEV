"""Validate agent definitions and resolve models and efforts."""

from __future__ import annotations

from aidw_core.config.base import agent_names
from aidw_core.config.catalog import equivalent_model, tier_model
from aidw_core.config.defaults import (
    DEFAULT_AGENTS, DELEGATION_MODES, EXECUTION_PROVIDERS, ORCHESTRATOR,
    PROVIDERS, REMOVED_SKILLS, RESERVED_NAMES, SLUG_RE,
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
            rep.warn(f"agent {role}: unknown role (agents/{role}/AGENT.md does not exist), ignored")
            continue
        ctx_agent = ctx.get("agents", {}).get(role, {}) if ctx else {}
        all_skills = list(dict.fromkeys([*a.get("skills", []), *ctx_agent.get("skills", [])]))
        preload = list(dict.fromkeys([*a.get("preload", []), *ctx_agent.get("preload", [])]))
        for gone in [x for x in all_skills if x in REMOVED_SKILLS and x not in skills]:
            rep.warn(f"agent {role}: the skill {gone!r} was removed and is ignored")
        all_skills = [x for x in all_skills if x not in REMOVED_SKILLS or x in skills]
        preload = [x for x in preload if x not in REMOVED_SKILLS or x in skills]
        for s in all_skills:
            if s not in skills:
                rep.error(f"agent {role}: skill {s!r} not found")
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
