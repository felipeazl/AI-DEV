"""Read context metadata, project paths, policies and skills."""

from __future__ import annotations

import os
import re
from pathlib import Path

from aidw_core.config.base import load_toml
from aidw_core.config.defaults import REMOVED_ROLES
from aidw_core.config.paths import (
    CONTEXTS_DIR, POLICIES_DIR, ROOT, SKILLS_DIR,
)
from aidw_core.infra.report import Report, rel, win


SYSTEMS_BY_ROLE = {"explorer": "full", "coder": "full"}


def list_contexts() -> list[str]:
    if not CONTEXTS_DIR.is_dir():
        return []
    return sorted(d.name for d in CONTEXTS_DIR.iterdir() if (d / "context.toml").exists())


def expand_vars(value, variables: dict[str, str]):
    """{{root}} and {{context}} in context.toml strings (paths in the system's format)."""
    if isinstance(value, str):
        for k, v in variables.items():
            value = value.replace("{{" + k + "}}", v)
        return value
    if isinstance(value, list):
        return [expand_vars(x, variables) for x in value]
    if isinstance(value, dict):
        return {k: expand_vars(x, variables) for k, x in value.items()}
    return value


def path_vars(ctx_dir: Path | None) -> dict[str, str]:
    variables = {"root": win(ROOT)}
    if ctx_dir:
        variables["context"] = win(ctx_dir)
    return variables


def in_cloud() -> bool:
    """A Claude Code cloud session (web, or a thread of a Project)."""
    return os.environ.get("CLAUDE_CODE_REMOTE") == "true"


def cloud_repo(repo: str) -> str:
    """The clone of a context's repository in the cloud: next to AiDW, with the folder name it has on the user's
    machine. The path itself, when there is none."""
    name = re.split(r"[\\/]", repo.rstrip("\\/"))[-1].casefold()
    return next((p.as_posix() for p in sorted(ROOT.parent.iterdir()) if p.is_dir() and p.name.casefold() == name), repo)


def load_context(cfg: dict, rep: Report) -> dict | None:
    name = cfg["context"]["active"]
    if not name:
        return None
    path = CONTEXTS_DIR / name / "context.toml"
    if not path.exists():
        rep.error(f"context {name!r} not found ({rel(path)}): clone its repository into "
                  f"contexts/{name}/ or run `setup` to choose another, create one or go on without one")
        return None
    ctx = expand_vars(load_toml(path), path_vars(path.parent))
    ctx["name"] = name
    ctx["dir"] = path.parent
    ctx.setdefault("description", name)
    if old := sorted(set(ctx.get("workflows") or {}) - {"external_steps"}):
        rep.warn(f"context {ctx['name']}: [workflows] {', '.join(old)} are no longer used and are ignored")
    for role in [r for r in ctx.get("agents", {}) if r in REMOVED_ROLES]:
        rep.warn(f"context {name}: [agents.{role}] is for a removed role and is ignored")
        del ctx["agents"][role]
    for agent, spec in ctx.get("agents", {}).items():
        for inc in spec.get("include", []):
            if not (ctx["dir"] / inc).is_file():
                rep.error(f"context {name}: [agents.{agent}] includes a missing file {inc!r}")
        for ref in spec.get("reference", []):
            if not (ctx["dir"] / ref.get("path", "")).is_file():
                rep.error(f"context {name}: [agents.{agent}] missing reference {ref.get('path')!r}")
    systems = ctx.get("systems", {})
    for key, sysdef in systems.items():
        if in_cloud():
            sysdef["repos"] = [r if Path(r).is_dir() else cloud_repo(r) for r in sysdef.get("repos", [])]
        for field in ("run", "verify"):
            if field in sysdef and (not isinstance(sysdef[field], str) or not sysdef[field].strip()):
                rep.error(f"context {name}: system {key!r} `{field}` must be a non-empty string")
        check_base_branch(name, key, sysdef, rep)
        for dep in sysdef.get("depends_on", []):
            if dep not in systems:
                rep.warn(f"context {name}: system {key!r} depends on {dep!r}, which is not in [systems]")
        for repo in sysdef.get("repos", []):
            if not Path(repo).is_dir():
                rep.warn(f"context {name}: repository of system {key!r} does not exist: {repo}")
    check_environments(ctx, rep)
    check_privacy_config(ctx, rep)
    check_provider_config(ctx, rep)
    return ctx


def check_base_branch(name: str, key: str, sysdef: dict, rep: Report) -> None:
    """[systems.<key>] `base`: a branch name, or a table {repository folder: branch} naming folders of `repos`."""
    if "base" not in sysdef:
        return
    base = sysdef["base"]
    branches = list(base.values()) if isinstance(base, dict) else [base]
    if not branches or any(not isinstance(branch, str) or not branch.strip() for branch in branches):
        rep.error(f"context {name}: system {key!r} `base` must be a branch name or a table "
                  "{ <repository folder> = \"<branch>\" }")
        return
    if isinstance(base, dict):
        folders = {Path(repo).name.casefold() for repo in sysdef.get("repos", [])}
        for folder in base:
            if folder.casefold() not in folders:
                rep.error(f"context {name}: system {key!r} `base` names {folder!r}, which is not one of its repos")


CONTEXT_PROVIDERS = ("claude", "opencode", "codex", "antigravity")


def check_provider_config(ctx: dict, rep: Report) -> None:
    """Validates optional [execution] providers in context.toml (public names; claude is ignored)."""
    if "execution" not in ctx:
        return
    execution = ctx["execution"]
    if not isinstance(execution, dict):
        rep.error(f"context {ctx['name']}: [execution] must be a table (providers = [...])")
        return
    if "providers" not in execution:
        return
    value = execution["providers"]
    if not isinstance(value, list):
        rep.error(f"context {ctx['name']}: [execution] providers must be a list of provider names "
                  f"({', '.join(CONTEXT_PROVIDERS)})")
        return
    for name in value:
        if not isinstance(name, str) or name not in CONTEXT_PROVIDERS:
            rep.error(f"context {ctx['name']}: [execution] providers has the unknown provider {name!r} "
                      f"(use: {', '.join(CONTEXT_PROVIDERS)})")


def check_privacy_config(ctx: dict, rep: Report) -> None:
    """Validates optional [privacy] section in context.toml (terms and ignore lists)."""
    if "privacy" not in ctx:
        return
    priv = ctx["privacy"]
    if not isinstance(priv, dict):
        rep.error(f"context {ctx['name']}: [privacy] must be a table (terms = [...], ignore = [...])")
        return
    for key in ("terms", "ignore"):
        if key not in priv:
            continue
        val = priv[key]
        if not isinstance(val, list) or any(not isinstance(item, str) or not item.strip() for item in val):
            rep.error(f"context {ctx['name']}: [privacy] {key} must be a list of non-empty strings")


def check_environments(ctx: dict, rep: Report) -> None:
    """[environments]: test, test_fallback and every explore entry must be one of `order`."""
    envs = ctx.get("environments", {})
    order = envs.get("order", [])
    for field in ("test", "test_fallback"):
        if envs.get(field) and envs[field] not in order:
            rep.error(f"context {ctx['name']}: [environments] {field} = {envs[field]!r} is not in order {order}")
    for env in envs.get("explore", []):
        if env not in order:
            rep.error(f"context {ctx['name']}: [environments] explore names {env!r}, which is not in order {order}")


def environment_lines(ctx: dict | None) -> list[str]:
    """The context's environments ([environments]) as Runtime lines: the order towards production, where tests run,
    the fallback and where the explorer reads. Nothing when the context declares none."""
    envs = ctx.get("environments", {}) if ctx else {}
    order = envs.get("order", [])
    if not order:
        return []
    code = lambda names: ", ".join(f"`{n}`" for n in names)
    lines = [f"- Environments, from the furthest to the closest to production: {' → '.join(f'`{n}`' for n in order)}"]
    if envs.get("test"):
        fallback = (f"; `{envs['test_fallback']}` only for a step that cannot be proved there — proposed with the "
                    f"reason, for that case only, never as the new default" if envs.get("test_fallback") else "")
        lines.append(f"- Test environment: `{envs['test']}` by default{fallback}")
    if envs.get("explore"):
        lines.append(f"- Explore in: {code(envs['explore'])} — every one of them; when they disagree, trust the one "
                     f"with more data and, in a tie, the one closest to production")
    return lines


def context_missing(cfg: dict) -> bool:
    name = cfg["context"]["active"]
    return bool(name) and not (CONTEXTS_DIR / name / "context.toml").exists()


def state_dir(ctx: dict | None) -> Path:
    return ROOT / (ctx.get("state_dir", "state") if ctx else "state")


def session_dirs(ctx: dict | None) -> list[Path]:
    """Folders the orchestrator session takes along: the active context's (plans, references) and the demands'
    state when it lives outside it."""
    dirs = [ctx["dir"]] if ctx else []
    state = state_dir(ctx)
    if not any(state == d or d in state.parents for d in dirs):
        dirs.append(state)
    return dirs


def worktree_root(cfg: dict) -> Path:
    return Path(os.path.expanduser(cfg["worktree"]["root"]))


def required_folders(cfg: dict, ctx: dict | None) -> list[tuple[Path, str]]:
    """Folders AiDW needs and that setup creates when missing."""
    return [(CONTEXTS_DIR, "work contexts"), (state_dir(ctx), "demand state"),
            (worktree_root(cfg), "demand worktrees")]


def project_dirs(cfg: dict, ctx: dict | None) -> list[str]:
    """Allowed folders: the workspace's (machine) + the context's, without repetition."""
    dirs = [*cfg["workspace"]["project_dirs"], *(ctx.get("additional_dirs", []) if ctx else [])]
    return list(dict.fromkeys(d.replace("\\", "/").rstrip("/") for d in dirs))


def available_skills(ctx: dict | None, rep: Report) -> dict[str, Path]:
    skills = {d.name: d for d in sorted(SKILLS_DIR.iterdir()) if (d / "SKILL.md").exists()}
    ctx_skills = ctx["dir"] / "skills" if ctx else None
    if ctx_skills and ctx_skills.is_dir():
        for d in sorted(ctx_skills.iterdir()):
            if (d / "SKILL.md").exists():
                if d.name in skills:
                    rep.warn(f"context skill {d.name!r} replaces the generic skill")
                skills[d.name] = d
    return skills


def context_files(ctx: dict | None, role: str) -> list[Path]:
    if not ctx:
        return []
    return [ctx["dir"] / inc for inc in ctx.get("agents", {}).get(role, {}).get("include", [])]


def orchestrator_policy_refs(ctx: dict | None) -> list[tuple[Path, str]]:
    """Policies the orchestrator reads on demand (frontmatter `orchestrator_when`)."""
    return [(f, w) for f in policy_files(ctx) if (w := read_frontmatter(f)[0].get("orchestrator_when"))]


def policy_files(ctx: dict | None, role: str | None = None) -> list[Path]:
    """The policies; with `role`, only those whose frontmatter `roles` names it (no `roles` = every role)."""
    files = sorted(POLICIES_DIR.glob("*.md"))
    if ctx and (ctx["dir"] / "policies").is_dir():
        files += sorted((ctx["dir"] / "policies").glob("*.md"))
    if role is None:
        return files
    return [f for f in files if role in policy_roles(f, role)]


def policy_roles(path: Path, default: str) -> list[str]:
    roles = read_frontmatter(path)[0].get("roles")
    if not roles:
        return [default]
    return csv_field(roles.strip("[]")) if isinstance(roles, str) else list(roles)


def systems_mode(ctx: dict | None, role: str) -> str:
    mode = (ctx or {}).get("agents", {}).get(role, {}).get("systems") or SYSTEMS_BY_ROLE.get(role, "short")
    return mode if mode in ("full", "short", "none") else "full"


def read_frontmatter(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}, text
    end = text.index("\n---\n", 4)
    meta = {}
    for line in text[4:end].splitlines():
        key, sep, value = line.partition(":")
        if sep:
            meta[key.strip()] = value.strip()
    return meta, text[end + 5:].lstrip()


def csv_field(value: str) -> list[str]:
    return [t.strip() for t in value.split(",") if t.strip()]


def context_external_steps(ctx: dict | None) -> list[dict]:
    """The outside steps the context adds ([[workflows.external_steps]]): step, name, before, who, when."""
    steps = (ctx.get("workflows", {}).get("external_steps", []) if ctx else []) or []
    return [s for s in steps if isinstance(s, dict) and s.get("step")]


def plugin_name(ctx: dict | None = None) -> str:
    """Always `aidw`: commands and agents have the same name on any machine and context (the active context changes
    the plugin's content — rules, systems, policies —, not its name)."""
    return "aidw"
