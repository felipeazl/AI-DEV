"""AiDW routing commands."""

from __future__ import annotations

import os
import json
import argparse
from pathlib import Path

from aidw_core.config.agents import resolve
from aidw_core.config.catalog import resolve_provider_models
from aidw_core.config.context_data import available_skills, load_context, state_dir
from aidw_core.routing.config import load_routing
from aidw_core.routing.models import load_capabilities
from aidw_core.config.paths import (
    ROOT,
)
from aidw_core.config.defaults import T3_CAPS_FILE_NAME
from aidw_core.infra.report import Report, heading
from aidw_core.installation.provider_state import allowed, read_state, state_path
from aidw_core.routing.state import resolve_demand_dir
from aidw_core.routing.host import detect_host
from aidw_core.routing.policy import compute_route
from aidw_core.workspace.t3 import t3_mcp_call


def host_info(cfg: dict | None = None, host_override: str = "", chat_override: str = "") -> dict:
    """Structured host snapshot (`aidw.py host`): host, provider, surface, thread."""
    host, provider = detect_host(cfg, host_override, chat_override)
    surface = os.environ.get("CLAUDE_CODE_ENTRYPOINT") or ("cli" if host != "t3-code" else "t3-code")
    out = {"host": host, "provider": provider, "surface": surface}
    if thread := os.environ.get("T3CODE_THREAD_ID"):
        out["thread"] = thread
    return out


def host_command(cfg: dict | None, args: argparse.Namespace) -> int:
    info = host_info(cfg)
    if getattr(args, "json", False):
        print(json.dumps(info, ensure_ascii=False))
    else:
        print(json.dumps(info, ensure_ascii=False))
    return 0


def t3_capabilities_file(ctx: dict | None) -> Path | None:
    for p in (state_dir(ctx) / T3_CAPS_FILE_NAME, ROOT / "state" / T3_CAPS_FILE_NAME):
        if p.is_file():
            return p
    return None


def ensure_t3_capabilities(ctx: dict | None) -> tuple[Path | None, bool]:
    """Returns existing `t3-capabilities.json` or fetches live T3 capabilities via ACP bridge when available."""
    if p := t3_capabilities_file(ctx):
        return p, False
    data, _ = t3_mcp_call("orchestrator_capabilities", {}, direct=True)
    if isinstance(data, dict) and data.get("providers"):
        rendered = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        target = state_dir(ctx) / T3_CAPS_FILE_NAME
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered, encoding="utf-8")
        shared = ROOT / "state" / T3_CAPS_FILE_NAME
        try:
            if shared.resolve() != target.resolve():
                shared.parent.mkdir(parents=True, exist_ok=True)
                shared.write_text(rendered, encoding="utf-8")
        except OSError:
            pass
        return target, True
    return None, False


def models_command(cfg: dict, catalog: dict, args: argparse.Namespace) -> int:
    """`aidw.py models`: shows the model family ruler, resolved newest models per provider, chat-only families
    and warns about any unknown/new family found in the environment catalog."""
    ctx = load_context(cfg, Report(quiet=True))
    host, chat = detect_host(cfg)
    caps_path = getattr(args, "capabilities", None) or (ensure_t3_capabilities(ctx)[0] if host == "t3-code" else None)
    caps = load_capabilities(caps_path)
    providers = ["claude", "codex", "gemini"]
    data = {p: resolve_provider_models(p, cfg, catalog, caps, chat) for p in providers}
    if getattr(args, "json", False):
        print(json.dumps({"chat_provider": chat, "providers": data}, ensure_ascii=False, indent=2))
        return 0
    heading("Model ruler (Claude as reference: top=Opus, mid=Sonnet, fast=Haiku)")
    for p, info in data.items():
        status = f"available ({info['source']})" if info["available"] else f"unavailable ({info['reason']})"
        print(f"\n  {info['label']} [{p}] — {status}")
        for tier in ("top", "mid", "fast"):
            fam = info["ruler"].get(tier) or "—"
            res = info["tiers"].get(tier)
            resolved_str = res["model_id"] if res else "not in catalog"
            print(f"    {tier:<6} family {fam:<10} -> {resolved_str}")
        if info["chat_only"]["families"]:
            found = ", ".join(info["chat_only"]["models"]) or "none in catalog"
            print(f"    chat-only (never for agents): {', '.join(info['chat_only']['families'])} ({found})")
        for fam, slugs in info["unknown_families"].items():
            print(f"    [warn] new family {fam!r} not in the ruler ({', '.join(slugs)}). "
                  f"Assign it in aidw.config.toml: [models.{p}] top|mid|fast = {fam!r} "
                  f"(or chat_only = [{fam!r}])")
    return 0


def route_command(cfg: dict, catalog: dict, args: argparse.Namespace) -> int:
    """`aidw.py route`: resolves provider, model, effort and method before each delegation."""
    rep = Report(quiet=True)
    ctx = load_context(cfg, rep)
    resolved = resolve(cfg, catalog, ctx, available_skills(ctx, rep), rep)
    routing = load_routing(rep, ctx)
    if rep.errors:
        error = "\n".join(rep.errors)
        print(json.dumps({"ok": False, "error": error}) if args.json else f"[error] {error}")
        return 1
    host_now, _ = detect_host(cfg, args.host or "", args.chat_provider or "")
    choices, state_error = read_state()
    if state_error:
        print(json.dumps({"ok": False, "error": state_error}) if args.json else f"[error] {state_error}")
        return 1
    if host_now == "t3-code":
        if not state_path().is_file():
            choices["active"] = ["opencode"]  # T3 has always run on OpenCode before any choice was saved
        choices["active"] = [n for n in choices["active"] if n in allowed(ctx)]
    caps_path = args.capabilities or (ensure_t3_capabilities(ctx)[0] if host_now == "t3-code" else None)
    caps = load_capabilities(caps_path)
    decision = compute_route(
        cfg, catalog, routing, args.role, choices=choices,
        demand_dir=resolve_demand_dir(ctx, args.demand), delivery=args.delivery or "", failures=args.failures,
        risk=args.risk or "", host_override=args.host or "", chat_override=args.chat_provider or "",
        capabilities=caps, resolved=resolved, save=not args.no_save,
    )
    if (not decision.get("ok") and host_now == "t3-code" and caps is None
            and "capabilities" in decision.get("error", "")):
        decision["needs_capabilities"] = True
        decision["capabilities_path"] = (state_dir(ctx) / T3_CAPS_FILE_NAME).as_posix()
    if args.json:
        print(json.dumps(decision, ensure_ascii=False, indent=2))
    elif not decision.get("ok"):
        print(f"[error] {decision['error']}")
        if decision.get("needs_capabilities"):
            print(f"[action] Call orchestrator_capabilities, save the JSON to {decision['capabilities_path']}, and rerun route.")
    else:
        shown = decision["model"] if decision["provider"] == "claude" and decision["method"] == "native" else decision["model_id"]
        print(f"Route [{decision['role']}] {decision['subagent_type']} -> "
              f"{decision['provider']} {shown} {decision['effort'] or '—'} ({decision['method']})")
        if decision.get("method") == "t3":
            opt = (f", options={{{decision['effort_option']!r}: {decision['effort']!r}}}"
                   if decision.get("effort") else "")
            print(f"  T3:      delegate_task target={{providerInstanceId: {decision['t3_provider']!r}, "
                  f"model: {decision['model_id']!r}{opt}}} (Claude: mcp__t3-code__delegate_task)")
        print(f"  Reason:  {decision['reason']}")
    return 0 if decision.get("ok") else 2
