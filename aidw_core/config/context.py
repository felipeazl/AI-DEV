"""AiDW context."""

from __future__ import annotations

import tomllib
import subprocess
import shutil
import re
import os
import json
import io
import contextlib
import argparse
from pathlib import Path
from datetime import date

from aidw_core.config.base import DEFAULT_LANGUAGE, LANGUAGE_TAG_RE, load_toml, ui_language
from aidw_core.config.context_data import (
    expand_vars, list_contexts, load_context, path_vars, plugin_name, state_dir,
)
from aidw_core.config.serialization import toml_value
from aidw_core.config.store import load_config, set_active_context
from aidw_core.workspace.demands import demand_list
from aidw_core.infra.filesystem import is_link, path_inside
from aidw_core.workspace.git import git_out, git_proc
from aidw_core.installation.install_claude import install
from aidw_core.installation.install_codex import install_codex
from aidw_core.installation.install_gemini import install_gemini
from aidw_core.installation.install_t3 import install_t3
from aidw_core.installation.t3_state import t3_present
from aidw_core.installation.install_manifest import load_manifest
from aidw_core.knowledge.commands import kb_check, obsidian_config
from aidw_core.knowledge.notes import KB_TYPES
from aidw_core.config.paths import (
    CONTEXTS_DIR,
    KB_README_TEMPLATE,
    NO_CONTEXT_NAMES,
    ROOT,
)
from aidw_core.config.defaults import (
    GENERATED_MARK,
    RESERVED_NAMES,
    SLUG_RE,
)
from aidw_core.infra.process import run
from aidw_core.infra.prompts import split_answer
from aidw_core.installation.render import apply, build
from aidw_core.infra.report import Report, rel


def create_context(name: str, description: str, required_mcp: list[str], required_env: list[str],
                   language: str = DEFAULT_LANGUAGE) -> Path:
    """Creates contexts/<name>/ with the minimal structure and its own Git repository. `language` (the AiDW
    [ui] language by default) goes into context.toml: the language of the context's content and of the demand
    artifacts."""
    d = CONTEXTS_DIR / name
    for sub in ("policies", "shared", "agents", "reference", "skills", "tools", "demandas"):
        (d / sub).mkdir(parents=True, exist_ok=True)
        if sub != "agents":
            (d / sub / ".gitkeep").touch()
    mcp_blocks = []
    for server in required_mcp:
        mcp_blocks += ["", f"[mcp.{json.dumps(server)}]",
                       "# Commands shown by `doctor` when the MCP is not registered.",
                       'add = ""        # Claude: claude mcp add --scope user <name> -- <command>',
                       'add_codex = ""  # Codex:  codex mcp add <name> -- <command>']
    (d / "context.toml").write_text("\n".join([
        f"# Work context: {description}.",
        f"# {GENERATED_MARK} setup on {date.today().isoformat()}; edit freely and run "
        "`python aidw.py install`.",
        "# File paths are relative to this folder. In strings, {{root}} is the AiDW root",
        "# and {{context}} is this folder.",
        "",
        f"name = {toml_value(name)}",
        f"description = {toml_value(description)}",
        "# Language of this context's content and of the demand artifacts (plans, reports, reviews; BCP-47 tag).",
        "# Without it, the AiDW [ui] language applies. File names are always English.",
        f"language = {toml_value(language)}",
        "",
        "# Where the demands' specs, plans and reviews live. Relative to the AiDW root.",
        f"state_dir = {toml_value(f'contexts/{name}/demandas')}",
        "",
        "# Folders allowed only with this context (the ones in [workspace] of aidw.config.toml already apply).",
        "additional_dirs = []",
        "",
        "# Checked by `doctor`: variables (presence only) and registered MCP servers.",
        f"required_env = {toml_value(required_env)}",
        f"required_mcp = {toml_value(required_mcp)}",
        "",
        "# Knowledge base: notes linked by [[links]] (Obsidian vault); conventions in conhecimento/README.md.",
        "[knowledge]",
        'dir = "conhecimento"',
        "",
        "[env]",
        "",
        "# One worktree per demand: branch `<prefix><number>-<slug>` and junctions for dependencies outside git.",
        "[worktree]",
        'branch_prefix = "feature/"',
        'link = ["packages", "node_modules"]',
        "",
        "[permissions]",
        "# Claude Code syntax. allow = no prompt · ask = always asks for OK · deny = blocked.",
        "# git_ask = git subcommands that always ask for OK.",
        "allow = []",
        "git_ask = []",
        "ask = []",
        "deny = []",
        "",
        "# What goes into each agent's instructions, besides policies/*.md (always included).",
        "[agents.orchestrator]",
        'include = ["agents/orchestrator.md"]',
        "",
        "# [agents.coder]",
        '# include = ["shared/team-guide.md", "agents/coder.md"]',
        '# skills = ["my-skill"]',
        *mcp_blocks,
    ]) + "\n", encoding="utf-8", newline="\n")
    (d / "agents" / "orchestrator.md").write_text(
        f"# Orchestrator — {description}\n\n"
        "<!-- The orchestrator's rules in this context: systems, repositories, workflow,\n"
        "     approval points. Name agents with {{agent:<role>}}, e.g. {{agent:coder}}. -->\n",
        encoding="utf-8", newline="\n")
    (d / "README.md").write_text(
        f"# Context {name}\n\n{description}.\n\n"
        f"Work rules AiDW uses when it is the active context (`python aidw.py context use {name}`). "
        "A **separate and private** Git repository; AiDW ignores this folder.\n\n"
        "After editing, run `python aidw.py install`.\n",
        encoding="utf-8", newline="\n")
    kb = d / "conhecimento"
    for tipo_dir in KB_TYPES.values():
        (kb / tipo_dir).mkdir(parents=True, exist_ok=True)
        (kb / tipo_dir / ".gitkeep").touch()
    (kb / "README.md").write_text(KB_README_TEMPLATE.read_text(encoding="utf-8").replace("{description}", description),
                                  encoding="utf-8", newline="\n")
    (d / ".obsidian").mkdir(exist_ok=True)  # the vault is the context folder: notes, policies, guides in one graph
    for fname, data in obsidian_config("conhecimento", ["demandas/"]).items():
        (d / ".obsidian" / fname).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                                             encoding="utf-8", newline="\n")
    (d / ".gitignore").write_text(".env\n.env.*\n/demandas/\n/.obsidian/*\n!/.obsidian/graph.json\n!/.obsidian/app.json\n",
                                  encoding="utf-8", newline="\n")
    (d / ".gitattributes").write_text("* text=auto eol=lf\n*.ps1 text eol=crlf\n", encoding="utf-8", newline="\n")
    if shutil.which("git"):
        run(["git", "init", "-b", "main"], cwd=d)
    return d


def remote_host(url: str | None) -> str | None:
    """Only the remote's host: the URL may have an embedded user/token and is never shown."""
    if not url:
        return None
    if "://" not in url and "@" not in url and re.match(r"^([A-Za-z]:[\/]|/|\.)", url.strip()):
        return "local"
    m = re.match(r"^(?:[a-z+]+://)?(?:[^@/]+@)?([^/:]+)", url.strip())
    return m.group(1) if m else "?"


def context_status(cfg: dict, name: str) -> dict:
    d = CONTEXTS_DIR / name
    info = {"name": name, "active": cfg["context"]["active"] == name, "path": d.as_posix()}
    try:
        raw = load_toml(d / "context.toml")
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return {**info, "ok": False, "error": f"invalid context.toml: {exc}"}
    info.update(description=raw.get("description", name), systems=sorted(raw.get("systems", {})),
                state_dir=expand_vars(raw.get("state_dir", "state"), path_vars(d)))
    info["git"] = (d / ".git").exists()
    info["remote"] = remote_host(git_out(d, "remote", "get-url", "origin")) if info["git"] else None
    ignored = run(["git", "check-ignore", "-q", rel(d)]) is not None
    info["ignored_by_aidw"] = ignored or run(["git", "rev-parse", "--is-inside-work-tree"]) is None
    manifest = load_manifest()
    info["plugin_installed"] = bool(manifest) and manifest.get("context") == name
    info["ok"] = True
    return info


def context_list(cfg: dict) -> list[dict]:
    return [context_status(cfg, n) for n in list_contexts()]


def context_check(cfg: dict, catalog: dict, name: str, fetch: bool = False) -> dict:
    """Validates a context as if it were active: full build, its own repository, an exclusive state folder and its
    upstreams (`fetch` refreshes their remote refs first: `context check`; `context use` does not fetch)."""
    if name not in list_contexts():
        return {"ok": False, "errors": [f"context {name!r} does not exist in {rel(CONTEXTS_DIR)}/"], "warnings": []}
    test_cfg = json.loads(json.dumps(cfg))
    test_cfg["context"]["active"] = name
    rep = Report(quiet=True)
    build(test_cfg, catalog, rep)
    errors, warnings = list(rep.errors), list(rep.warnings)
    ctx = load_context(test_cfg, Report(quiet=True))
    kb = kb_check(ctx)
    errors += [f"knowledge base: {e}" for e in kb["errors"]]
    warnings += [f"knowledge base: {w}" for w in kb["warnings"]]
    priv = privacy_check(ctx)
    errors += priv["errors"]
    errors += context_code_check(ctx)
    warnings += upstream_check(ctx, fetch=fetch)
    st = context_status(cfg, name)
    if not st.get("git"):
        warnings.append(f"{rel(CONTEXTS_DIR / name)} is not its own Git repository (run `git init` in it)")
    if not st.get("ignored_by_aidw"):
        errors.append(f"{rel(CONTEXTS_DIR / name)} is NOT in the AiDW .gitignore (the private content would leak)")
    mine = st.get("state_dir")
    for other in list_contexts():
        if other != name and context_status(cfg, other).get("state_dir") == mine:
            errors.append(f"state_dir {mine!r} is the same as context {other!r}'s: each context needs its own folder")
    return {"ok": not errors, "errors": errors, "warnings": warnings, **{k: st.get(k) for k in ("description", "systems")}}


def context_code_check(ctx: dict | None) -> list[str]:
    """The context repository never receives code: under its demand folder (`state_dir`, when inside the context)
    there is no `.git` (file or folder), no nested repository or gitlink (mode 160000) and no junction/symlink."""
    if not ctx:
        return []
    demands, cdir = state_dir(ctx), ctx["dir"]
    if not path_inside(demands, cdir) or not demands.is_dir():
        return []
    errors: list[str] = []

    def walk(d: Path) -> None:
        try:
            children = sorted(d.iterdir())
        except OSError:
            return
        for c in children:
            if is_link(c):
                errors.append(f"{c.as_posix()} is a junction/symlink inside the context's demand folder: remove only "
                              "the link (rmdir on Windows, rm on the link elsewhere; never delete recursively through "
                              "it) — code lives in the worktrees, never in the context")
            elif c.name == ".git":
                errors.append(f"{c.as_posix()} is a Git repository inside the context's demand folder: move that code "
                              "out (to a worktree) and remove the nested .git — the context never receives code")
            elif c.is_dir():
                walk(c)

    walk(demands)
    if (cdir / ".git").exists():
        rel_demands = Path(os.path.relpath(demands, cdir)).as_posix()
        for line in (git_out(cdir, "ls-files", "-s", "--", rel_demands) or "").splitlines():
            if line.startswith("160000"):
                errors.append(f"{line.split(chr(9), 1)[-1]} is a gitlink (nested repository) in the context's index: "
                              f"run `git -C \"{cdir.as_posix()}\" rm --cached <path>` and move the code out")
    return errors


def privacy_check(ctx: dict | None, root: Path | None = None) -> dict:
    """Scans git-tracked AiDW files outside contexts/ for sensitive context terms declared in [privacy] terms."""
    base = root or ROOT
    priv = (ctx or {}).get("privacy") if isinstance((ctx or {}).get("privacy"), dict) else {}
    terms = [str(t).strip() for t in (priv.get("terms") or []) if isinstance(t, str) and str(t).strip()]
    ignore = {
        str(p).replace("\\", "/").lstrip("./")
        for p in (priv.get("ignore") or [])
        if isinstance(p, str) and str(p).strip()
    }
    if not terms:
        return {"ok": True, "terms": [], "scanned": 0, "hits": [], "errors": []}
    ls = subprocess.run(["git", "-C", str(base), "ls-files", "-z"], capture_output=True)
    if ls.returncode != 0:
        return {"ok": True, "terms": terms, "scanned": 0, "hits": [], "errors": [], "skipped": "not a git repository"}
    compiled: list[tuple[str, re.Pattern[str]]] = []
    for t in terms:
        if len(t) <= 4 and t.isalnum():
            rx = re.compile(r"(?<![A-Za-z0-9])" + re.escape(t) + r"(?![A-Za-z0-9])", re.IGNORECASE)
        else:
            rx = re.compile(re.escape(t), re.IGNORECASE)
        compiled.append((t, rx))
    hits: list[dict] = []
    errors: list[str] = []
    scanned = 0
    for raw_path in ls.stdout.split(b"\x00"):
        path_str = raw_path.decode("utf-8", errors="replace").replace("\\", "/").strip()
        if not path_str or path_str.startswith("contexts/") or path_str in ignore:
            continue
        file_path = base / path_str
        if not file_path.is_file():
            continue
        try:
            raw = file_path.read_bytes()
        except OSError:
            continue
        if b"\x00" in raw[:8192]:
            continue
        scanned += 1
        text = raw.decode("utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            seen_terms: set[str] = set()
            for term, rx in compiled:
                if term in seen_terms:
                    continue
                if rx.search(line):
                    seen_terms.add(term)
                    hits.append({"path": path_str, "line": lineno, "term": term})
                    errors.append(f"privacy: {path_str}:{lineno} contains sensitive context term {term!r}")
    return {"ok": not errors, "terms": terms, "scanned": scanned, "hits": hits, "errors": errors}


def upstream_ref(repo: str, up: dict) -> str:
    """The ref an upstream is compared against: `origin/<branch>` when the context names the branch, else the
    tracking branch of the checkout (`@{u}`), else HEAD (a repository without a remote)."""
    if up.get("branch"):
        return f"origin/{up['branch']}"
    tracking = git_out(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    return tracking or "HEAD"


def upstream_check(ctx: dict | None, fetch: bool = False) -> list[str]:
    """[upstream.<name>]: an outside repository the context summarizes (e.g. the team's code guide). Warns when the
    remote has commits after `synced` (the copies in the context fell behind) and when the local checkout is behind
    the remote (agents that read its files read old rules). `fetch` refreshes the remote ref first."""
    warnings = []
    for name, up in (ctx or {}).get("upstream", {}).items():
        repo, synced, covers = up.get("repo", ""), up.get("synced", ""), ", ".join(up.get("covers", [])) or "context"
        if not Path(repo).is_dir():
            warnings.append(f"upstream {name}: {repo} does not exist on this machine (cannot check {covers})")
            continue
        if fetch:
            try:
                fetched = subprocess.run(["git", "-C", repo, "fetch", "--quiet"], capture_output=True, text=True,
                                         encoding="utf-8", errors="replace", timeout=60)
                if fetched.returncode:
                    warnings.append(f"upstream {name}: `git fetch` failed in {repo} (network/VPN?) — compared with "
                                    f"the last fetched state")
            except subprocess.TimeoutExpired:
                warnings.append(f"upstream {name}: `git fetch` timed out in {repo} — compared with the last fetched "
                                f"state")
        ref = upstream_ref(repo, up)
        if not synced:
            warnings.append(f"upstream {name}: `synced` is missing (the commit of {repo} that {covers} reflects)")
        else:
            log = git_proc(repo, "log", "--format=%h %ad %s", "--date=short", f"{synced}..{ref}")
            if log.returncode:
                warnings.append(f"upstream {name}: the `synced` commit {synced[:10]} does not exist in {repo} "
                                f"(fetch?)")
            elif log.stdout.strip():
                new = log.stdout.strip().splitlines()
                warnings.append(f"upstream {name}: {ref} has {len(new)} commit(s) after {synced[:10]} "
                                f"(e.g. {'; '.join(new[:3])}) — recheck {covers} and update `synced`")
        if ref != "HEAD":
            behind = git_out(repo, "rev-list", "--count", f"HEAD..{ref}")
            if behind and behind != "0":
                warnings.append(f"upstream {name}: the local checkout of {repo} is {behind} commit(s) behind {ref} — "
                                f"whoever reads its files reads old rules; pull it (`git -C {repo} pull --ff-only`)")
    return warnings


def upstream_command(cfg: dict, args: argparse.Namespace) -> int:
    """`context check --upstream`: fetches and checks the active context's upstreams (cheap; run at the start of a
    demand)."""
    ctx = load_context(cfg, Report(quiet=True))
    warnings = upstream_check(ctx, fetch=not args.no_fetch)
    names = list((ctx or {}).get("upstream", {}))
    if args.json:
        print(json.dumps({"ok": not warnings, "upstreams": names, "warnings": warnings}, ensure_ascii=False, indent=2))
        return 0
    if not names:
        print("The active context declares no [upstream.*].")
    for w in warnings:
        print(f"[warn]  {w}")
    if names and not warnings:
        print(f"[ok]    up to date: {', '.join(names)}")
    return 0


def context_command(cfg: dict, catalog: dict, args: argparse.Namespace) -> int:
    action = args.ctx_action
    if action == "check" and args.upstream:
        if args.name and args.name != cfg["context"]["active"]:
            print(f"[error] --upstream checks the active context ({cfg['context']['active'] or 'none'}), "
                  f"not {args.name!r}")
            return 1
        return upstream_command(cfg, args)
    if action == "list":
        items = context_list(cfg)
        if args.json:
            print(json.dumps({"ok": True, "active": cfg["context"]["active"] or None, "contexts": items},
                             ensure_ascii=False, indent=2))
            return 0
        if not items:
            print("No context in contexts/. Create one with `/aidw context create` (or `aidw.py context create`).")
        for c in items:
            mark = "*" if c["active"] else " "
            if not c["ok"]:
                print(f" {mark} {c['name']:<16} [error] {c['error']}")
                continue
            repo = ("own git" + (f", remote {c['remote']}" if c["remote"] else ", no remote")) if c["git"] else \
                "NO git repository"
            print(f" {mark} {c['name']:<16} {c['description']}")
            print(f"   {'':<16} {repo}; systems: {', '.join(c['systems']) or 'none'}; "
                  f"plugin {'installed' if c['plugin_installed'] else 'not installed'}")
        print(f"\nActive: {cfg['context']['active'] or 'none'}")
        return 0
    if action == "check":
        args.name = args.name or cfg["context"]["active"]
        result = context_check(cfg, catalog, args.name, fetch=not args.no_fetch)
    elif action == "create":
        name = args.name.strip().lower()
        if not SLUG_RE.match(name) or name in RESERVED_NAMES or name in NO_CONTEXT_NAMES:
            result = {"ok": False, "errors": [f"invalid name {name!r} (lowercase, digits and hyphen)"], "warnings": []}
        elif (CONTEXTS_DIR / name).exists():
            result = {"ok": False, "errors": [f"{rel(CONTEXTS_DIR / name)} already exists"], "warnings": []}
        elif args.language and not LANGUAGE_TAG_RE.match(args.language.strip()):
            result = {"ok": False, "errors": [f"invalid language tag {args.language!r} (BCP-47, e.g. en, pt-BR)"],
                      "warnings": []}
        else:
            d = create_context(name, args.description or name, split_answer(args.mcp or ""), split_answer(args.env or ""),
                               language=(args.language or "").strip() or ui_language(cfg))
            result = {"ok": True, "errors": [], "warnings": [], "path": d.as_posix(),
                      "note": "own git repository created (no remote). Fill in context.toml and run "
                              f"`aidw.py context check {name}`."}
    else:  # use
        check = context_check(cfg, catalog, args.name) if args.name else {"ok": True, "errors": [], "warnings": []}
        previous = cfg["context"]["active"]
        open_demands = [d["id"] for d in demand_list(cfg, active_only=True)] if previous != args.name else []
        if open_demands:
            check["warnings"].append(f"active demands in context {previous!r} are paused: {', '.join(open_demands)}")
        if not check["ok"]:
            result = check
        else:
            set_active_context(args.name)
            new_cfg = load_config()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                applied = apply(new_cfg, catalog, dry=False)
                installed = None
                manifest = load_manifest()
                has_t3 = t3_present()
                if applied and (manifest or has_t3) and not args.skip_install:
                    installed = True
                    if manifest.get("plugins"):
                        installed = install(new_cfg, catalog, dry=False, force=False, skip_cli=args.skip_cli)
                    if manifest.get("codex"):
                        installed = install_codex(new_cfg, catalog, dry=False, force=False) and installed
                    if manifest.get("gemini"):
                        installed = install_gemini(new_cfg, catalog, dry=False, force=False) and installed
                    if has_t3:
                        installed = install_t3(new_cfg, catalog, dry=False, force=False) and installed
            if not applied:  # the active context never stays pointing to an environment that was not generated
                set_active_context(previous)
            result = {"ok": applied and installed is not False,
                      "errors": [] if applied else [f"apply failed; active context kept as {previous!r}"],
                      "warnings": check["warnings"], "active": args.name or None,
                      "plugin": plugin_name(load_context(new_cfg, Report(quiet=True))) if installed and manifest.get("plugins") else None,
                      "log_tail": out.getvalue().strip().splitlines()[-3:]}
            if installed is False:
                result["errors"].append("install failed — run `python aidw.py install` to see the error")
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for e in result.get("errors", []):
            print(f"[error] {e}")
        for w in result.get("warnings", []):
            print(f"[warn]  {w}")
        if result["ok"]:
            print(f"[ok]    {action} {args.name or ''}".rstrip() +
                  (f" — {result['note']}" if result.get("note") else "") +
                  (f" — plugin {result['plugin']}; open a new chat" if result.get("plugin") else "") +
                  (" — open a new chat" if action == "use" and not result.get("plugin") else ""))
    return 0 if result["ok"] else 1
