"""Demand and session management helpers."""

from __future__ import annotations

import os
import json
from datetime import datetime
import argparse
from pathlib import Path

from aidw_core.config.context_data import context_external_steps, list_contexts, load_context, plugin_name, state_dir
from aidw_core.infra.filesystem import file_lock, norm_path, write_json_atomic
from aidw_core.config.paths import (
    CONTEXT_RULES_DIR,
    GUARD_SCRIPT,
    MODE_SOURCES,
    NO_CONTEXT,
    ROOT,
    ROOT_CLAUDE_MD_EXCLUDE,
)
from aidw_core.config.defaults import (
    CLOSED_STATUS,
    DEMAND_GROUPS,
    DEMAND_RE,
    DEMAND_STATUS,
    EXTERNAL_STEPS,
    SESSION_ENV,
    STEPS,
    mode_name,
    step_name,
)
from aidw_core.infra.report import Report
from aidw_core.routing.host import detect_host
from aidw_core.workspace.context_selection import requested_demand, with_context
from aidw_core.workspace.t3 import t3_here
from aidw_core.workspace.host_adaptation import demand_workspace_plan


STALE_DAYS = 14  # Unfinished demands idle longer than this go to the idle group.
MAX_LIST_ITEMS = 20  # dead_ends and open_questions keep only the most recent entries.
MAX_ITEM_CHARS = 300
INTERRUPTION_FIELDS = ("at", "session", "provider", "error", "step")


def demand_set(cfg: dict, demand: str, step: str = "", status: str = "", title: str = "", note: str = "",
               summary: str = "", prs: list[str] | None = None,
               tasks: list[str] | None = None, loop: str | None = None, extra_steps: list[str] | None = None,
               dead_ends: list[str] | None = None, open_questions: list[str] | None = None,
               answered: list[str] | None = None) -> dict:
    ctx = load_context(cfg, Report(quiet=True))
    demand = demand.strip().lower()
    if not DEMAND_RE.match(demand):
        return {"ok": False, "error": f"invalid demand id {demand!r} (use lowercase letters, digits and -)"}
    outside = [s["step"] for s in context_external_steps(ctx)]
    if step and step != "HUMAN_APPROVAL" and step_name(step) not in (*STEPS, *outside):
        return {"ok": False, "error": f"unknown step {step!r} (use {', '.join([*STEPS, *outside])})"}
    for item in extra_steps or []:
        if item.lstrip("-") not in outside:
            return {"ok": False, "error": f"--extra-step {item!r}: not an outside step of the context "
                                          f"({', '.join(outside) or 'the context declares none'})"}
    if status and status not in DEMAND_STATUS:
        return {"ok": False, "error": f"invalid status {status!r} (use {', '.join(DEMAND_STATUS)})"}
    if summary and len(summary.splitlines()) > 4:
        return {"ok": False, "error": "the summary has at most 4 lines"}
    added: dict[str, list[str]] = {}
    for option, key, items in (("--dead-end", "dead_ends", dead_ends),
                               ("--open-question", "open_questions", open_questions)):
        texts = []
        for item in items or []:
            text = item.strip()
            if not text:
                return {"ok": False, "error": f"{option}: empty text"}
            if len(text) > MAX_ITEM_CHARS:
                return {"ok": False, "error": f"{option}: text has {len(text)} characters "
                                              f"(the limit is {MAX_ITEM_CHARS})"}
            texts.append(text)
        added[key] = texts
    closed = []
    for item in answered or []:
        text = item.strip()
        if not text:
            return {"ok": False, "error": "--answered: empty text"}
        closed.append(text)
    pr_map: dict[str, str] = {}
    for item in prs or []:
        repo, sep, number = item.partition("=")
        if not sep or not repo.strip() or not number.strip().isdigit():
            return {"ok": False, "error": f"invalid --pr {item!r} (use <repository>=<number>)"}
        pr_map[repo.strip().lower()] = number.strip()
    task_map: dict[str, str] = {}
    for item in tasks or []:
        ticket, sep, number = item.partition("=")
        if not sep or not ticket.strip() or not number.strip().lstrip("#").isdigit():
            return {"ok": False, "error": f"invalid --task {item!r} (use <ticket>=<work item id>)"}
        task_map[ticket.strip()] = number.strip().lstrip("#")
    with file_lock(demand_path(ctx, demand)):
        data, warning, kind = load_demand(ctx, demand)
        if kind == "context":
            return {"ok": False, "error": warning}
        data = data or {"id": demand, "context": ctx["name"] if ctx else None, "status": "active", "repos": []}
        return _change_demand(ctx, demand, data, warning, step_name(step, data.get("history")) or "", status, title,
                              note, summary, pr_map, task_map, loop, extra_steps, added, closed)


def _change_demand(ctx: dict | None, demand: str, data: dict, warning: str, step: str, status: str, title: str,
                   note: str, summary: str, pr_map: dict, task_map: dict, loop: str | None,
                   extra_steps: list[str] | None, added: dict, closed: list[str]) -> dict:
    now = datetime.now().isoformat(timespec="seconds")
    if step and step != data.get("step"):
        data.setdefault("history", []).append({"step": step, "at": now})
        data["step"] = step
    for key, value in (("status", status), ("title", title), ("note", note), ("summary", summary.strip())):
        if value:
            data[key] = value
    for name, number in pr_map.items():
        repo = next((r for r in data.get("repos", []) if name in (
            Path(r.get("repo") or "").name.lower(), Path(r.get("path") or "").name.lower())), None)
        if repo is None:
            return {"ok": False, "error": f"--pr: the demand has no repository {name!r}"}
        repo["pr"] = number
    if task_map:
        data["tasks"] = {**data.get("tasks", {}), **task_map}
    if loop == "-":
        data.pop("loop", None)
    elif loop:
        if not DEMAND_RE.match(loop.strip().lower()):
            return {"ok": False, "error": f"invalid --loop {loop!r} (use lowercase letters, digits and -, "
                                          "e.g. bug-1234)"}
        data["loop"] = loop.strip().lower()
    for item in extra_steps or []:
        chosen = [s for s in data.get("extra_steps", []) if s != item.lstrip("-")]
        data["extra_steps"] = chosen if item.startswith("-") else [*chosen, item]
        if not data["extra_steps"]:
            data.pop("extra_steps")
    for key, texts in added.items():
        if not texts:
            continue
        entries = [e for e in data.get(key, []) if isinstance(e, dict)]
        seen = {e.get("text") for e in entries}
        for text in texts:
            if text not in seen:
                entries.append({"text": text, "at": now})
                seen.add(text)
        data[key] = entries[-MAX_LIST_ITEMS:]
    for text in closed:
        entries = [e for e in data.get("open_questions", []) if isinstance(e, dict)]
        texts = [e.get("text", "") for e in entries]
        matches = [i for i, value in enumerate(texts) if value == text]
        if not matches:
            matches = [i for i, value in enumerate(texts) if value.startswith(text)]
        if len(matches) != 1:
            listed = "; ".join(texts) or "none"
            reason = "matches no open question" if not matches else "matches more than one open question"
            return {"ok": False, "error": f"--answered {text!r}: {reason} (open questions: {listed})"}
        entries.pop(matches[0])
        data["open_questions"] = entries
    data["updated"] = now
    path = demand_path(ctx, demand)
    write_json_atomic(path, data)
    try:
        (path.parent / "interruption.json").unlink()
    except OSError:
        pass
    exclude_root_claude_md(path.parent)
    session_follow(ctx, demand, path.parent)
    return {"ok": True, "folder": path.parent.as_posix(), **({"warning": warning} if warning else {}), **data}


def exclude_root_claude_md(folder: Path) -> None:
    """Demand folder inside the AiDW root: a chat opened there would load the project-mode CLAUDE.md on top of the
    `aidw` skill, the same rules twice. The folder's `.claude/settings.json` (read from the session folder)
    excludes the root one; whatever is already in the file stays."""
    try:
        folder.resolve().relative_to(ROOT)
    except ValueError:
        return
    f = folder / ".claude" / "settings.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, json.JSONDecodeError):
        return  # a file that is not ours and that we cannot read: leave it alone
    excludes = data.setdefault("claudeMdExcludes", [])
    if ROOT_CLAUDE_MD_EXCLUDE not in excludes:
        excludes.append(ROOT_CLAUDE_MD_EXCLUDE)
        write_json_atomic(f, data)


def demand_list(cfg: dict, active_only: bool = False, stale_days: int = STALE_DAYS) -> list[dict]:
    """The context's demands, most recent first. Each one also carries `prs` (`repo=n`), `idle_days` (since the last
    `demand set`) and, when unfinished, `group` (DEMAND_GROUPS): outside steps wait on others whatever their age;
    the rest goes to `stale` once idle for more than `stale_days`."""
    ctx = load_context(cfg, Report(quiet=True))
    base = state_dir(ctx)
    outside = {*EXTERNAL_STEPS, *(s["step"] for s in context_external_steps(ctx))}
    now = datetime.now()
    out = []
    for f in sorted(base.glob("*/demand.json")) if base.is_dir() else []:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if d.get("context", ctx["name"] if ctx else None) != (ctx["name"] if ctx else None):
            continue  # another context sharing the state/ folder
        if active_only and d.get("status") in CLOSED_STATUS:
            continue
        try:
            idle = (now - datetime.fromisoformat(d["updated"])).days if d.get("updated") else None
        except (TypeError, ValueError):
            idle = None
        repos = d.get("repos", [])
        step = step_name(d.get("step"), d.get("history"))
        item = {"id": d.get("id", f.parent.name), "context": ctx["name"] if ctx else None, "status": d.get("status"),
                "step": step,
                "title": d.get("title", ""), "note": d.get("note", ""),
                "updated": d.get("updated"), "idle_days": idle,
                "folder": f.parent.as_posix(), "repos": [r.get("repo") for r in repos],
                "prs": [f"{Path(r.get('repo') or r.get('path') or '').name}={r['pr']}" for r in repos if r.get("pr")],
                "t3_link": (d.get("t3_thread") or {}).get("link") or ""}
        if d.get("status") not in CLOSED_STATUS:
            item["group"] = ("outside" if step in outside else
                             "stale" if idle is not None and idle > stale_days else
                             "paused" if d.get("status") == "paused" else "yours")
        out.append(item)
    return sorted(out, key=lambda d: d.get("updated") or "", reverse=True)


def short(text: str, size: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= size else text[:size - 1].rstrip() + "…"


def print_demand_groups(demands: list[dict], stale_days: int) -> None:
    """`demand list --active` as text: one block per group, with the idle days, the PRs and the note."""
    several = len({d["context"] for d in demands}) > 1
    for key, label in DEMAND_GROUPS:
        rows = [d for d in demands if d.get("group") == key]
        if not rows:
            continue
        print(f"{label.format(days=stale_days)} ({len(rows)})")
        for d in rows:
            idle = f"{d['idle_days']}d" if d.get("idle_days") is not None else "—"
            extra = "  ".join(x for x in ("PR " + ", ".join(d["prs"]) if d["prs"] else "",
                                          f"note: {short(d['note'], 80)}" if d.get("note") else "",
                                          f"continue in {d['t3_link']}" if d.get("t3_link") and detect_host()[0] == "t3-code" else "") if x)
            print(f"  {d['id']:<18} {d['step'] or '—':<15} {idle:>4}  {d['title']}" + (f"  [{extra}]" if extra else "")
                  + (f"  ({d['context'] or NO_CONTEXT})" if several else ""))
        print()


# ---------------------------------------------------------------------------
# Orchestrator session ↔ demand (state/sessions.json)
# ---------------------------------------------------------------------------
# The registry says the session is in orchestrator mode and which demand (context, id and folder) it drives; the
# aidw-mods read its folder without guessing the demand from the text. The `/aidw` router turns the mode on with
# `session bind --mode <mode>` once the mode is chosen (in any client); `/aidw exit` and `/aidw:done` turn it off
# (`session unbind`, and the hook where the client sends it the command).


def guard_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("aidw_guard", GUARD_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def session_follow(ctx: dict | None, demand: str, folder: Path) -> None:
    """`demand set` in a session already in orchestrator mode: the registry now points to this demand."""
    session = os.environ.get(SESSION_ENV)
    if not session:
        return
    try:
        guard = guard_module()
        if session not in guard.read_json(guard.SESSIONS, {}):
            return
        def change(sessions: dict) -> None:
            if session in sessions:  # left the mode between the read and the lock: do not turn it back on
                sessions[session].update(context=ctx["name"] if ctx else None, demand=demand,
                                         folder=folder.as_posix())

        guard.update_sessions(change)
    except Exception:  # the session registry never breaks demand set
        pass


def context_rules(name: str | None, mode: str = "") -> dict:
    """What the orchestrator reads for a context (`.aidw/contexts/<name>/`, written by install): the shared rules, the
    mode's file and the context's own modes. Empty before the first install."""
    folder = CONTEXT_RULES_DIR / (name or NO_CONTEXT)
    rules = [folder / "orchestrator.md", *([folder / "modes" / f"{mode}.md"] if mode else [])]
    if not all(f.is_file() for f in rules):
        return {}
    try:
        modes = json.loads((folder / "runtime.json").read_text(encoding="utf-8")).get("modes") or {}
    except (OSError, json.JSONDecodeError):
        modes = {}
    return {"rules": [f.as_posix() for f in rules], **({"modes": modes} if modes else {})}


def session_rules_command(cfg: dict, args: argparse.Namespace, session: str) -> int:
    """`session rules`: what the context gives, without entering orchestrator mode."""
    name = cfg["context"]["active"]
    folder = CONTEXT_RULES_DIR / (name or NO_CONTEXT)
    result: dict = {"ok": True, "context": name or None}
    if not (folder / "runtime.json").is_file():
        result = {"ok": False, "error": f"no rules generated for {name or NO_CONTEXT}: run `aidw.py install`"}
    elif args.role:
        if not (folder / "agents" / f"{args.role}.md").is_file():
            result = {"ok": False, "error": f"unknown role {args.role!r}"}
        else:
            guard = guard_module()
            entry = guard.read_json(guard.SESSIONS, {}).get(session) or {}
            result["rules"] = [guard.composed_rules(folder, args.role, entry.get("folder") or "")[1].as_posix()]
    else:
        result["modes"] = context_rules(name).get("modes", {})
    if args.json or not result["ok"]:
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["ok"] else 1
    print(f"context: {name or NO_CONTEXT}")
    if args.role:
        print(f"read now, whole: {result['rules'][0]}")
    for mode, info in result.get("modes", {}).items():
        print(f"mode `{mode}`: {info['summary']} — {info['path']}")
    return 0


def session_command(cfg: dict, args: argparse.Namespace) -> int:
    session = (args.session or os.environ.get(SESSION_ENV) or "").strip()
    if args.ss_action == "rules":
        return session_rules_command(cfg, args, session)
    if not session:
        result = {"ok": False, "error": f"no session id: pass --session or run inside Claude Code "
                                        f"({SESSION_ENV})"}
    elif args.ss_action == "unbind":
        guard_module().update_sessions(lambda s: s.pop(session, None))
        result = {"ok": True, "session": session, "bound": False}
    else:
        ctx = load_context(cfg, Report(quiet=True))
        name = ctx["name"] if ctx else None
        fields: dict = {"context": name}
        if getattr(args, "context", None) is not None:
            fields["context_asked"] = True
        note = ""
        mode = mode_name(args.mode) if args.mode else ""  # what the session resumes with after a compaction
        if mode == "knowledge":
            note = "`kb-review` is now the `knowledge` skill: call `aidw:knowledge`"
        elif mode:
            if not MODE_SOURCES.get(mode):
                print(json.dumps({"ok": False, "error": f"{mode!r} is not an orchestrator mode (valid: "
                                  f"{', '.join(m for m, p in MODE_SOURCES.items() if p)})"}, ensure_ascii=False))
                return 1
            fields["mode"] = mode
        if args.request is not None:
            fields["argument"] = args.request.strip()[:200]
        if args.demand:
            demand = args.demand.strip().lower()
            path = demand_path(ctx, demand)
            if not DEMAND_RE.match(demand) or not path.exists():
                print(json.dumps({"ok": False, "error": f"demand {demand!r} has no demand.json in "
                                  f"{state_dir(ctx).as_posix()} (create it with `demand set`)"}, ensure_ascii=False))
                return 1
            fields |= {"demand": demand, "folder": path.parent.as_posix()}

        def change(sessions: dict) -> None:
            entry = sessions.get(session) or {
                "plugin": plugin_name(ctx), "provider": "claude", "argument": "", "cwd": os.getcwd(),
                "since": datetime.now().isoformat(timespec="seconds")}
            if entry.get("context", name) != name:  # another context: its demand and choice do not come along
                entry = {k: v for k, v in entry.items() if k not in ("demand", "folder", "context_asked")}
            sessions[session] = {**entry, **fields}

        entry = guard_module().update_sessions(change)[session]
        result = {"ok": True, "session": session, **entry, **context_rules(name, entry.get("mode") or ""),
                  **({"note": note} if note else {})}
        others = [(d, c) for d, c in requested_demand(args.request or "") if c != (name or "")]
        if others and not args.demand:
            result["other_context_demands"] = [{"demand": d, "context": c or NO_CONTEXT} for d, c in others]
        if args.demand:  # T3 Code: the demand's own thread (launched by `worktree t3-launch`) and whether this is it
            data, _, _ = load_demand(ctx, demand)
            workspace = demand_workspace_plan(cfg, demand, data, path.parent.as_posix())
            if workspace:
                result["workspace"] = workspace
            if (data or {}).get("t3_thread"):
                result["t3_thread"] = data["t3_thread"]
            if workspace and workspace["host"] == "t3-code":
                result["in_workspace"] = t3_here(demand, data)
                result["t3_migrate"] = workspace["action"] == "request_t3_migration"
    if args.json or not result["ok"]:
        print(json.dumps(result, ensure_ascii=False))
    elif args.ss_action == "unbind":
        print(f"session {session[:8]}: out of orchestrator mode")
    else:
        print(f"session {session[:8]}: orchestrator mode" + (f", demand {result['demand']} ({result['context'] or NO_CONTEXT})"
                                                             if result.get("demand") else ", no demand yet"))
        print(f"context: {result['context'] or NO_CONTEXT}")
        if result.get("note"):
            print(result["note"])
        if result.get("rules"):
            print("read now, whole: " + ", ".join(result["rules"]))
        if result.get("modes"):
            print("context modes: " + "; ".join(f"{k} ({v['summary']}) — {v['path']}" for k, v in result["modes"].items()))
        for other in result.get("other_context_demands", []):
            print(f"ask the user: the request names demand {other['demand']}, of context {other['context']}")
        link = (result.get("t3_thread") or {}).get("link")
        is_t3 = (result.get("workspace") or {}).get("host") == "t3-code"
        if is_t3 and link and not result.get("in_workspace"):
            print(f"continue in {link} (the demand's T3 thread)")
        elif is_t3 and result.get("in_workspace"):
            print("T3 Code: this thread is the demand's workspace; continue here")
        if result.get("t3_migrate"):
            print(f"T3 Code: the demand has AiDW worktrees outside T3; ask the user now, before anything else "
                  f"(even if this step changes no code), whether to run `worktree t3-migrate --demand "
                  f"{result['demand']}` (backup, then a T3 thread on the same branch)")
        elif result.get("workspace"):
            print(result["workspace"]["text"])
    return 0 if result["ok"] else 1


def demand_command(cfg: dict, args: argparse.Namespace) -> int:
    if args.dm_action == "set":
        result = demand_set(cfg, args.id, args.step or "", args.status or "", args.title or "", args.note or "",
                            args.summary or "", args.pr, args.task, args.loop, args.extra_step,
                            args.dead_end, args.open_question, args.answered)
        from aidw_core.workspace.cloud import save_after_set  # it loads what the other actions do not need
        if result["ok"] and (saved := save_after_set(load_context(cfg, Report(quiet=True)), result["id"])):
            result["cloud"] = saved
        if not args.json:  # one line: the whole demand.json (with history) would only weigh on the chat
            if result["ok"]:
                print(f"{result['id']}: {result.get('step') or '—'} ({result.get('status') or '—'})"
                      + (f" — warning: {result['warning']}" if result.get("warning") else "")
                      + (f" — {result['cloud']}" if result.get("cloud") else ""))
            else:
                print(f"error: {result['error']}")
            return 0 if result["ok"] else 1
    elif args.dm_action == "show":
        ctx = load_context(cfg, Report(quiet=True))
        data, warning, _ = load_demand(ctx, args.id)
        folder = demand_path(ctx, args.id).parent
        workspace = demand_workspace_plan(cfg, args.id, data, folder.as_posix())
        if data:
            interruption = load_interruption(folder)
            result = {"ok": True, "folder": folder.as_posix(), **data,
                      "dead_ends": data.get("dead_ends", []), "open_questions": data.get("open_questions", []),
                      **({"interruption": interruption} if interruption else {}),
                      **({"workspace": workspace} if workspace else {})}
        else:
            result = {"ok": False, "error": warning or f"demand {args.id!r} has no demand.json in "
                                                         f"{state_dir(ctx).as_posix()}"}
    else:
        contexts = ["", *list_contexts()] if args.all_contexts else [cfg["context"]["active"]]
        demands = [d for name in contexts for d in demand_list(with_context(cfg, name), args.active, args.stale_days)]
        result = {"ok": True, "demands": sorted(demands, key=lambda d: d.get("updated") or "", reverse=True)}
    if args.json or args.dm_action != "list":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif not result["demands"]:
        print("No" + (" active" if args.active else "") + " demands.")
    elif args.active:
        print_demand_groups(result["demands"], args.stale_days)
    else:
        for d in result["demands"]:
            print(f"  {d['id']:<18} {d['status'] or '—':<7} {d['step'] or '—':<15} {d['updated'] or '':<20} {d['title']}")
    return 0 if result["ok"] else 1


def load_interruption(folder: Path) -> dict | None:
    """The last quota/login interruption written by the guard hook: an unreadable or incomplete file is ignored."""
    try:
        data = json.loads((folder / "interruption.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or any(key not in data for key in INTERRUPTION_FIELDS):
        return None
    return data


def demand_path(ctx: dict | None, demand: str) -> Path:
    return state_dir(ctx) / demand / "demand.json"


def load_demand(ctx: dict | None, demand: str) -> tuple[dict | None, str, str]:
    """(data, warning, warning kind: "" | "corrupt" | "context"). An unreadable file becomes a .bak (it never
    vanishes silently); a demand from another context is not this session's (two contexts without their own
    state_dir share the state/ folder)."""
    path = demand_path(ctx, demand)
    if not path.exists():
        return None, "", ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        backup = path.with_name(f"demand.json.{datetime.now().strftime('%Y%m%d%H%M%S')}.bak")
        os.replace(path, backup)
        return None, f"demand.json unreadable; saved to {backup.as_posix()} and recreated (check the history)",             "corrupt"
    mine = ctx["name"] if ctx else None
    if data.get("context", mine) != mine:
        return None, f"demand {demand} belongs to context {data.get('context')!r}, not {mine!r}", "context"
    if data.get("step"):
        data["step"] = step_name(data["step"], data.get("history"))
    return data, "", ""


def update_demand_file(ctx: dict | None, demand: str, repo_entry: dict) -> Path:
    """demand.json in the demand folder: one item per repository (a demand may touch more than one)."""
    path = demand_path(ctx, demand)
    with file_lock(path):
        data, _, _ = load_demand(ctx, demand)
        data = data or {"id": demand, "context": ctx["name"] if ctx else None, "status": "active", "repos": []}
        same = [r for r in data.get("repos", []) if norm_path(r["repo"]) == norm_path(repo_entry["repo"])]
        data["repos"] = [r for r in data.get("repos", []) if r not in same]
        data["repos"].append({**(same[-1] if same else {}), **repo_entry})  # keeps what this call does not know (`pr`)
        data["updated"] = datetime.now().isoformat(timespec="seconds")
        write_json_atomic(path, data)
    return path
