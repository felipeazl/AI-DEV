"""AiDW doctor."""

from __future__ import annotations

import sys
import subprocess
import shutil
import re
import os
import json
import io
import contextlib
from pathlib import Path

from aidw_core.config.agents import resolve
from aidw_core.config.base import context_language, execution_providers, language_label, ui_language
from aidw_core.config.catalog import codex_available_models
from aidw_core.config.context_data import (
    available_skills, load_context, project_dirs, required_folders, state_dir, worktree_root,
)
from aidw_core.config.store import config_hints
from aidw_core.config.context import context_code_check, privacy_check, upstream_check
from aidw_core.installation.install_claude import check_global_install
from aidw_core.installation.install_codex import check_codex_install
from aidw_core.installation.install_gemini import check_gemini_install
from aidw_core.installation.install_manifest import load_manifest
from aidw_core.installation.provider_state import (
    WORKER_PROVIDERS, active_providers, check_ready, read_state,
)
from aidw_core.config.paths import (
    IS_WINDOWS,
    RUNTIME_FILE,
)
from aidw_core.config.defaults import (
    ORCHESTRATOR,
    PROVIDERS,
    PROVIDER_LABEL,
)
from aidw_core.infra.process import run
from aidw_core.infra.prompts import confirm
from aidw_core.installation.render import apply, build
from aidw_core.installation.render_mcp import resolve_mcp
from aidw_core.infra.report import Report, heading, rel
from aidw_core.routing.commands import host_info


def version_tuple(text: str) -> tuple[int, ...]:
    match = re.search(r"\d+(?:\.\d+)+", text or "")
    return tuple(int(x) for x in match.group().split(".")) if match else ()


def env_defined(name: str) -> bool:
    if os.environ.get(name):
        return True
    if IS_WINDOWS:  # user variable defined after this terminal opened
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                return bool(winreg.QueryValueEx(key, name)[0])
        except OSError:
            return False
    return False


def list_mcp_servers(provider: str) -> dict[str, str] | None:
    """{name: status} from `claude mcp list` / `codex mcp list`; None if the CLI fails."""
    out = run([provider, "mcp", "list"])
    if out is None:
        return None
    servers = {}
    for line in out.splitlines():
        line = line.strip()
        if provider == "claude":
            m = re.match(r"^(.+?): (.+) - (.+)$", line)
            if m:
                servers[m.group(1)] = m.group(3)
        else:
            m = re.match(r"^([\w.-]+)\s+(.*)$", line)
            if m and m.group(1).lower() not in ("name", "no"):
                servers[m.group(1)] = m.group(2)
    return servers


def check_mcp(cfg: dict, ctx: dict | None, rep: Report) -> None:
    provider = cfg["provider"]["name"]
    project = resolve_mcp(cfg, Report(quiet=True))
    required = ctx.get("required_mcp", []) if ctx else []
    if any(s["type"] == "stdio" and s["command"] == "npx" for s in project.values()) and not shutil.which("npx"):
        rep.error("npx not found — the local MCPs need Node.js (install Node LTS)")
    if not required and not project:
        return
    servers = list_mcp_servers(provider) if shutil.which(provider) else None
    if servers is None:
        rep.warn(f"could not run `{provider} mcp list`; MCPs not checked")
        return
    if provider == "claude":
        for key, s in project.items():
            status = servers.get(key)
            if status is None:
                rep.warn(f"MCP {key} does not show up in `claude mcp list` — `python aidw.py install --mcp` "
                         "registers it (user scope)")
            elif "connected" in status.lower():
                rep.ok(f"MCP {key} connected")
            elif s.get("auth") == "oauth":
                rep.warn(f"MCP {key} needs authentication: in Claude Code, /mcp → {key} → Authenticate")
            else:
                rep.warn(f"MCP {key} with status {status!r}")
    else:
        for key, s in project.items():
            extra = " (OAuth: `codex mcp login " + key + "`)" if s.get("auth") == "oauth" else ""
            rep.info(f"MCP {key}: register it in Codex (`codex mcp add`) for the agents to use it{extra}")
    hints = ctx.get("mcp", {}) if ctx else {}
    for name in required:
        if name not in servers:
            hint = hints.get(name, {}).get("add" if provider == "claude" else "add_codex") or \
                f"{provider} mcp add {name} -- <command>"
            rep.warn(f"MCP {name!r} not registered in {provider} (required by the context). Register it with:\n"
                     f"            {hint}")
        else:
            rep.ok(f"MCP {name} registered in {provider} (required by the context)")


def claude_login() -> bool | None:
    """Claude Code login from `claude auth status` (JSON); None when it cannot be known."""
    out = run(["claude", "auth", "status"])
    try:
        return bool(json.loads(out).get("loggedIn")) if out else None
    except (json.JSONDecodeError, AttributeError):
        return None


def codex_login() -> bool:
    return "logged in" in (run(["codex", "login", "status"]) or "").lower()


def check_provider(provider: str, cfg: dict, resolved: dict, rep: Report) -> None:
    """A provider's CLI, version and login. The active one is mandatory; the other, optional (informational only)."""
    active = cfg["provider"]["name"] == provider
    heading(f"{PROVIDER_LABEL[provider]} — {'active provider' if active else 'optional'}")
    if not shutil.which(provider):
        hint = INSTALL_HINTS[provider][platform_key()]
        if active:
            rep.error(f"CLI `{provider}` not found — it runs the orchestrator and the agents. "
                      f"Install it with: {hint}")
        else:
            rep.info(f"`{provider}` not installed (optional). To install: {hint}")
        return
    version = run([provider, "--version"]) or "?"
    rep.ok(f"{provider} {version.splitlines()[0]}")
    logged = claude_login() if provider == "claude" else codex_login()
    login_hint = "run `claude` and authenticate" if provider == "claude" else "run `codex login`"
    if logged:
        rep.ok("logged in")
    elif logged is None:
        rep.info("could not confirm the login (`claude auth status`)")
    else:
        (rep.warn if active else rep.info)(f"not logged in — {login_hint}")
    if not active:
        return
    for a in resolved.values():
        need = a["model"].get("min_cli")
        if need and version_tuple(version) < version_tuple(need):
            rep.warn(f"{a['model']['name']} requires {provider} {need}+ (current {version.split()[0]}); "
                     f"run `{provider} update`")
            break
    if provider != "codex":
        return
    available = codex_available_models()
    for a in resolved.values():
        if available and a["model"]["model_id"] not in available:
            rep.warn(f"{a['name']}: {a['model']['model_id']} is not enabled for this account "
                     f"(available: {', '.join(sorted(available))})")
    if cfg["delegation"]["mode"] == "native":
        features = run(["codex", "features", "list"]) or ""
        if re.search(r"^multi_agent_v2\s", features, re.M):
            rep.ok("multi_agent_v2 available (subagents with model and effort per spawn)")
        else:
            rep.error("this Codex version does not have multi_agent_v2 — update Codex or use "
                      '[delegation] mode = "headless"')


def check_worker_providers(ctx: dict | None, rep: Report) -> None:
    """Active CLI providers in Claude Code: CLI in PATH and login, as ok/warn (never an error); off ones are skipped."""
    heading("Providers")
    active, error = read_state()
    if error:
        rep.warn(error)
        return
    names = active_providers(ctx)
    if not names:
        rep.info("no CLI provider turned on in Claude Code (see `python aidw.py providers`)")
        return
    for name in names:
        meta = WORKER_PROVIDERS[name]
        label, cli = meta["label"], meta["cli"]
        reason = check_ready(name)
        if not reason:
            rep.ok(f"{label}: `{cli}` in PATH, logged in")
        elif reason.startswith("not installed:"):
            rep.warn(f"{label} is on in Claude Code, but {reason}")
        else:
            rep.ok(f"{label}: `{cli}` in PATH")
            rep.warn(f"{label} is on in Claude Code: {reason}")


def inside_git_repo(path: Path) -> bool:
    return path.is_dir() and run(["git", "-C", str(path), "rev-parse", "--is-inside-work-tree"]) == "true"


def check_folders(cfg: dict, ctx: dict | None, rep: Report, created: tuple[Path, ...] = ()) -> None:
    heading("Folders")
    for path, why in required_folders(cfg, ctx):
        if path.is_dir():
            rep.ok(f"{why}: {path.as_posix()}" + (" (created)" if path in created else ""))
        else:
            rep.warn(f"{why}: {path.as_posix()} does not exist — `setup` creates it")
    root = worktree_root(cfg)
    if inside_git_repo(root):
        rep.warn(f"the worktree root ({root.as_posix()}) is inside a Git repository; "
                 "use a folder outside any repository ([worktree] root)")
    for d in project_dirs(cfg, ctx):
        if Path(d).is_dir():
            rep.ok(f"allowed folder {d}")
        else:
            rep.warn(f"allowed folder {d} does not exist (clone the repositories or adjust the config)")


def pending_apply(cfg: dict, catalog: dict) -> int | None:
    """How many files `apply` would change now; None if the config has errors."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        ok = apply(cfg, catalog, dry=True)
    # Only the report lines ("  [--]    (dry-run) create …"), not the section title.
    return sum(bool(re.match(r"\s+\[[^]]+\]\s+\(dry-run\) ", line))
               for line in out.getvalue().splitlines()) if ok else None


def one_line(msg: str) -> str:
    """A multi-line message (e.g. a warning with the fix command) on a single line, for the summary."""
    return " ".join(part.strip() for part in msg.splitlines() if part.strip())


def doctor(cfg: dict, catalog: dict) -> bool:
    """Checks everything and ends with the verdict: READY or NOT READY (with what is missing)."""
    rep = Report()
    heading("Core")
    rep.ok(f"Python {sys.version.split()[0]}")
    if shutil.which("git"):
        rep.ok(run(["git", "--version"]) or "git")
        if not run(["git", "config", "user.email"]):
            rep.warn("git user.email not configured")
    else:
        rep.error(f"git not found in PATH. Install it with: {INSTALL_HINTS['git'][platform_key()]}")
    if shutil.which("npx"):
        rep.ok(f"Node.js {run(['node', '--version']) or '?'} (npx for the local MCPs)")
    else:
        rep.warn("npx not found — the local MCPs need Node.js. "
                 f"Install it with: {INSTALL_HINTS['npx'][platform_key()]}")

    b = build(cfg, catalog, Report(quiet=True))
    resolved = b["resolved"] if b else {}
    for provider in PROVIDERS:
        check_provider(provider, cfg, resolved, rep)

    heading("Context")
    ctx = load_context(cfg, rep)
    if ctx:
        rep.ok(f"context {ctx['name']}: {ctx['description']}")
        if not (ctx["dir"] / ".git").exists():
            rep.warn(f"context {ctx['name']}: {rel(ctx['dir'])} is not a Git repository")
        if run(["git", "rev-parse", "--is-inside-work-tree"]) is not None:
            if run(["git", "check-ignore", "-q", rel(ctx["dir"])]) is None:
                rep.error(f"{rel(ctx['dir'])} is NOT in the AiDW .gitignore (internal content would leak)")
            else:
                rep.ok(f"{rel(ctx['dir'])} ignored by the AiDW Git")
        for var in ctx.get("required_env", []):
            if env_defined(var):
                rep.ok(f"variable {var} defined")
            else:
                rep.warn(f"variable {var} not defined (needed by context {ctx['name']})")
        for w in upstream_check(ctx, fetch=True):
            rep.warn(w)
        for e in context_code_check(ctx):
            rep.error(e)
        priv = privacy_check(ctx)
        if priv["terms"]:
            if priv["errors"]:
                for e in priv["errors"]:
                    rep.error(e)
            elif not priv.get("skipped"):
                rep.ok(f"privacy: 0 sensitive context term(s) in {priv['scanned']} tracked AiDW file(s)")
    else:
        rep.info("no active work context")

    check_worker_providers(ctx, rep)

    heading("MCP")
    check_mcp(cfg, ctx, rep)
    check_folders(cfg, ctx, rep)

    if cfg["provider"]["name"] == "claude":
        check_global_install(cfg, catalog, rep)
    if shutil.which("codex") or load_manifest().get("codex"):
        check_codex_install(rep, cfg, catalog)
    if shutil.which("gemini") or load_manifest().get("gemini"):
        check_gemini_install(rep, cfg, catalog)

    heading("Configuration and run-time state (.aidw)")
    h = host_info(cfg)
    rep.info(f"host {h['host']} (provider {h['provider']}) · execution profile {cfg['execution']['profile']} · "
             f"providers {', '.join(execution_providers(cfg))}")
    for hint in config_hints(catalog):
        rep.info(f"config: {hint}")
    pending = pending_apply(cfg, catalog)
    if pending is None:
        rep.error("the configuration has errors — run `python aidw.py apply --dry-run` to see which")
    elif not RUNTIME_FILE.exists():
        rep.warn("run-time state not written yet — run `python aidw.py install` (or `apply`)")
    elif pending:
        rep.warn(f"{pending} item(s) of the run-time state out of date relative to the sources (or leftovers of "
                 "the old project mode at the root) — run `python aidw.py install` (or `apply`)")
    else:
        rep.ok(f"run-time state up to date with the sources ({PROVIDER_LABEL[cfg['provider']['name']]}, "
               f"delegation {cfg['delegation']['mode']})")

    heading("Result")
    if rep.errors:
        print(f"  NOT READY — {len(rep.errors)} error(s) to fix:")
        for msg in rep.errors:
            print(f"    - {one_line(msg)}")
        if rep.warnings:
            print(f"  and {len(rep.warnings)} warning(s):")
    else:
        print("  READY to use" + (f", with {len(rep.warnings)} warning(s):" if rep.warnings else "."))
    for msg in rep.warnings:
        print(f"    - {one_line(msg)}")
    return not rep.errors


INSTALL_HINTS = {
    "git": {"win": "winget install --id Git.Git -e", "mac": "brew install git", "linux": "sudo apt install git"},
    "npx": {"win": "winget install --id OpenJS.NodeJS.LTS -e", "mac": "brew install node",
            "linux": "sudo apt install nodejs npm"},
    "claude": {"win": "irm https://claude.ai/install.ps1 | iex", "mac": "curl -fsSL https://claude.ai/install.sh | bash",
               "linux": "curl -fsSL https://claude.ai/install.sh | bash"},
    "codex": {"win": "npm install -g @openai/codex", "mac": "npm install -g @openai/codex",
              "linux": "npm install -g @openai/codex"},
}


def platform_key() -> str:
    return "win" if IS_WINDOWS else ("mac" if sys.platform == "darwin" else "linux")


def install_tool(tool: str, default: bool) -> None:
    hint = INSTALL_HINTS[tool][platform_key()]
    if confirm(f"  Install {tool} now? ({hint})", default):
        shell = ["powershell", "-NoProfile", "-Command", hint] if IS_WINDOWS else ["bash", "-lc", hint]
        code = subprocess.run(shell).returncode
        result = "installed" if code == 0 else f"failed (code {code})"
        print(f"  {result} — if the command is not found, reopen the terminal and run setup again")


def ensure_tools(provider: str) -> None:
    """Git, Node and both CLIs. The active provider is mandatory; the other is offered as optional."""
    heading("Prerequisites")
    for tool in ("git", "npx", *PROVIDERS):
        if shutil.which(tool):
            print(f"  [ok]    {tool}")
        elif tool not in PROVIDERS or tool == provider:
            print(f"  [missing] {tool}")
            install_tool(tool, True)
        else:
            print(f"  [--]    {tool} not installed (optional: the other provider)")
            install_tool(tool, False)
    if shutil.which("claude") and claude_login() is False:
        print("  [--]    Claude Code not logged in: run `claude` once and authenticate")
    if shutil.which("codex") and not codex_login():
        print("  [--]    Codex not logged in: run `codex login` (ChatGPT account)")


def ensure_folders(cfg: dict) -> None:
    """Creates the folders AiDW needs; the project folders are only checked."""
    ctx = load_context(cfg, Report(quiet=True))
    created = tuple(path for path, _ in required_folders(cfg, ctx) if not path.is_dir())
    for path in created:
        path.mkdir(parents=True, exist_ok=True)
    check_folders(cfg, ctx, Report(), created)


def offer_mcp_registration(cfg: dict) -> None:
    rep = Report(quiet=True)
    ctx = load_context(cfg, rep)
    provider = cfg["provider"]["name"]
    required = ctx.get("required_mcp", []) if ctx else []
    if not required or not shutil.which(provider):
        return
    servers = list_mcp_servers(provider) or {}
    for name in required:
        if name in servers:
            continue
        hint = ctx.get("mcp", {}).get(name, {}).get("add" if provider == "claude" else "add_codex")
        if not hint:
            print(f"  [warn]  MCP {name!r} required by the context and without a registration command for {provider}")
            continue
        heading(f"MCP {name}")
        print(f"  Required by context {ctx['name']} and not registered in {provider}:\n    {hint}")
        if confirm("  Register now (user scope)?", True):
            shell = ["powershell", "-NoProfile", "-Command", hint] if IS_WINDOWS else ["bash", "-lc", hint]
            subprocess.run(shell)


def show(cfg: dict, catalog: dict) -> None:
    rep = Report()
    ctx = load_context(cfg, rep)
    resolved = resolve(cfg, catalog, ctx, available_skills(ctx, rep), rep)
    heading(f"AiDW · {PROVIDER_LABEL.get(cfg['provider']['name'], '?')} · delegation "
            f"{cfg['delegation']['mode']} · context {ctx['name'] if ctx else 'none'}")
    print(f"  {'NAME':<16} {'DISPLAY':<16} {'ROLE':<13} {'MODEL':<26} {'EFFORT':<8} KIND")
    for role, a in resolved.items():
        kind = "chat" if role == ORCHESTRATOR else (
            "subagent" if cfg["delegation"]["mode"] == "native" else "headless")
        status = "" if a["enabled"] else "  (disabled)"
        print(f"  {a['name']:<16} {a['display']:<16} {role:<13} {a['model']['model_id']:<26} "
              f"{a['effort'] or '—':<8} {kind}{status}")
    print(f"\n  Execution profile: {cfg['execution']['profile']} · providers: {', '.join(execution_providers(cfg))}")
    print(f"  State: {state_dir(ctx).as_posix()}")
    inherited = bool(ctx) and not (ctx.get("language") or "").strip()
    print(f"  Language: UI {language_label(ui_language(cfg))}; demand artifacts "
          f"{language_label(context_language(cfg, ctx))}" + (" (inherited from the UI)" if inherited else ""))
