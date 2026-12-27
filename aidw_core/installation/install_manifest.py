"""Read the shared installation manifest."""

from __future__ import annotations

import json
import re
from pathlib import Path

from aidw_core.config.paths import INSTALL_MANIFEST
from aidw_core.infra.filesystem import is_link
from aidw_core.installation.render_skills import sha


def load_manifest() -> dict:
    try:
        data = json.loads(INSTALL_MANIFEST.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def non_claude_records() -> dict:
    """Claude owns the top-level fields. Keep the other providers' nested records."""
    manifest = load_manifest()
    return {key: manifest[key] for key in ("codex", "gemini") if key in manifest}


def check_path(path: Path, checked: set, *, directory=False):
    for part in reversed(path.parents):
        if part in checked:
            continue
        if is_link(part) or (part.exists() and not part.is_dir()):
            raise ValueError(f"Unsafe installation directory: {part}")
        checked.add(part)
    if is_link(path) or (path.exists() and not (path.is_dir() if directory else path.is_file())):
        raise ValueError(f"Unsafe installation path: {path}")


def checked_manifest(rep) -> dict | None:
    """Mutation requires a readable manifest. Only a missing file means a fresh install."""
    try:
        check_path(INSTALL_MANIFEST, set())
        if not INSTALL_MANIFEST.exists():
            return {}
        data = json.loads(INSTALL_MANIFEST.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("expected an object")
        for record in (data, data.get("codex", {}), data.get("gemini", {})):
            if not isinstance(record, dict) or not isinstance(record.get("files", {}), dict):
                raise ValueError("invalid provider record")
            for digest in record.get("files", {}).values():
                if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                    raise ValueError("invalid file digest")
        settings = data.get("settings", {})
        if not isinstance(settings, dict) or not isinstance(settings.get("env", {}), dict):
            raise ValueError("invalid settings")
        for record, keys in ((data, ("plugins", "mcp_added")),
                             (settings, ("allow", "ask", "deny", "additionalDirectories"))):
            for key in keys:
                items = record.get(key, [])
                if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
                    raise ValueError(f"invalid {key} list")
        return data
    except (OSError, ValueError) as exc:
        rep.error(f"Invalid installation manifest {INSTALL_MANIFEST}: {exc}")
        return None


def preflight_files(files, old, force, rep, extra=(), *, roots, directories=()):
    """Check new and retired destinations before changing any of them."""
    try:
        checked = set()
        for path in directories:
            check_path(path, checked, directory=True)
        for path in extra:
            check_path(path, checked)
        previous = {Path(k): v for k, v in old.items()}
        for path in sorted(files.keys() | previous.keys()):
            if (not path.is_absolute() or ".." in path.parts
                    or not any(root in path.parents for root in roots)):
                raise ValueError(f"Path outside installation roots: {path}")
            check_path(path, checked)
            if force or not path.is_file():
                continue
            if path not in previous:
                rep.error(f"{path} already exists and is not managed by AiDW; back it up or use --force")
            elif sha(path.read_bytes()) != previous[path]:
                rep.error(f"{path} was changed outside AiDW; change the sources or run with --force")
    except (OSError, ValueError) as exc:
        rep.error(f"Installation preflight failed: {exc}")
    return not rep.errors
