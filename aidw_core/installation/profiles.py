"""Selection of independently installable AiDW profiles.

Profiles are the public CLI vocabulary.  Native installers still use their
historic provider names, so Antigravity is deliberately mapped to Gemini here
rather than leaking that implementation detail into the command dispatcher.
"""

from __future__ import annotations

import json

from aidw_core.config.paths import GEN_DIR
from aidw_core.infra.filesystem import is_link
from aidw_core.installation.provider_state import (
    active_providers, legacy_path, read_state, set_active, state_path,
)


PROFILE_NAMES = ("claude", "codex", "antigravity", "t3")
PROVIDER_PROFILES = {
    "claude": ("claude",),
    "codex": ("codex",),
    "gemini": ("antigravity",),
    "antigravity": ("antigravity",),
    "all": ("claude", "codex", "antigravity"),
}


def unique_profiles(profiles) -> tuple[str, ...]:
    """Return selected profiles once, preserving the user's order."""
    return tuple(dict.fromkeys(profiles or ()))


def native_installed(manifest: dict) -> tuple[str, ...]:
    """Profiles with an installation record in the shared manifest."""
    installed = []
    # Claude owns the top-level record, unlike the nested native providers.
    if manifest.get("plugins"):
        installed.append("claude")
    if manifest.get("codex"):
        installed.append("codex")
    if manifest.get("gemini"):
        installed.append("antigravity")
    return tuple(installed)


def selected_profiles(profiles, provider: str | None, manifest: dict, *, t3_is_installed: bool,
                      uninstall: bool = False) -> tuple[str, ...]:
    """Resolve CLI selection without performing any I/O or mutation.

    Explicit profiles are a set (in first-occurrence order).  ``--provider``
    retains its legacy mapping.  With neither flag, a pre-T3 installation keeps
    the old Claude-default behavior; once T3 is installed, refresh only touches
    T3 and native profiles that are actually recorded as installed.
    """
    explicit = unique_profiles(profiles)
    if explicit:
        return explicit
    if provider:
        return PROVIDER_PROFILES[provider]

    installed = native_installed(manifest)
    if uninstall:
        # The former no-argument uninstall meant every native provider; include
        # T3 when it exists so an all-profile cleanup remains possible.
        return (*PROVIDER_PROFILES["all"], *(("t3",) if t3_is_installed else ()))
    if t3_is_installed:
        return (*installed, "t3")
    # Preserve the long-standing first-install default, and refresh optional
    # native providers only when their manifest records exist.
    return tuple(dict.fromkeys(("claude", *installed)))


def worker_file(profile):
    return GEN_DIR / f"workers-{profile}.txt"


def _claude_state_ok():
    path, legacy = state_path(), legacy_path()
    for candidate in (path, legacy):
        if is_link(GEN_DIR) or is_link(candidate) or (candidate.exists() and not candidate.is_file()):
            print(f"[error] Unmanaged worker selection: {candidate}")
            return False
    if legacy.exists() and legacy.read_bytes() != b"deepseek":
        print(f"[error] Unmanaged worker selection: {legacy}")
        return False
    _active, error = read_state()
    if error:
        print(f"[error] {error}")
        return False
    return True


def configure_workers(targets, workers, dry):
    if workers is None:
        return True
    if workers == "deepseek" and any(profile in ("codex", "antigravity") for profile in targets):
        print("[error] Codex and Antigravity only use their own models: DeepSeek workers are not available there")
        return False
    for profile in targets:
        if profile == "t3":
            continue
        if profile == "claude":
            if not _claude_state_ok():
                return False
            continue
        path = worker_file(profile)
        if is_link(GEN_DIR) or is_link(path) or (path.exists() and
                (not path.is_file() or path.read_bytes() != b"deepseek")):
            print(f"[error] Unmanaged worker selection: {path}")
            return False
    if not dry:
        for profile in targets:
            if profile == "t3":
                continue
            if profile == "claude":
                error = set_active("opencode", workers != "native")
                if error:
                    print(f"[error] {error}")
                    return False
                continue
            path = worker_file(profile)
            if workers == "native":
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"deepseek")
    return True


def workers_command(mode, profiles, usage=False):
    """`aidw.py workers [native|deepseek]`: `route` reads the choice on every delegation, so it needs no install and
    no new chat, and the agents stay installed."""
    if usage:
        from aidw_core.execution.opencode import go_usage
        print(json.dumps(go_usage() if worker_mode("claude-code") == "deepseek" else {}))
        return 0
    if mode and not configure_workers(profiles or ("claude",), mode, False):
        return 1
    for profile, host in (("claude", "claude-code"), ("codex", "codex"), ("antigravity", "antigravity")):
        print(f"  {profile:<12} {worker_mode(host)}")
    return 0


def worker_mode(host):
    profile = {"claude-code": "claude", "codex": "codex", "antigravity": "antigravity",
               "gemini": "antigravity"}.get(host)
    if profile == "claude":
        return "deepseek" if "opencode" in active_providers() else "native"
    return "native"
