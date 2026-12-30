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


def effective_functions(active, chosen: Mapping[str, str] | None = None) -> dict[str, str]:
    """The provider that performs each function: the saved choice (or its default) when it is active,
    otherwise Claude. Pure: reads no disk."""
    available = {str(name).strip().lower() for name in (active or ())}
    if "gemini" in available:
        available.add("antigravity")
    available |= {"claude", "chat"}
    choices = chosen if isinstance(chosen, Mapping) else {}
    result: dict[str, str] = {}
    for name, spec in FUNCTIONS.items():
        picked = choices.get(name, spec["default"])
        if picked not in spec["options"]:
            picked = spec["default"]
        result[name] = picked if picked in available else "claude"
    return result
