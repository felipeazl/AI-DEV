"""AiDW process."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
from pathlib import Path

from aidw_core.config.paths import ROOT


def run(cmd: list[str], cwd: Path = ROOT) -> str | None:
    exe = shutil.which(cmd[0])
    if not exe:
        return None
    try:
        p = subprocess.run([exe, *cmd[1:]], capture_output=True, text=True, check=True, cwd=cwd,
                           encoding="utf-8", errors="replace", timeout=120)
        return (p.stdout or p.stderr).strip()
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None


def kill_tree(proc: subprocess.Popen) -> None:
    """Ends a process and everything it started (on POSIX it must lead its own session: `start_new_session`)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.wait()
