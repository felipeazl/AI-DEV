"""Keeps the OpenCode CLI up to date (`aidw.py opencode`), alone or from a scheduled Windows task. On Windows a running
opencode.exe cannot be replaced, so an update waits for the workers and restarts OpenCode's background server."""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from aidw_core.config.paths import ROOT
from aidw_core.infra.filesystem import write_json_atomic

PACKAGE = "@opencode/cli"
TASK = "AiDW OpenCode update"
EVERY_HOURS = 4
RESULT_FILE = ROOT / "state" / "opencode-update.json"
LOCK_FILE = ROOT / "state" / "opencode-update.lock"
LOCK_STALE_S = 600
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # the scheduled run has no console: no window may flash


def _run(*command: str, timeout: int = 60) -> subprocess.CompletedProcess:
    exe = shutil.which(command[0])
    if not exe:
        raise OSError(f"{command[0]} not found")
    return subprocess.run([exe, *command[1:]], capture_output=True, encoding="utf-8", errors="replace", timeout=timeout,
                          stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)


def _version(text: str) -> tuple[int, ...] | None:
    """Only stable releases: a beta answers None."""
    m = re.fullmatch(r"(?:opencode )?v?(\d+)\.(\d+)\.(\d+)", text.strip())
    return tuple(map(int, m.groups())) if m else None


def installed() -> str:
    found = _version(_run("opencode", "--version").stdout)
    return ".".join(map(str, found)) if found else ""


def latest() -> str:
    found = _version(_run("npm", "view", PACKAGE, "version").stdout)
    return ".".join(map(str, found)) if found else ""


def _processes() -> list[str]:
    """Command lines of the running OpenCode (Windows; elsewhere a running program can be replaced)."""
    if os.name != "nt":
        return []
    ran = _run("powershell", "-NoProfile", "-Command", "ConvertTo-Json -Compress @(Get-CimInstance Win32_Process -Filter "
               "\"Name='opencode.exe'\" -ErrorAction Stop | ForEach-Object { [string]$_.CommandLine })")
    if ran.returncode:
        raise OSError("could not list the running programs")
    return json.loads(ran.stdout or "[]")


def _is_service(command: str) -> bool:
    return re.search(r"\bserve\b.*--service\b", command) is not None


def _npm_install(version: str) -> bool:
    return _run("npm", "install", "--global", f"{PACKAGE}@{version}", timeout=600).returncode == 0


def _works(version: str) -> bool:
    try:
        return installed() == version and "opencode-go/" in _run("opencode", "models", "--standalone").stdout
    except (OSError, subprocess.TimeoutExpired):
        return False


def _update(check: bool) -> dict:
    now, new = installed(), latest()
    if not now or not new:
        return {"state": "error", "message": "could not read the installed or the latest version"}
    out = {"installed": now, "latest": new}
    if _version(new) <= _version(now):
        return {**out, "state": "current", "message": f"OpenCode {now} is the latest version"}
    if _version(new)[0] != _version(now)[0]:
        return {**out, "state": "major", "message": f"OpenCode {new} is a new major version: check that AiDW supports it, "
                f"then `npm install --global {PACKAGE}@{new}`"}
    if check:
        return {**out, "state": "available", "message": f"OpenCode {now} → {new} available"}
    if not _from_npm():
        return {**out, "state": "error", "message": "OpenCode was not installed with npm: run `opencode upgrade`"}
    running = _processes()
    if any(not _is_service(c) for c in running):
        return {**out, "state": "waiting", "message": f"OpenCode {new} waits: OpenCode is in use"}
    if running and _run("opencode", "service", "stop").returncode:
        return {**out, "state": "error", "message": "could not stop OpenCode's background server"}
    try:
        for _ in range(20):  # the server takes a moment to let go of the file
            if not _processes():
                break
            time.sleep(0.5)
        if _npm_install(new) and _works(new):
            return {**out, "installed": new, "state": "updated", "message": f"OpenCode updated: {now} → {new}"}
        back = _npm_install(now) and _works(now)
        return {**out, "state": "error", "message": f"OpenCode {new} did not install or did not answer; " + (
            f"back to {now}" if back else f"going back failed: run `npm install --global {PACKAGE}@{now}`")}
    finally:
        if running:
            _run("opencode", "service", "start")


def _from_npm() -> bool:
    root = _run("npm", "root", "--global").stdout.strip()
    return bool(root) and (Path(root) / "@opencode" / "cli").is_dir()


def update(check: bool = False) -> dict:
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    if updating():
        return {"state": "waiting", "message": "another update is running"}
    LOCK_FILE.unlink(missing_ok=True)
    try:
        os.close(os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL))
    except FileExistsError:
        return {"state": "waiting", "message": "another update is running"}
    try:
        out = _update(check)
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        out = {"state": "error", "message": str(exc)}
    finally:
        LOCK_FILE.unlink(missing_ok=True)
    write_json_atomic(RESULT_FILE, {**out, "at": datetime.now().isoformat(timespec="seconds")})
    return out


def updating() -> bool:
    try:
        return time.time() - LOCK_FILE.stat().st_mtime < LOCK_STALE_S
    except OSError:
        return False


def wait_for_update(limit_s: int = 180) -> None:
    """A worker that starts in the middle of an update waits for it."""
    end = time.time() + limit_s
    while updating() and time.time() < end:
        time.sleep(1)


def last_result() -> dict:
    try:
        return json.loads(RESULT_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def scheduled() -> bool:
    return os.name == "nt" and _run("schtasks", "/Query", "/TN", TASK).returncode == 0


def _schedule(on: bool) -> str:
    if os.name != "nt":
        return "scheduling is only for Windows: put `aidw.py opencode update` in cron"
    if on:
        python = Path(sys.executable).with_name("pythonw.exe")
        action = f'"{python if python.is_file() else sys.executable}" "{ROOT / "aidw.py"}" opencode update'
        ran = _run("schtasks", "/Create", "/F", "/TN", TASK, "/SC", "HOURLY", "/MO", str(EVERY_HOURS), "/TR", action)
    else:
        ran = _run("schtasks", "/Delete", "/F", "/TN", TASK)
    return "" if ran.returncode == 0 else (ran.stderr or ran.stdout).strip()


def opencode_command(action: str | None) -> int:
    if action in ("schedule", "unschedule"):
        error = _schedule(action == "schedule")
        print(f"[error] {error}" if error else f"[ok] checks every {EVERY_HOURS} h" if action == "schedule"
              else "[ok] schedule removed")
        return 1 if error else 0
    if action in ("check", "update"):
        out = update(check=action == "check")
        if sys.stdout:  # None under pythonw
            print(f"[{'error' if out['state'] == 'error' else 'ok'}] {out['message']}")
        return 1 if out["state"] == "error" else 0
    last = last_result()
    print(f"  schedule   {f'every {EVERY_HOURS} h' if scheduled() else 'off (`aidw.py opencode schedule`)'}")
    print(f"  last check {last['at'] + ': ' + last['message'] if last else 'never'}")
    return 0
