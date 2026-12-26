"""AiDW route state."""

from __future__ import annotations

import re
import json
from datetime import datetime
from pathlib import Path

from aidw_core.config.context_data import state_dir
from aidw_core.infra.filesystem import file_lock, write_json_atomic
from aidw_core.config.defaults import (
    ROUTES_FILE_NAME,
    WORKER_RUNS_FILE_NAME,
)
from aidw_core.routing.complexity import SURVEY_SP_RE, parse_plan_deliveries


def current_plan_file(demand_dir: Path) -> Path | None:
    """The current plan file in a demand folder (`plan-<id>.md` without `-vN`, else highest `-vN`)."""
    if not demand_dir.is_dir():
        return None
    plans = sorted(p for p in demand_dir.glob("plan-*.md") if not p.name.startswith("plan-review-"))
    if not plans:
        return None
    plain = [p for p in plans if not re.search(r"-v\d+(?:\.\d+)?\.md$", p.name)]
    return plain[-1] if plain else plans[-1]


def load_demand_routes(demand_dir: Path | None) -> dict:
    if not demand_dir:
        return {}
    path = demand_dir / ROUTES_FILE_NAME
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_demand_route(demand_dir: Path, decision: dict) -> Path:
    """Parallel deliveries route at the same second: without the lock, one save would drop the other's route."""
    with file_lock(demand_dir / ROUTES_FILE_NAME):
        return _save_demand_route(demand_dir, decision)


def _save_demand_route(demand_dir: Path, decision: dict) -> Path:
    data = load_demand_routes(demand_dir)
    active = data.get("active") if isinstance(data.get("active"), dict) else {}
    history = data.get("history") if isinstance(data.get("history"), list) else []
    record_item = {
        "at": datetime.now().isoformat(timespec="seconds"),
        "role": decision["role"],
        "qa_task": decision.get("qa_task"),
        "agent": decision["agent"],
        "delivery": decision["delivery"],
        "round": decision["round"],
        "kind": decision["kind"],
        "level": decision["level"],
        "signals": decision["signals"],
        "tier": decision["tier"],
        "host": decision.get("host"),
        "provider": decision["provider"],
        "model": decision["model"],
        "model_id": decision["model_id"],
        "effort": decision["effort"],
        "variant": decision.get("variant", ""),
        "t3_provider": decision.get("t3_provider", ""),
        "method": decision["method"],
        "reason": decision["reason"],
    }
    active[decision["role"]] = record_item
    history.append(record_item)
    data = {"updated_at": record_item["at"], "active": active, "history": history[-200:]}
    path = demand_dir / ROUTES_FILE_NAME
    write_json_atomic(path, data)
    return path


def record_worker_run(demand_dir: Path, run: dict, limit: int) -> None:
    """One line per CLI worker run. Append-only: parallel deliveries end at the same time. `failures` (in a row, this
    run included) and `limit` are for the panel; the route counts again from the runs."""
    run = {"at": datetime.now().isoformat(timespec="seconds"), **run}
    run["failures"] = consecutive_worker_failures([*load_worker_runs(demand_dir), run], run["role"],
                                                  run.get("delivery") or "",
                                                  provider=run.get("provider") or "opencode")
    line = json.dumps({**run, "limit": limit}, ensure_ascii=False)
    with (demand_dir / WORKER_RUNS_FILE_NAME).open("a", encoding="utf-8", newline="\n") as f:
        f.write(line + "\n")


def load_worker_runs(demand_dir: Path | None) -> list[dict]:
    if not demand_dir:
        return []
    try:
        lines = (demand_dir / WORKER_RUNS_FILE_NAME).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    runs = []
    for line in lines:
        try:
            run = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(run, dict):
            runs.append(run)
    return runs


def consecutive_worker_failures(runs: list[dict], role: str, delivery: str = "", kind: str = "default",
                                provider: str = "opencode") -> int:
    """Failures in a row of a role on a delivery, counting the call about to be made. A failure is a run that ended
    in error or without a valid result, or work sent back: a `fix` after a run that had ended well. Only a new task
    (not a fix) that ends well clears the count, so a delivery that reached Max stays on Max until it is accepted.
    A run or a call without a delivery counts for all of them (the short path does not name one). Only runs of
    `provider` count (a record without `provider` is OpenCode): Codex and Antigravity failures never move OpenCode."""
    wanted = delivery.strip().upper()
    failures, last_ok = 0, False
    for run in runs:
        if (run.get("provider") or "opencode") != provider:
            continue
        ran_on = str(run.get("delivery") or "").upper()
        if run.get("role") != role or (wanted and ran_on and ran_on != wanted):
            continue
        is_fix = run.get("kind") == "fix"
        failures += int(is_fix and last_ok)
        last_ok = bool(run.get("ok"))
        if not last_ok:
            failures += 1
        elif not is_fix:
            failures = 0
    return failures + int(kind == "fix" and last_ok)


def route_for(demand_dir: Path, role: str, delivery: str = "") -> dict:
    """The saved decision to execute: the role's latest one, or the latest of that delivery (parallel deliveries of
    the same role overwrite each other's active route)."""
    data = load_demand_routes(demand_dir)
    wanted = delivery.strip().upper()
    if not wanted:
        active = data.get("active") if isinstance(data.get("active"), dict) else {}
        return active.get(role) or {}
    history = data.get("history") if isinstance(data.get("history"), list) else []
    return next((h for h in reversed(history) if h.get("role") == role and h.get("delivery") == wanted), {})


def resolve_demand_dir(ctx: dict | None, demand: str | None) -> Path | None:
    if not demand:
        return None
    p = Path(demand)
    if p.is_dir() or p.is_absolute() or "/" in demand or "\\" in demand:
        return p.resolve()
    return (state_dir(ctx) / demand).resolve()


def parse_demand_complexity(demand_dir: Path | None, delivery: str = "", role: str = "") -> dict:
    """Collects objective complexity signals from a demand folder: plan deliveries, survey SP, card type,
    previous coder provider (for cross-provider review), first-round provider (for round stickiness), and
    failed fix count."""
    info: dict = {"files": None, "systems": None, "signals": [], "story_points": None, "card_type": "",
                  "dev_provider": None, "first_round_provider": None, "failed_fixes": 0, "delivery_found": False}
    if not demand_dir or not demand_dir.is_dir():
        return info
    demand_json = demand_dir / "demand.json"
    if demand_json.is_file():
        try:
            dm = json.loads(demand_json.read_text(encoding="utf-8"))
            did = str(dm.get("id") or demand_dir.name).lower()
            prefix = did.split("-", 1)[0] if "-" in did else ""
            if prefix in ("bug", "us", "dt", "feat", "fix", "pr", "lv", "inv"):
                info["card_type"] = prefix
        except (OSError, json.JSONDecodeError):
            pass
    plan = current_plan_file(demand_dir)
    if plan:
        deliveries = parse_plan_deliveries(plan.read_text(encoding="utf-8", errors="replace"))
        wanted = delivery.strip().upper()
        if wanted and wanted in deliveries:
            d = deliveries[wanted]
            info.update(files=d["files"], systems=d["systems"], signals=list(d["signals"]), delivery_found=True)
        elif deliveries:
            all_sigs: list[str] = []
            total_files = 0
            has_files = False
            max_sys = 1
            for d in deliveries.values():
                for s in d["signals"]:
                    if s not in all_sigs:
                        all_sigs.append(s)
                if d["files"] is not None:
                    total_files += d["files"]
                    has_files = True
                max_sys = max(max_sys, d["systems"], d["plan_systems"])
            info.update(files=total_files if has_files else None, systems=max_sys, signals=all_sigs,
                        delivery_found=not wanted)
    for sf in sorted(demand_dir.glob("survey-*.md")):
        if m := SURVEY_SP_RE.search(sf.read_text(encoding="utf-8", errors="replace")):
            info["story_points"] = int(m.group(1))
            break
    routes = load_demand_routes(demand_dir)
    hist = routes.get("history") if isinstance(routes.get("history"), list) else []
    wanted_del = delivery.strip().upper()
    for entry in reversed(hist):
        if entry.get("role") == "coder" and (not wanted_del or entry.get("delivery", "").upper() == wanted_del):
            info["dev_provider"] = entry.get("provider")
            break
    if role:
        for entry in hist:
            if entry.get("role") == role and entry.get("round", 1) == 1 and (
                not wanted_del or entry.get("delivery", "").upper() == wanted_del
            ):
                info["first_round_provider"] = entry.get("provider")
                break
    metrics_file = demand_dir / "metrics.md"
    if metrics_file.is_file():
        for line in metrics_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.startswith("| 2"):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 6 and cells[5] in ("implementation_failed", "tests_failed"):
                info["failed_fixes"] += 1
    return info
