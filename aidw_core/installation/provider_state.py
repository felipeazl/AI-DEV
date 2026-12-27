"""Which CLI providers are turned on in Claude Code, and whether they can run."""

from __future__ import annotations

import json
import re
import shutil
import subprocess

from aidw_core.config.functions import FUNCTION_NAMES, FUNCTIONS, effective_functions
from aidw_core.config.paths import GEN_DIR
from aidw_core.infra.filesystem import is_link, write_json_atomic


WORKER_PROVIDERS = {
    "opencode": {"label": "OpenCode", "cli": "opencode"},
    "codex": {"label": "Codex", "cli": "codex"},
    "antigravity": {"label": "Antigravity", "cli": "agy"},
}
STATE_FILE = "providers-claude.json"
LEGACY_FILE = "workers-claude.txt"
FAMILY_RE = re.compile(r"^[a-z][a-z0-9-]*$")
CHECK_TIMEOUT_S = 25


def state_path():
    return GEN_DIR / STATE_FILE


def legacy_path():
    return GEN_DIR / LEGACY_FILE


def _error(path, detail: str) -> str:
    return f"{path}: {detail}"


def _read_state() -> tuple[tuple[str, ...], dict[str, str], dict[str, dict[str, str]], str]:
    """(active providers, chosen functions, chosen models, error). Missing file falls back to the legacy
    workers-claude.txt."""
    path = state_path()
    legacy = legacy_path()
    try:
        if is_link(GEN_DIR):
            return (), {}, {}, _error(GEN_DIR, "provider state directory is a link")
        if is_link(path):
            return (), {}, {}, _error(path, "provider state is a link")
        if path.exists():
            if not path.is_file():
                return (), {}, {}, _error(path, "provider state is not a file")
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or "active" not in data or not isinstance(data["active"], list):
                return (), {}, {}, _error(path, 'invalid provider state (expected {"active": [...]})')
            names = data["active"]
            for name in names:
                if not isinstance(name, str) or name not in WORKER_PROVIDERS:
                    return (), {}, {}, _error(path, f"unknown provider {name!r}")
            chosen = data.get("functions", {})
            if not isinstance(chosen, dict):
                return (), {}, {}, _error(path, 'invalid provider state (expected "functions": {...})')
            for function, provider in chosen.items():
                if not isinstance(function, str) or function not in FUNCTIONS:
                    return (), {}, {}, _error(path, f"unknown function {function!r}")
                options = FUNCTIONS[function]["options"]
                if not isinstance(provider, str) or provider not in options:
                    return (), {}, {}, _error(
                        path, f"invalid provider {provider!r} for function {function!r} "
                              f"(valid: {', '.join(options)})")
            raw_models = data.get("models", {})
            if not isinstance(raw_models, dict):
                return (), {}, {}, _error(path, 'invalid provider state (expected "models": {...})')
            models: dict[str, dict[str, str]] = {}
            for function in FUNCTION_NAMES:
                if function not in raw_models:
                    continue
                by_provider = raw_models[function]
                if not isinstance(by_provider, dict):
                    return (), {}, {}, _error(path, f'invalid models for function {function!r} (expected {{...}})')
                options = FUNCTIONS[function]["options"]
                chosen_models: dict[str, str] = {}
                for provider, family in by_provider.items():
                    if not isinstance(provider, str) or provider not in options:
                        return (), {}, {}, _error(
                            path, f"invalid model provider {provider!r} for function {function!r} "
                                  f"(valid: {', '.join(options)})")
                    if not isinstance(family, str) or not FAMILY_RE.fullmatch(family):
                        return (), {}, {}, _error(
                            path, f"invalid model family {family!r} for function {function!r} and provider {provider!r}")
                    chosen_models[provider] = family
                if chosen_models:
                    models[function] = chosen_models
            for function in raw_models:
                if not isinstance(function, str) or function not in FUNCTIONS:
                    return (), {}, {}, _error(path, f"unknown function {function!r}")
            functions = {name: chosen[name] for name in FUNCTION_NAMES if name in chosen}
            return tuple(n for n in WORKER_PROVIDERS if n in names), functions, models, ""
        if is_link(legacy):
            return (), {}, {}, _error(legacy, "legacy worker selection is a link")
        if not legacy.exists():
            return (), {}, {}, ""
        if not legacy.is_file():
            return (), {}, {}, _error(legacy, "legacy worker selection is not a file")
        return (("opencode",) if legacy.read_bytes() == b"deepseek" else ()), {}, {}, ""
    except (OSError, UnicodeError, ValueError, TypeError) as exc:
        return (), {}, {}, _error(path, f"could not read provider state ({type(exc).__name__})")


def read_state() -> tuple[tuple[str, ...], str]:
    """(active providers, error). Missing file falls back to the legacy workers-claude.txt."""
    active, _, _, error = _read_state()
    return active, error


def has_state() -> bool:
    """Whether the per-provider state file exists (unlike the absent default)."""
    path = state_path()
    return not is_link(GEN_DIR) and not is_link(path) and path.is_file()


def read_functions() -> tuple[dict[str, str], str]:
    """(chosen functions, error). Absent `functions` means every function uses its default."""
    _, chosen, _, error = _read_state()
    return chosen, error


def read_models() -> tuple[dict[str, dict[str, str]], str]:
    """(chosen model family per function and provider, error). Absent models mean automatic."""
    _, _, models, error = _read_state()
    return models, error


def active_functions(ctx: dict | None = None) -> tuple[dict[str, str], str]:
    """(effective provider per function, error), with the context's restrictions applied."""
    active, chosen, _, error = _read_state()
    if error:
        return effective_functions((), None), error
    allowed_names = allowed(ctx)
    visible = tuple(name for name in active if name in allowed_names)
    return effective_functions(visible, chosen), ""


def _prepare_legacy() -> tuple[bool, str]:
    legacy = legacy_path()
    if is_link(legacy):
        return False, _error(legacy, "legacy worker selection is a link")
    if legacy.exists() and not legacy.is_file():
        return False, _error(legacy, "legacy worker selection is not a file")
    try:
        return (legacy.is_file() and legacy.read_bytes() == b"deepseek"), ""
    except OSError as exc:
        return False, _error(legacy, f"could not read legacy worker selection ({type(exc).__name__})")


def _write_state(names: set[str], functions: dict[str, str], legacy_deepseek: bool,
                 models: dict[str, dict[str, str]] | None = None) -> str:
    path = state_path()
    ordered = [n for n in WORKER_PROVIDERS if n in names]
    chosen = {name: functions[name] for name in FUNCTION_NAMES if name in functions}
    payload: dict = {"active": ordered}
    if chosen:
        payload["functions"] = chosen
    chosen_models: dict[str, dict[str, str]] = {}
    for function in FUNCTION_NAMES:
        by_provider = (models or {}).get(function)
        if not isinstance(by_provider, dict):
            continue
        kept = {provider: family for provider, family in by_provider.items() if isinstance(family, str) and family}
        if kept:
            chosen_models[function] = kept
    if chosen_models:
        payload["models"] = chosen_models
    try:
        write_json_atomic(path, payload)
        if legacy_deepseek:
            legacy_path().unlink()
    except OSError as exc:
        return _error(path, f"could not write provider state ({type(exc).__name__})")
    return ""


def set_active(name: str, on: bool) -> str:
    """Turns one provider on or off, preserving the others and the chosen functions; returns "" or the error."""
    if name not in WORKER_PROVIDERS:
        return _error(state_path(), f"unknown provider {name!r}")
    active, functions, models, error = _read_state()
    if error:
        return error
    legacy_deepseek, error = _prepare_legacy()
    if error:
        return error
    names = set(active)
    if on:
        names.add(name)
    else:
        names.discard(name)
    return _write_state(names, functions, legacy_deepseek, models)


def assign_function(function: str, provider: str) -> str:
    """Saves one function's provider and turns a CLI provider on in the same write; returns "" or the error."""
    if function not in FUNCTIONS:
        return _error(state_path(), f"unknown function {function!r} "
                                    f"(valid: {', '.join(FUNCTION_NAMES)})")
    options = FUNCTIONS[function]["options"]
    if provider not in options:
        return _error(state_path(), f"invalid provider {provider!r} for function {function!r} "
                                    f"(valid: {', '.join(options)})")
    active, functions, models, error = _read_state()
    if error:
        return error
    legacy_deepseek, error = _prepare_legacy()
    if error:
        return error
    names = set(active)
    if provider in WORKER_PROVIDERS:
        names.add(provider)
    updated = {**functions, function: provider}
    return _write_state(names, updated, legacy_deepseek, models)


def set_model(function: str, provider: str, family: str) -> str:
    """Saves or clears (`family == ""`) the model family of a function on one provider; returns "" or the error."""
    if function not in FUNCTIONS:
        return _error(state_path(), f"unknown function {function!r} "
                                    f"(valid: {', '.join(FUNCTION_NAMES)})")
    options = FUNCTIONS[function]["options"]
    if provider not in options:
        return _error(state_path(), f"invalid provider {provider!r} for function {function!r} "
                                    f"(valid: {', '.join(options)})")
    if family and not FAMILY_RE.fullmatch(family):
        return _error(state_path(), f"invalid model family {family!r} for function {function!r}")
    active, functions, models, error = _read_state()
    if error:
        return error
    legacy_deepseek, error = _prepare_legacy()
    if error:
        return error
    updated = {name: dict(by_provider) for name, by_provider in models.items()}
    if family:
        updated.setdefault(function, {})[provider] = family
    else:
        updated.get(function, {}).pop(provider, None)
        if not updated.get(function):
            updated.pop(function, None)
    return _write_state(set(active), functions, legacy_deepseek, updated)


def clear_state(dry: bool = False) -> str:
    """Removes the Claude Code provider state and the legacy file when managed; "" when it succeeded."""
    path = state_path()
    legacy = legacy_path()
    try:
        if is_link(GEN_DIR):
            return _error(GEN_DIR, "provider state directory is a link")
        if is_link(path):
            return _error(path, "provider state is a link")
        if path.exists() and not path.is_file():
            return _error(path, "provider state is not a file")
        if is_link(legacy):
            return _error(legacy, "legacy worker selection is a link")
        if legacy.exists() and not legacy.is_file():
            return _error(legacy, "legacy worker selection is not a file")
        if dry:
            return ""
        if path.exists():
            path.unlink()
        if legacy.is_file() and legacy.read_bytes() == b"deepseek":
            legacy.unlink()
        return ""
    except OSError as exc:
        return _error(path, f"could not remove provider state ({type(exc).__name__})")


def allowed(ctx: dict | None) -> tuple[str, ...]:
    """Providers the context allows; absent list means every worker provider."""
    if not isinstance(ctx, dict):
        return tuple(WORKER_PROVIDERS)
    execution = ctx.get("execution")
    if execution is None:
        return tuple(WORKER_PROVIDERS)
    if not isinstance(execution, dict):
        return ()
    if "providers" not in execution:
        return tuple(WORKER_PROVIDERS)
    providers = execution["providers"]
    if not isinstance(providers, list):
        return ()
    return tuple(name for name in WORKER_PROVIDERS if name in providers)


def active_providers(ctx: dict | None = None) -> tuple[str, ...]:
    """Providers turned on in Claude Code, in canonical order, minus the ones the context forbids."""
    active, error = read_state()
    if error:
        return ()
    allowed_names = allowed(ctx)
    return tuple(name for name in WORKER_PROVIDERS if name in active and name in allowed_names)


def check_ready(name: str) -> str:
    """Returns "" when the provider CLI is installed and logged in, otherwise why it is not."""
    if name not in WORKER_PROVIDERS:
        return f"unknown provider: {name}"
    cli = WORKER_PROVIDERS[name]["cli"]
    exe = shutil.which(cli)
    if not exe:
        return f"not installed: {cli} not found in PATH"
    if name == "opencode":
        from aidw_core.execution.opencode import cli_flash

        info = cli_flash()
        if info.get("available"):
            return ""
        return info.get("reason") or "OpenCode CLI is not ready"
    command = [exe, "login", "status"] if name == "codex" else [exe, "models"]
    try:
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=CHECK_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return f"not logged in: `{cli} {' '.join(command[1:])}` timed out"
    except OSError:
        return f"could not run `{cli} {' '.join(command[1:])}`"
    if name == "codex":
        return "" if result.returncode == 0 else "not logged in: run `codex login`"
    if result.returncode == 0 and any(line.strip().startswith("gemini-")
                                      for line in (result.stdout or "").splitlines()):
        return ""
    return "not logged in: `agy models` listed no Gemini model"
