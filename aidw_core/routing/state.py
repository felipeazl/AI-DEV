"""AiDW route state."""

from __future__ import annotations

import re
import json
from datetime import datetime
from pathlib import Path

from aidw_core.config.context_data import state_dir
from aidw_core.infra.filesystem import file_lock, write_json_atomic
from aidw_core.config.defaults import (
    RISKS,
    ROUTES_FILE_NAME,
)
DELIVERY_HEAD_RE = re.compile(r"(?m)^###\s+(E\d+)\s*[—–:\-]")
RISK_LINE_RE = re.compile(r"(?mi)^\s*-\s*Ris(?:k|co)\s*:\s*(.+)$")


def current_plan_file(demand_dir: Path) -> Path | None:
    """The current plan file in a demand folder (`plan-<id>.md` without `-vN`, else highest `-vN`)."""
    if not demand_dir.is_dir():
        return None
    plans = sorted(p for p in demand_dir.glob("plan-*.md") if not p.name.startswith("plan-review-"))
    if not plans:
        return None
    plain = [p for p in plans if not re.search(r"-v\d+(?:\.\d+)?\.md$", p.name)]
    return plain[-1] if plain else plans[-1]


def plan_risks(demand_dir: Path | None, delivery: str = "") -> list[str]:
    """The risks of the `Risk:` line of a delivery of the current plan; without `delivery`, of every delivery."""
    plan = current_plan_file(demand_dir) if demand_dir else None
    if not plan:
        return []
    text = plan.read_text(encoding="utf-8", errors="replace")
    wanted, found = delivery.strip().upper(), []
    for m in DELIVERY_HEAD_RE.finditer(text):
        if wanted and m.group(1).upper() != wanted:
            continue
        block = re.split(r"(?m)^##", text[m.end():])[0]
        for line in RISK_LINE_RE.findall(block):
            found += [x for x in re.findall(r"[a-z_]+", line.lower()) if x in RISKS]
    return list(dict.fromkeys(found))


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
        "agent": decision["agent"],
        "delivery": decision["delivery"],
        "row": decision["row"],
        "failures": decision.get("failures", 0),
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
