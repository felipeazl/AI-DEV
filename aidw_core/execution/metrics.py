"""Delegation and orchestrator metrics helpers."""

from __future__ import annotations

import time
import re
import json
from datetime import datetime
import argparse
from pathlib import Path
from datetime import date

from aidw_core.config.agents import attach_variants, resolve
from aidw_core.config.base import slugify
from aidw_core.config.context_data import available_skills, load_context
from aidw_core.routing.config import escalate_after, load_routing
from aidw_core.routing.models import EFFORTS
from aidw_core.execution.contracts import ROLE_STATES
from aidw_core.config.paths import (
    CODEX_HOME,
)
from aidw_core.config.defaults import (
    CODEX_NS,
    ORCHESTRATOR,
)
from aidw_core.infra.report import Report, header
from aidw_core.routing.state import load_demand_routes, record_worker_run, route_for


def fmt_window(w: dict | None, fmt: str) -> str:
    if w and w.get("stale"):
        return "no current data"
    if not w or w.get("pct") is None:
        return "?"
    when = f" (resets {datetime.fromtimestamp(w['resets_at']).strftime(fmt)})" if w.get("resets_at") else ""
    return f"{w['pct']:.0f}%{when}"


def claude_limits(events: list[dict]) -> str:
    for e in reversed(events):
        if e.get("type") == "rate_limit_event":
            windows = (e.get("rate_limit_info") or {}).get("unifiedWindows") or {}
            out = {}
            for key, name in (("five_hour", "5h"), ("seven_day", "week")):
                w = windows.get(key) or {}
                if w.get("utilization") is not None:
                    out[name] = {"pct": round(w["utilization"] * 100), "resets_at": w.get("resetsAt")}
            if out:
                return (f"Claude 5h {fmt_window(out.get('5h'), '%H:%M')} · week "
                        f"{fmt_window(out.get('week'), '%d/%m %H:%M')}")
    return "Claude limits ?"


def codex_limits() -> str:
    """ChatGPT plan windows from the most recent event of the Codex sessions."""
    root = CODEX_HOME / "sessions"
    try:
        files = sorted(root.rglob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)[:3]
    except OSError:
        return "Codex limits ?"
    for f in files:
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()[-400:]
        except OSError:
            continue
        for line in reversed(lines):
            if '"rate_limits"' not in line:
                continue
            try:
                payload = json.loads(line).get("payload") or {}
            except json.JSONDecodeError:
                continue
            rl = payload.get("rate_limits") or (payload.get("info") or {}).get("rate_limits")
            if not rl:
                continue
            parts = []
            for key in ("primary", "secondary"):
                w = rl.get(key) or {}
                if w.get("used_percent") is None:
                    continue
                minutes = w.get("window_minutes") or 0
                name = {300: "5h", 10080: "week", 43200: "month"}.get(minutes, f"{minutes // 60}h")
                stale = bool(w.get("resets_at")) and w["resets_at"] < time.time()
                parts.append(f"{name} " + fmt_window({"pct": w["used_percent"], "resets_at": w.get("resets_at"),
                                                      "stale": stale}, "%H:%M" if name == "5h" else "%d/%m %H:%M"))
            if parts:
                plan = f" ({rl['plan_type']})" if rl.get("plan_type") else ""
                return f"Codex{plan} " + " · ".join(parts)
    return "Codex limits ?"


def append_metrics(demand: Path, row: dict) -> None:
    f = demand / "metrics.md"
    head = ("| Date | Agent | Model | Effort | Label | State | Turns or tools | Duration | Input tokens "
            "(with cache) | Output tokens | Cost (USD) | Plan limits | Level | Signals |\n"
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n")
    cost = f"{row['cost_usd']:.4f}" if row["cost_usd"] is not None else "—"
    level = row.get("level") or "—"
    signals = row.get("signals") or "—"
    if isinstance(signals, list):
        signals = ", ".join(signals) or "—"

    def num(v) -> str:
        return f"{v:,}" if isinstance(v, int) else "—"

    line = (f"| {row['date']} | {row['agent']} | {row['model']} | {row['effort'] or '—'} | "
            f"{row['label']} | {row['state']} | {num(row['turns'])} | {row['duration_s']}s | "
            f"{num(row['tokens_in'])} | {num(row['tokens_out'])} | {cost} | {row['limits']} | "
            f"{level} | {signals} |\n")
    if not f.exists():
        f.write_text("# Demand metrics\n\nReal usage of each delegation (recorded by "
                     "`aidw.py delegate` or `aidw.py record`). For Claude's native subagent, the input "
                     "is the total tokens and the output is —.\n\n" + head, encoding="utf-8", newline="\n")
    elif not f.read_bytes().endswith(b"\n"):
        line = "\n" + line  # file edited by hand without the trailing newline
    with f.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(line)
    append_delivery_usage(demand, row)


def append_delivery_usage(demand: Path, row: dict) -> None:
    """One line per run of a delivery, the source of `delivery-metrics.md`. Append-only: runs end in parallel."""
    delivery = str(row.get("delivery") or "").strip().upper()
    if delivery:
        entry = {"at": datetime.now().isoformat(timespec="seconds"), "delivery": delivery,
                 "agent": row.get("agent"), "model": row.get("model"), "label": row.get("label"),
                 "state": row.get("state"), "kind": row.get("kind") or "default",
                 "duration_s": row.get("duration_s"), "tokens_in": row.get("tokens_in"),
                 "tokens_out": row.get("tokens_out"), "cost_usd": row.get("cost_usd")}
        with (demand / DELIVERY_USAGE_FILE).open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


DELIVERY_USAGE_FILE = "delivery-usage.jsonl"
DELIVERY_METRICS_FILE = "delivery-metrics.md"
FAILED_RUN_STATES = frozenset({"implementation_failed", "environment_blocked", "missing_state",
                               "agent_wrote", "failed", ""})


def delivery_from_label(history: list[dict], label: str) -> str:
    """The routed delivery a label starts with; the longest wins (`E10-r1` is E10, not E1)."""
    text = str(label or "").strip().lower()
    best, match = "", ""
    for entry in history or []:
        if not isinstance(entry, dict):
            continue
        delivery = str(entry.get("delivery") or "").strip()
        low = delivery.lower()
        if not text or not low:
            continue
        if text == low or text.startswith(low + "-"):
            if len(low) > len(best):
                best, match = low, delivery.upper()
    return match


def record_delivery(routes: dict, role: str, label: str, requested: str = "") -> str:
    """Named by the call, else by the label, else the role's active route (parallel deliveries overwrite that one)."""
    wanted = str(requested or "").strip().upper()
    if wanted:
        return wanted
    history = routes.get("history") if isinstance(routes.get("history"), list) else []
    matched = delivery_from_label(history, label)
    if matched:
        return matched
    active = routes.get("active") if isinstance(routes.get("active"), dict) else {}
    entry = active.get(role) if isinstance(active.get(role), dict) else {}
    return str(entry.get("delivery") or "").strip().upper()


def load_delivery_usage(path: Path) -> list[dict]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    entries = []
    for line in lines:
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def delivery_runs(entries: list[dict], delivery: str) -> list[dict]:
    """The runs of a delivery and of the parts it was split into (`E1-P1`)."""
    own = re.compile(rf"{re.escape(delivery)}(-P\d+)?", re.IGNORECASE)
    return [e for e in entries if not e.get("accepted") and own.fullmatch(str(e.get("delivery") or "").strip())]


def summarize_delivery(runs: list[dict]) -> dict:
    prices = [run["cost_usd"] for run in runs if run.get("cost_usd")]  # 0 or none: a subscription, not a free run
    return {"runs": len(runs),
            "fix_runs": sum(run.get("kind") == "fix" for run in runs),
            "failed_runs": sum((run.get("state") or "") in FAILED_RUN_STATES for run in runs),
            **{key: sum(run.get(key) or 0 for run in runs) for key in ("duration_s", "tokens_in", "tokens_out")},
            "cost_usd": round(sum(prices), 4) if prices else None, "unpriced_runs": len(runs) - len(prices)}


def orchestrator_cost_from_text(text: str) -> float | None:
    total, found = 0.0, False
    for line in text.split("## By step", 1)[0].splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != len(ORCH_COLS):
            continue
        try:
            total += float(cells[-1])
            found = True
        except ValueError:
            continue
    return round(total, 4) if found else None


def render_delivery_metrics(accepted: dict[str, str], usage: list[dict], chat_cost: float | None) -> str:
    lines = [
        "# Delivery metrics", "",
        "Cost per accepted delivery, for the runs that built, reviewed and corrected it.", "",
        "| Delivery | Accepted at | Runs | Fix runs | Failed runs | Agent time | Input tokens (with cache) | "
        "Output tokens | Equiv. cost (USD) | Runs without a price |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for delivery, accepted_at in accepted.items():
        stats = summarize_delivery(delivery_runs(usage, delivery))
        cost = f"{stats['cost_usd']:.4f}" if stats["cost_usd"] is not None else "—"
        lines.append(f"| {delivery} | {accepted_at} | {stats['runs']} | {stats['fix_runs']} | "
                     f"{stats['failed_runs']} | {stats['duration_s']}s | {stats['tokens_in']:,} | "
                     f"{stats['tokens_out']:,} | {cost} | {stats['unpriced_runs']} |")
    if chat_cost is not None:
        lines += ["", f"Chat cost in this demand (`orchestrator-metrics.md`): US$ {chat_cost:.2f} — "
                      "not divided by delivery."]
    return "\n".join(lines) + "\n"


def record_accepted(args: argparse.Namespace) -> int:
    """The user approved a delivery: rewrites the table of the accepted ones."""
    demand = Path(args.demand).resolve()
    delivery = str(getattr(args, "delivery", None) or "").strip().upper()
    if not delivery:
        print(json.dumps({"ok": False, "error": "record --accepted needs --delivery"}, ensure_ascii=False))
        return 2
    usage_path = demand / DELIVERY_USAGE_FILE
    entries = load_delivery_usage(usage_path)
    runs = delivery_runs(entries, delivery)
    if not runs:
        print(json.dumps({"ok": False, "error": f"no runs recorded for delivery {delivery}"}, ensure_ascii=False))
        return 2
    accepted_at = datetime.now().isoformat(timespec="seconds")
    with usage_path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps({"at": accepted_at, "delivery": delivery, "accepted": True},
                            ensure_ascii=False) + "\n")
    entries.append({"at": accepted_at, "delivery": delivery, "accepted": True})
    accepted: dict[str, str] = {}
    for entry in entries:
        if entry.get("accepted"):
            name = str(entry.get("delivery") or "").strip().upper()
            if name:
                accepted[name] = str(entry.get("at") or "")
    chat_cost = None
    chat_file = demand / ORCH_METRICS
    if chat_file.is_file():
        try:
            chat_cost = orchestrator_cost_from_text(chat_file.read_text(encoding="utf-8"))
        except OSError:
            chat_cost = None
    text = render_delivery_metrics(accepted, entries, chat_cost)
    metrics_path = demand / DELIVERY_METRICS_FILE
    metrics_path.write_text(text, encoding="utf-8", newline="\n")
    stats = summarize_delivery(runs)
    print(json.dumps({"ok": True, "file": metrics_path.as_posix(), "delivery": delivery, **stats},
                     ensure_ascii=False))
    return 0


def recorded_by_mod(demand: Path, row: dict) -> dict | None:
    """The delegation the aidw-mods mod already recorded (with the numbers) among the last lines of metrics.md: a
    `record` without numbers would repeat the line, empty. Returns its turns, duration and tokens."""
    f = demand / "metrics.md"
    if not f.exists():
        return None
    text = f.read_text(encoding="utf-8")
    rows = [r for r in text.splitlines() if r.startswith("| 2")][-3:]
    for r in reversed(rows):
        c = [x.strip() for x in r.strip().strip("|").split("|")]
        if len(c) >= 9 and c[0] == row["date"] and c[1] == row["agent"] and c[4] == row["label"] and c[8] != "—":
            num = lambda v: int(v.replace(",", "")) if v.replace(",", "").isdigit() else None
            return {"turns": num(c[6]), "duration_s": num(c[7].rstrip("s")) or 0, "tokens_in": num(c[8])}
    return None


# API price in US$ per million tokens (input, output, cache read), by model id prefix; the first one that matches
# wins. Cache writes cost 2× the input (1h TTL, the Claude Code chat's). A yardstick of the weight on the plan limit,
# not the bill: a subscription has no per-token charge.
# The mods read these tables by position, not by column name.


def api_cost(model: str, tokens_in: int, cache_write: int, cache_read: int, tokens_out: int) -> float | None:
    model = re.sub(r"-\d{8}$", "", model)  # dated id
    # a prefix ending in a version does not cover the next one: claude-opus-5 is not claude-opus-5-7
    price = next((p for p in API_PRICES if model.startswith(p[0])
                  and not (p[0][-1].isdigit() and re.match(r"-\d", model[len(p[0]):]))), None)
    if price is None:
        return None
    _, inp, out, read = price
    return (tokens_in * inp + cache_write * inp * 2 + cache_read * read + tokens_out * out) / 1_000_000


def record_orchestrator(args: argparse.Namespace) -> int:
    """Adds one turn of the main chat (the orchestrator) to the session-and-model row of the orchestrator metrics
    file."""
    f = Path(args.demand).resolve() / ORCH_METRICS
    session, model = args.session[:8], args.model or "?"
    rows: list[list[str]] = []
    steps: list[list[str]] = []
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) == len(ORCH_COLS) and re.fullmatch(r"[0-9a-f-]{4,}", cells[0]):
                rows.append(cells)
            elif len(cells) == len(STEP_COLS) and re.fullmatch(r"[A-Z][A-Z_]*", cells[0]):
                steps.append(cells)

    def num(s: str) -> int:
        return int(re.sub(r"\D", "", s) or 0)

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    row = next((r for r in rows if r[0] == session and r[3] == model), None)
    if row is None:
        row = [session, now, now, model, "0", "0s", "0", "0", "0", "0", "—"]
        rows.append(row)
    sums = [num(row[4]) + 1, num(row[5]) + round((args.duration_ms or 0) / 1000), num(row[6]) + args.input,
            num(row[7]) + args.cache_write, num(row[8]) + args.cache_read, num(row[9]) + args.output]
    cost = api_cost(model, *sums[2:])
    f.parent.mkdir(parents=True, exist_ok=True)
    row[2:] = [now, model, str(sums[0]), f"{sums[1]}s", *(f"{n:,}" for n in sums[2:]),
               f"{cost:.2f}" if cost is not None else "—"]
    # per step (the step recorded in demand.json when the turn started): adds each turn's cost on its own model
    step = (args.step or "").strip().upper() or NO_STEP
    srow = next((r for r in steps if r[0] == step), None)
    if srow is None:
        srow = [step, "0", "0s", "0", "0", "0", "0", "—"]
        steps.append(srow)
    turn = (args.input, args.cache_write, args.cache_read, args.output)
    ssums = [num(srow[1]) + 1, num(srow[2]) + round((args.duration_ms or 0) / 1000),
             *(num(srow[3 + i]) + turn[i] for i in range(4))]
    tcost = api_cost(model, *turn)
    prev = None if srow[7] == "—" else float(srow[7].replace(",", "."))
    scost = None if tcost is None and prev is None else (prev or 0) + (tcost or 0)
    srow[1:] = [str(ssums[0]), f"{ssums[1]}s", *(f"{n:,}" for n in ssums[2:]),
                f"{scost:.4f}" if scost is not None else "—"]
    f.write_text("# Orchestrator metrics\n\nUsage of the main chat (the orchestrator) by session and model, added on "
                 "every turn by the aidw-mods mod. The cost is the API-price equivalent (cache written at 2× the input), "
                 "a yardstick of the weight on the plan limit, not the bill. The delegations are in metrics.md.\n\n"
                 "| " + " | ".join(ORCH_COLS) + " |\n|" + "---|" * len(ORCH_COLS) + "\n"
                 + "".join("| " + " | ".join(r) + " |\n" for r in rows)
                 + "\n## By step\n\nThe same turns added up by the demand step they happened in.\n\n"
                 "| " + " | ".join(STEP_COLS) + " |\n|" + "---|" * len(STEP_COLS) + "\n"
                 + "".join("| " + " | ".join(r) + " |\n" for r in steps), encoding="utf-8", newline="\n")
    print(json.dumps({"ok": True, "file": f.as_posix(), "session": session, "model": model, "turns": sums[0],
                      "cost_usd": cost}, ensure_ascii=False))
    return 0


def codex_subagent_usage(task_name: str) -> dict | None:
    """Real tokens, duration and model of the Codex subagent, from its session in ~/.codex/sessions
    (the most recent one whose agent_path ends in /<task_name>)."""
    root = CODEX_HOME / "sessions"
    try:
        files = sorted(root.rglob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)[:60]
    except OSError:
        return None
    for f in files:
        try:
            with f.open(encoding="utf-8", errors="replace") as fh:
                meta = json.loads(fh.readline()).get("payload") or {}
                if not str(meta.get("agent_path", "")).endswith("/" + task_name):
                    continue
                lines = fh.readlines()
        except (OSError, json.JSONDecodeError):
            continue
        usage, model, effort, last_ts, turns = {}, None, None, meta.get("timestamp"), 0
        for line in lines:
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            last_ts = e.get("timestamp") or last_ts
            payload = e.get("payload") or {}
            if e.get("type") == "turn_context":
                model = payload.get("model")
                effort = payload.get("effort")
                turns += 1
            info = payload.get("info") if isinstance(payload, dict) else None
            if isinstance(info, dict) and info.get("total_token_usage"):
                usage = info["total_token_usage"]
        duration = 0
        try:
            t0 = datetime.fromisoformat(meta["timestamp"].replace("Z", "+00:00"))
            t1 = datetime.fromisoformat(last_ts.replace("Z", "+00:00"))
            duration = round((t1 - t0).total_seconds())
        except (KeyError, AttributeError, ValueError):
            pass
        return {"tokens_in": usage.get("input_tokens", 0),
                "tokens_out": usage.get("output_tokens", 0) + usage.get("reasoning_output_tokens", 0),
                "duration_s": duration, "model": model, "effort": effort,
                "turns": turns or None, "thread": meta.get("id")}
    return None


def execution_record(requested_model: str, requested_effort: str, observed_model: str, observed_effort: str,
                     source: str, provider: str, is_t3: bool) -> dict:
    """Comparison of what AiDW requested with evidence emitted by the provider, never a capability guess."""
    comparable = observed_model
    if provider == "gemini" and is_t3 and observed_model.startswith("gemini-"):
        base, _, suffix = observed_model.rpartition("-")
        if suffix in EFFORTS:
            observed_effort = observed_effort or suffix
            if requested_model == base:
                comparable = base
    if provider == "claude" and requested_model in ("haiku", "sonnet", "opus", "fable"):
        if re.fullmatch(rf"claude-{requested_model}-\d+(?:[.-]\d+)*", observed_model):
            comparable = requested_model
    model_status = "unknown" if not requested_model or not observed_model else (
        "match" if comparable == requested_model else "mismatch")
    effort_status = "unknown" if not requested_effort or not observed_effort else (
        "match" if requested_effort == observed_effort else "mismatch")
    return {"requested_model": requested_model or None, "requested_effort": requested_effort or None,
            "executed_model": observed_model or None, "executed_effort": observed_effort or None,
            "source": source, "model_status": model_status, "effort_status": effort_status}


def append_execution(demand: Path, agent: str, provider: str, host: str | None, t3_task: str | None,
                     label: str, execution: dict) -> None:
    """Append one compact, content-free execution trace for every `record` call."""
    event = {"recorded_at": datetime.now().astimezone().isoformat(timespec="seconds"), "agent": agent,
             "provider": provider, "host": host or None, "t3_task": t3_task or None, "label": label,
             "execution": execution}
    with (demand / "executions.jsonl").open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")


def record(cfg: dict, catalog: dict, args: argparse.Namespace) -> int:
    """Records a delegation made with a native subagent: metrics.md + header and summary."""
    if getattr(args, "codex_task", None) and cfg["provider"]["name"] != "codex":
        # a Codex delegation (global install) on a machine whose config is Claude's: Codex models and tokens
        cfg = json.loads(json.dumps(cfg))
        cfg["provider"]["name"] = "codex"
    rep = Report(quiet=True)
    ctx = load_context(cfg, rep)
    resolved = resolve(cfg, catalog, ctx, available_skills(ctx, rep), rep)
    routing = load_routing(rep, ctx)
    provider = cfg["provider"]["name"]
    attach_variants(resolved, routing, catalog, rep)
    wanted = slugify(args.agent.rsplit(":", 1)[-1])
    if wanted.startswith(CODEX_NS) and not any(wanted in (r, a["name"]) for r, a in resolved.items()):
        wanted = wanted[len(CODEX_NS):]
    role, effort, model = None, args.effort or "", None
    for r, a in resolved.items():
        if r == ORCHESTRATOR:
            continue
        if wanted in (r, a["name"]):
            role = r
            break
        for name, v in a["variants"].items():
            if wanted == name:
                role, effort, model = r, effort or v["effort"], v["model"]
                break
        if role:
            break
    if role is None:
        print(json.dumps({"error": f"unknown agent {args.agent!r}"}, ensure_ascii=False))
        return 2
    a = resolved[role]
    demand = Path(args.demand).resolve()
    demand.mkdir(parents=True, exist_ok=True)
    routes = load_demand_routes(demand)
    active_route = (routes.get("active") or {}).get(role) or {}
    delivery = record_delivery(routes, role, args.label, getattr(args, "delivery", None))
    if delivery:
        active_route = route_for(demand, role, delivery) or active_route
    if getattr(args, "model", None):
        req_m = args.model.strip()
        if req_m in catalog:
            model = {**catalog[req_m], "key": req_m}
        else:
            match = next(({**m, "key": k} for k, m in catalog.items()
                          if m.get("model_id") == req_m or m.get("alias") == req_m), None)
            model = match or {"key": req_m, "model_id": req_m, "name": req_m, "label": req_m, "efforts": list(EFFORTS)}
    elif active_route.get("model_id"):
        rm = active_route["model_id"]
        match = next(({**m, "key": k} for k, m in catalog.items()
                      if m.get("model_id") == rm or k == rm), None)
        model = match or {"key": rm, "model_id": rm, "name": rm,
                          "label": active_route.get("model_label") or rm, "efforts": list(EFFORTS)}
    model = model or a["model"]
    if not effort and active_route.get("effort"):
        effort = active_route["effort"]
    if not effort and model.get("efforts"):
        effort = a["effort"]
    if not model.get("efforts"):
        effort = ""
    requested_model = model["model_id"] if getattr(args, "model", None) else active_route.get("model_id") or ""
    requested_effort = args.effort or active_route.get("effort") or ""
    level = getattr(args, "level", None) or active_route.get("level") or ""
    raw_signals = getattr(args, "signals", None)
    signals = raw_signals if raw_signals is not None else active_route.get("signals") or []
    row = {"date": date.today().isoformat(), "agent": a["name"], "model": model["model_id"],
           "effort": effort, "label": args.label, "state": args.state or "missing_state", "turns": None,
           "duration_s": round((args.duration_ms or 0) / 1000), "tokens_in": args.tokens,
           "tokens_out": None, "cost_usd": None, "limits": "—", "level": level, "signals": signals,
           "delivery": delivery, "kind": active_route.get("kind") or "default"}
    if args.tool_uses is not None:
        row["turns"] = args.tool_uses  # in the Claude subagent, the column holds the tool calls
    if args.usage_model:  # the mod added up the usage of each subagent response: the equivalent cost at API price
        row["cost_usd"] = api_cost(args.usage_model, args.input, args.cache_write, args.cache_read, args.output)
    codex_usage = None
    if provider == "codex" and args.codex_task:
        codex_usage = codex_subagent_usage(args.codex_task)
        if codex_usage:
            row.update({k: codex_usage[k] for k in ("tokens_in", "tokens_out", "duration_s", "turns")})
            if codex_usage.get("model") and codex_usage["model"] != model["model_id"]:
                row["model"] = codex_usage["model"]
        else:
            rep.warn(f"session of subagent {args.codex_task!r} not found in {CODEX_HOME / 'sessions'}")
        row["limits"] = codex_limits()
    rec_provider = (getattr(args, "provider", None) or active_route.get("provider") or provider).strip().lower()
    is_t3 = bool(getattr(args, "t3_task", None)) or getattr(args, "host", None) in ("t3", "t3-code")
    known = recorded_by_mod(demand, row) if args.tokens is None and not args.codex_task else None
    if known:
        row.update(known)
        rep.warn("the aidw-mods mod already recorded this delegation: nothing was written")
    else:
        append_metrics(demand, row)
        if is_t3 and rec_provider in ("opencode", "codex", "gemini", "antigravity", "claude"):
            state = row["state"]
            record_worker_run(demand, {
                "role": role, "agent": a["display"], "delivery": delivery,
                "kind": row["kind"], "provider": rec_provider, "model_id": model["model_id"],
                "label": args.label, "state": state,
                "ok": state in ROLE_STATES.get(role, ()) and state != "implementation_failed",
            }, escalate_after(routing))
    observed_model = getattr(args, "executed_model", None) or ""
    observed_effort = getattr(args, "executed_effort", None) or ""
    source = "explicit" if observed_model or observed_effort else "unknown"
    if rec_provider == "claude" and not observed_model and args.usage_model:
        observed_model, source = args.usage_model, "claude_usage_model"
    if codex_usage:
        if not observed_model and codex_usage.get("model"):
            observed_model, source = codex_usage["model"], "codex_turn_context"
        if not observed_effort and codex_usage.get("effort"):
            observed_effort = codex_usage["effort"]
            if source == "unknown":
                source = "codex_turn_context"
    execution = execution_record(requested_model, requested_effort, observed_model, observed_effort, source,
                                 rec_provider, is_t3)
    for field in ("model", "effort"):
        if execution[f"{field}_status"] == "mismatch":
            rep.warn(f"{field} mismatch: requested {execution['requested_' + field]}, "
                     f"observed {execution['executed_' + field]}")
    append_execution(demand, a["name"], rec_provider, getattr(args, "host", None), getattr(args, "t3_task", None),
                     args.label, execution)
    real_id = row["model"] != model["model_id"]
    if real_id:  # the Codex session ran on another model: the header shows the real one
        real = next((m for m in catalog.values() if m["model_id"] == row["model"]), {})
        model = {**model, "name": real.get("name", row["model"]), "label": real.get("label", row["model"]),
                 "model_id": row["model"]}
    head_model = dict(model)
    if rec_provider != provider and not str(head_model.get("label") or "").startswith(f"{rec_provider}"):
        head_model["label"] = f"{rec_provider} {head_model['model_id']}"
    head = header({**a, "model": head_model}, effort)
    if row["tokens_out"] is None:
        tokens = f"{row['tokens_in']:,} tokens" if row["tokens_in"] is not None else "no usage reported"
    else:
        tokens = f"{row['tokens_in']:,} input tokens + {row['tokens_out']:,} output"
    shown = model["name"] + (f" ({row['model']})" if real_id else "")  # same family, different versions
    parts = [f"{a['display']} ({args.label})", shown, f"effort {effort or '—'}", tokens, f"{row['duration_s']} s"]
    if getattr(args, "host", None):
        parts.append(f"host {args.host}")
    if getattr(args, "t3_task", None):
        parts.append(f"t3:{args.t3_task}")
    if row["limits"] != "—":
        parts.append(row["limits"])
    print(json.dumps({"header": head, "resumo": " | ".join(parts), **row, "execution": execution,
                      "provider": rec_provider,
                      "host": getattr(args, "host", None), "t3_task": getattr(args, "t3_task", None),
                      "warnings": rep.warnings},
                     ensure_ascii=False))
    return 0


# Checked 2026-12-26 against the official pricing. Known limit: Haiku 5.5 above 100k prompt tokens costs
# 0.50 / 2.50 / 0.05, which the per-session sum cannot apply.
API_PRICES = (("claude-opus-5-6", 4, 20, 0.2), ("claude-opus-5-5", 4, 20, 0.2), ("claude-opus-5", 5, 25, 0.5),
              ("claude-opus-4-", 5, 25, 0.5), ("claude-opus-4", 5, 25, 0.5), ("claude-opus", 4, 20, 0.2),
              ("claude-sonnet-5-6", 2, 10, 0.1), ("claude-sonnet-5-5", 2, 10, 0.1),
              ("claude-sonnet-5", 2, 10, 0.2), ("claude-sonnet-4-", 3, 15, 0.3), ("claude-sonnet-4", 3, 15, 0.3),
              ("claude-sonnet", 2, 10, 0.1),
              ("claude-haiku-5-5", 0.1, 0.5, 0.01), ("claude-haiku", 1, 5, 0.1),
              ("claude-fable-5-2", 8, 40, 0.2), ("claude-fable-5-1", 10, 50, 0.25),
              ("claude-fable-5", 10, 50, 1.0), ("claude-fable", 8, 40, 0.2),
              ("gemini-4-carbon", 4, 20, 0.2), ("gemini-4-neon", 3, 15, 0.15),
              ("gemini-4-hydrogen", 1.5, 7.5, 0.075), ("gemini-helium", 1.5, 7.5, 0.075))


ORCH_METRICS = "orchestrator-metrics.md"


ORCH_COLS = ("Session", "Started", "Updated", "Model", "Turns", "Duration", "Input", "Cache written",
             "Cache read", "Output", "Equiv. cost (USD)")


STEP_COLS = ("Step", "Turns", "Duration", "Input", "Cache written", "Cache read", "Output", "Equiv. cost (USD)")


NO_STEP = "NO_STEP"   # turns before any step was recorded
