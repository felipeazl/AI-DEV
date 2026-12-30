"""`aidw.py verify <demand>`: runs the build, test and verify commands of the systems in the demand's worktrees and
records the result for the exact content of the files (verification.json), which the commit guard requires."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path

from aidw_core.config.context_data import load_context
from aidw_core.config.defaults import DEMAND_RE
from aidw_core.config.paths import IS_WINDOWS
from aidw_core.infra.filesystem import norm_path, write_json_atomic
from aidw_core.infra.process import kill_tree
from aidw_core.infra.redact import redact
from aidw_core.infra.report import Report
from aidw_core.workspace.demands import demand_path, guard_module
from aidw_core.workspace.registry import load_registry
from aidw_core.workspace.worktree_layout import wt_folder

TAIL_LINES = 40


def shell_command(command: str) -> list[str] | None:
    """The command line for the platform's shell; None when there is no shell."""
    if IS_WINDOWS:
        exe = shutil.which("pwsh") or shutil.which("powershell")
        return [exe, "-NoProfile", "-NonInteractive", "-Command", command] if exe else None
    exe = shutil.which("bash") or shutil.which("sh")
    return [exe, "-c", command] if exe else None


def decode(raw: bytes) -> str:
    """The output as text, line by line: on Windows one command may mix UTF-8 with the console's code page."""
    def line(data: bytes) -> str:
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return data.decode("oem" if IS_WINDOWS else "utf-8", errors="replace")

    return "".join(map(line, raw.splitlines(keepends=True))).replace("\r\n", "\n")


def run_command(command: str, cwd: str, log: Path, timeout: int) -> tuple[int | None, float, str]:
    """(exit code, seconds, reason of a failure that has no exit code). The output goes to `log`, without secrets."""
    start = time.monotonic()
    argv = shell_command(command)
    code, reason = None, ""
    with tempfile.TemporaryFile() as raw:  # the unredacted output never stays on disk
        if argv is None:
            reason = "no shell found (PowerShell on Windows, bash or sh elsewhere)"
        else:
            try:
                proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=raw, stderr=subprocess.STDOUT,
                                        start_new_session=os.name != "nt")
                try:
                    code = proc.wait(timeout)
                except subprocess.TimeoutExpired:
                    kill_tree(proc)
                    reason = f"timed out after {timeout} s"
                except BaseException:  # Ctrl+C does not reach the new session: end the command too
                    kill_tree(proc)
                    raise
            except OSError as error:
                reason = f"could not start: {error}"
        raw.seek(0)
        text = decode(raw.read())
    if reason:
        text += f"\n{reason}\n"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(redact(text)[0], encoding="utf-8", newline="\n")
    return code, round(time.monotonic() - start, 1), reason


def changed_files(path: str, before: str, after: str, known: list[str]) -> tuple[list[str], list[str]]:
    """(sources, generated): the files the commands changed, split between the ones that were already there and the
    ones the commands create (now or, `known`, in an earlier run)."""
    if before == after:
        return [], []

    def git(*args: str) -> list[str]:
        out = subprocess.run(["git", "-C", path, *args, "-z"], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", check=True).stdout
        return [f for f in out.split("\0") if f]

    changed = git("diff", "--name-only", "--no-renames", before, after)
    sources = set(git("ls-files")) | (set(git("ls-tree", "-r", "--name-only", before)) - set(known))
    return [f for f in changed if f in sources], [f for f in changed if f not in sources]


def verify_worktree(ctx: dict | None, entry: dict, folder: Path, timeout: int, tree_id,
                    known: list[str]) -> dict:
    path = str(Path(entry["path"]))
    result = {"repo": entry["repo"], "path": entry["path"], "tree": None, "result": "failed", "reason": "",
              "commands": []}
    if not os.path.isdir(path):
        result["reason"] = "the worktree folder does not exist"
        return result
    systems = {key: s for key, s in (ctx or {}).get("systems", {}).items()
               if norm_path(entry["repo"]) in {norm_path(r) for r in s.get("repos", [])}}
    guard = guard_module()
    commands = [(key, kind, s[kind]) for key, s in systems.items() for kind in guard.VERIFY_KINDS
                if str(s.get(kind) or "").strip()]
    planned = [c for c in commands if guard.runnable(c[2])]
    if by_hand := [f"{key} {kind}" for key, kind, command in commands if not guard.runnable(command)]:
        result["by_hand"] = by_hand
    before = tree_id(path)
    if not planned:
        result.update(tree=before, result="unverified",
                      reason="no system of the context has this repository" if not systems else
                             "its commands have parts to fill in" if commands else
                             f"system {', '.join(systems)} has no build, test or verify command")
        return result
    failed: dict[str, str] = {}  # system -> reason: its remaining commands are skipped
    for key, kind, command in planned:
        if key in failed:
            continue
        command = command.replace("<repo>", path)
        name = "-".join([wt_folder(entry), *([key] if len(systems) > 1 else []), kind])
        log = folder / "verify" / f"{name}.log"
        code, seconds, reason = run_command(command, path, log, timeout)
        result["commands"].append({"kind": kind, "command": redact(command)[0], "exit_code": code,
                                   "duration_s": seconds, "log": log.as_posix()})
        if code != 0:
            failed[key] = f"{kind}: {reason or f'exit code {code}'}"
    result["tree"] = tree_id(path)
    reasons = list(failed.values())
    edited, generated = changed_files(path, before, result["tree"], known)
    if edited:
        reasons.append(f"the commands changed {', '.join(edited[:5])}, so what was tested is not what is there now: "
                       "run verify again. If they rewrite it every time, make them stop or have git ignore it")
    if entry.get("pr"):  # someone else's PR: leave its worktree as it was, or it could not be updated or removed
        for name in generated:
            (Path(path) / name).unlink(missing_ok=True)
        if generated:
            result["tree"], generated = tree_id(path), []
    result.update(result="failed" if reasons else "passed", reason="; ".join(reasons))
    if generated or known:  # e.g. a cache or a report: harmless, but it would go into the commit
        result["generated"] = sorted({*generated, *known})[:200]
    return result


def print_result(data: dict, file: Path) -> None:
    for w in data["worktrees"]:
        name = Path(w["path"]).name
        for c in w["commands"]:
            ok = c["exit_code"] == 0
            print(f"{'passed' if ok else 'failed'}  {name}  {c['kind']}  {c['duration_s']}s")
            if not ok:
                lines = Path(c["log"]).read_text(encoding="utf-8").rstrip().splitlines()
                print("\n".join(lines[-TAIL_LINES:]))
                print(f"log: {c['log']}")
        if w["reason"]:
            print(f"{w['result']}  {name}: {w['reason']}")
        if w.get("by_hand"):
            print(f"note  {name}: not run, the command has a part to fill in: {', '.join(w['by_hand'])}. Run it by hand "
                  "and tell the user the result")
        if w.get("generated"):
            print(f"note  {name}: the commands left files git does not ignore; keep them out of the commit: "
                  f"{', '.join(w['generated'][:5])}")
    print(f"verification {'ok' if data['ok'] else 'failed'}: {file.as_posix()}")


def verify_command(cfg: dict, args: argparse.Namespace) -> int:
    """Exit code 0: no worktree failed; 1: some failed; 2: nothing to verify."""
    ctx = load_context(cfg, Report(quiet=True))
    demand = args.demand.strip().lower()
    mine = ctx["name"] if ctx else None
    entries = [e for e in load_registry()["worktrees"]
               if e["demand"] == demand and e.get("status") == "active" and e.get("context", mine) == mine]
    if not DEMAND_RE.match(demand) or not entries:
        error = f"demand {demand!r} has no active worktree: nothing to verify"
        print(json.dumps({"ok": False, "error": error}, ensure_ascii=False) if args.json else error)
        return 2
    folder = demand_path(ctx, demand).parent
    tree_id = guard_module().tree_id  # the same identity the commit guard compares
    file = folder / "verification.json"
    try:
        known = {w["path"]: w.get("generated", []) for w in json.loads(file.read_text(encoding="utf-8"))["worktrees"]}
    except (OSError, ValueError, KeyError, TypeError):
        known = {}
    worktrees = [verify_worktree(ctx, e, folder, args.timeout, tree_id, known.get(e["path"], [])) for e in entries]
    data = {"at": datetime.now().isoformat(timespec="seconds"),
            "ok": not any(w["result"] == "failed" for w in worktrees), "worktrees": worktrees}
    write_json_atomic(file, data)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print_result(data, file)
    return 0 if data["ok"] else 1
