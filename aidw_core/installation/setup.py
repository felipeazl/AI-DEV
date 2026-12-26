"""AiDW setup."""

from __future__ import annotations

import shutil
from pathlib import Path

from aidw_core.config.base import DEFAULT_LANGUAGE, LANGUAGE_TAG_RE, agent_names, slugify, ui_language
from aidw_core.config.context_data import list_contexts
from aidw_core.config.context import create_context
from aidw_core.config.paths import (
    CONTEXTS_DIR,
)
from aidw_core.config.defaults import (
    DEFAULT_EXECUTION_PROFILE,
    DEFAULT_NAMES,
    EXECUTION_PROFILES,
    EXECUTION_PROVIDERS,
    PROVIDERS,
    RESERVED_NAMES,
    SLUG_RE,
)
from aidw_core.infra.prompts import ask, choose, confirm, normalize_dir, split_answer
from aidw_core.infra.report import heading, rel


def ask_project_dirs(cfg: dict, step: str) -> None:
    print(f"{step} Your projects' folders: the folder(s) that hold your Git repositories (e.g. C:/Repos), open to\n"
          "     the orchestrator and every agent. Without one, the agents only see the folder the chat is opened in.")
    current = cfg["workspace"]["project_dirs"]
    answer = ask("  Paths separated by ';' ('-' = none)", "; ".join(current) or "-")
    dirs = []
    for raw in split_answer(answer, ";"):
        p = normalize_dir(raw)
        if Path(p).is_dir() or confirm(f"  {p} does not exist. Keep it anyway?", False):
            dirs.append(p)
    cfg["workspace"]["project_dirs"] = list(dict.fromkeys(dirs))


def ask_new_context(language: str = DEFAULT_LANGUAGE) -> str:
    while True:
        name = ask("  Name of the new context (lowercase, digits and hyphen)").lower()
        if not SLUG_RE.match(name):
            print("  Invalid name.")
        elif (CONTEXTS_DIR / name).exists():
            print(f"  contexts/{name}/ already exists.")
        else:
            break
    description = ask("  Description (e.g. Company X — Squad Y)", name)
    required_env = split_answer(ask("  Required environment variables (comma, '-' = none)", "-"))
    required_mcp = split_answer(ask("  Required MCP servers (comma, '-' = none)", "-"))
    d = create_context(name, description, required_mcp, required_env, language=language)
    print(f"  Created {rel(d)}/ with its own Git repository. Write the rules in it later.")
    return name


def ask_context(cfg: dict, step: str) -> None:
    contexts = list_contexts()
    current = cfg["context"]["active"]
    if current and current not in contexts:
        print(f"  The configured context {current!r} does not exist on this machine (contexts/{current}/).")
        print(f"  To use it, cancel (Ctrl+C), clone its repository into contexts/{current}/ and "
              "run setup again.")
        current = ""
    options = ([("", "none — only AiDW's generic rules (you can add one later)")] + [(c, c) for c in contexts]
               + [("+", "create an empty context now, to fill in by hand")])
    prefix = f"{step} " if step else ""
    print(f"{prefix}Work context: your team's rules (systems, build commands, conventions, board) in "
          "contexts/<name>/.\n"
          "     Your team has one? Clone it into contexts/<name>/ and run setup again. None yet? Pick none and,\n"
          "     later, in a Claude Code chat, run /aidw context create: it reads your repositories and asks you\n"
          "     about them.")
    choice = choose("  Context:", options, current)
    cfg["context"]["active"] = ask_new_context(ui_language(cfg)) if choice == "+" else choice


def installed_providers() -> list[str]:
    return [p for p in PROVIDERS if shutil.which(p)]


def wizard(cfg: dict, catalog: dict) -> dict:
    """The few questions of the user config: execution profile and providers, project folders,
    language, the agents' names (optional) and the context. Everything else keeps its default in code."""
    heading("AiDW · configuration")
    print("Enter keeps the current value. Everything can be changed later in aidw.config.toml.\n")
    ask_execution(cfg, "1/5")
    print()
    ask_project_dirs(cfg, "2/5")
    print()
    ask_language(cfg, "3/5")  # before the context: a context created now inherits it
    print()
    ask_agent_names(cfg, "4/5")
    print()
    ask_context(cfg, "5/5")
    return cfg


EXECUTION_PROFILE_HELP = {
    "native": "native   — one tool: the chat's provider runs every step",
    "work": "work     — primary Claude, secondary Gemini (review & docs), Codex fallback",
    "personal": "personal — Codex with Gemini (review & docs); never Claude",
    "custom": "custom   — another combination, set explicitly",
}


def ask_execution(cfg: dict, step: str) -> None:
    """[execution] profile (asked once; default native) and the providers this machine may use."""
    ex = cfg.setdefault("execution", {"profile": DEFAULT_EXECUTION_PROFILE, "providers": []})
    print(f"{step} Execution profile (used by `aidw.py route`):")
    ex["profile"] = choose("  Profile:", [(p, EXECUTION_PROFILE_HELP[p]) for p in EXECUTION_PROFILES],
                           ex.get("profile") if ex.get("profile") in EXECUTION_PROFILES else DEFAULT_EXECUTION_PROFILE)
    found = [p for p in EXECUTION_PROVIDERS if shutil.which(p)]
    current = list(ex.get("providers") or found or [cfg["provider"]["name"]])
    print(f"  Providers this machine may use: {', '.join(EXECUTION_PROVIDERS)} "
          f"(installed: {', '.join(found) or 'none'})")
    while True:
        chosen = split_answer(ask("  Which? (comma)", ",".join(current)))
        unknown = [p for p in chosen if p not in EXECUTION_PROVIDERS]
        if chosen and not unknown:
            break
        print(f"  Unknown: {', '.join(unknown)}." if unknown else "  At least one.")
    ex["providers"] = list(dict.fromkeys(chosen))
    previous = cfg["provider"]["name"]
    if previous not in ex["providers"]:  # the chat's provider: Claude when allowed, otherwise Codex
        cfg["provider"]["name"] = next((p for p in PROVIDERS if p in ex["providers"]), previous)
    if cfg["provider"]["name"] != previous:  # the other provider's models do not apply
        for a in cfg["agents"].values():
            a.pop("model", None)


def ask_agent_names(cfg: dict, step: str) -> None:
    """[agents.<role>] name: optional custom names (accents and spaces allowed)."""
    names = ", ".join(f"{r}={agent_names(r, a)[1]}" for r, a in cfg["agents"].items())
    print(f"{step} Agents' names: {names}")
    if not confirm("  Customize them?", False):
        return
    print("  The name may have accents and spaces (e.g. \"José Reviewer\"); Enter keeps it.")
    for role, a in cfg["agents"].items():
        default = DEFAULT_NAMES.get(role, role)
        while True:
            name = ask(f"    {role} (default {default})", a.get("name") or default).strip()
            slug = slugify(name)
            if SLUG_RE.match(slug) and slug not in RESERVED_NAMES:
                break
            print("    Invalid name: it must start with a letter and cannot be a name reserved by the CLI.")
        if slug == default and name.lower() == default:
            a.pop("name", None)
        else:
            a["name"] = name


def ask_language(cfg: dict, step: str) -> None:
    """[ui] language: the language the orchestrator chat talks to the user in (a context inherits it)."""
    current = ui_language(cfg)
    options = [("en", "English"), ("pt-BR", "Português (Brasil)"), ("other", "other — type a BCP-47 tag (e.g. es)")]
    choice = choose(f"{step} Language of the conversation with you (contexts inherit it):", options,
                    current if current in ("en", "pt-BR") else "other")
    if choice == "other":
        while True:
            tag = ask("  Language tag (BCP-47, e.g. es, fr, pt-PT)", "" if current in ("en", "pt-BR") else current)
            if LANGUAGE_TAG_RE.match(tag.strip()):
                choice = tag.strip()
                break
            print("  Invalid tag: letters, digits and hyphens, e.g. es or pt-PT.")
    cfg["ui"]["language"] = choice
