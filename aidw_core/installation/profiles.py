"""Selection of independently installable AiDW profiles (the public CLI vocabulary)."""

from __future__ import annotations


PROFILE_NAMES = ("claude", "t3")
PROVIDER_PROFILES = {
    "claude": ("claude",),
    "all": ("claude",),
}


def unique_profiles(profiles) -> tuple[str, ...]:
    """Return selected profiles once, preserving the user's order."""
    return tuple(dict.fromkeys(profiles or ()))


def native_installed(manifest: dict) -> tuple[str, ...]:
    """Profiles with an installation record in the shared manifest."""
    return ("claude",) if manifest.get("plugins") else ()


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
        # The former no-argument uninstall meant every native profile; include
        # T3 when it exists so an all-profile cleanup remains possible.
        return (*PROVIDER_PROFILES["all"], *(("t3",) if t3_is_installed else ()))
    if t3_is_installed:
        return (*installed, "t3")
    # Preserve the long-standing first-install default.
    return ("claude",)
