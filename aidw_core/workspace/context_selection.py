"""Choose the context of one command: the one asked for, the demand's, the session's or the machine default.

The default (`state/config.json`) is never changed here: `context use` is the only command that does it."""

from __future__ import annotations

import argparse
import copy
import difflib
import json
import os
import re
from pathlib import Path

from aidw_core.config.base import load_toml
from aidw_core.config.context_data import list_contexts, state_dir
from aidw_core.config.defaults import SESSION_ENV
from aidw_core.config.paths import CONTEXTS_DIR, NO_CONTEXT, NO_CONTEXT_NAMES, ROOT
from aidw_core.infra.filesystem import norm_path
from aidw_core.workspace.registry import load_registry


class ContextError(ValueError):
    """A context that cannot be chosen; `data` goes to the JSON output."""

    def __init__(self, message: str, **data) -> None:
        super().__init__(message)
        self.data = {"ok": False, "error": message, **data}


def context_name(value: str) -> str:
    """The context of an option (`-Acme`, `acme`, `-NC`): its name, or "" for no context."""
    name = value.strip().lstrip("-").lower()
    if name in NO_CONTEXT_NAMES:
        return ""
    known = {c.lower(): c for c in list_contexts()}
    if name in known:
        return known[name]
    close = difflib.get_close_matches(name, known, n=1, cutoff=0.7)
    raise ContextError(f"context {name!r} does not exist", unknown_context=name,
                       suggestion=known[close[0]] if close else None, contexts=list(known.values()))


def label(name: str) -> str:
    return name or NO_CONTEXT


def demand_roots() -> dict[str, Path]:
    """{context ("" = none): its demands folder}. A context that cannot be read is left out."""
    roots = {"": state_dir(None)}
    for name in list_contexts():
        try:
            raw = load_toml(CONTEXTS_DIR / name / "context.toml")
        except (OSError, ValueError, SystemExit):
            continue
        roots[name] = ROOT / raw.get("state_dir", "state")
    return roots


def demand_owners(demand: str) -> list[str]:
    """The contexts that hold this demand. Contexts may share `state/`: there, demand.json names the owner."""
    owners, roots = [], demand_roots()
    shared = {root for name, root in roots.items() if name}
    for name, root in roots.items():
        try:
            data = json.loads((root / demand / "demand.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if "context" not in data:  # an old demand.json: in a folder a context uses, it is the context's
            if name or root not in shared:
                owners.append(name)
        elif (data["context"] or "") == name:
            owners.append(name)
    return owners


def folder_owner(folder: Path) -> str | None:
    """The context of a demand folder passed by path; None when it has no readable demand.json."""
    try:
        data = json.loads((folder / "demand.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and "context" in data:
        return data["context"] or ""
    return next((n for n, root in demand_roots().items() if norm_path(root) == norm_path(folder.parent)), None)


def requested_demand(text: str) -> list[tuple[str, str]]:
    """(demand, context) of the demands the user's request names, by id (`us-1234`) or card number (`1234`)."""
    words = {w.lower() for w in re.findall(r"[A-Za-z0-9][\w-]*", text)}
    found = []
    for name, root in demand_roots().items():
        for f in root.glob("*/demand.json") if words and root.is_dir() else ():
            demand = f.parent.name
            number = demand.rsplit("-", 1)[-1]
            if (demand in words or (number.isdigit() and len(number) > 2 and number in words)) \
                    and name in demand_owners(demand):
                found.append((demand, name))
    return found


def cwd_context() -> str | None:
    """The context of the demand worktree this command runs in."""
    here = norm_path(os.getcwd())
    for e in load_registry()["worktrees"]:
        path = norm_path(e.get("path") or "")
        if e.get("status") == "active" and "context" in e and path and (here == path or here.startswith(path + os.sep)):
            return e["context"] or ""
    return None


def session_context(session: str) -> tuple[str | None, bool]:
    """(the context this session was bound to, whether the user asked for it by name); None when not bound to any."""
    try:
        entry = json.loads((ROOT / "state" / "sessions.json").read_text(encoding="utf-8")).get(session)
    except (OSError, ValueError, AttributeError):
        return None, False
    if not isinstance(entry, dict) or "context" not in entry:
        return None, False
    return entry["context"] or "", bool(entry.get("context_asked"))


def with_context(cfg: dict, name: str) -> dict:
    if name and not (CONTEXTS_DIR / name / "context.toml").is_file():
        raise ContextError(f"context {name!r} not found in contexts/: restore it, or choose another with --context",
                           unknown_context=name, suggestion=None, contexts=list_contexts())
    chosen = copy.deepcopy(cfg)
    chosen["context"]["active"] = name
    return chosen


def command_demand(args: argparse.Namespace) -> str:
    """The demand a command names: `demand set <id>`, `--demand`, `kb collect <demand>` or `worktree remove <id>`."""
    for field in ("demand", "id", "target"):
        value = getattr(args, field, None)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def select_context(cfg: dict, args: argparse.Namespace) -> dict:
    """The configuration of this command, with the chosen context active. Order: `--context`; the demand the command
    names; the session's; for `session bind`, the demand in the request and the worktree of this folder; the default."""
    default = cfg["context"]["active"]
    asked = getattr(args, "context", None)
    explicit = context_name(asked) if asked is not None else None
    base, bound = explicit, None
    if base is None:
        base, chosen = session_context(getattr(args, "session", None) or os.environ.get(SESSION_ENV) or "")
        if chosen:  # the user asked for it in this chat: as firm as the option itself
            explicit = base
        bound = base
    demand = command_demand(args)
    if demand and (os.path.isabs(demand) or "/" in demand or "\\" in demand or demand.startswith(".")):
        found = folder_owner(Path(demand))
        owners = [] if found is None else [found]
    else:
        owners = demand_owners(demand.lower()) if demand else []
    if not demand and explicit is None and getattr(args, "request", None):
        named = requested_demand(args.request)
        owners = list(dict.fromkeys(name for _, name in named))
        demand = ", ".join(dict.fromkeys(d for d, _ in named))
    if explicit is not None and owners and explicit not in owners:
        raise ContextError(f"demand {demand} belongs to context {label(owners[0])!r}, not {label(explicit)!r}: a "
                           "demand never changes context", demand=demand, demand_context=label(owners[0]))
    follows = getattr(args, "ss_action", "") in ("bind", "rules") or getattr(args, "dm_action", "") == "show"
    if owners and bound is not None and bound not in owners and not follows:
        # never in silence: the chat has read the rules of its own context (and a new demand may repeat a slug)
        raise ContextError(f"demand {demand} is of context {label(owners[0])!r} and this chat is on {label(bound)!r}: "
                           f"to go on with it, `session bind --demand {demand}` and read the rules it prints; for a new "
                           "demand, use another id", demand=demand, demand_context=label(owners[0]))
    if owners and base not in owners:
        fallback = default if base is None and default in owners else None
        if len(owners) > 1 and fallback is None:
            raise ContextError(f"demand {demand} exists in more than one context ({', '.join(map(label, owners))}): "
                               "pass --context", demand=demand, contexts=[label(o) for o in owners])
        base = owners[0] if fallback is None else fallback
    if base is None and getattr(args, "ss_action", "") == "bind":
        base = cwd_context()
    if base is None or base == default:
        return cfg  # the default keeps its own checks and messages
    return with_context(cfg, base)
