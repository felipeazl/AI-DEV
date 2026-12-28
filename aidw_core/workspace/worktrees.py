"""Worktree commands, project detection and creation hook. Re-export helpers for existing callers."""

from __future__ import annotations

from pathlib import Path
import argparse
import json
import os
import sys

from aidw_core.config.defaults import T3_LAUNCH_TOOL
from aidw_core.config.paths import ROOT
from aidw_core.config.base import slugify
from aidw_core.config.context_data import load_context
from aidw_core.workspace.context_selection import ContextError, select_context
from aidw_core.config.store import load_config
from aidw_core.infra.filesystem import norm_path, path_inside
from aidw_core.infra.report import Report
from aidw_core.workspace.demands import demand_path
from aidw_core.workspace.git import repo_info
from aidw_core.workspace.registry import load_registry
from aidw_core.workspace.t3 import t3_project_action
from aidw_core.workspace.worktree_adoption import pr_squash, worktree_adopt
from aidw_core.workspace.worktree_backup import (
    _check_migration_removal, _verify_backup, changed_files, migration_backup, migration_restore,
)
from aidw_core.workspace.worktree_cleanup import (
    _entry_is_link, demand_age_days, dir_size_bytes, format_bytes, prune_build_artifacts, rmtree_no_links,
    worktree_cleanup,
)
from aidw_core.workspace.worktree_launch import t3_launch_payload, worktree_t3_launch
from aidw_core.workspace.worktree_layout import (
    find_worktree, in_demand_folder, link_outside, make_dep_links, system_for, wt_folder,
)
from aidw_core.workspace.worktree_lifecycle import (
    plan_branch_base, pr_refresh, prune_empty_dirs, review_clean, worktree_create, worktree_remove,
    worktree_state,
)
from aidw_core.workspace.worktree_migration import migration_failed, t3_take_back_branch, worktree_t3_migrate


def project_detect(cfg: dict, path: str) -> dict:
    ctx = load_context(cfg, Report(quiet=True))
    info = repo_info(path)
    result = {"path": Path(path).resolve().as_posix(), "context": ctx["name"] if ctx else None, "git": bool(info)}
    reg = load_registry()
    if not info:  # the demand folder (`<root>/<demand>`) is not a repository: its worktrees are inside it
        inner = [e for e in reg["worktrees"] if e["status"] == "active" and in_demand_folder(e)
                 and path_inside(path, Path(e["path"]).parent)]
        if inner:
            result.update(demand=inner[0]["demand"], demand_folder=Path(inner[0]["path"]).parent.as_posix(),
                          worktrees=[{"folder": wt_folder(e), "path": e["path"], "branch": e["branch"]}
                                     for e in inner if e["demand"] == inner[0]["demand"]])
        return result
    active = [e for e in reg["worktrees"] if norm_path(e["repo"]) == norm_path(info["main"]) and e["status"] == "active"]
    here = [e for e in active if path_inside(path, e["path"])]
    result.update(info, system=system_for(ctx, info["main"]),
                  demand=here[0]["demand"] if here else None,
                  active_demands=[{"demand": e["demand"], "path": e["path"], "branch": e["branch"]} for e in active])
    return result


def worktree_hook_create() -> int:
    """WorktreeCreate hook (EnterWorktree / claude --worktree): prints the path of the demand's worktree."""
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))  # UTF-8, not the console code page
    except (json.JSONDecodeError, UnicodeDecodeError):
        print("AiDW: invalid input in the WorktreeCreate hook", file=sys.stderr)
        return 1
    raw = str(data.get("name") or "")
    cwd = str(data.get("cwd") or os.getcwd())
    reg = load_registry()
    if "/" in raw:  # `<demand>/<repository folder>` (diff skill): that repository's worktree, from any folder
        demand, folder = (x.strip() for x in raw.split("/", 1))
        hits = [e for e in reg["worktrees"] if e["demand"] == slugify(demand) and e["status"] == "active"
                and Path(e["path"]).is_dir() and wt_folder(e).lower() == folder.lower()]
        if len(hits) != 1:
            print(f"AiDW: no active worktree of demand {demand} in folder {folder} "
                  "(`aidw.py worktree list`)", file=sys.stderr)
            return 1
        print(Path(hits[0]["path"]))
        return 0
    name = slugify(raw) or "sessao"
    same = [e for e in reg["worktrees"] if e["demand"] == name and e["status"] == "active" and Path(e["path"]).is_dir()]
    info = repo_info(cwd)
    here = [e for e in same if norm_path(e["repo"]) == norm_path(info["main"])] if info else same[:1]
    at_root = bool(info) and norm_path(info["main"]) == norm_path(ROOT)
    if at_root and not here and same:
        # chat opened at the AiDW root, which is never a demand repository: enter the worktree the demand already has
        # (with several, the first one created; the orchestrator reaches the others by absolute path). In another
        # repository, creating one is right (a demand with more than one repository, `claude --worktree <id>`).
        here = same[:1]
    same = here
    if len(same) == 1:  # created earlier by the orchestrator (`worktree create`): the session only enters it
        print(Path(same[0]["path"]))
        return 0
    cfg = load_config()
    if cfg is None:
        print("AiDW: aidw.config.toml not found", file=sys.stderr)
        return 1
    try:
        cfg = select_context(cfg, argparse.Namespace(demand=name))
    except ContextError as error:
        print(f"AiDW: {error}", file=sys.stderr)
        return 1
    if at_root and demand_path(load_context(cfg, Report(quiet=True)), name).exists():
        print(f"AiDW: demand {name} has no worktree yet; create it with `worktree create --repo <repo> --demand "
              f"{name}` and call EnterWorktree again (the AiDW root is not a demand repository)", file=sys.stderr)
        return 1
    result = worktree_create(cfg, cwd, name)
    if not result["ok"]:
        print(f"AiDW: {result['error']}", file=sys.stderr)
        return 1
    print(Path(result["path"]))
    return 0


def worktree_command(cfg: dict, args: argparse.Namespace) -> int:
    action = args.wt_action
    if action == "hook-create":
        return worktree_hook_create()
    if action == "hook-remove":  # the worktree stays; removal goes through the `worktree remove` checks
        print("AiDW: worktree kept; remove it with `python aidw.py worktree remove <demand>`", file=sys.stderr)
        return 0
    if action == "create":
        result = worktree_create(cfg, args.repo, args.demand, args.slug or "", args.base or "", args.pr or "")
    elif action == "t3-launch":
        result = worktree_t3_launch(cfg, args.demand, args.repo or [], args.mode or "", args.slug or "",
                                    args.base or "", args.base_for, args.pr or "", args.project_id or "")
    elif action == "adopt":
        result = worktree_adopt(cfg, args.demand, args.pr or "", args.path or "")
    elif action == "t3-migrate":
        result = worktree_t3_migrate(cfg, args.demand, args.mode or "go", args.project_id or "")
    elif action == "remove":
        result = worktree_remove(args.target, args.repo, cfg=cfg)
    elif action == "cleanup":
        result = worktree_cleanup(cfg=cfg, closed=args.closed, older_than=args.older_than,
                                  prune_build=args.prune_build, dry_run=args.dry_run)
    elif action == "inspect":
        hits = find_worktree(load_registry(), args.target, args.repo)
        result = ({"ok": True, **hits[0], **worktree_state(hits[0])} if len(hits) == 1 else
                  {"ok": False, "error": "none or more than one worktree with that path/demand (use --repo)"})
    else:  # list
        result = {"ok": True, "worktrees": [{**e, "folder": wt_folder(e), **worktree_state(e)}
                                            for e in load_registry()["worktrees"]]}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    if not result["ok"]:
        print(f"[error] {result['error']}")
        return 1
    if action == "create" and result.get("pr"):
        state = "created" if result["created"] else ("updated" if result.get("updated") else "already up to date")
        print(f"[ok]    PR {result['pr']} worktree {state}: {result['path']} (read-only, detached)")
        print(f"        merge {result['head'][:8]} = target {result['base'][:8]} + PR {result['source'][:8]}; "
              f"junctions: {', '.join(result['links'] + result.get('outside_links', [])) or 'none'}")
        for key, label in (("diff", "PR diff"), ("incremental_diff", "what changed since the review")):
            if result.get(key):
                print(f"        {label}: {result[key]}")
        for w in result.get("warnings", []):
            print(f"[warn]  {w}")
    elif action == "create":
        print(f"[ok]    worktree {'created' if result['created'] else 'already exists'}: {result['path']}")
        print(f"        branch {result['branch']} (base {result['base']}); junctions: "
              f"{', '.join(result['links'] + result.get('outside_links', [])) or 'none'}")
        for w in result.get("warnings", []):
            print(f"[warn]  {w}")
    elif action in ("t3-launch", "t3-migrate"):
        if action == "t3-migrate":
            print(f"[ok]    backup of the old worktrees in {result['backup']} (kept; never deleted automatically); "
                  f"they are detached, branch {result['branch']} is free")
            print("[info]  the launch reuses the existing branch as branch and baseRef: if T3 refuses it, adjust "
                  "workspaceStrategy and keep the branch")
        for w in result.get("warnings", []):
            print(f"[warn]  {w}")
        if result["already_here"]:
            print(f"[ok]    already_here: this thread is demand {result['demand']}'s T3 thread: no launch; run "
                  f"`worktree adopt --demand {result['demand']}` and continue here")
            return 0
        if result.get("existing_thread"):
            print(f"[ok]    existing_thread: demand {result['demand']} continues in {result['existing_thread']}; "
                  "give the user this link and stop here")
            return 0
        if result.get("t3_migrate"):
            print(f"[action] t3_migrate: demand {result['demand']} has AiDW worktrees from before; ask the user "
                  f"(even if this step changes no code) whether to run `worktree t3-migrate --demand "
                  f"{result['demand']}` (backup, then a T3 thread on the same branch)")
            return 0
        if result["project"].get("needs_mcp"):
            print(t3_project_action(result["project"]))
        print(f"[action] T3 Code: call {T3_LAUNCH_TOOL} with this JSON"
              + (" (put the context project's id in projectId)" if result["needs_project_id"] else "")
              + f": {json.dumps(result['launch'], ensure_ascii=False)}")
        print("        Then give the user the returned `link` and stop working on this demand in this chat.")
        for r in result["repos"]:
            if r["repoint"]:
                print(f"[info]  {Path(r['repo']).name} uses base {r['base']}: `worktree adopt` re-points it")
    elif action == "adopt":
        for path in result.get("migrated", []):
            print(f"[ok]    migrated: the changes of {path} are in the T3 worktree; the old worktree was removed")
        for e in result["worktrees"]:
            print(f"[ok]    adopted {e['path']} (branch {e['branch']}, base {e['base']}"
                  + (f", PR {e['pr']} as pending changes" if e.get("pr") else "") + "); junctions: "
                  f"{', '.join(e['links'] + e.get('outside_links', [])) or 'none'}")
        if (result.get("t3_thread") or {}).get("link"):
            print(f"        T3 thread: {result['t3_thread']['link']}")
        for w in result.get("warnings", []):
            print(f"[warn]  {w}")
    elif action == "remove":
        print(f"[ok]    removed {result['path']}; {result['note']}")
    elif action == "cleanup":
        tag = "[dry-run]" if result.get("dry_run") else "[ok]   "
        verb = "would remove" if result.get("dry_run") else "removed"
        print(f"{tag} {len(result['removed_from_registry'])} orphan worktree(s) "
              f"{'would be removed' if result.get('dry_run') else 'removed'} from the registry")
        for item in result.get("removed_closed", []):
            age = f"{item['age_days']}d" if item.get("age_days") is not None else "—"
            print(f"{tag} {verb} {item['demand']}: {item['path']} "
                  f"({item['status']}, {age}, {format_bytes(item['bytes'])}; {item['note']})")
        for item in result.get("skipped_closed", []):
            print(f"[skip]  {item['demand']}: {item['path']} — {item['reason']}")
        for item in result.get("pruned_build", []):
            action_word = "would prune" if result.get("dry_run") else "pruned"
            print(f"{tag} {action_word} build in {item['demand']}: {item['path']} "
                  f"({len(item['dirs'])} dir(s), {format_bytes(item['bytes'])})")
        if args.closed or args.prune_build:
            free_word = "would free" if result.get("dry_run") else "freed"
            n_dirs = sum(len(x["dirs"]) for x in result.get("pruned_build", []))
            print(f"{tag} {free_word} {format_bytes(result.get('freed_bytes', 0))} "
                  f"({len(result.get('removed_closed', []))} worktree(s), {n_dirs} build dir(s))")
    elif action == "inspect":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if not result["worktrees"]:
            print("No demand worktree registered.")
        for e in result["worktrees"]:
            if not e["exists"]:
                state = "orphan (folder gone — run `worktree cleanup`)"
            elif e.get("error"):
                state = e["error"]
            else:
                state = ("with changes" if e["dirty"] else "clean") + f", {e['ahead']} ahead of the base" + \
                        (" (published)" if e["ahead"] and e["published"] else "")
            print(f"  {e['demand']:<14} {e['path']:<50} {e['branch']:<40} {state}")
    return 0
