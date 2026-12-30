"""Which providers are on in T3 Code, and the provider and model family of each function."""

from __future__ import annotations

import json
import re
import sys

from aidw_core.config.functions import FUNCTION_NAMES, FUNCTIONS
from aidw_core.config.paths import GEN_DIR
from aidw_core.infra.filesystem import write_json_atomic

WORKER_PROVIDERS = {"opencode": {"label": "OpenCode"}, "codex": {"label": "Codex"},
                    "antigravity": {"label": "Antigravity"}}
STATE_FILE = "providers-claude.json"
FAMILY_RE = re.compile(r"^[a-z][a-z0-9-]*$")
_WARNED: set[str] = set()


def state_path():
    return GEN_DIR / STATE_FILE


def read_state() -> tuple[dict, str]:
    """({"active": [...], "functions": {...}, "models": {function: {provider: family}}}, error). Functions saved
    by older versions are ignored with one warning."""
    empty = {"active": [], "functions": {}, "models": {}}
    path = state_path()
    if not path.exists():  # nothing chosen yet: T3 runs on OpenCode
        return {**empty, "active": ["opencode"]}, ""
    try:
        data = {**empty, **json.loads(path.read_text(encoding="utf-8"))}
        for name in {*data["functions"], *data["models"]} - set(FUNCTION_NAMES):
            if name not in _WARNED:
                _WARNED.add(name)
                print(f"[warn] function {name!r} in the provider state is no longer supported: ignored",
                      file=sys.stderr)
        state = {
            "active": [n for n in WORKER_PROVIDERS if n in data["active"]],
            "functions": {f: p for f, p in data["functions"].items()
                          if f in FUNCTIONS and p in FUNCTIONS[f]["options"]},
            "models": {f: dict(m) for f, m in data["models"].items() if f in FUNCTIONS},
        }
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        return empty, f"{path}: could not read provider state ({type(exc).__name__}); delete it to start again"
    return state, ""


def _write(state: dict) -> str:
    try:
        write_json_atomic(state_path(), {key: value for key, value in state.items() if value or key == "active"})
    except OSError as exc:
        return f"{state_path()}: could not write provider state ({type(exc).__name__})"
    return ""


def set_active(name: str, on: bool) -> str:
    state, error = read_state()
    if error:
        return error
    names = {*state["active"], name} if on else {*state["active"]} - {name}
    return _write({**state, "active": [n for n in WORKER_PROVIDERS if n in names]})


def assign_function(function: str, provider: str) -> str:
    """Saves one function's provider, turning it on in the same write; returns "" or the error."""
    state, error = read_state()
    if error:
        return error
    names = {*state["active"], provider}
    return _write({**state, "active": [n for n in WORKER_PROVIDERS if n in names],
                   "functions": {**state["functions"], function: provider}})


def set_model(function: str, provider: str, family: str) -> str:
    """Saves or clears (`family == ""`) the model family of a function on one provider; returns "" or the error."""
    if family and not FAMILY_RE.fullmatch(family):
        return f"invalid model family {family!r} for function {function!r}"
    state, error = read_state()
    if error:
        return error
    chosen = state["models"].setdefault(function, {})
    if family:
        chosen[provider] = family
    else:
        chosen.pop(provider, None)
    state["models"] = {f: m for f, m in state["models"].items() if m}
    return _write(state)


def clear_state(dry: bool = False) -> str:
    """Removes the provider state; "" when it succeeded."""
    try:
        if not dry:
            state_path().unlink(missing_ok=True)
    except OSError as exc:
        return f"{state_path()}: could not remove provider state ({type(exc).__name__})"
    return ""


def allowed(ctx: dict | None) -> tuple[str, ...]:
    """Providers the context allows; without the list, every one."""
    execution = (ctx or {}).get("execution", {})
    providers = execution.get("providers", list(WORKER_PROVIDERS)) if isinstance(execution, dict) else []
    return tuple(n for n in WORKER_PROVIDERS if isinstance(providers, list) and n in providers)


def active_providers(ctx: dict | None = None) -> tuple[str, ...]:
    """Providers turned on, minus the ones the context forbids."""
    return tuple(n for n in read_state()[0]["active"] if n in allowed(ctx))
