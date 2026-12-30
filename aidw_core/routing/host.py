"""Where AiDW is running, and the provider names of T3."""

import os

EFFORT_ORDER = {"low": 0, "medium": 1, "high": 2, "xhigh": 3, "max": 4}
T3_PROVIDER_MAP = {"claudeagent": "claude", "claude": "claude", "codex": "codex",
                   "antigravity": "gemini", "gemini": "gemini",
                   "opencode": "opencode", "opencode-go": "opencode"}


def clamp_effort(effort: str, supported: list[str]) -> str:
    if not supported:
        return ""
    if effort in supported:
        return effort
    target = EFFORT_ORDER.get(effort, 1)
    best = min(supported, key=lambda e: abs(EFFORT_ORDER.get(e, 1) - target))
    return best


def detect_host(cfg: dict | None = None, host_override: str = "", chat_override: str = "") -> tuple[str, str]:
    """Detects (host, chat_provider): `t3-code` when T3CODE_THREAD_ID or CLAUDE_CODE_ENTRYPOINT=t3-code is set,
    otherwise the native surface of the agent that is running. The agent's own marks come before the editor's
    (TERM_PROGRAM): Claude Code or Codex in an Antigravity terminal keep their own rules."""
    host = (host_override or "").strip().lower()
    t3_active = bool(os.environ.get("T3CODE_THREAD_ID") or os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "t3-code")
    other_agent = os.environ.get("CLAUDECODE") == "1" or bool(os.environ.get("CODEX_THREAD_ID"))
    # `agy` marks the commands it runs, in or out of the editor's terminal.
    antigravity = not other_agent and (
        bool(os.environ.get("ANTIGRAVITY_AGENT") or os.environ.get("ANTIGRAVITY_CONVERSATION_ID"))
        or (os.environ.get("TERM_PROGRAM") or "").strip().lower() == "antigravity")
    chat = (chat_override or "").strip().lower()
    if not chat:
        if host == "antigravity" or (not host and antigravity):
            chat = "gemini"
        elif host in ("claude-code", "codex", "gemini"):
            chat = "claude" if host == "claude-code" else host
        elif os.environ.get("CLAUDECODE") == "1":
            chat = "claude"
        elif os.environ.get("CODEX_THREAD_ID"):
            chat = "codex"
        elif os.environ.get("GEMINI_CLI") or os.environ.get("GEMINI_SESSION_ID"):
            chat = "gemini"
        else:
            chat = (cfg or {}).get("provider", {}).get("name") or "claude"
    if not host:
        if t3_active:
            host = "t3-code"
        elif antigravity:
            host = "antigravity"
        elif chat == "claude":
            host = "claude-code"
        else:
            host = chat
    return host, chat


