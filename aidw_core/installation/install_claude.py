"""Manage the Claude marketplace, plugins and user settings."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from aidw_core.config.context_data import project_dirs, worktree_root
from aidw_core.config.defaults import MARKETPLACE_NAME
from aidw_core.config.paths import CLAUDE_HOME, INSTALL_MANIFEST, MARKETPLACE_DIR, ROOT, USER_SETTINGS
from aidw_core.infra.process import run
from aidw_core.infra.report import Report, heading, rel, win
from aidw_core.installation.install_manifest import checked_manifest, load_manifest, non_claude_records, preflight_files
from aidw_core.installation.render import build_plugin
from aidw_core.installation.render_runtime import expand_git_ask, write_if_changed
from aidw_core.installation.render_skills import sha


def global_managed_settings(cfg: dict, ctx: dict | None, servers: dict, others: list[dict] = ()) -> dict:
    """What AiDW adds to ~/.claude/settings.json. The file is of the machine, not of a demand: what runs without a
    prompt is only the default context's; what asks or is refused, and the folders, are every context's (`others`),
    so a demand on another context never runs with fewer blocks than its own."""
    perms = ctx.get("permissions", {}) if ctx else {}
    rest = [c.get("permissions", {}) for c in others]
    # The common spellings of the same path (models vary): with/without quotes, / or \, and /c/... in Git Bash.
    posix, windows = (ROOT / "aidw.py").as_posix(), win(ROOT / "aidw.py")
    drive = re.match(r"^([A-Za-z]):/(.*)$", posix)
    gitbash = f"/{drive.group(1).lower()}/{drive.group(2)}" if drive else posix
    forms = {"Bash": list(dict.fromkeys([f'"{posix}"', posix, f'"{windows}"', gitbash])),
             "PowerShell": list(dict.fromkeys([f'"{posix}"', posix, f'"{windows}"', windows]))}
    aidw_rules = [f"{tool}(python {form} {sub})" for tool, tool_forms in forms.items() for form in tool_forms
                  for sub in ("record *", "status", "status *", "doctor", "project *", "demand *", "session *",
                              "worktree *", "context *", "kb *",
                              "route *", "guard *", "host", "host *", "models", "models *", "delegate *",
                              "providers", "providers *", "workers", "workers *", "opencode",
                              "updates", "updates check", "updates check *", "updates models", "updates models *")]
    return {
        "allow": list(dict.fromkeys([*perms.get("allow", []), *aidw_rules,
                                     *[f"mcp__{k}" for k, s in servers.items() if s.get("allow")]])),
        "ask": list(dict.fromkeys([*cfg["policies"]["ask"], *perms.get("ask", []),
                                   *expand_git_ask(perms.get("git_ask", [])),
                                   *[x for p in rest for x in (*p.get("ask", []), *expand_git_ask(p.get("git_ask", [])))]])),
        "deny": list(dict.fromkeys([*cfg["policies"]["deny"], *perms.get("deny", []),
                                    *[x for p in rest for x in p.get("deny", [])]])),
        # the session may be in any folder: AiDW (demand state), the projects and the worktrees
        "additionalDirectories": list(dict.fromkeys([ROOT.as_posix(), *project_dirs(cfg, ctx),
                                                     *[d for c in others for d in project_dirs(cfg, c)],
                                                     worktree_root(cfg).as_posix()])),
        "env": {k: str(v) for k, v in ctx.get("env", {}).items()} if ctx else {},
    }


def merge_owned(existing: list, owned_before: list, managed: list) -> tuple[list, list]:
    """(final list, AiDW's items). An item the user already had stays theirs and is never removed."""
    kept = [x for x in existing if x not in owned_before]
    owned = [x for x in managed if x not in kept]
    return kept + owned, owned


def merge_user_settings(managed: dict, owned_before: dict, dry: bool, rep: Report) -> dict | None:
    """Applies to ~/.claude/settings.json only what belongs to AiDW; returns what is now AiDW's."""
    try:
        data = json.loads(USER_SETTINGS.read_text(encoding="utf-8")) if USER_SETTINGS.exists() else {}
    except json.JSONDecodeError:
        rep.error(f"{USER_SETTINGS} is not valid JSON; fix the file before installing")
        return None
    owned: dict = {}
    perms = data.setdefault("permissions", {})
    for key in ("allow", "ask", "deny", "additionalDirectories"):
        merged, owned[key] = merge_owned(perms.get(key, []), owned_before.get(key, []), managed.get(key, []))
        if merged:
            perms[key] = merged
        else:
            perms.pop(key, None)
    if not perms:
        data.pop("permissions")
    env = data.setdefault("env", {})
    for k, v in owned_before.get("env", {}).items():
        if env.get(k) == v:
            env.pop(k)
    owned["env"] = {}
    for k, v in managed.get("env", {}).items():
        if k not in env:  # a value the user already set wins
            env[k] = v
            owned["env"][k] = v
    if not env:
        data.pop("env")
    write_if_changed(USER_SETTINGS, json.dumps(data, indent=2, ensure_ascii=False) + "\n", dry, rep)
    return owned


def installed_plugins() -> dict[str, str]:
    """{"plugin@marketplace": version} from ~/.claude/plugins/installed_plugins.json."""
    try:
        data = json.loads((CLAUDE_HOME / "plugins" / "installed_plugins.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {k: (v[0].get("version") if isinstance(v, list) and v else "") for k, v in data.get("plugins", {}).items()}


def known_marketplaces() -> set[str]:
    try:
        return set(json.loads((CLAUDE_HOME / "plugins" / "known_marketplaces.json").read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        return set()


def claude_cli(args: list[str], rep: Report, dry: bool) -> bool:
    shown = "claude " + " ".join(args)
    if dry:
        rep.info(f"(dry-run) {shown}")
        return True
    exe = shutil.which("claude")
    if not exe:
        rep.error(f"`claude` CLI not found; could not run `{shown}`")
        return False
    proc = subprocess.run([exe, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=300, cwd=Path.home())
    if proc.returncode != 0:
        rep.error(f"`{shown}` failed: {(proc.stderr or proc.stdout).strip()[-300:]}")
        return False
    rep.ok(shown)
    return True


def user_mcp_servers() -> dict[str, str] | None:
    """MCP servers visible outside any project (user scope)."""
    out = run(["claude", "mcp", "list"], cwd=Path.home())
    if out is None:
        return None
    return {m.group(1): m.group(3) for line in out.splitlines()
            if (m := re.match(r"^(.+?): (.+) - (.+)$", line.strip()))}


def mcp_add_args(key: str, s: dict) -> list[str]:
    if s["type"] == "http":
        return ["mcp", "add", "--scope", "user", "--transport", "http", key, s["url"]]
    env = [x for k, v in s.get("env", {}).items() for x in ("-e", f"{k}={v}")]
    return ["mcp", "add", "--scope", "user", *env, key, "--", s["command"], *s.get("args", [])]


def prune_marketplace(records):
    for folder in sorted({(MARKETPLACE_DIR / k).parent for k in records}, key=lambda p: -len(p.parts)):
        while folder != MARKETPLACE_DIR.parent and folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
            folder = folder.parent


def install(cfg: dict, catalog: dict, dry: bool, force: bool, skip_cli: bool, with_mcp: bool = False) -> bool:
    heading("Global install in Claude" + (" (dry-run)" if dry else ""))
    rep = Report()
    plug = build_plugin(cfg, catalog, rep)
    if plug is None:
        print("\nFix the errors above and run again.")
        return False
    manifest = checked_manifest(rep)
    if manifest is None:
        return False
    if not manifest and MARKETPLACE_DIR.is_dir():
        rep.warn(f"{rel(MARKETPLACE_DIR)} exists, but the manifest is gone: there is no way to know what was changed "
                 "by hand or which settings rules were AiDW's; check ~/.claude/settings.json")
    plugin, version, files, mods = plug["plugin"], plug["version"], plug["files"], plug["mods"]
    rep.ok(f"plugin {plugin} {version}: {sum(1 for k in files if '/agents/' in k)} agents, "
           f"{len({k.split('/')[3] for k in files if '/skills/' in k})} skills")
    if mods:
        rep.ok(f"plugin {mods['plugin']} {mods['version']}: Claude Code mods (on in orchestrator mode)")
    # `aidw` goes last: status and doctor read its version from plugins[-1]
    wanted = {**({f"{mods['plugin']}@{MARKETPLACE_NAME}": mods["version"]} if mods else {}),
              f"{plugin}@{MARKETPLACE_NAME}": version}

    heading("Local marketplace (.aidw/marketplace)")
    old_hashes = manifest.get("files", {})
    destinations = {MARKETPLACE_DIR / k: v for k, v in files.items()}
    previous = {str(MARKETPLACE_DIR / k): v for k, v in old_hashes.items()}
    if not preflight_files(destinations, previous, force, rep, (USER_SETTINGS,), roots=(MARKETPLACE_DIR,)):
        return False
    for k, content in files.items():
        path = MARKETPLACE_DIR / k
        if path.is_file() and path.read_bytes() == content:
            continue
        if dry:
            rep.info(f"(dry-run) {'update' if path.exists() else 'create'} {k}")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    for k in old_hashes:
        if k not in files and (MARKETPLACE_DIR / k).is_file():
            if dry:
                rep.info(f"(dry-run) remove {k}")
            else:
                (MARKETPLACE_DIR / k).unlink()
    if not dry:
        prune_marketplace(old_hashes)
    heading(f"User settings ({USER_SETTINGS})")
    owned = merge_user_settings(global_managed_settings(cfg, plug["ctx"], plug["build"]["servers"],
                                                        [c for c in plug["contexts"].values()
                                                         if c and c["name"] != (plug["ctx"] or {}).get("name")]),
                                manifest.get("settings", {}), dry, rep)
    if owned is None:
        return False
    rep.info("rules: " + ", ".join(f"{len(owned[k])} {k}" for k in ("allow", "ask", "deny")) +
             f"; allowed folders: {len(owned['additionalDirectories'])}")

    mcp_added = list(manifest.get("mcp_added", []))

    def save_manifest(cli_done: bool) -> None:
        if dry:
            return
        plugins = [*[k for k in manifest.get("plugins", []) if k not in wanted], *wanted]
        if cli_done:  # plugins from previous contexts were already uninstalled
            plugins = list(wanted)
        write_if_changed(INSTALL_MANIFEST, json.dumps({
            "generated_by": "aidw.py install", "plugin": plugin, "version": version, "plugins": plugins,
            **({"mods_version": mods["version"]} if mods else {}),
            "marketplace": MARKETPLACE_NAME, "context": plug["ctx"]["name"] if plug["ctx"] else None,
            "files": {k: sha(v) for k, v in files.items()}, "settings": owned,
            "mcp_added": sorted(set(mcp_added)), "cli": not skip_cli, "cli_done": cli_done,
            **non_claude_records(),
        }, indent=2, ensure_ascii=False) + "\n", dry, Report(quiet=True))

    save_manifest(cli_done=skip_cli)
    if not skip_cli:
        heading("Claude Code (plugin and MCPs)")
        installed = installed_plugins()
        for old in manifest.get("plugins", []):
            if old not in wanted and old in installed:
                claude_cli(["plugin", "uninstall", old], rep, dry)
        if MARKETPLACE_NAME not in known_marketplaces():
            claude_cli(["plugin", "marketplace", "add", str(MARKETPLACE_DIR)], rep, dry)
        elif any(installed.get(k) != v for k, v in wanted.items()):
            claude_cli(["plugin", "marketplace", "update", MARKETPLACE_NAME], rep, dry)
        for key, ver in wanted.items():
            if key not in installed:
                claude_cli(["plugin", "install", key], rep, dry)
            elif installed[key] != ver:
                claude_cli(["plugin", "update", key], rep, dry)
            else:
                rep.ok(f"plugin {key} already at version {ver}")
        present = user_mcp_servers()
        if present is None:
            rep.warn("could not run `claude mcp list`; user MCPs not checked")
        else:
            missing = [k for k in plug["build"]["servers"] if k not in present]
            # An MCP in user scope starts in EVERY Claude session, not only in AiDW: only with --mcp.
            if missing and not with_mcp:
                rep.info(f"Catalog MCPs outside user scope: {', '.join(missing)}. Outside AiDW the agents "
                         "go without them; `install --mcp` registers them (they start in every Claude session)")
            for k in missing if with_mcp else []:
                if claude_cli(mcp_add_args(k, plug["build"]["servers"][k]), rep, dry) and not dry:
                    mcp_added.append(k)
    if rep.errors:
        save_manifest(cli_done=False)
        print(f"\n{len(rep.errors)} error(s) in Claude Code. Files and settings already recorded in the manifest; "
              "fix them and run `install` again (or `uninstall` to undo).")
        return False
    save_manifest(cli_done=True)
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}. In any folder, open a new chat and "
          f"call /{plugin} <demand or text>.")
    return True


def uninstall(dry: bool, skip_cli: bool) -> bool:
    heading("Global uninstall from Claude" + (" (dry-run)" if dry else ""))
    rep = Report()
    manifest = checked_manifest(rep)
    if manifest is None:
        return False
    previous = {str(MARKETPLACE_DIR / k): v for k, v in manifest.get("files", {}).items()}
    cache = CLAUDE_HOME / "plugins" / "cache" / MARKETPLACE_NAME
    if not preflight_files({}, previous, True, rep, (USER_SETTINGS,), roots=(MARKETPLACE_DIR,),
                           directories=(MARKETPLACE_DIR, cache) if not skip_cli else (MARKETPLACE_DIR,)):
        return False
    if not manifest:
        if MARKETPLACE_DIR.is_dir() or INSTALL_MANIFEST.exists():
            where = rel(MARKETPLACE_DIR) if MARKETPLACE_DIR.is_dir() else rel(INSTALL_MANIFEST)
            rep.warn(f"manifest missing or unreadable ({rel(INSTALL_MANIFEST)}), and install leftovers remain in "
                     f"{where}: "
                     "without it there is no way to know what is AiDW's. Remove by hand the plugin (`claude plugin "
                     f"uninstall`), the {MARKETPLACE_NAME} marketplace and the AiDW rules in ~/.claude/settings.json")
            return False
        rep.info("nothing installed by AiDW (no .aidw/install-manifest.json)")
        return True
    if not skip_cli and manifest.get("cli", True):
        installed = installed_plugins()
        for key in manifest.get("plugins", []):
            if key in installed:
                claude_cli(["plugin", "uninstall", key], rep, dry)
        if manifest.get("marketplace") in known_marketplaces():
            claude_cli(["plugin", "marketplace", "remove", manifest["marketplace"]], rep, dry)
        for k in manifest.get("mcp_added", []):
            claude_cli(["mcp", "remove", "--scope", "user", k], rep, dry)
        if cache.is_dir():
            if dry:
                rep.info(f"(dry-run) remove {cache}")
            else:
                shutil.rmtree(cache)
                rep.ok(f"removed {cache}")
    merge_user_settings({}, manifest.get("settings", {}), dry, rep)
    if not dry:  # `marketplace remove` leaves `extraKnownMarketplaces: {}` behind
        try:
            data = json.loads(USER_SETTINGS.read_text(encoding="utf-8"))
            if data.get("extraKnownMarketplaces") == {}:
                data.pop("extraKnownMarketplaces")
                write_if_changed(USER_SETTINGS, json.dumps(data, indent=2, ensure_ascii=False) + "\n", dry, rep)
        except (OSError, json.JSONDecodeError):
            pass
    for k, h in manifest.get("files", {}).items():
        path = MARKETPLACE_DIR / k
        if not path.is_file():
            continue
        if sha(path.read_bytes()) != h:
            rep.warn(f"{k} was changed outside AiDW; kept")
        elif not dry:
            path.unlink()
    if not dry:
        prune_marketplace(manifest.get("files", {}))
        if not rep.errors:
            kept = non_claude_records()
            if kept:  # Codex or Gemini is still installed: only their records stay
                write_if_changed(INSTALL_MANIFEST, json.dumps(kept, indent=2, ensure_ascii=False) + "\n",
                                 dry, Report(quiet=True))
            else:
                INSTALL_MANIFEST.unlink()
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}"
          f"{f' with {len(rep.errors)} error(s)' if rep.errors else ''}.")
    return not rep.errors


def check_global_install(cfg: dict, catalog: dict, rep: Report) -> None:
    heading("Global install (Claude)")
    manifest = load_manifest()
    if not manifest:
        rep.info("not installed yet: run `python aidw.py install` so `/aidw` shows up in any folder")
        return
    plugins = manifest.get("plugins") or []
    if not plugins or not isinstance(manifest.get("settings"), dict):
        rep.error(f"{rel(INSTALL_MANIFEST)} malformed — run `python aidw.py install` again")
        return
    key = plugins[-1]
    plug = build_plugin(cfg, catalog, Report(quiet=True))
    if plug is None:
        rep.error("the configuration has errors — run `python aidw.py install` to see which")
        return
    if plug["version"] != manifest.get("version"):
        rep.warn(f"the sources changed since the install ({manifest.get('version')} → {plug['version']}) — "
                 "run `python aidw.py install`")
    elif manifest.get("cli", True) and not manifest.get("cli_done", True):
        rep.warn("the last install stopped at Claude Code (plugin or MCP) — run `python aidw.py install`")
    elif manifest.get("cli", True):
        installed = installed_plugins().get(key)
        if installed is None:
            rep.warn(f"plugin {key} does not show up in Claude — run `python aidw.py install`")
        elif installed != manifest["version"]:
            rep.warn(f"Claude has {key} {installed}, and the generated one is {manifest['version']} (the desktop app "
                     "uses the cache) — run `python aidw.py install`")
        else:
            rep.ok(f"plugin {key} {installed}, up to date with the sources")
        mods = plug["mods"]
        if mods:
            mods_key = f"{mods['plugin']}@{MARKETPLACE_NAME}"
            got = installed_plugins().get(mods_key)
            if got == mods["version"]:
                rep.ok(f"plugin {mods_key} {got} (Claude Code mods), up to date")
            else:
                rep.warn(f"plugin {mods_key} {got or 'missing'}, and the generated one is {mods['version']} — "
                         "run `python aidw.py install`")
    try:
        data = json.loads(USER_SETTINGS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    perms = data.get("permissions", {})
    missing = [f"{k}: {x}" for k in ("allow", "ask", "deny", "additionalDirectories")
               for x in manifest.get("settings", {}).get(k, []) if x not in perms.get(k, [])]
    if missing:
        rep.warn(f"{len(missing)} AiDW rule(s) missing from {USER_SETTINGS} (e.g. {missing[0]}) — "
                 "run `python aidw.py install`")
    else:
        rep.ok(f"AiDW global rules present in {USER_SETTINGS}")
