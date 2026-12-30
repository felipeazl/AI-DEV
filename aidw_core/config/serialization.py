"""Serialize user settings and overrides to TOML."""

from __future__ import annotations

import json
from datetime import date

from aidw_core.config.base import default_config, ui_language
from aidw_core.config.catalog import load_catalog, tier_model
from aidw_core.config.defaults import DEFAULT_AGENTS, DEFAULT_EXECUTION_PROFILE, GENERATED_MARK


USER_KEYS = ("ui.language", "workspace.project_dirs", "execution.profile", "execution.providers",
             "agents.<role>.name")
ADVANCED_SECTIONS = ("provider", "delegation", "worktree", "mcp", "policies", "review", "verify")
AGENT_ADVANCED_KEYS = ("enabled", "model", "effort", "skills", "preload")


def toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k} = {toml_value(x)}" for k, x in v.items()) + " }"
    raise TypeError(f"type not supported in TOML: {type(v)}")


def render_config(cfg: dict) -> str:
    """The user config: the keys in USER_KEYS, and an advanced value only when it differs from the default (so a
    rewrite never loses a choice). The active context is not here: it lives in state/config.json."""
    ex = cfg.get("execution", {})
    out = [
        f"# AiDW configuration. {GENERATED_MARK} configure on {date.today().isoformat()}.",
        "# Local to this machine (not versioned). Every other setting has its default in code.",
        "# You may edit it by hand; then run `python aidw.py install` and open a new chat.",
        "# Warning: `configure` rewrites this file (your own comments are lost).",
        "",
        "[ui]",
        '# The language the orchestrator chat talks to you in (BCP-47 tag: "en", "pt-BR", ...). A context\'s own',
        "# content and the demand artifacts use the context's `language` (context.toml), which inherits this one.",
        f"language = {toml_value(ui_language(cfg))}",
        "",
        "[workspace]",
        "# Your projects' folders. Open to the orchestrator and every agent.",
        f"project_dirs = {toml_value(cfg['workspace']['project_dirs'])}",
        "",
        "[execution]",
        "# profile: native | work | personal | custom (docs/configuration.md). Used by `aidw.py route`.",
        "# providers: the ones this machine may use (claude; [] = the chat's). T3 Code: `aidw.py providers`.",
        f"profile = {toml_value(ex.get('profile') or DEFAULT_EXECUTION_PROFILE)}",
        f"providers = {toml_value(list(ex.get('providers') or []))}",
    ]
    advanced = advanced_config_lines(cfg)
    agents = agent_config_lines(cfg)
    if agents:
        out += ["", "# [agents.<role>] name: the agent's name (accents and spaces allowed). Other keys there are",
                "# advanced: they differ from the role's default.", *agents]
    if advanced:
        out += ["", "# Advanced: values that differ from the default in code.", *advanced]
    return "\n".join(out) + "\n"


def agent_differences(cfg: dict, role: str, a: dict, catalog: dict | None = None) -> dict:
    """The advanced keys of [agents.<role>] that differ from the role's default (a model equal to the role's tier
    model is the default)."""
    if role not in DEFAULT_AGENTS:
        return {k: a[k] for k in AGENT_ADVANCED_KEYS if k in a}
    default = DEFAULT_AGENTS[role]
    diff = {}
    for k in AGENT_ADVANCED_KEYS:
        if k not in a:
            continue
        if k == "model":
            catalog = catalog if catalog is not None else load_catalog()
            same = a[k] == tier_model(catalog, cfg["provider"]["name"], default.get("tier", "mid"))
        elif k == "enabled":
            same = a[k] is True
        else:
            same = a[k] == default.get(k, [] if k in ("skills", "preload") else None)
        if not same:
            diff[k] = a[k]
    return diff


def agent_config_lines(cfg: dict) -> list[str]:
    """[agents.<role>] sections: the custom name and what differs from the role's default; nothing for the rest."""
    out: list[str] = []
    for role, a in cfg["agents"].items():
        lines = ([f"name = {toml_value(a['name'])}"] if a.get("name") else []) + \
                [f"{k} = {toml_value(v)}" for k, v in agent_differences(cfg, role, a).items()]
        if lines:
            out += ["", f"[agents.{role}]", *lines]
    return out


def advanced_config_lines(cfg: dict) -> list[str]:
    """The sections that differ from the defaults (provider, delegation, worktree, mcp, policies, review,
    verify) as TOML lines;
    [] for a default config."""
    base = default_config(cfg["provider"]["name"])
    out: list[str] = []
    if cfg["provider"]["name"] != "claude":
        out += ["", "[provider]", f"name = {toml_value(cfg['provider']['name'])}"]
    for section in ("delegation", "worktree", "mcp", "policies", "review", "verify"):
        diff = {k: v for k, v in cfg.get(section, {}).items() if base[section].get(k) != v}
        if diff:
            out += ["", f"[{section}]", *[f"{k} = {toml_value(v)}" for k, v in diff.items()]]
    if cfg.get("routing"):
        out += ["", "[routing]", *[f"{k} = {toml_value(v)}" for k, v in cfg["routing"].items()]]
    for prov, over in (cfg.get("models") or {}).items():
        if isinstance(over, dict) and over:
            out += ["", f"[models.{prov}]", *[f"{k} = {toml_value(v)}" for k, v in over.items()]]
    return out
