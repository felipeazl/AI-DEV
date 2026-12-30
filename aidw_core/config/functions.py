"""Which provider performs each function in T3 Code."""

from __future__ import annotations

from collections.abc import Mapping


FUNCTIONS: dict[str, dict] = {
    "explore": {"role": "explorer", "default": "opencode",
                "options": ("claude", "opencode", "codex", "antigravity")},
    "code": {"role": "coder", "default": "opencode",
             "options": ("claude", "opencode", "codex")},
    "docs": {"role": "documenter", "default": "opencode",
             "options": ("claude", "opencode", "codex")},
    "tests": {"role": "qa", "default": "opencode",
              "options": ("claude", "opencode", "codex")},
    "research": {"role": "researcher", "default": "antigravity",
                 "options": ("claude", "antigravity")},
}
FUNCTION_NAMES = tuple(FUNCTIONS)


def function_for_role(role: str, qa_task: str = "plan") -> str | None:
    """The function a route role performs, or None for the roles the chat keeps inline."""
    if role == "qa":
        return "tests" if qa_task in ("data", "automated") else None
    for name, spec in FUNCTIONS.items():
        if spec["role"] == role:
            return name
    return None


def effective_functions(active, chosen: Mapping[str, str] | None = None) -> dict[str, str]:
    """The provider that performs each function: the saved choice (or its default) when it is active,
    otherwise Claude. Pure: reads no disk."""
    available = {str(name).strip().lower() for name in (active or ())}
    if "gemini" in available:
        available.add("antigravity")
    available.add("claude")
    choices = chosen if isinstance(chosen, Mapping) else {}
    result: dict[str, str] = {}
    for name, spec in FUNCTIONS.items():
        picked = choices.get(name, spec["default"])
        if picked not in spec["options"]:
            picked = spec["default"]
        result[name] = picked if picked in available else "claude"
    return result
