"""Complexity signals, plan parsing and routing floor rules."""

import os
import re

TIER_ORDER = {"fast": 0, "mid": 1, "top": 2}
EFFORT_ORDER = {"low": 0, "medium": 1, "high": 2, "xhigh": 3, "max": 4}

HIGH_RISK_SIGNALS = ("contract", "migration", "sql_write", "concurrency", "performance", "auth", "legacy_no_tests")
SIGNAL_ALIASES = {
    "contract": "contract", "contrato": "contract", "contracts": "contract", "contratos": "contract",
    "migration": "migration", "migracao": "migration", "migração": "migration", "migrations": "migration",
    "sql_write": "sql_write", "sql-write": "sql_write", "sql": "sql_write", "ddl": "sql_write", "dml": "sql_write",
    "database": "sql_write", "banco": "sql_write",
    "concurrency": "concurrency", "concorrencia": "concurrency", "concorrência": "concurrency",
    "thread": "concurrency", "async": "concurrency", "lock": "concurrency",
    "performance": "performance", "desempenho": "performance",
    "auth": "auth", "authentication": "auth", "authorization": "auth", "security": "auth",
    "autenticacao": "auth", "autenticação": "auth", "seguranca": "auth", "segurança": "auth",
    "legacy_no_tests": "legacy_no_tests", "legacy-no-tests": "legacy_no_tests",
    "legacy": "legacy_no_tests", "legado": "legacy_no_tests",
}
DEFAULT_ROUTING_MATRIX: dict[str, dict] = {
    "planner": {"light": {"tier": "mid", "effort": "high"}, "standard": {"tier": "mid", "effort": "high"},
                "complex": {"tier": "top", "effort": "high"}, "floor": {"tier": "mid", "effort": "high"}},
    "coder": {"light": {"tier": "mid", "effort": "medium"}, "standard": {"tier": "mid", "effort": "high"},
              "complex": {"tier": "top", "effort": "medium"}},
    "reviewer": {"light": {"tier": "mid", "effort": "high"}, "standard": {"tier": "mid", "effort": "high"},
                 "complex": {"tier": "top", "effort": "high"}, "floor": {"tier": "mid", "effort": "high"}},
    "reviewer_fix": {"light": {"tier": "mid", "effort": "low"}, "standard": {"tier": "mid", "effort": "medium"},
                     "complex": {"tier": "mid", "effort": "medium"}},
    "explorer": {"light": {"tier": "fast", "effort": "medium"}, "standard": {"tier": "fast", "effort": "medium"},
                 "complex": {"tier": "mid", "effort": "high"}},
    "researcher": {"light": {"tier": "fast", "effort": "medium"}, "standard": {"tier": "mid", "effort": "medium"},
                   "complex": {"tier": "top", "effort": "high"}},
    "qa": {"light": {"tier": "mid", "effort": "medium"}, "standard": {"tier": "mid", "effort": "medium"},
           "complex": {"tier": "mid", "effort": "high"}},
    "documenter": {"light": {"tier": "fast", "effort": "medium"}, "standard": {"tier": "fast", "effort": "medium"},
                   "complex": {"tier": "fast", "effort": "medium"}},
}
T3_PROVIDER_MAP = {"claudeagent": "claude", "claude": "claude", "codex": "codex",
                   "antigravity": "gemini", "gemini": "gemini",
                   "opencode": "opencode", "opencode-go": "opencode"}
DELIVERY_HEAD_RE = re.compile(r"(?m)^###\s+(E\d+)\s*[—–:\-]\s*([^\n]+)$")
COMPLEXITY_LINE_RE = re.compile(r"(?mi)^-\s*(?:Complexity|Complexidade)\s*:\s*(.+)$")
LEGACY_COMPLEX_RE = re.compile(r"(?i)\bComplex(?:o|a)?\s*:\s*(yes|sim|no|n[aã]o)(?:\s*[—–\-]\s*([^\n·]+))?")
FILES_LINE_RE = re.compile(r"(?mi)^-\s*(?:Files|Arquivos)\s*:\s*(.+)$")
SURVEY_SP_RE = re.compile(r"\b(\d+)\s*SP\b", re.I)


def extract_signal_tokens(text: str) -> list[str]:
    """Normalizes known complexity signal tokens from a signals=[...] list or free-text reason."""
    found: list[str] = []
    cleaned = re.sub(r"[\[\](),;]", " ", text.lower())
    for raw in cleaned.split():
        tok = raw.strip("`'\" .:")
        if not tok or tok in ("none", "nenhum", "nenhuma", "no", "nao", "não"):
            continue
        mapped = SIGNAL_ALIASES.get(tok)
        if mapped and mapped not in found:
            found.append(mapped)
    return found


def parse_plan_deliveries(text: str) -> dict[str, dict]:
    """Parses delivery blocks (`### E1 — <system>: ...`) from a plan file, returning per-delivery
    `{system, files, systems, signals, legacy_complex}`."""
    matches = list(DELIVERY_HEAD_RE.finditer(text))
    if not matches:
        return {}
    deliveries: dict[str, dict] = {}
    all_systems: set[str] = set()
    for i, m in enumerate(matches):
        did = m.group(1).upper()
        title = m.group(2).strip()
        system = title.split(":", 1)[0].strip() if ":" in title else title
        if system:
            all_systems.add(system.lower())
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        block = text[m.end():end]
        files_count: int | None = None
        systems_count: int | None = None
        signals: list[str] = []
        legacy_complex = False
        if cm := COMPLEXITY_LINE_RE.search(block):
            line = cm.group(1)
            if fm := re.search(r"\b(?:files|arquivos)\s*=\s*(\d+)", line, re.I):
                files_count = int(fm.group(1))
            if sm := re.search(r"\b(?:systems|sistemas)\s*=\s*(\d+)", line, re.I):
                systems_count = int(sm.group(1))
            if sigm := re.search(r"\b(?:signals|sinais)\s*=\s*\[([^\]]*)\]", line, re.I):
                signals = extract_signal_tokens(sigm.group(1))
            else:
                signals = extract_signal_tokens(line)
        if lm := LEGACY_COMPLEX_RE.search(block):
            if lm.group(1).lower() in ("yes", "sim"):
                legacy_complex = True
                extra = extract_signal_tokens(lm.group(2) or "")
                for s in extra:
                    if s not in signals:
                        signals.append(s)
                if not extra and "plan_complex" not in signals:
                    signals.append("plan_complex")
        if files_count is None:
            file_paths: set[str] = set()
            for fl in FILES_LINE_RE.finditer(block):
                for fp in re.findall(r"`([^`]+)`", fl.group(1)):
                    path_only = fp.split(":", 1)[0].strip()
                    if path_only and ("/" in path_only or "\\" in path_only or "." in path_only):
                        file_paths.add(path_only)
            if file_paths:
                files_count = len(file_paths)
        deliveries[did] = {"id": did, "system": system, "files": files_count, "systems": systems_count,
                           "signals": signals, "legacy_complex": legacy_complex}
    total_systems = max(1, len(all_systems))
    for d in deliveries.values():
        if d["systems"] is None:
            d["systems"] = 1
        d["plan_systems"] = total_systems
    return deliveries


def classify_complexity(role: str, ctx_signals: dict, kind: str = "default", round_num: int = 1,
                        extra_signals: list[str] | None = None) -> tuple[str, list[str]]:
    """Deterministic per-delegation complexity level (`light` | `standard` | `complex`) and its signal list."""
    signals = list(ctx_signals.get("signals") or [])
    for s in extra_signals or []:
        for tok in extract_signal_tokens(s) or [s.strip().lower()]:
            if tok and tok not in signals:
                signals.append(tok)
    files = ctx_signals.get("files")
    systems = ctx_signals.get("systems")
    sp = ctx_signals.get("story_points")
    failed = int(ctx_signals.get("failed_fixes") or 0)
    card_type = ctx_signals.get("card_type") or ""
    kind_norm = (kind or "default").strip().lower()

    reasons = list(signals)
    if files is not None:
        reasons.append(f"files={files}")
    if systems is not None and systems > 1:
        reasons.append(f"systems={systems}")
    if sp is not None:
        reasons.append(f"sp={sp}")
    if failed:
        reasons.append(f"failed_fixes={failed}")
    if card_type:
        reasons.append(f"type={card_type}")
    if kind_norm != "default":
        reasons.append(f"kind={kind_norm}")
    if round_num > 1:
        reasons.append(f"round={round_num}")

    has_high_risk = any(s in HIGH_RISK_SIGNALS or s == "plan_complex" for s in signals)

    if role in ("explorer", "researcher") and kind_norm in ("survey", "deep"):
        return "complex", reasons
    if has_high_risk:
        return "complex", reasons
    if (systems is not None and systems >= 2) or (files is not None and files >= 8) or (sp is not None and sp >= 8):
        return "complex", reasons
    if failed >= 2:
        return "complex", reasons

    if role == "reviewer" and (round_num > 1 or kind_norm in ("fix", "trivial")):
        if kind_norm == "trivial" and failed == 0:
            return "light", reasons
        if files is not None and 0 < files <= 2 and failed == 0 and kind_norm != "default":
            return "light", reasons
        return "standard", reasons

    if failed >= 1:
        return "standard", reasons
    if kind_norm in ("light", "trivial", "fix", "plan-fix"):
        return "light", reasons
    if files is not None and 0 < files <= 2 and (systems is None or systems <= 1) and (sp is None or sp <= 2):
        return "light", reasons
    return "standard", reasons


def enforce_floor(row: dict, tier: str, effort: str) -> tuple[str, str, bool]:
    """Never lets tier or effort drop below the role's floor."""
    floor = row.get("floor")
    if not isinstance(floor, dict):
        return tier, effort, False
    f_tier, f_effort = floor["tier"], floor["effort"]
    cur = (TIER_ORDER[tier], EFFORT_ORDER[effort])
    min_val = (TIER_ORDER[f_tier], EFFORT_ORDER[f_effort])
    if cur < min_val:
        return f_tier, f_effort, True
    return tier, effort, False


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


