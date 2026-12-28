"""AiDW status."""

from __future__ import annotations

import subprocess
import shutil
import json
from pathlib import Path

from aidw_core.config.base import execution_providers
from aidw_core.config.context_data import load_context, plugin_name, session_dirs, state_dir
from aidw_core.workspace.demands import demand_list, load_demand
from aidw_core.infra.filesystem import norm_path
from aidw_core.installation.install_claude import installed_plugins
from aidw_core.installation.install_manifest import load_manifest
from aidw_core.installation.t3_state import t3_installed
from aidw_core.installation.profiles import worker_mode
from aidw_core.installation.provider_state import WORKER_PROVIDERS, active_providers
from aidw_core.knowledge.notes import KB_TYPES, kb_dir
from aidw_core.config.paths import CONTEXT_RULES_DIR, NO_CONTEXT, ROOT
from aidw_core.config.defaults import CLOSED_STATUS, DEMAND_RE
from aidw_core.workspace.registry import load_registry
from aidw_core.installation.render import build_plugin
from aidw_core.infra.report import Report, heading
from aidw_core.workspace.worktree_layout import in_demand_folder
from aidw_core.workspace.worktree_lifecycle import worktree_state


def demand_worktrees(demand: str) -> list[dict]:
    """Active worktrees of the demand; `1234` also finds `us-1234`/`bug-1234`."""
    demand = demand.strip().lower()
    return [e for e in load_registry()["worktrees"] if e["status"] == "active" and
            (e["demand"] == demand or (demand.isdigit() and e["demand"].endswith("-" + demand)))]


def open_command(cfg: dict, provider: str, demand: str, path: str, print_only: bool, orchestrate: bool = True,
                 repo: str = "", app: bool = False) -> int:
    """Opens Claude or Codex right in the demand folder (its worktree) — Codex with `multi_agent_v2` — and, with
    `--demand`, calls the orchestrator to resume the demand (the session's first message). A demand with more than
    one repository: the session opens in the demand folder, which holds the worktrees (`/aidw diff` switches the
    diff panel between them); with `--repo`, or with old-format worktrees, in that worktree (default: the first one
    created), and the others come in through `--add-dir`."""
    target = Path(path).resolve() if path else Path.cwd()
    folder = prompt = None
    extra: list[Path] = []
    shared: list[Path] = []
    if demand:
        hits = [item for item in demand_worktrees(demand) if Path(item["path"]).is_dir()]
        if not hits and DEMAND_RE.fullmatch(demand):
            context = load_context(cfg, Report(quiet=True))
            data, _, _ = load_demand(context, demand)
            if data and data.get("status") not in CLOSED_STATUS:
                hits = [{"demand": demand, "repo": entry["path"], "path": entry["path"], "layout": "repository"}
                        for entry in data.get("repos", []) if isinstance(entry, dict) and entry.get("path")
                        and Path(entry["path"]).is_dir()]
                if not hits and not repo:
                    folder_path = str(state_dir(context) / demand)
                    hits = [{"demand": demand, "repo": folder_path, "path": folder_path, "layout": "state"}]
        ids = sorted({e["demand"] for e in hits})
        if not hits or len(ids) > 1:
            print(f"[error] {'no active worktree' if not hits else 'more than one demand (' + ', '.join(ids) + ')'} "
                  f"for {demand!r} (`aidw.py worktree list`)")
            return 1
        main = hits[0]
        if repo:
            chosen = [e for e in hits if norm_path(e["repo"]) == norm_path(repo) or Path(e["repo"]).name.lower() ==
                      Path(repo).name.lower()]
            if len(chosen) != 1:
                print(f"[error] demand {ids[0]} does not have exactly one worktree in {repo!r}; its repositories: "
                      + ", ".join(e["repo"] for e in hits))
                return 1
            main = chosen[0]
        extra = [Path(e["path"]) for e in hits if e is not main]
        demand, target = main["demand"], Path(main["path"])
        parents = {norm_path(Path(e["path"]).parent) for e in hits}
        if (provider == "claude" or app) and not repo and len(hits) > 1 and len(parents) == 1 and \
                all(in_demand_folder(e) for e in hits):
            target, extra = Path(main["path"]).parent, []  # the demand folder: the worktrees are inside it
        ctx = load_context(cfg, Report(quiet=True))
        folder = state_dir(ctx) / demand
        if provider == "claude":  # the whole context (plans, reports, references) opens in the app; covers the folder
            shared = [d for d in session_dirs(ctx) if d.is_dir()]
            folder = None if any(d == folder or d in folder.parents for d in shared) else folder
        manifest = load_manifest()
        installed = bool(manifest.get("codex")) if provider == "codex" else bool(manifest.get("plugins"))
        if orchestrate and installed:
            prompt = f"$aidw go {demand}" if provider == "codex" else f"/{plugin_name()}:aidw go {demand}"
        elif orchestrate:
            print(f"[warn]  AiDW is not installed in {provider} (`aidw.py install --provider {provider}`): "
                  "opening without calling the orchestrator")
    exe = shutil.which(provider) or (provider if print_only else None)
    if not exe:
        print(f"[error] CLI `{provider}` not found")
        return 1
    if app:  # Codex desktop app: opens the folder as a workspace; the conversation starts empty
        cmd = [exe, "app", str(target)]
        print(f"[ok]    in the app, start the conversation with `{prompt or '$aidw go <demand>'}`")
        print(f"Opening the Codex app in {target}: {subprocess.list2cmdline([Path(exe).stem, *cmd[1:]])}")
        return 0 if print_only else subprocess.run(cmd, cwd=target).returncode
    if provider == "codex":  # no AiDW profile: only the subagent and the AiDW folder (demand artifacts) allowed
        cmd = [exe, "-C", str(target), "--enable", "multi_agent_v2", "--add-dir", str(ROOT)]
    else:
        cmd = [exe]
    for d in [*extra, *shared, *([folder] if folder else [])]:
        cmd += ["--add-dir", str(d)]
    if extra:
        print(f"[ok]    the demand has {len(extra) + 1} worktrees: the session opens in {target} and the others come "
              "in through --add-dir (switch with --repo)")
    elif demand and not (target / ".git").exists():
        print(f"[ok]    demand folder {target}: the worktrees are inside; /aidw diff switches the diff panel "
              "between them")
    if prompt:
        cmd.append(prompt)
    print(f"Opening {provider} in {target}: {subprocess.list2cmdline([Path(exe).stem, *cmd[1:]])}")
    if print_only:
        return 0
    return subprocess.run(cmd, cwd=target).returncode


def status_data(cfg: dict, catalog: dict) -> dict:
    """Quick snapshot (without calling the CLIs): context, install, active demands with each one's worktree and
    what needs attention. The full diagnosis is `doctor`."""
    ctx = load_context(cfg, Report(quiet=True))
    manifest = load_manifest()
    claude = {"installed": bool(manifest.get("plugins"))}
    if claude["installed"]:
        plug = build_plugin(cfg, catalog, Report(quiet=True)) if cfg["provider"]["name"] == "claude" else None
        claude.update(version=manifest.get("version"), sources=plug["version"] if plug else None,
                      cli=installed_plugins().get(manifest["plugins"][-1], "") if manifest.get("cli", True) else None,
                      cli_done=manifest.get("cli_done", True), context=manifest.get("context"))
    codex = {"installed": bool(manifest.get("codex"))}
    if codex["installed"]:
        files = manifest["codex"].get("files", {})
        codex.update(files=len(files), missing=sum(not Path(k).is_file() for k in files))
    reg = load_registry()["worktrees"]
    demands = demand_list(cfg, active_only=True)
    known = {d["id"] for d in demand_list(cfg)}
    for d in demands:
        d["worktrees"] = [{**e, **worktree_state(e)} for e in reg if e["status"] == "active" and e["demand"] == d["id"]]
    attention = []
    active_ids = {d["id"] for d in demands}
    for e in reg:
        if e["status"] != "active" or e["demand"] in active_ids:
            continue
        state = worktree_state(e)
        if not state["exists"]:
            attention.append(f"orphan worktree of {e['demand']} (the folder is gone): `aidw.py worktree cleanup`")
        elif e["demand"] in known:
            pending = state.get("error") or ("has uncommitted changes" if state["dirty"] else
                                             "has unpublished commits" if state["ahead"] and not state["published"]
                                             else "")
            attention.append(f"worktree of finished demand {e['demand']} ({e['path']}) " +
                             (f"{pending}: check before removing" if pending else
                              f"can go: `aidw.py worktree remove {e['demand']}`"))
        elif e.get("context") == (ctx["name"] if ctx else None):
            attention.append(f"worktree of {e['demand']} ({e['path']}) without demand.json: "
                             f"`aidw.py demand set {e['demand']} --status active` or `worktree remove`")
    notes_dir = kb_dir(ctx) / KB_TYPES["demanda"] if kb_dir(ctx) else None
    for d in demand_list(cfg) if notes_dir else []:
        if (d["status"] == "done" and any(Path(d["folder"]).glob("learnings-*.md"))
                and not (notes_dir / f"{d['id']}.md").is_file()):
            attention.append(f"finished demand {d['id']} has learnings that did not go to the knowledge "
                             "base: run `/aidw:done` in one of its sessions")
    if claude["installed"] and not (CONTEXT_RULES_DIR / (ctx["name"] if ctx else NO_CONTEXT) / "runtime.json").is_file():
        attention.append(f"no rules generated for {ctx['name'] if ctx else NO_CONTEXT}: `aidw.py install`")
    return {"context": {"name": ctx["name"], "description": ctx["description"]} if ctx else None,
            "execution": {"profile": cfg["execution"]["profile"], "providers": execution_providers(cfg)},
            "state_dir": state_dir(ctx).as_posix(), "claude": claude, "codex": codex, "demands": demands,
            "antigravity": {"installed": bool(manifest.get("gemini"))},
            "t3": {"installed": t3_installed()},
            "providers": list(active_providers(ctx)),
            "workers": {host: worker_mode(host) for host in ("claude-code", "codex", "antigravity")},
            "attention": attention}


def status_command(cfg: dict, catalog: dict, as_json: bool) -> int:
    data = status_data(cfg, catalog)
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    ctx = data["context"]
    print(f"AiDW — context {ctx['name']}: {ctx['description']}" if ctx else "AiDW — no active context")
    ex = data["execution"]
    print(f"Execution profile: {ex['profile']} · providers: {', '.join(ex['providers'])}")
    rep = Report()
    heading("Install")
    c = data["claude"]
    if not c["installed"]:
        rep.info("Claude: not installed for every folder (`aidw.py install`)")
    elif c.get("cli") is not None and not c["cli_done"]:
        rep.warn("Claude: the last install stopped at Claude Code (plugin or MCP): `aidw.py install`")
    elif c.get("sources") and c["sources"] != c["version"]:
        rep.warn(f"Claude: the sources changed since the install ({c['version']} → {c['sources']}): "
                 "`aidw.py install`")
    elif c.get("cli") is not None and c["cli"] != c["version"]:
        rep.warn(f"Claude: Claude has plugin {c['cli'] or '(missing)'} and the generated one is {c['version']}: "
                 "`aidw.py install`")
    else:
        rep.ok(f"Claude: plugin {plugin_name()} {c['version']}, up to date")
    x = data["codex"]
    if not x["installed"]:
        rep.info("Codex: not installed (`aidw.py install --provider codex`)")
    elif x["missing"]:
        rep.warn(f"Codex: {x['missing']} of {x['files']} AiDW files disappeared: `aidw.py install --provider codex`")
    else:
        rep.ok(f"Codex: {x['files']} files (agents and skills)")
    for profile, label in (("antigravity", "Antigravity"), ("t3", "T3 Code")):
        if data[profile]["installed"]:
            rep.ok(f"{label}: installed")
        else:
            rep.info(f"{label}: not installed (`aidw.py install --profile {profile}`)")
    if data["providers"]:
        labels = ", ".join(WORKER_PROVIDERS[name]["label"] for name in data["providers"])
        rep.info(f"claude-code: providers {labels}")
    for host, mode in data["workers"].items():
        if host != "claude-code" and mode == "deepseek":
            rep.info(f"{host}: DeepSeek workers via OpenCode CLI (Flash High, Flash Max after consecutive failures)")
    heading(f"Active demands ({len(data['demands'])})")
    if not data["demands"]:
        print(f"  none in {data['state_dir']}")
    for d in data["demands"]:
        print(f"  {d['id']:<16} {d['status'] or '—':<7} {d['step'] or '—':<15} {(d['updated'] or '')[:16]:<17} {d['title']}")
        if d.get("note"):
            print(f"  {'':<16} note: {d['note']}")
        for w in d["worktrees"]:
            if not w["exists"]:
                state = "the folder is gone"
            elif w.get("error"):
                state = w["error"]
            else:
                state = ("with changes" if w["dirty"] else "clean") + f", {w['ahead']} commit(s) ahead of the base" + \
                        (" (published)" if w["ahead"] and w["published"] else "")
            print(f"  {'':<16} {w['path']} ({w['branch']}): {state}")
        if not d["worktrees"]:
            print(f"  {'':<16} no worktree (read-only or not created yet)")
    if data["attention"]:
        heading("Attention")
        for a in data["attention"]:
            rep.warn(a)
    if data["demands"]:
        print("\nResume: `aidw.py open --demand <id>` (Claude) or `--provider codex`.")
    return 0
