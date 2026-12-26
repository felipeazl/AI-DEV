"""AiDW guard commands."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from aidw_core.config.context_data import load_context
from aidw_core.infra.guard import guard_check, guard_snapshot, worktree_fingerprint
from aidw_core.infra.report import Report
from aidw_core.routing.state import resolve_demand_dir


def guard_command(cfg: dict, args: argparse.Namespace) -> int:
    ctx = load_context(cfg, Report(quiet=True))
    ddir = resolve_demand_dir(ctx, args.demand)
    wt = Path(args.worktree).resolve()
    label = getattr(args, "label", None) or "default"
    if args.guard_action == "snapshot":
        res = guard_snapshot(wt, ddir, label=label)
        print(json.dumps(res, ensure_ascii=False, indent=2) if args.json else json.dumps(res, ensure_ascii=False))
        return 0 if res.get("ok") else 2
    res = guard_check(wt, ddir, label=label)
    print(json.dumps(res, ensure_ascii=False, indent=2) if args.json else json.dumps(res, ensure_ascii=False))
    if res.get("changed"):
        return 1
    return 0 if res.get("ok") else 2
