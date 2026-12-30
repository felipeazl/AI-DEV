"""Load and save user configuration and machine-local context state."""

from __future__ import annotations

import json
import sys

from aidw_core.config.base import DEFAULT_LANGUAGE, default_config, load_toml
from aidw_core.config.defaults import DEFAULT_AGENTS, DEFAULT_EXECUTION_PROFILE
from aidw_core.config.paths import CONFIG_FILE, CONFIG_STATE_FILE
from aidw_core.config.serialization import (
    ADVANCED_SECTIONS, AGENT_ADVANCED_KEYS, agent_differences, render_config,
)
from aidw_core.infra.filesystem import write_json_atomic
from aidw_core.infra.report import rel


def load_config_state() -> dict:
    """This machine's mutable selections (state/config.json): today the active context. Never versioned."""
    try:
        data = json.loads(CONFIG_STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_config_state(cfg: dict) -> None:
    data = load_config_state()
    data["context"] = {"active": str(cfg.get("context", {}).get("active") or "")}
    write_json_atomic(CONFIG_STATE_FILE, data)


def save_config(cfg: dict) -> None:
    """Write configuration and record the active context separately."""
    CONFIG_FILE.write_text(render_config(cfg), encoding="utf-8", newline="\n")
    save_config_state(cfg)
    print(f"\nWrote {rel(CONFIG_FILE)} (active context in {rel(CONFIG_STATE_FILE)}).")


def set_active_context(name: str) -> None:
    """Record the active context without changing aidw.config.toml."""
    save_config_state({"context": {"active": name}})


def state_active_context() -> str | None:
    """The active context recorded in state/config.json; None when it was never recorded there."""
    value = load_config_state().get("context", {})
    value = value.get("active") if isinstance(value, dict) else None
    return value if isinstance(value, str) else None


def load_raw_config() -> dict:
    return load_toml(CONFIG_FILE) if CONFIG_FILE.exists() else {}


_WARNED: set[str] = set()


def _ignored(key: str, what: str) -> None:
    """One warning per key and process, on stderr (stdout may be JSON)."""
    if key not in _WARNED:
        _WARNED.add(key)
        print(f"[warn] aidw.config.toml: {what} is no longer supported and is ignored", file=sys.stderr)


def drop_removed_keys(cfg: dict) -> dict:
    """`cfg` without what an older aidw.config.toml set for the removed hosts and CLI workers. [models.codex] and
    [models.gemini] stay: T3 Code routes with them."""
    provider = cfg["provider"].get("name")
    if provider in ("codex", "gemini", "antigravity"):
        _ignored("[provider] name", f"[provider] name = {provider!r}")
        cfg["provider"]["name"] = "claude"
    if cfg["delegation"].get("mode") == "headless":
        _ignored("[delegation] mode", '[delegation] mode = "headless"')
        cfg["delegation"]["mode"] = "native"
    for section in ("delegation", "execution"):
        if "workers" in cfg[section]:
            _ignored(f"[{section}] workers", f"[{section}] workers")
            del cfg[section]["workers"]
    providers = cfg["execution"].get("providers")
    if isinstance(providers, list):
        kept = [p for p in providers if p not in ("codex", "gemini", "antigravity")]
        if kept != providers:
            _ignored("[execution] providers", "[execution] providers other than claude")
            cfg["execution"]["providers"] = kept
    for role, prefs in list((cfg.get("routing") or {}).items()):
        if isinstance(prefs, list):
            kept = [p for p in prefs if p not in ("codex", "gemini", "antigravity", "opencode")]
            if kept != prefs:
                _ignored(f"[routing] {role}", f"[routing] {role} with a provider other than claude")
                if kept:
                    cfg["routing"][role] = kept
                else:
                    del cfg["routing"][role]
    for role, agent in cfg["agents"].items():
        if str(agent.get("model") or "").startswith(("gpt-", "gemini-")):
            _ignored(f"[agents.{role}] model", f"[agents.{role}] model = {agent['model']!r}")
            del agent["model"]
    return cfg


def load_config() -> dict | None:
    if not CONFIG_FILE.exists():
        return None
    cfg = load_toml(CONFIG_FILE)
    base = default_config()
    if "workers" in cfg:
        _ignored("[workers]", "[workers]")
    for section in ("provider", "delegation", "execution", "routing", "models", "workspace", "worktree", "mcp",
                    "context", "ui", "policies", "review",
                    "verify"):
        base[section].update(cfg.get(section, {}))
    base["ui"]["language"] = str(base["ui"].get("language") or DEFAULT_LANGUAGE).strip() or DEFAULT_LANGUAGE
    base["execution"]["profile"] = str(base["execution"].get("profile") or "").strip() or DEFAULT_EXECUTION_PROFILE
    providers = base["execution"].get("providers") or []
    base["execution"]["providers"] = [str(p).strip() for p in providers] if isinstance(providers, list) else providers
    # Each [agents.<role>] goes on top of that role's default: a config with only one custom name keeps every other
    # agent (the whole map used to be replaced, so the roles it did not list disappeared).
    for role, a in cfg.get("agents", {}).items():
        defaults = {k: v for k, v in DEFAULT_AGENTS.get(role, {"enabled": True, "skills": []}).items()
                    if k != "tier"}
        base["agents"][role] = {**defaults, **a}
    # The active context lives in state/config.json. An old config's [context] active is read only while the state
    # has none: the first `context use`, setup, configure or apply records it there.
    active = state_active_context()
    if active is not None:
        base["context"]["active"] = active
    return drop_removed_keys(base)


def config_hints(catalog: dict) -> list[str]:
    """What an older aidw.config.toml still sets that is no longer the user's to set: the value is
    honored, and the hint says which lines can go."""
    raw = load_raw_config()
    if not raw:
        return []
    hints = []
    if "active" in raw.get("context", {}):
        where = "state/config.json" + (" (already recorded there)" if state_active_context() is not None else
                                      " (recorded at the next `context use`, apply or install)")
        hints.append(f"[context] active moved to {where}: remove the [context] section from aidw.config.toml")
    provider = raw.get("provider", {}).get("name", "claude")
    base = default_config(provider)
    base["provider"]["name"] = "claude"  # the default provider; the rest of `base` is the chosen provider's
    same = [f"[{section}] {key}" for section in ADVANCED_SECTIONS for key, value in raw.get(section, {}).items()
            if base[section].get(key) == value]
    cfg = {"provider": {"name": provider}}
    for role, a in raw.get("agents", {}).items():
        if role in DEFAULT_AGENTS:
            differs = agent_differences(cfg, role, a, catalog)
            same += [f"[agents.{role}] {k}" for k in AGENT_ADVANCED_KEYS if k in a and k not in differs]
    if same:
        hints.append("equal to the default (now in code), can be removed from aidw.config.toml: " + ", ".join(same))
    extra = [f"[{s}] {k}" for s in ADVANCED_SECTIONS for k, v in raw.get(s, {}).items()
             if f"[{s}] {k}" not in same and (s, k, v) != ("delegation", "mode", "headless")]
    extra += [f"[agents.{r}] {k}" for r, a in raw.get("agents", {}).items() for k in AGENT_ADVANCED_KEYS
              if k in a and f"[agents.{r}] {k}" not in same]
    if extra:
        hints.append("advanced overrides kept (they differ from the default): " + ", ".join(extra))
    return hints
