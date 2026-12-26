"""Which CLI providers are turned on in Claude Code, and whether they can run."""

from __future__ import annotations

import json
import shutil
import subprocess

from aidw_core.config.paths import GEN_DIR
from aidw_core.infra.filesystem import is_link, write_json_atomic


WORKER_PROVIDERS = {
    "opencode": {"label": "OpenCode", "cli": "opencode"},
    "codex": {"label": "Codex", "cli": "codex"},
    "antigravity": {"label": "Antigravity", "cli": "agy"},
}
STATE_FILE = "providers-claude.json"
LEGACY_FILE = "workers-claude.txt"
CHECK_TIMEOUT_S = 25


def state_path():
    return GEN_DIR / STATE_FILE


def legacy_path():
    return GEN_DIR / LEGACY_FILE


def _error(path, detail: str) -> str:
    return f"{path}: {detail}"


def read_state() -> tuple[tuple[str, ...], str]:
    """(active providers, error). Missing file falls back to the legacy workers-claude.txt."""
    path = state_path()
    legacy = legacy_path()
    try:
        if is_link(GEN_DIR):
            return (), _error(GEN_DIR, "provider state directory is a link")
        if is_link(path):
            return (), _error(path, "provider state is a link")
        if path.exists():
            if not path.is_file():
                return (), _error(path, "provider state is not a file")
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or "active" not in data or not isinstance(data["active"], list):
                return (), _error(path, 'invalid provider state (expected {"active": [...]})')
            names = data["active"]
            for name in names:
                if not isinstance(name, str) or name not in WORKER_PROVIDERS:
                    return (), _error(path, f"unknown provider {name!r}")
            return tuple(n for n in WORKER_PROVIDERS if n in names), ""
        if is_link(legacy):
            return (), _error(legacy, "legacy worker selection is a link")
        if not legacy.exists():
            return (), ""
        if not legacy.is_file():
            return (), _error(legacy, "legacy worker selection is not a file")
        return (("opencode",) if legacy.read_bytes() == b"deepseek" else ()), ""
    except (OSError, UnicodeError, ValueError, TypeError) as exc:
        return (), _error(path, f"could not read provider state ({type(exc).__name__})")


def set_active(name: str, on: bool) -> str:
    """Turns one provider on or off, preserving the others; returns "" or the error."""
    if name not in WORKER_PROVIDERS:
        return _error(state_path(), f"unknown provider {name!r}")
    active, error = read_state()
    if error:
        return error
    path = state_path()
    legacy = legacy_path()
    if is_link(legacy):
        return _error(legacy, "legacy worker selection is a link")
    if legacy.exists() and not legacy.is_file():
        return _error(legacy, "legacy worker selection is not a file")
    legacy_deepseek = False
    try:
        if legacy.is_file():
            legacy_deepseek = legacy.read_bytes() == b"deepseek"
    except OSError as exc:
        return _error(legacy, f"could not read legacy worker selection ({type(exc).__name__})")
    names = set(active)
    if on:
        names.add(name)
    else:
        names.discard(name)
    ordered = [n for n in WORKER_PROVIDERS if n in names]
    try:
        write_json_atomic(path, {"active": ordered})
        if legacy_deepseek:
            legacy.unlink()
    except OSError as exc:
        return _error(path, f"could not write provider state ({type(exc).__name__})")
    return ""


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
