"""Configuration defaults, language, names and execution checks."""

from __future__ import annotations

import json
import re
import tomllib
import unicodedata
from pathlib import Path

from aidw_core.config.defaults import (
    DEFAULT_AGENTS, DEFAULT_DENY, DEFAULT_EXECUTION_PROFILE, DEFAULT_MCP, DEFAULT_NAMES, DELEGATED_ROLES,
    EXECUTION_PROFILES, EXECUTION_PROVIDERS, TIERS,
)
from aidw_core.config.paths import DEFAULT_WORKTREE_ROOT
from aidw_core.infra.report import Report


LANGUAGE_TAG_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
LANGUAGE_NAMES = {"en": "English", "pt-BR": "Portuguese (Brazil)", "pt": "Portuguese", "es": "Spanish"}
DEFAULT_LANGUAGE = "en"


def load_toml(path: Path) -> dict:
    with path.open("rb") as f:
        return tomllib.load(f)


AUTO_TRIAGE_MODES = ("off", "suggestions")


def default_config(provider: str = "claude") -> dict:
    """Every default lives here: the user config only says what differs from it."""
    return {
        "provider": {"name": provider},
        "delegation": {"mode": "native"},
        "execution": {"profile": DEFAULT_EXECUTION_PROFILE, "providers": []},
        "routing": {},
        "models": {},
        "workspace": {"project_dirs": []},
        "worktree": {"root": DEFAULT_WORKTREE_ROOT},
        "mcp": {"enabled": list(DEFAULT_MCP)},
        "context": {"active": ""},
        "ui": {"language": DEFAULT_LANGUAGE},
        "policies": {"deny": list(DEFAULT_DENY), "ask": []},
        "review": {"auto_triage": "off"},
        "verify": {"commit_gate": True},
        "agents": json.loads(json.dumps({role: {k: v for k, v in a.items() if k != "tier"}
                                         for role, a in DEFAULT_AGENTS.items()})),
    }


def execution_providers(cfg: dict) -> list[str]:
    """[execution] providers, or the chat's provider when the list is empty."""
    return list(cfg.get("execution", {}).get("providers") or [cfg["provider"]["name"]])


def check_review(cfg: dict, rep: Report) -> None:
    value = cfg.get("review", {}).get("auto_triage", "off")
    if value not in AUTO_TRIAGE_MODES:
        rep.error(f"aidw.config.toml: [review] auto_triage = {value!r} is unknown "
                  f"(use one of: {', '.join(AUTO_TRIAGE_MODES)})")


def check_verify(cfg: dict, rep: Report) -> None:
    value = cfg.get("verify", {}).get("commit_gate", True)
    if not isinstance(value, bool):
        rep.error(f"aidw.config.toml: [verify] commit_gate = {value!r} must be true or false")


def check_execution(cfg: dict, rep: Report) -> None:
    """Validates [execution], optional [routing] preferences (custom profile) and optional [models] ruler overrides."""
    ex = cfg.get("execution", {})
    profile = ex.get("profile")
    if profile not in EXECUTION_PROFILES:
        rep.error(f"aidw.config.toml: [execution] profile = {profile!r} is unknown "
                  f"(use one of: {', '.join(EXECUTION_PROFILES)})")
    providers = ex.get("providers")
    if not isinstance(providers, list):
        rep.error("aidw.config.toml: [execution] providers must be a list, e.g. [\"claude\"]")
    else:
        for p in providers:
            if p not in EXECUTION_PROVIDERS:
                rep.error(f"aidw.config.toml: [execution] providers has the unknown provider {p!r} "
                          f"(use: {', '.join(EXECUTION_PROVIDERS)})")
        if profile == "personal" and "claude" in providers:
            rep.warn("aidw.config.toml: profile 'personal' never selects Claude; 'claude' in [execution] providers "
                     "is ignored")
    valid_targets = (*EXECUTION_PROVIDERS, "chat")
    for role, prefs in (cfg.get("routing") or {}).items():
        if role not in DELEGATED_ROLES:
            rep.error(f"aidw.config.toml: [routing] unknown role {role!r} (use: {', '.join(DELEGATED_ROLES)})")
            continue
        if not isinstance(prefs, list) or not prefs:
            rep.error(f"aidw.config.toml: [routing] {role} must be a non-empty list of providers")
            continue
        for p in prefs:
            if p not in valid_targets:
                rep.error(f"aidw.config.toml: [routing] {role} has unknown provider {p!r} "
                          f"(use: {', '.join(valid_targets)})")
    for prov, over in (cfg.get("models") or {}).items():
        if prov not in EXECUTION_PROVIDERS:
            rep.error(f"aidw.config.toml: [models.{prov}] unknown provider (use: {', '.join(EXECUTION_PROVIDERS)})")
            continue
        if not isinstance(over, dict):
            rep.error(f"aidw.config.toml: [models.{prov}] must be a table (top/mid/fast/chat_only)")
            continue
        for key, val in over.items():
            if key in TIERS:
                if not isinstance(val, str) or not val.strip():
                    rep.error(f"aidw.config.toml: [models.{prov}] {key} must be a non-empty family name")
            elif key == "chat_only":
                if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
                    rep.error(f"aidw.config.toml: [models.{prov}] chat_only must be a list of family names")
            else:
                rep.error(f"aidw.config.toml: [models.{prov}] unknown key {key!r} (use: top, mid, fast, chat_only)")


def ui_language(cfg: dict | None) -> str:
    """The language the orchestrator chat uses with the user ([ui] language; default English)."""
    return ((cfg or {}).get("ui", {}).get("language") or DEFAULT_LANGUAGE).strip() or DEFAULT_LANGUAGE


def context_language(cfg: dict | None, ctx: dict | None) -> str:
    """The language of the context's content and of the demand artifacts: context.toml `language`, inheriting
    the AiDW [ui] language."""
    return ((ctx or {}).get("language") or "").strip() or ui_language(cfg)


def language_label(tag: str) -> str:
    """`pt-BR` → `Portuguese (Brazil) (pt-BR)`; an unknown tag is shown as is."""
    name = LANGUAGE_NAMES.get(tag) or LANGUAGE_NAMES.get(tag.split("-")[0], "")
    return f"{name} (`{tag}`)" if name else f"`{tag}`"


def slugify(text: str) -> str:
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9]+", "-", s)).strip("-")


def prompt_host(cfg: dict) -> str:
    """Whose tools the generated prompts describe: Antigravity is a host rendered from the Claude catalog."""
    return cfg["provider"].get("host") or cfg["provider"]["name"]


def agent_names(role: str, agent: dict) -> tuple[str, str]:
    """(slug, display name). The configured name may have accents and spaces; the slug is the
    identifier used in commands and files."""
    raw = (agent.get("name") or "").strip() or DEFAULT_NAMES.get(role, role)
    slug = slugify(raw)
    if raw != slug:
        return slug, raw
    words = [w.upper() if len(w) <= 3 else w.capitalize() for w in raw.split("-")]
    return slug, " ".join(words)
