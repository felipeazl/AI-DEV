"""AiDW report."""

from __future__ import annotations

import os
from pathlib import Path

from aidw_core.config.paths import ROOT


class Report:
    def __init__(self, quiet: bool = False) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.quiet = quiet

    def _print(self, tag: str, msg: str) -> None:
        if not self.quiet:
            print(f"  {tag} {msg}")

    def ok(self, msg: str) -> None:
        self._print("[ok]   ", msg)

    def info(self, msg: str) -> None:
        self._print("[--]   ", msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)
        self._print("[warn] ", msg)

    def error(self, msg: str) -> None:
        self.errors.append(msg)
        self._print("[error]", msg)


def heading(title: str) -> None:
    print(f"\n== {title} ==")


def rel(p: Path) -> str:
    """Path relative to the root, without following links (skill junctions show the link itself)."""
    try:
        return Path(os.path.abspath(p)).relative_to(ROOT).as_posix()
    except ValueError:
        return p.as_posix()


def win(p: Path | str) -> str:
    """Path in the system's format (backslashes on Windows)."""
    return str(Path(p))


def variant_name(a: dict, model: dict, effort: str) -> str:
    for name, v in a.get("variants", {}).items():
        if v["model"]["key"] == model["key"] and v["effort"] == effort:
            return name
    return a["name"]


def model_tag(m: dict) -> str:
    """How the model appears to the user: the family without version (`label`); `model_id` is what goes to the CLI."""
    return m.get("label") or m["model_id"]


def model_label(a: dict, effort: str | None = None) -> str:
    effort = a["effort"] if effort is None else effort
    e = f", effort {effort}" if effort and a["model"].get("efforts") else ""
    return f"{a['model']['name']} (`{model_tag(a['model'])}`{e})"


def header(a: dict, effort: str) -> str:
    e = f" {effort.capitalize()}" if effort and a["model"].get("efforts") else ""
    return f"## {a['display']} - {model_tag(a['model'])}{e}"
