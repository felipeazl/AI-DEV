"""AiDW filesystem."""

from __future__ import annotations

import subprocess
import os
import json
from pathlib import Path

from aidw_core.config.paths import IS_WINDOWS


def norm_path(p: Path | str) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def path_inside(child: Path | str, parent: Path | str) -> bool:
    c, par = norm_path(child), norm_path(parent)
    return c == par or c.startswith(par.rstrip("\\/") + os.sep)


def write_json_atomic(path: Path, data) -> None:
    """Writes to a temp file and swaps it in at once: a reader never sees a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def is_link(p: Path) -> bool:
    return p.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(p))


def make_link(link: Path, target: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    if not IS_WINDOWS:
        os.symlink(target, link, target_is_directory=True)
        return
    try:  # junction: needs neither admin nor developer mode on Windows
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    except (ImportError, AttributeError, OSError):
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


def remove_link(p: Path) -> None:
    if IS_WINDOWS:
        os.rmdir(p)
    else:
        p.unlink()
