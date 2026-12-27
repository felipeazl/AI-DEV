"""AiDW routing commands."""

from __future__ import annotations

import re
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
from aidw_core.config.defaults import (
    DELEGATED_ROLES,
    T3_CAPS_FILE_NAME,
)
from aidw_core.infra.report import Report, heading
from aidw_core.routing.state import load_demand_routes, resolve_demand_dir
from aidw_core.routing.complexity import detect_host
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
    if caps and "opencode" in caps:
        from aidw_core.routing.models import resolve_t3_flash_capability
        data["opencode"] = {"label": "OpenCode Go", "ruler": {"fast": "deepseek-flash"}, "source": "capabilities", "tiers": {},
                            "chat_only": {"families": [], "models": []}, "unknown_families": {},
                            **resolve_t3_flash_capability(caps)}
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


def route_report_data(cfg: dict, ctx: dict | None) -> dict:
    """Calibration report across demands: level × provider × role × delegations × kept findings × review rounds × cost."""
    sdir = state_dir(ctx)
    buckets: dict[tuple[str, str, str], dict] = {}
    triage_kept_re = re.compile(r"\b(?:keep|kept|fix|fixed|corrigir|corrigido|manter|mantido|publicar|sim)\b", re.I)
    triage_disc_re = re.compile(r"\b(?:discard|drop|rejected|descartar|descartado|recusado|n[aã]o publicar)\b", re.I)

    def infer_provider(model_id: str) -> str:
        m = (model_id or "").lower()
        if any(k in m for k in ("claude", "opus", "sonnet", "haiku", "fable")):
            return "claude"
        if any(k in m for k in ("gpt", "sol", "terra", "luna", "astra", "codex")):
            return "codex"
        if any(k in m for k in ("gemini", "carbon", "neon", "hydrogen")):
            return "gemini"
        return "other"

    if sdir.is_dir():
        for folder in sorted(p for p in sdir.iterdir() if p.is_dir()):
            metrics = folder / "metrics.md"
            if not metrics.is_file():
                continue
            routes = load_demand_routes(folder)
            hist = routes.get("history") if isinstance(routes.get("history"), list) else []
            kept = discarded = 0
            review_rounds = len(list(folder.glob("review-*-r*.md")))
            for tf in folder.glob("triage-*.md"):
                for line in tf.read_text(encoding="utf-8", errors="replace").splitlines():
                    if not line.startswith("|") or line.startswith("|---"):
                        continue
                    cols = [c.strip() for c in line.strip().strip("|").split("|")]
                    if len(cols) >= 2 and re.match(r"^[A-Z]\d+-", cols[0]):
                        decision = cols[1] if len(cols) == 2 else " ".join(cols[1:3])
                        if triage_disc_re.search(decision):
                            discarded += 1
                        elif triage_kept_re.search(decision):
                            kept += 1
            demand_counted: set[tuple[str, str, str]] = set()
            for line in metrics.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.startswith("| 2"):
                    continue
                c = [x.strip() for x in line.strip().strip("|").split("|")]
                if len(c) < 12:
                    continue
                agent, model_id, cost_s = c[1], c[2], c[10]
                level = c[12] if len(c) >= 13 and c[12] not in ("", "—") else "unrecorded"
                provider = infer_provider(model_id)
                for h in hist:
                    if h.get("agent") == agent and h.get("model_id") == model_id:
                        provider = h.get("provider") or provider
                        if level == "unrecorded" and h.get("level"):
                            level = h["level"]
                        break
                key = (level, provider, agent)
                b = buckets.setdefault(key, {"level": level, "provider": provider, "agent": agent,
                                             "delegations": 0, "review_rounds": 0, "kept_findings": 0,
                                             "discarded_findings": 0, "cost_usd": 0.0, "tokens": 0})
                b["delegations"] += 1
                try:
                    if cost_s not in ("", "—"):
                        b["cost_usd"] += float(cost_s.replace("$", "").replace(",", "."))
                except ValueError:
                    pass
                for tok_s in (c[8], c[9]):
                    clean = re.sub(r"[^\d]", "", tok_s)
                    if clean:
                        b["tokens"] += int(clean)
                if key not in demand_counted:
                    b["review_rounds"] += review_rounds
                    b["kept_findings"] += kept
                    b["discarded_findings"] += discarded
                    demand_counted.add(key)
    rows = sorted(buckets.values(), key=lambda r: (r["level"], r["provider"], r["agent"]))
    for r in rows:
        r["cost_usd"] = round(r["cost_usd"], 4)
    return {"state_dir": sdir.as_posix(), "rows": rows}


def route_command(cfg: dict, catalog: dict, args: argparse.Namespace) -> int:
    """`aidw.py route`: resolves provider, model, effort and method before each delegation (`--role`),
    shows the session table (`--session`), or prints the calibration report (`--report`)."""
    rep = Report(quiet=True)
    ctx = load_context(cfg, rep)
    resolved = resolve(cfg, catalog, ctx, available_skills(ctx, rep), rep)
    routing = load_routing(rep, ctx)
    if rep.errors and not getattr(args, "report", False):
        error = "\n".join(rep.errors)
        print(json.dumps({"ok": False, "error": error}) if args.json else f"[error] {error}")
        return 1
    host_now, _ = detect_host(cfg, getattr(args, "host", "") or "", getattr(args, "chat_provider", "") or "")
    from aidw_core.installation.profiles import worker_mode
    from aidw_core.installation.provider_state import (
        active_providers, allowed, has_state, read_functions, read_models,
    )
    execution = dict(cfg.get("execution", {}))
    if host_now in ("claude-code", "t3-code"):
        active = list(active_providers(ctx))
        if host_now == "claude-code":
            override = getattr(args, "workers", None)
            if override == "deepseek" and "opencode" not in active:
                active.append("opencode")
            elif override == "native" and "opencode" in active:
                active.remove("opencode")
        functions_state = read_functions()[0]
        models_state = read_models()[0]
        if (host_now == "t3-code" and not has_state() and not functions_state and not models_state
                and "opencode" in allowed(ctx)):
            # T3 has always run on OpenCode when no provider state was written yet.
            active = ["opencode"]
        execution["active"] = tuple(n for n in ("opencode", "codex", "antigravity") if n in active)
        execution["functions"] = functions_state
        execution["models"] = models_state
        workers = "deepseek" if host_now == "claude-code" and "opencode" in execution["active"] else "native"
    else:
        execution.pop("active", None)
        execution.pop("functions", None)
        execution.pop("models", None)
        workers = getattr(args, "workers", None) or worker_mode(host_now)
    execution["workers"] = workers
    cfg = {**cfg, "execution": execution}
    qa_inline = (getattr(args, "role", None) == "qa" and
                 getattr(args, "qa_task", "plan") in ("plan", "manual") and
                 not getattr(args, "session", False))
    caps_path = getattr(args, "capabilities", None) or (ensure_t3_capabilities(ctx)[0] if host_now == "t3-code" and not qa_inline else None)
    caps = load_capabilities(caps_path)

    if getattr(args, "report", False):
        data = route_report_data(cfg, ctx)
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0
        heading(f"Routing calibration report ({data['state_dir']})")
        if not data["rows"]:
            print("  No delegation metrics found yet.")
            return 0
        print(f"  {'LEVEL':<11} {'PROVIDER':<10} {'AGENT':<14} {'CALLS':>5} {'ROUNDS':>6} {'KEPT':>5} {'DISC':>5} "
              f"{'TOKENS':>10} {'COST':>8}")
        for r in data["rows"]:
            print(f"  {r['level']:<11} {r['provider']:<10} {r['agent']:<14} {r['delegations']:>5} "
                  f"{r['review_rounds']:>6} {r['kept_findings']:>5} {r['discarded_findings']:>5} "
                  f"{r['tokens']:>10,} ${r['cost_usd']:>7.4f}")
        return 0

    if getattr(args, "session", False):
        host, chat = detect_host(cfg, getattr(args, "host", "") or "", getattr(args, "chat_provider", "") or "")
        rows = []
        for role in DELEGATED_ROLES:
            if not resolved.get(role, {}).get("enabled", True):
                continue
            qa_task = getattr(args, "qa_task", "plan")
            r_std = compute_route(cfg, catalog, routing, role, host_override=host, chat_override=chat,
                                  capabilities=caps, resolved=resolved, save=False, qa_task=qa_task)
            r_cpx = compute_route(cfg, catalog, routing, role, host_override=host, chat_override=chat,
                                  capabilities=caps, resolved=resolved, extra_signals=["contract"], save=False, qa_task=qa_task)
            remote = r_std.get("method") in ("cli", "t3") or (
                not r_std.get("ok") and (host == "t3-code" or workers == "deepseek"))
            if remote and r_std.get("ok"):
                pref = f"{r_std['provider']}/{r_std.get('model_label') or r_std.get('model_id')} {r_std.get('effort') or '—'}"
                preferences = [pref]
            else:
                preferences = ["opencode/deepseek-flash high" if remote else chat]
            rows.append({"role": role, "agent": resolved[role]["name"],
                         "preferences": preferences,
                         "standard": r_std, "complex": r_cpx})
        if args.json:
            print(json.dumps({"host": host, "chat_provider": chat, "roles": rows}, ensure_ascii=False, indent=2))
            return 0
        print(f"Host: {host} · chat: {chat}")
        print(f"\n  {'ROLE':<12} {'PREFERENCES':<26} {'STANDARD':<32} {'COMPLEX'}")
        for item in rows:
            prefs = " -> ".join(item["preferences"])
            s = item["standard"]
            c = item["complex"]
            s_m = s["model"] if s.get("provider") == "claude" and s.get("method") == "native" else s.get("model_id")
            c_m = c["model"] if c.get("provider") == "claude" and c.get("method") == "native" else c.get("model_id")
            s_txt = f"{s['provider']} {s_m} {s['effort']} ({s['method']})" if s.get("ok") else s.get("error", "?")
            c_txt = f"{c['provider']} {c_m} {c['effort']} ({c['method']})" if c.get("ok") else c.get("error", "?")
            print(f"  {item['role']:<12} {prefs:<26} {s_txt:<32} {c_txt}")
            for sk in s.get("skipped") or []:
                print(f"               [warn] skipped {sk['provider']}: {sk['reason']}")
        return 0

    if not args.role:
        print(json.dumps({"ok": False, "error": "route needs --role <role> (or --session / --report)"}))
        return 2
    ddir = resolve_demand_dir(ctx, getattr(args, "demand", None))
    decision = compute_route(
        cfg, catalog, routing, args.role,
        demand_dir=ddir, delivery=args.delivery or "", round_num=args.round,
        kind=args.kind or "default", raise_to=args.raise_to or "", reason=args.reason or "",
        dev_provider=args.dev_provider or "", host_override=args.host or "",
        chat_override=args.chat_provider or "", capabilities=caps,
        extra_signals=args.signal or [], resolved=resolved, save=not args.no_save,
        qa_task=getattr(args, "qa_task", "plan"),
        second_opinion=getattr(args, "second_opinion", False),
        without=tuple(getattr(args, "without", None) or ()),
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
        print(f"  Level:   {decision['level']}" + (f" (signals: {', '.join(decision['signals'])})" if decision["signals"] else ""))
        print(f"  Reason:  {decision['reason']}")
        for w in decision["warnings"]:
            print(f"  [warn]   {w}")
    return 0 if decision.get("ok") else 2
