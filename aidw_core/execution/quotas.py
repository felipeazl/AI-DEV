"""Quota usage of the CLI providers, in one common shape."""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from aidw_core.execution import opencode
from aidw_core.execution.live import kill_tree

CODEX_TIMEOUT_S = 15
AGY_TIMEOUT_S = 25
WINDOW_ORDER = ("5h", "7d", "30d")
CODEX_WINDOWS = {300: "5h", 10080: "7d", 43200: "30d"}
ANTIGRAVITY_WINDOWS = {"gemini-5h": "5h", "gemini-weekly": "7d"}


def _error(message: str) -> dict:
    return {"plan": "", "windows": {}, "error": message}


def _limit(explicit: float | None, default: float) -> float:
    value = explicit
    if value is None:
        raw = os.environ.get("AIDW_USAGE_TIMEOUT_S")
        if raw:
            try:
                value = float(raw)
            except ValueError:
                value = None
    if value is None or not math.isfinite(value) or value <= 0:
        return default
    return value


def _percent(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    if not math.isfinite(value):
        return None
    return max(0.0, min(100.0, value))


def _iso_epoch(value) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return ""
    try:
        return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OSError, OverflowError, ValueError):
        return ""


def _ordered(windows: dict) -> dict:
    return {name: windows[name] for name in WINDOW_ORDER if name in windows}


def _send(stream, message: dict) -> None:
    stream.write(json.dumps(message, separators=(",", ":")) + "\n")
    stream.flush()


def _stop(proc, lock: threading.Lock) -> None:
    with lock:
        try:
            if proc.poll() is None:
                kill_tree(proc)
        except (OSError, subprocess.SubprocessError):
            pass


def _parse_codex(message: dict) -> dict:
    if message.get("error") is not None:
        return _error("not signed in")
    result = message.get("result")
    if not isinstance(result, dict):
        return _error("unexpected answer")
    limits = result.get("rateLimits")
    if not isinstance(limits, dict):
        return _error("unexpected answer")
    plan = limits.get("planType") if isinstance(limits.get("planType"), str) else ""
    windows = {}
    for key in ("primary", "secondary"):
        window = limits.get(key)
        if window is None:
            continue
        if not isinstance(window, dict):
            return _error("unexpected answer")
        minutes = window.get("windowDurationMins")
        numeric = isinstance(minutes, (int, float)) and not isinstance(minutes, bool)
        name = CODEX_WINDOWS.get(minutes) if numeric else None
        if name is None:
            continue
        percent = _percent(window.get("usedPercent"))
        if percent is None:
            return _error("unexpected answer")
        windows[name] = {"percent": percent, "resetsAt": _iso_epoch(window.get("resetsAt"))}
    return {"plan": plan, "windows": _ordered(windows), "error": ""}


def codex_usage(timeout: float | None = None) -> dict:
    """Codex plan windows from `codex app-server` (experimental interface)."""
    exe = shutil.which("codex")
    if not exe:
        return _error("not installed")
    limit = _limit(timeout, CODEX_TIMEOUT_S)
    try:
        proc = subprocess.Popen(
            [exe, "app-server"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            start_new_session=os.name != "nt",
        )
    except OSError:
        return _error("not installed")
    lock = threading.Lock()
    expired = threading.Event()

    def expire() -> None:
        expired.set()
        _stop(proc, lock)

    timer = threading.Timer(limit, expire)
    timer.daemon = True
    timer.start()
    try:
        _send(proc.stdin, {"id": 1, "method": "initialize",
                           "params": {"clientInfo": {"name": "aidw", "title": "AiDW", "version": "0"}}})
        while True:
            line = proc.stdout.readline()
            if not line:
                break
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            if message.get("id") == 1:
                if message.get("error") is not None:
                    return _error("unexpected answer")
                _send(proc.stdin, {"method": "initialized"})
                _send(proc.stdin, {"id": 2, "method": "account/rateLimits/read"})
            elif message.get("id") == 2:
                return _parse_codex(message)
        return _error("timed out" if expired.is_set() else "unexpected answer")
    except (OSError, ValueError):
        return _error("timed out" if expired.is_set() else "unexpected answer")
    finally:
        timer.cancel()
        _stop(proc, lock)
        if timer.is_alive():
            timer.join(5)
        for stream in (proc.stdin, proc.stdout):
            try:
                stream.close()
            except (OSError, AttributeError):
                pass


def _parse_antigravity(payload) -> dict:
    try:
        groups = payload["command"]["data"]["groups"]
    except (KeyError, TypeError):
        return _error("unexpected answer")
    if not isinstance(groups, list):
        return _error("unexpected answer")
    windows = {}
    for group in groups:
        if not isinstance(group, dict):
            return _error("unexpected answer")
        buckets = group.get("buckets")
        if not isinstance(buckets, list):
            continue
        for bucket in buckets:
            if not isinstance(bucket, dict):
                continue
            bucket_id = bucket.get("id")
            if not isinstance(bucket_id, str):
                continue
            name = ANTIGRAVITY_WINDOWS.get(bucket_id)
            if name is None:
                continue
            fraction = bucket.get("remaining_fraction")
            if isinstance(fraction, bool) or not isinstance(fraction, (int, float)):
                return _error("unexpected answer")
            percent = _percent((1.0 - float(fraction)) * 100.0)
            if percent is None:
                return _error("unexpected answer")
            reset = bucket.get("reset_time")
            windows[name] = {"percent": round(percent, 2), "resetsAt": reset if isinstance(reset, str) else ""}
    return {"plan": "", "windows": _ordered(windows), "error": ""}


def antigravity_usage(timeout: float | None = None) -> dict:
    """Antigravity plan windows from `agy usage --output-format json`."""
    exe = shutil.which("agy")
    if not exe:
        return _error("not installed")
    limit = _limit(timeout, AGY_TIMEOUT_S)
    try:
        proc = subprocess.Popen(
            [exe, "usage", "--output-format", "json"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace",
            start_new_session=os.name != "nt",
        )
    except OSError:
        return _error("not installed")
    lock = threading.Lock()
    try:
        try:
            stdout, _ = proc.communicate(timeout=limit)
        except subprocess.TimeoutExpired:
            _stop(proc, lock)
            try:
                proc.communicate(timeout=5)
            except (subprocess.TimeoutExpired, OSError, ValueError):
                pass
            return _error("timed out")
        if proc.returncode:
            return _error("not signed in")
        if not isinstance(stdout, str):
            return _error("unexpected answer")
        try:
            payload = json.loads(stdout)
        except ValueError:
            return _error("unexpected answer")
        return _parse_antigravity(payload)
    except OSError:
        return _error("unexpected answer")
    finally:
        _stop(proc, lock)


def _normalize_windows(raw: dict) -> dict | None:
    windows = {}
    for name in WINDOW_ORDER:
        if name not in raw:
            continue
        window = raw[name]
        if not isinstance(window, dict):
            return None
        percent = _percent(window.get("percent"))
        if percent is None:
            return None
        resets = window.get("resetsAt", window.get("resets_at", ""))
        windows[name] = {"percent": percent, "resetsAt": resets if isinstance(resets, str) else ""}
    return windows


def opencode_usage() -> dict:
    """OpenCode Go's quota windows and local token totals."""
    data = opencode.go_usage()
    if not isinstance(data, dict) or not data:
        return {"plan": "", "windows": {}, "error": "quota unavailable", "tokens": {}}
    tokens = {"today": data.get("today"), "week": data.get("week")}
    quota = data.get("quota")
    if not isinstance(quota, dict) or not quota:
        return {"plan": "", "windows": {}, "error": "quota unavailable", "tokens": tokens}
    windows = _normalize_windows(quota)
    if windows is None:
        return {"plan": "", "windows": {}, "error": "unexpected answer", "tokens": tokens}
    return {"plan": "", "windows": windows, "error": "", "tokens": tokens}


QUERY_NAMES = ("opencode", "codex", "antigravity")


def usage(names) -> dict[str, dict]:
    """Ask each requested provider once, in parallel. One failure never affects the others."""
    queries = {"opencode": opencode_usage, "codex": codex_usage, "antigravity": antigravity_usage}
    selected = list(dict.fromkeys(name for name in names if name in queries))
    if not selected:
        return {}
    results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=len(selected)) as pool:
        futures = {name: pool.submit(queries[name]) for name in selected}
        for name in selected:
            try:
                result = futures[name].result()
            except Exception:
                result = _error("unexpected answer")
            results[name] = result if isinstance(result, dict) else _error("unexpected answer")
    return results
