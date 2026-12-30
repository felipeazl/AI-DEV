"""Which provider performs each function in T3 Code."""

from __future__ import annotations

from collections.abc import Mapping


# `chat` (review only): the T3 chat reviews by itself
FUNCTIONS: dict[str, dict] = {
    "explore": {"role": "explorer", "default": "opencode",
                "options": ("claude", "opencode", "codex", "antigravity")},
    "code": {"role": "coder", "default": "opencode",
             "options": ("claude", "opencode", "codex")},
    "review": {"role": "reviewer", "default": "chat",
               "options": ("chat", "claude", "codex", "antigravity", "opencode")},
}
FUNCTION_NAMES = tuple(FUNCTIONS)


def function_for_role(role: str) -> str | None:
    """The function a route role performs."""
    return next((name for name, spec in FUNCTIONS.items() if spec["role"] == role), None)


def effective_functions(chosen: Mapping[str, str] | None = None) -> dict[str, str]:
    """The provider of each function: the saved choice or its default. When it is off, `route` refuses."""
    chosen = chosen or {}
    return {name: chosen.get(name) if chosen.get(name) in spec["options"] else spec["default"]
            for name, spec in FUNCTIONS.items()}
