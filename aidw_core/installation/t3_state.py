"""State owned by the portable T3 profile.

This module deliberately knows nothing about rendering or any host installation.  It
is also used by commands that only need to answer whether the profile is usable.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from aidw_core.config.paths import ROOT
from aidw_core.infra.filesystem import is_link


T3_PROFILE_DIR = ROOT / ".aidw" / "t3"
T3_PROFILE_MANIFEST = T3_PROFILE_DIR / "manifest.json"
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")


def safe_profile_dir(path: Path) -> bool:
    """Profile paths must not cross a symlink/junction, including `.aidw`."""
    if path != ROOT and ROOT not in path.parents:
        return False
    try:
        current = path
        while current != ROOT:
            if is_link(current) or (current.exists() and not current.is_dir()):
                return False
            current = current.parent
        return True
    except OSError:
        return False


def profile_path(name: str) -> Path | None:
    """Return a manifest-relative profile file, refusing traversal and absolutes."""
    candidate = Path(name)
    if (not name or candidate == Path("manifest.json") or candidate.anchor or ".." in candidate.parts
            or candidate == Path(".")):
        return None
    path = T3_PROFILE_DIR / candidate
    try:
        path.relative_to(T3_PROFILE_DIR)
    except ValueError:
        return None
    return path


def t3_manifest() -> dict | None:
    """Read a structurally safe T3 manifest, or ``None`` when it is absent/invalid."""
    try:
        if not safe_profile_dir(T3_PROFILE_DIR) or is_link(T3_PROFILE_MANIFEST) or not T3_PROFILE_MANIFEST.is_file():
            return None
        data = json.loads(T3_PROFILE_MANIFEST.read_text(encoding="utf-8"))
        files = data.get("files") if isinstance(data, dict) else None
        if not isinstance(files, dict) or not files:
            return None
        for name, digest in files.items():
            if not isinstance(name, str) or profile_path(name) is None or \
                    not isinstance(digest, str) or not _SHA256.fullmatch(digest):
                return None
        return data if "AGENTS.md" in files else None
    except (OSError, ValueError):
        return None


def t3_installed() -> bool:
    """Whether the complete, unmodified T3 profile installed by AiDW is present."""
    manifest = t3_manifest()
    if manifest is None:
        return False
    try:
        for name, digest in manifest["files"].items():
            path = profile_path(name)
            if path is None or not safe_profile_dir(path.parent) or is_link(path) or not path.is_file():
                return False
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                return False
        return profile_path("AGENTS.md").is_file()
    except OSError:
        return False


def t3_present() -> bool:
    """Fast presence probe for UI refreshes; unlike ``t3_installed`` it trusts nothing."""
    try:
        return T3_PROFILE_MANIFEST.exists() or is_link(T3_PROFILE_MANIFEST)
    except OSError:
        return False
