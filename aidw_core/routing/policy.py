"""AiDW routing policy."""

from __future__ import annotations

import time
from pathlib import Path

from aidw_core.config.base import slugify
from aidw_core.config.catalog import resolve_provider_models
from aidw_core.config.context_data import plugin_name
from aidw_core.config.defaults import (
    COMPLEXITY_LEVELS,
    COMPLEXITY_ORDER,
    DEFAULT_EXECUTION_PROFILE,
    DEFAULT_NAMES,
    DELEGATED_ROLES,
    LEVEL_ALIASES,
    ORCHESTRATOR,
)
from aidw_core.config.functions import function_for_role
from aidw_core.routing.config import escalate_after, provider_routing, routing_matrix
from aidw_core.routing.families import families_from_capability
from aidw_core.routing.models import (
    CLI_EFFORTS, resolve_t3_flash_capability,
)
from aidw_core.routing.state import (
    consecutive_worker_failures, load_worker_runs, parse_demand_complexity, save_demand_route,
)
from aidw_core.routing.complexity import (
    clamp_effort, classify_complexity, detect_host, enforce_floor,
)


def _chosen_model_family(execution: dict, function: str, provider: str) -> str:
    models = execution.get("models")
    if not isinstance(models, dict) or not function:
        return ""
    by_provider = models.get(function)
    if not isinstance(by_provider, dict):
        return ""
    family = by_provider.get(provider)
    return family.strip() if isinstance(family, str) else ""


def _family_gone_error(function: str, family: str, provider: str, reason: str) -> str:
    target = function or "<function>"
    return (f"model family {family!r} for {target} is not available on {provider}: "
            f"{reason or 'family absent from the catalog'}; choose another with "
            f"`aidw.py providers model {target} <family|auto>`")


def _resolve_provider_info(decision: dict, cfg: dict, catalog: dict, chat_provider: str,
                           capabilities: dict | None) -> dict:
    provider = decision["_provider_required"]
    method = decision.get("_method") or ""
    family = decision.get("_chosen_family") or ""
    if method == "t3":
        cap_key = "gemini" if provider == "antigravity" else provider
        cap = capabilities.get(cap_key) if isinstance(capabilities, dict) else None
        if provider == "opencode" and not family:
            return resolve_t3_flash_capability(capabilities)
        if provider == "opencode":
            models = (cap or {}).get("models") if isinstance(cap, dict) else None
            entries = families_from_capability("opencode", models)
            return {
                "available": bool(entries),
                "reason": "" if entries else "T3 capabilities expose no OpenCode Go model families",
                "t3_provider": (cap or {}).get("provider_instance_id") or "opencode" if isinstance(cap, dict) else "opencode",
                "effort_option": (cap or {}).get("effort_option") or "variant" if isinstance(cap, dict) else "variant",
                "families": entries,
            }
        lookup = "gemini" if provider == "antigravity" else provider
        info = resolve_provider_models(lookup, cfg, catalog, capabilities, chat_provider)
        models = (cap or {}).get("models") if isinstance(cap, dict) else None
        return {**info, "families": families_from_capability(provider, models)}
    return resolve_provider_models(provider, cfg, catalog, capabilities, chat_provider)


def compute_route(cfg: dict, catalog: dict, routing: dict, role_arg: str, *,
                  demand_dir: Path | None = None, delivery: str = "", round_num: int = 1,
                  kind: str = "default", raise_to: str = "", reason: str = "",
                  dev_provider: str = "", host_override: str = "", chat_override: str = "",
                  capabilities: dict | None = None, extra_signals: list[str] | None = None,
                  resolved: dict | None = None, save: bool = True, qa_task: str = "plan") -> dict:
    """Resolve inputs, evaluate the policy, and optionally persist the decision."""
    # Preserve validation before reading demand files or inspecting the environment.
    role = _resolve_role(role_arg, resolved)
    if role is None:
        return {"ok": False, "error": f"unknown role or agent {role_arg!r} (valid roles: {', '.join(DELEGATED_ROLES)})"}
    if qa_task not in ("plan", "manual", "data", "automated"):
        return {"ok": False, "error": f"unknown QA task {qa_task!r}"}
    host, chat_provider = detect_host(cfg, host_override, chat_override)
    ctx_signals = parse_demand_complexity(demand_dir, delivery=delivery, role=role)
    if dev_provider:
        ctx_signals["dev_provider"] = dev_provider.strip().lower()
    inputs = dict(cfg=cfg, routing=routing, role=role, host=host, chat_provider=chat_provider,
                  ctx_signals=ctx_signals, delivery=delivery, round_num=round_num, kind=kind,
                  raise_to=raise_to, reason=reason, capabilities=capabilities,
                  extra_signals=extra_signals, resolved=resolved, qa_task=qa_task,
                  worker_failures=consecutive_worker_failures(
                      load_worker_runs(demand_dir), role, delivery, (kind or "").strip().lower()))
    decision = evaluate_route(**inputs)
    if "_provider_required" in decision:
        info = _resolve_provider_info(decision, cfg, catalog, chat_provider, capabilities)
        decision = evaluate_route(**inputs, provider_info=info)
    if decision.get("ok") and save and demand_dir is not None:
        demand_dir.mkdir(parents=True, exist_ok=True)
        for attempt in range(20):
            try:
                decision["routes_file"] = save_demand_route(demand_dir, decision).as_posix()
                break
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.05)
    return decision


def _resolve_role(role_arg: str, resolved: dict | None) -> str | None:
    wanted = slugify(role_arg.rsplit(":", 1)[-1])
    if wanted in DELEGATED_ROLES:
        return wanted
    for role, agent in (resolved or {}).items():
        if role != ORCHESTRATOR and wanted in (role, agent["name"]):
            return role
    return None


def evaluate_route(*, cfg: dict, routing: dict, role: str, host: str, chat_provider: str,
                   ctx_signals: dict, delivery: str = "", round_num: int = 1,
                   kind: str = "default", raise_to: str = "", reason: str = "",
                   capabilities: dict | None = None, extra_signals: list[str] | None = None,
                   resolved: dict | None = None, qa_task: str = "plan",
                   provider_info: dict | None = None, worker_failures: int = 0) -> dict:
    """Evaluate a route using resolved inputs, without reading or writing external state.

    A non-inline route requests its provider data with ``_provider_required`` when
    that data was not supplied. The caller can resolve it and evaluate again.
    """
    profile = cfg.get("execution", {}).get("profile") or DEFAULT_EXECUTION_PROFILE
    computed_level, signals = classify_complexity(role, ctx_signals, kind=kind, round_num=round_num,
                                                  extra_signals=extra_signals)
    level = computed_level
    raised = False
    if raise_to:
        norm_target = LEVEL_ALIASES.get(raise_to.strip().lower())
        if not norm_target:
            return {"ok": False, "error": f"unknown complexity level {raise_to!r} (use: {', '.join(COMPLEXITY_LEVELS)})"}
        if not (reason or "").strip():
            return {"ok": False, "error": "--raise-to requires a non-empty --reason"}
        diff = COMPLEXITY_ORDER[norm_target] - COMPLEXITY_ORDER[computed_level]
        if diff < 0:
            return {"ok": False, "error": f"cannot lower complexity from {computed_level!r} to {norm_target!r} "
                                          "(the orchestrator may only raise one level, never lower)"}
        if diff > 1:
            return {"ok": False, "error": f"cannot jump from {computed_level!r} to {norm_target!r} "
                                          "(raise at most one level at a time)"}
        if diff == 1:
            level = norm_target
            raised = True

    matrix = routing_matrix(routing)
    is_fix_review = role == "reviewer" and (round_num > 1 or (kind or "").strip().lower() in ("fix", "trivial"))
    matrix_key = "reviewer_fix" if is_fix_review else role
    row = matrix[matrix_key]
    spec = row[level]
    tier, effort, floor_applied = enforce_floor(row, spec["tier"], spec["effort"])

    execution = cfg.get("execution") or {}
    active = tuple(str(p).strip().lower() for p in (execution.get("active") or ()))
    claude_host = host == "claude-code"
    t3_host = host == "t3-code"
    if not (claude_host or t3_host):
        return {"ok": False, "error": f"host {host!r} is not supported: AiDW routes on Claude Code and T3 Code"}
    if t3_host and "active" not in execution:
        # Calls without per-provider state keep the historical T3 default.
        active = ("opencode",)
    skipped: list[dict] = []
    warnings: list[str] = []
    chosen_functions = execution.get("functions")
    if not isinstance(chosen_functions, dict):
        chosen_functions = None
    inline = False
    chosen_family = ""
    chosen_function = ""
    if claude_host:
        chosen_function = function_for_role(role, qa_task) or ""
        chosen_family = _chosen_model_family(execution, chosen_function, "claude")
        chosen_provider, method = "claude", "native"
    else:
        inline_roles = role in ("planner", "reviewer") or (role == "qa" and qa_task in ("plan", "manual"))
        if inline_roles:
            inline = True
            chosen_provider = chat_provider or "claude"
            method = "inline"
        else:
            function = function_for_role(role, qa_task)
            chosen_function = function or ""
            explicit = chosen_functions.get(function) if function and chosen_functions else None
            if explicit:
                provider = str(explicit).strip().lower()
                if provider != "claude" and provider not in active:
                    return {"ok": False, "error": f"{provider} is off in T3; turn it on with "
                                                  f"`aidw.py providers on {provider}` or choose another provider "
                                                  f"for {function} with `aidw.py providers assign {function} <provider>`"}
            else:
                provider = "opencode"
                if provider not in active:
                    return {"ok": False, "error": "opencode is off in T3; turn it on with "
                                                  "`aidw.py providers on opencode` or assign a provider to "
                                                  f"{function} with `aidw.py providers assign {function} <provider>`"}
            cap_key = "gemini" if provider == "antigravity" else provider
            if not isinstance(capabilities, dict):
                return {"ok": False, "error": f"T3 delegation requires capabilities offering {provider} "
                                              "(run orchestrator_capabilities and save t3-capabilities.json)"}
            cap = capabilities.get(cap_key)
            if not isinstance(cap, dict):
                return {"ok": False, "error": f"T3 capabilities do not offer provider {provider}"}
            if cap.get("available") is False:
                return {"ok": False, "error": f"{provider} is disabled in T3 capabilities: "
                                              f"{cap.get('reason') or 'not available'}"}
            if provider == "opencode" and cap.get("cross_provider") is False:
                return {"ok": False, "error": "T3 capabilities forbid cross-provider child tasks to OpenCode"}
            chosen_family = _chosen_model_family(execution, function or "", provider)
            if role == "researcher" and provider == "antigravity":
                provider_spec = provider_routing(routing, "antigravity")
                tier, effort, floor_applied = provider_spec["tier"], provider_spec["effort"], False
            chosen_provider, method = provider, "t3"
    from_choice = bool(chosen_family)
    opencode_provider = chosen_provider == "opencode" and method == "t3"
    flash = opencode_provider
    model_tier = "fast" if flash else tier
    limit = escalate_after(routing)
    if not inline and provider_info is None:
        pending = {"_provider_required": chosen_provider, "_method": method}
        if from_choice:
            pending["_chosen_family"] = chosen_family
            pending["_function"] = chosen_function
        return pending
    info = provider_info or {}
    chosen_model = None
    if inline:
        chosen_model = {"family": "current-chat", "model_id": "current-chat", "label": "current-chat",
                        "name": "Current chat", "efforts": []}
    elif from_choice:
        entries = info.get("families") if isinstance(info.get("families"), list) else []
        entry = next((e for e in entries if isinstance(e, dict) and e.get("family") == chosen_family), None)
        if entry is None:
            reason = info.get("reason") or f"family {chosen_family!r} is not in the {chosen_provider} catalog"
            return {"ok": False, "error": _family_gone_error(chosen_function, chosen_family,
                                                             chosen_provider, reason)}
        label = entry.get("label") or chosen_family
        chosen_model = {
            **entry,
            "family": entry.get("family") or chosen_family,
            "model_id": entry.get("model_id") or chosen_family,
            "label": label,
            "name": entry.get("name") or label,
            "efforts": list(entry.get("efforts") or []),
        }
    else:
        if not info.get("available"):
            return {"ok": False, "error": f"{chosen_provider} model for {model_tier!r} unavailable for {method}: "
                                          f"{info.get('reason') or 'configured family absent from capabilities or catalog'}"}
        chosen_model = info.get("tiers", {}).get(model_tier)
    if not inline and not chosen_model:
        return {"ok": False, "error": f"{chosen_provider} model for {model_tier!r} unavailable for {method}: "
                                      f"{info.get('reason') or 'configured family absent from capabilities or catalog'}"}
    efforts = chosen_model.get("efforts") or []
    escalated = False
    if flash and not from_choice:
        # A fixed worker contract, not a complexity matrix.
        if "high" not in efforts:
            return {"ok": False, "error": f"{chosen_model['name']} requires variant high"}
        escalated = worker_failures >= limit and "max" in efforts
        effort = CLI_EFFORTS[1 if escalated else 0]
        if escalated:
            warnings.append(f"{worker_failures} consecutive failures on this delivery: DeepSeek Flash Max instead of High")
        elif worker_failures >= limit:
            warnings.append(f"{worker_failures} consecutive failures on this delivery: catalog does not offer "
                            "DeepSeek Flash Max, staying on High")
        if worker_failures >= 2 * limit:
            warnings.append(
                f"DeepSeek Flash {effort.capitalize()} keeps failing too: stop, find the cause and take it to the user "
                "before another round")
        eff_final = clamp_effort(effort, efforts) if efforts else ""
    elif flash and from_choice:
        if "high" in efforts:
            base_effort = "high"
        else:
            base_effort = next((e for e in ("xhigh", "max", "medium", "low") if e in efforts), "")
        effort = base_effort
        name = chosen_model.get("name") or chosen_model.get("label") or "model"
        if worker_failures >= limit and base_effort:
            if "max" in efforts and base_effort != "max":
                effort = "max"
                escalated = True
                warnings.append(f"{worker_failures} consecutive failures on this delivery: "
                                f"{name} Max instead of {base_effort.capitalize()}")
            elif "xhigh" in efforts and base_effort != "xhigh":
                effort = "xhigh"
                escalated = True
                warnings.append(f"{worker_failures} consecutive failures on this delivery: "
                                f"{name} XHigh instead of {base_effort.capitalize()}")
            elif "max" not in efforts:
                warnings.append(f"{worker_failures} consecutive failures on this delivery: catalog does not offer "
                                f"{name} Max, staying on {base_effort.capitalize()}")
        if worker_failures >= 2 * limit and base_effort:
            warnings.append(f"{name} {effort.capitalize()} keeps failing too: stop, find the cause and take it to "
                            "the user before another round")
        eff_final = effort if effort in efforts else ""
    else:
        eff_final = clamp_effort(effort, efforts) if efforts else ""
    model_id = chosen_model["model_id"]
    if chosen_provider in ("gemini", "antigravity") and eff_final:
        model_id = chosen_model.get("effort_ids", {}).get(eff_final, model_id)

    agent_info = (resolved or {}).get(role) or {"name": DEFAULT_NAMES.get(role, role),
                                                "display": DEFAULT_NAMES.get(role, role).capitalize()}
    ns = f"{plugin_name()}:" if chosen_provider == "claude" else ""
    reason_parts = [f"level={level}" + (f" ({', '.join(signals)})" if signals else "")]
    if raised:
        reason_parts.append(f"raised from {computed_level}: {reason.strip()}")
    if floor_applied:
        reason_parts.append(f"floor applied ({row['floor']['tier']} {row['floor']['effort']})")
    reason_parts.append(f"host={host} -> {chosen_provider} {model_id} {eff_final or '—'} ({method})")
    if skipped:
        reason_parts.append("skipped: " + "; ".join(f"{s['provider']} ({s['reason']})" for s in skipped))

    decision = {
        "ok": True,
        "host": host,
        "chat_provider": chat_provider,
        "profile": profile,
        "role": role,
        "qa_task": qa_task if role == "qa" else None,
        "agent": agent_info["name"],
        "display": agent_info["display"],
        "delivery": delivery.strip().upper(),
        "round": round_num,
        "kind": (kind or "default").strip().lower(),
        "level": level,
        "computed_level": computed_level,
        "raised": raised,
        "signals": signals,
        "tier": tier,
        "effective_tier": model_tier if not inline else None,
        "effort": eff_final,
        "floor_applied": floor_applied,
        "provider": chosen_provider,
        "t3_provider": info.get("t3_provider", ""),
        "effort_option": info.get("effort_option", ""),
        "variant": eff_final if flash else info.get("variant", ""),
        "model": chosen_model["family"] if chosen_provider == "claude" else model_id,
        "model_id": model_id,
        "model_label": chosen_model["label"],
        "model_name": chosen_model["name"],
        "method": method,
        "subagent_type": (f"{ns}{agent_info['name']}" if method == "native" else agent_info["name"] if method == "t3" else ""),
        "skipped": skipped,
        "warnings": warnings,
        **({"worker_failures": worker_failures, "escalated": escalated} if flash else {}),
        **({"chosen_model": True} if from_choice else {}),
        "reason": "; ".join(reason_parts),
    }
    return decision
