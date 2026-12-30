"""Which provider, model and effort each delegation takes."""

from __future__ import annotations

from pathlib import Path

from aidw_core.config.base import slugify
from aidw_core.config.catalog import load_provider_ruler, resolve_provider_models
from aidw_core.config.context_data import plugin_name
from aidw_core.config.defaults import (
    COMPLEX_RISK, DEFAULT_NAMES, DELEGATED_ROLES, ORCHESTRATOR, RECHECK_RISKS, RISKS,
)
from aidw_core.config.functions import FUNCTIONS, function_for_role
from aidw_core.routing.host import clamp_effort, detect_host
from aidw_core.routing.models import newest_model
from aidw_core.routing.state import plan_risks, save_demand_route


def matrix_row(role: str, failures: int, risks: list[str], round_: int = 1) -> str:
    """The row of [routing.matrix.<role>] a delegation takes on Claude Code."""
    if role == "coder" and failures:
        return "after_1_failure" if failures == 1 else "after_2_failures"
    if role != "reviewer":
        return "default"
    if round_ > 1:
        return "risk" if any(x in RECHECK_RISKS for x in risks) else "recheck"
    return "risk" if risks else "default"


def _error(text: str) -> dict:
    return {"ok": False, "error": text}


def _no_family(function: str, family: str, provider: str) -> dict:
    return _error(f"model family {family!r} for {function} is not available on {provider}; choose another with "
                  f"`aidw.py providers model {function} <family|auto>`")


def _claude_model(cfg: dict, catalog: dict, tier: str, family: str, chat: str,
                  capabilities: dict | None) -> dict | None:
    """The Claude Code model: the chosen family, or the newest of the tier."""
    if not family:
        return resolve_provider_models("claude", cfg, catalog, capabilities, chat)["tiers"].get(tier)
    found = next((m for m in catalog.values() if m.get("provider") == "claude" and m.get("alias") == family), None)
    return found and {**found, "family": family, "label": family.capitalize()}


def _t3_route(cfg: dict, routing: dict, provider: str, function: str, spec: dict, family: str,
              capabilities: dict | None) -> dict:
    """Model and effort of a T3 child task, from what T3 says the provider offers."""
    if not isinstance(capabilities, dict):
        return _error(f"T3 delegation requires capabilities offering {provider} "
                      "(run orchestrator_capabilities and save t3-capabilities.json)")
    key = "gemini" if provider == "antigravity" else provider
    cap = capabilities.get(key)
    if not isinstance(cap, dict):
        return _error(f"T3 capabilities do not offer provider {provider}")
    if not cap.get("available"):
        return _error(f"{provider} is disabled in T3 capabilities: {cap.get('reason') or 'not available'}")
    if provider == "opencode":
        if cap.get("cross_provider") is False:
            return _error("T3 capabilities forbid cross-provider child tasks to OpenCode")
        default = routing["routing"].get("t3", {})
        family = family or default.get("family", "deepseek-flash")
        effort, option = default.get("variant", "high"), "variant"
    else:
        ruler = load_provider_ruler(cfg)[key]
        family = family or ruler["tiers"].get(spec["tier"], "")
        effort, option = spec["effort"], cap.get("effort_option") or ruler["effort_option"]
    model = newest_model(cap.get("models") or [], key, family)
    if not model:
        return _no_family(function, family, provider)
    label = family if provider == "opencode" else f"{provider}-{family}"
    return {"ok": True, "effort": clamp_effort(effort, model.get("efforts") or []), "family": family,
            "model_id": model["slug"], "label": label, "name": label,
            "t3_provider": cap.get("provider_instance_id") or provider, "effort_option": option}


def compute_route(cfg: dict, catalog: dict, routing: dict, role_arg: str, *, choices: dict | None = None,
                  demand_dir: Path | None = None, delivery: str = "", failures: int = 0, risk: str = "", round_: int = 1,
                  host_override: str = "", chat_override: str = "", capabilities: dict | None = None,
                  resolved: dict | None = None, save: bool = True) -> dict:
    """The decision for one delegation; `choices` is the provider state ({active, functions, models}).
    Failures, risk and round only count on Claude Code: T3 has one model and effort per function. From the reviewer's
    round 2 on, only the risks given count: they are those of the fixes, and the plan's are those of the delivery."""
    role = _resolve_role(role_arg, resolved)
    if role is None:
        return _error(f"unknown role or agent {role_arg!r} (valid roles: {', '.join(DELEGATED_ROLES)})")
    given = [x.strip().lower() for x in (risk or "").split(",") if x.strip().lower() not in ("", "none")]
    if unknown := [x for x in given if x not in (*RISKS, COMPLEX_RISK)]:
        return _error(f"unknown risk {unknown[0]!r} (use: {', '.join((*RISKS, COMPLEX_RISK))} or none)")
    host, chat = detect_host(cfg, host_override, chat_override)
    if host not in ("claude-code", "t3-code"):
        return _error(f"host {host!r} is not supported: AiDW routes on Claude Code and T3 Code")
    choices = choices or {}
    failures = max(failures or 0, 0)
    recheck = role == "reviewer" and (round_ or 1) > 1
    risks = list(dict.fromkeys([*([] if recheck else plan_risks(demand_dir, delivery)), *given]))
    function = function_for_role(role)
    matrix = routing["routing"]["matrix"][role]
    provider, method, row = "claude", "native", "default"
    if host == "t3-code":
        provider, method = choices.get("functions", {}).get(function) or FUNCTIONS[function]["default"], "t3"
        if provider == "chat":
            provider, method = chat or "claude", "inline"
        elif provider != "claude" and provider not in choices.get("active", ()):
            return _error(f"{provider} is off in T3; turn it on with `aidw.py providers on {provider}` or choose "
                          f"another provider for {function} with `aidw.py providers assign {function} <provider>`")
    else:
        row = matrix_row(role, failures, risks, round_ or 1)
    spec = matrix[row]
    family = choices.get("models", {}).get(function, {}).get(provider, "")

    if method == "inline":
        model = {"model_id": "current-chat", "label": "current-chat", "name": "Current chat", "effort": ""}
    elif method == "t3":
        model = _t3_route(cfg, routing, provider, function, spec, family, capabilities)
        if not model["ok"]:
            return model
    else:
        found = _claude_model(cfg, catalog, spec["tier"], family, chat, capabilities)
        if not found:
            return _no_family(function, family or spec["tier"], provider)
        model = {**found, "effort": clamp_effort(spec["effort"], found.get("efforts") or []),
                 "t3_provider": "claudeAgent", "effort_option": "effort"}

    agent = (resolved or {}).get(role) or {"name": DEFAULT_NAMES[role], "display": role.capitalize()}
    ns = f"{plugin_name()}:" if method == "native" else ""
    why = f"{row} ({', '.join(risks)})" if row == "risk" else row
    decision = {
        "ok": True, "host": host, "chat_provider": chat, "role": role, "agent": agent["name"],
        "display": agent["display"], "delivery": delivery.strip().upper(), "row": row, "failures": failures,
        "risk": risks, "tier": spec["tier"], "effort": model["effort"], "provider": provider,
        "t3_provider": model.get("t3_provider", ""), "effort_option": model.get("effort_option", ""),
        "variant": model["effort"] if provider == "opencode" else "",
        "model": model["family"] if method == "native" else model["model_id"], "model_id": model["model_id"],
        "model_label": model["label"], "model_name": model["name"], "method": method,
        "subagent_type": "" if method == "inline" else f"{ns}{agent['name']}",
        "reason": f"{why}; host={host} -> {provider} {model['model_id']} {model['effort'] or '—'} ({method})",
    }
    if save and demand_dir is not None:
        demand_dir.mkdir(parents=True, exist_ok=True)
        decision["routes_file"] = save_demand_route(demand_dir, decision).as_posix()
    return decision


def _resolve_role(role_arg: str, resolved: dict | None) -> str | None:
    wanted = slugify(role_arg.rsplit(":", 1)[-1])
    if wanted in DELEGATED_ROLES:
        return wanted
    for role, agent in (resolved or {}).items():
        if role != ORCHESTRATOR and wanted in (role, agent["name"]):
            return role
    return None
