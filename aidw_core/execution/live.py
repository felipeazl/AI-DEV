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


def live_action(kind: str, target: str) -> dict:
    return {"kind": kind, "target": " ".join(str(target or "").split())[:300]}


def agy_tokens(usage: dict | None) -> tuple[int, int]:
    """(input with cache, output with thinking) of an Antigravity `usage`."""
    u = usage if isinstance(usage, dict) else {}
    def num(key: str) -> int:
        try:
            return int(u.get(key) or 0)
        except (TypeError, ValueError):
            return 0
    return num("input_tokens") + num("cache_read_tokens"), num("output_tokens")


def codex_live_event(event: dict) -> tuple[dict | None, int | None]:
    """Translates one Codex `--json` event to (action, token delta)."""
    kind = event.get("type")
    if kind == "item.started":
        item = event.get("item") or {}
        item_type = item.get("type")
        if item_type == "command_execution":
            command = str(item.get("command") or "")
            wrapped = CODEX_CMD_WRAPPER_RE.match(command)
            return live_action("shell", wrapped.group(2) if wrapped else command), None
        if item_type == "file_change":
            changes = [c for c in (item.get("changes") or []) if isinstance(c, dict)]
            path = next((str(c.get("path") or c.get("file_path") or "") for c in changes
                         if c.get("path") or c.get("file_path")), "")
            path = path or str(item.get("path") or item.get("file_path") or "")
            return live_action("edit", path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]), None
        if item_type == "mcp_tool_call":
            server, tool = str(item.get("server") or ""), str(item.get("tool") or "")
            return live_action("other", ".".join(filter(None, (server, tool))) or "mcp_tool_call"), None
        if item_type == "web_search":
            return live_action("web", str(item.get("query") or item.get("url") or "")), None
        return None, None
    if kind == "turn.completed":
        u = event.get("usage") or {}
        try:
            tokens = int(u.get("input_tokens") or 0) + int(u.get("output_tokens") or 0)
        except (TypeError, ValueError):
            tokens = 0
        return None, tokens
    return None, None


def antigravity_live_event(event: dict) -> tuple[dict | None, int | None]:
    """Translates one Antigravity `stream-json` event to (action, token delta)."""
    if event.get("event") != "step_update":
        return None, None
    step = event.get("step_update") or {}
    kind, state = step.get("step_type"), step.get("state")
    if kind == "tool" and state == "ACTIVE":
        tool = str(step.get("tool_name") or "")
        info = step.get("tool_info") or {}
        params = info.get("parameters") if isinstance(info, dict) else {}
        params = params if isinstance(params, dict) else {}
        target = next((str(params[key]) for key in ("query", "command", "path", "file_path", "url", "pattern", "target")
                       if params.get(key)), "")
        low = tool.lower()
        if ("search" in low and "web" in low) or low in ("search_web", "web_search", "google_search"):
            action_kind = "web"
        elif any(word in low for word in ("command", "shell", "terminal", "bash", "exec")):
            action_kind = "shell"
        elif any(word in low for word in ("write", "edit", "replace", "delete", "create")):
            action_kind = "edit"
        elif any(word in low for word in ("read", "view", "open")):
            action_kind = "read"
        elif any(word in low for word in ("search", "grep", "find", "list")):
            action_kind = "search"
        else:
            action_kind = "other"
        if action_kind in ("edit", "read") and target:
            target = target.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
        return live_action(action_kind, target or tool), None
    if kind == "agent_response" and state == "DONE":
        tokens_in, tokens_out = agy_tokens(step.get("usage"))
        return None, tokens_in + tokens_out
    return None, None


CODEX_CMD_WRAPPER_RE = re.compile(
    r"""^\s*"?[^"]*?(?:pwsh|powershell)(?:\.exe)?"?\s+(?:-\w+\s+)*?-Command\s+(["']?)(.*)\1\s*$""", re.I | re.S)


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
        self.data = {**info, "provider": info.get("provider", ""),
                     "started_ms": int(time.time() * 1000), "tokens": 0, "action": None}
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

    def event(self, action: dict | None = None, tokens: int | None = None) -> None:
        """Applies an already translated action and/or token delta; nothing is written for an empty event."""
        if action is None and tokens is None:
            return
        if action is not None:
            self.data["action"] = action
        if tokens is not None:
            self.data["tokens"] += tokens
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
