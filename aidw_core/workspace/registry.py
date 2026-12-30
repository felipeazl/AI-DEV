"""AiDW registry: the worktree of each demand and repository (state/worktrees.json)."""

from __future__ import annotations

import json

from aidw_core.config.paths import REGISTRY_FILE
from aidw_core.infra.filesystem import file_lock, norm_path, write_json_atomic


def load_registry() -> dict:
    if not REGISTRY_FILE.exists():
        return {"worktrees": []}
    try:
        data = json.loads(REGISTRY_FILE.read_text(encoding="utf-8"))
        data.setdefault("worktrees", [])
        return data
    except (ValueError, AttributeError) as exc:  # reading it as empty would forget every worktree on the next save
        raise SystemExit(f"{REGISTRY_FILE.as_posix()} is not valid JSON ({exc}); fix it or restore a copy") from exc


def register(path: str, entry: dict | None) -> dict:
    """Saves the entry of one worktree (None: forgets it) over what the file has now: other processes may have
    registered theirs since this one read it. Returns the registry saved."""
    with file_lock(REGISTRY_FILE):
        reg = load_registry()
        reg["worktrees"] = [e for e in reg["worktrees"] if norm_path(e["path"]) != norm_path(path)]
        if entry:
            reg["worktrees"].append(entry)
        write_json_atomic(REGISTRY_FILE, reg)
    return reg
