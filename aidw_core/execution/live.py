"""Live progress of a CLI worker. While it runs, `<demand>/worker-live-<pid>.json` says what it is doing; the
Claude Code strip (mods/aidw-mods) reads it. The file is transient: it goes away when the run ends."""
from __future__ import annotations

import os
import re
import signal
import subprocess
import threading
import time
from pathlib import Path

from aidw_core.config.defaults import WORKER_LIVE_PREFIX
from aidw_core.infra.filesystem import write_json_atomic

BEAT_S = 5  # the reader ignores a file whose beat stopped (a killed run): keep it well below STALE_S
STALE_S = 60
KINDS = {"write": "edit", "edit": "edit", "patch": "edit", "apply_patch": "edit", "multiedit": "edit",
         "read": "read", "grep": "search", "glob": "search", "list": "search", "shell": "shell", "bash": "shell",
         "webfetch": "web", "websearch": "web"}


def step_tokens(part: dict) -> tuple[int, int]:
    """(input with cache, output with reasoning) of an OpenCode `step_finish`."""
    tokens = part.get("tokens") or {}
    cached = tokens.get("cache") or {}
    return (tokens.get("input", 0) + cached.get("read", 0) + cached.get("write", 0),
            tokens.get("output", 0) + tokens.get("reasoning", 0))


MCP_CALL_RE = re.compile(r"""\btools(?:\.(\w+)|\[["']([^"']+)["']\])(?:\.(\w+)|\[["']([^"']+)["']\])""")


def action_of(part: dict) -> dict:
    """The last tool call as `{kind, target}`: the file name, the command or the pattern."""
    tool = str(part.get("tool") or "")
    what = (part.get("state") or {}).get("input") or {}
    path = str(what.get("path") or what.get("filePath") or what.get("file_path") or "")
    kind = KINDS.get(tool, "other")
    if kind in ("edit", "read"):
        target = path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    elif tool == "execute" and (used := MCP_CALL_RE.search(str(what.get("code") or ""))):
        target = " ".join(filter(None, used.groups()))  # an MCP tool, called from OpenCode's code mode
    else:
        target = str(what.get("command") or what.get("pattern") or what.get("url") or what.get("query") or "")
    return {"kind": kind, "target": " ".join((target or tool).split())[:300]}


class LiveRun:
    """The live file of one run: written at every event and at every beat."""

    def __init__(self, demand: Path, info: dict) -> None:
        self.path = Path(demand) / f"{WORKER_LIVE_PREFIX}{os.getpid()}.json"
        self.lock = threading.Lock()
        self.data = {**info, "started_ms": int(time.time() * 1000), "tokens": 0, "action": None}
        for old in self.path.parent.glob(f"{WORKER_LIVE_PREFIX}*.json"):  # left by a killed run
            try:
                if time.time() - old.stat().st_mtime > STALE_S:
                    old.unlink()
            except OSError:
                pass
        self.save()

    def save(self) -> None:
        with self.lock:
            self.data["beat_ms"] = int(time.time() * 1000)
            try:
                write_json_atomic(self.path, self.data)
            except OSError:
                pass  # Windows: someone is reading it; the next beat writes. Progress never breaks the run.

    def event(self, event: dict) -> None:
        part = event.get("part") or {}
        if event.get("type") == "tool_use":
            self.data["action"] = action_of(part)
        elif event.get("type") == "step_finish":
            self.data["tokens"] += sum(step_tokens(part))
        else:
            return
        self.save()

    def close(self) -> None:
        with self.lock:
            for path in (self.path, self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")):
                for _ in range(10):
                    try:
                        path.unlink(missing_ok=True)
                        break
                    except OSError:
                        time.sleep(0.05)


def kill_tree(proc: subprocess.Popen) -> None:
    """Ends the CLI and what it started: on Windows `opencode` is a .cmd, and ending only it leaves the worker editing."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.wait()


def run_streaming(command: list[str], *, cwd, text: str, env: dict, timeout: float, on_line, on_beat) -> tuple[str, str, int]:
    """`subprocess.run` that hands over each output line as it arrives. Returns (stdout, stderr, exit code)."""
    proc = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
                            start_new_session=os.name != "nt")
    out: list[str] = []
    err: list[str] = []

    def feed() -> None:
        try:
            proc.stdin.write(text)
            proc.stdin.close()
        except OSError:
            pass  # it ended without reading everything: the exit code tells

    def read() -> None:
        for line in proc.stdout:
            out.append(line)
            on_line(line)

    threads = [threading.Thread(target=f, daemon=True)
               for f in (feed, read, lambda: err.extend(proc.stderr))]
    for t in threads:
        t.start()
    end = time.monotonic() + timeout
    try:
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise subprocess.TimeoutExpired(command, timeout)
            try:
                proc.wait(min(BEAT_S, left))
                break
            except subprocess.TimeoutExpired:
                on_beat()
    except BaseException:
        kill_tree(proc)
        raise
    for t in threads:
        t.join(10)
    return "".join(out), "".join(err), proc.returncode
