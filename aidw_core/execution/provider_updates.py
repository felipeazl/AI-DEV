"""Keeps the provider CLIs up to date (`aidw.py updates`) and stores the result read by the panel."""
from __future__ import annotations

from datetime import date, datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from aidw_core.config.paths import ROOT
from aidw_core.execution import opencode_update
from aidw_core.infra.filesystem import file_lock, path_inside, write_json_atomic
from aidw_core.routing.families import provider_families

PROVIDERS = {
    "claude": {"label": "Claude", "cli": "claude"},
    "opencode": {"label": "OpenCode", "cli": "opencode"},
    "codex": {"label": "Codex", "cli": "codex"},
    "antigravity": {"label": "Antigravity", "cli": "agy"},
}
STATES = {"current", "available", "waiting", "updated", "major", "self", "unknown", "error"}
CODEX_PACKAGE = "@openai/codex"
TASK = "AiDW provider updates"
LEGACY_TASK = opencode_update.TASK
WINDOWS = os.name == "nt"
EVERY_HOURS = 4
NEW_MODELS_DAYS = 7
LOCK_STALE_S = 600
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

STATE_DIR = ROOT / "state"
UPDATES_FILE = STATE_DIR / "provider-updates.json"
AGY_PREVIOUS = STATE_DIR / "agy-previous.exe"

_VERSION_RE = re.compile(r"(?:[A-Za-z][\w.-]*\s+)*v?(\d+)\.(\d+)\.(\d+)(?:\s*\([^)]*\))?")


def _run(*command: str, timeout: int = 60) -> subprocess.CompletedProcess:
    exe = shutil.which(command[0])
    if not exe:
        raise OSError(f"{command[0]} not found")
    return subprocess.run([exe, *command[1:]], capture_output=True, encoding="utf-8", errors="replace", timeout=timeout,
                          stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)


def _stable_version(text: str) -> tuple[int, ...] | None:
    """Only stable releases: a beta answers None."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return None
    match = _VERSION_RE.fullmatch(lines[0])
    return tuple(map(int, match.groups())) if match else None


def _version_text(found: tuple[int, ...]) -> str:
    return ".".join(map(str, found))


def _exe_version(cli: str) -> tuple[int, ...] | None:
    ran = _run(cli, "--version")
    return _stable_version(ran.stdout) if ran.returncode == 0 else None


def _short_error(exc: BaseException) -> str:
    if isinstance(exc, subprocess.TimeoutExpired):
        return "timeout"
    if isinstance(exc, ValueError):
        return "unexpected answer"
    if isinstance(exc, OSError):
        return "command not found" if "not found" in str(exc) else "could not run the command"
    return "unexpected error"


def _now() -> datetime:
    return datetime.now()


def _today() -> date:
    return _now().date()


def _write(text: str) -> None:
    if sys.stdout:
        print(text)


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def read_updates() -> dict:
    """The cache file, or {}; never raises."""
    try:
        data = json.loads(_read_text(UPDATES_FILE))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _cache_providers(data: dict) -> dict:
    raw = data.get("providers") if isinstance(data, dict) else {}
    if not isinstance(raw, dict):
        return {}
    providers = {name: raw[name] for name in PROVIDERS if isinstance(raw.get(name), dict)}
    for name, entry in raw.items():
        if name not in providers and isinstance(entry, dict):
            providers[name] = entry
    return providers


def _save_provider(name: str, entry: dict) -> None:
    with file_lock(UPDATES_FILE):
        providers = _cache_providers(read_updates())
        providers[name] = entry
        data = {"at": _now().isoformat(timespec="seconds"), "providers": providers}
        write_json_atomic(UPDATES_FILE, data)


def _lock_path(name: str) -> Path:
    return STATE_DIR / f"provider-update-{name}.lock"


def _lock_payload() -> str:
    return json.dumps({"pid": os.getpid(), "expires": time.time() + LOCK_STALE_S})


def _lock_held(path: Path) -> bool:
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return False
    try:
        data = json.loads(raw)
        expires = float(data.get("expires", 0))
    except (ValueError, TypeError, AttributeError):
        try:
            return time.time() - path.stat().st_mtime < LOCK_STALE_S
        except OSError:
            return False
    return time.time() < expires


def _acquire_lock(name: str) -> bool:
    path = _lock_path(name)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    for _ in range(2):
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if _lock_held(path):
                return False
            try:
                path.unlink(missing_ok=True)
            except OSError:
                return False
            continue
        except OSError:
            return False
        try:
            os.write(handle, _lock_payload().encode("utf-8"))
        finally:
            os.close(handle)
        return True
    return False


def _release_lock(name: str) -> None:
    try:
        _lock_path(name).unlink(missing_ok=True)
    except OSError:
        pass


def updating(name: str) -> bool:
    try:
        path = _lock_path(name)
        if not path.exists():
            return False
    except OSError:
        return False
    return _lock_held(path)


def wait_for_update(name: str, limit_s: int = 180) -> None:
    """A run that starts in the middle of an update of that provider waits for it."""
    if name == "opencode":
        opencode_update.wait_for_update(limit_s)
        return
    end = time.time() + limit_s
    while updating(name) and time.time() < end:
        time.sleep(1)


def _prune_new(items, today: date) -> list[dict]:
    kept = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        model_id, added = item.get("model_id"), item.get("at")
        if not isinstance(model_id, str) or not isinstance(added, str):
            continue
        try:
            when = date.fromisoformat(added)
        except ValueError:
            continue
        if 0 <= (today - when).days < NEW_MODELS_DAYS:
            kept.append({"model_id": model_id, "at": added})
    return kept


def _families_for(name: str, previous: dict) -> tuple[list[dict], list[dict]]:
    today = _today()
    previous_families = previous.get("families") if isinstance(previous.get("families"), list) else []
    new_models = _prune_new(previous.get("new_models"), today)
    try:
        families, _reason = provider_families(name)
    except Exception:
        families = []
    clean = []
    if isinstance(families, list):
        for item in families:
            if not isinstance(item, dict) or not item.get("model_id"):
                continue
            efforts = item.get("efforts")
            clean.append({
                "family": str(item.get("family", "")),
                "label": str(item.get("label", "")),
                "model_id": str(item.get("model_id", "")),
                "efforts": [str(effort) for effort in efforts if isinstance(effort, str)]
                if isinstance(efforts, list) else [],
            })
    if not clean:
        return [dict(item) for item in previous_families if isinstance(item, dict)], new_models
    previous_ids = {item.get("model_id") for item in previous_families if isinstance(item, dict)}
    known = {item.get("model_id") for item in new_models}
    if previous_ids:
        for item in clean:
            model_id = item["model_id"]
            if model_id not in previous_ids and model_id not in known:
                new_models.append({"model_id": model_id, "at": today.isoformat()})
                known.add(model_id)
    return clean, new_models


def _probe_error(exc: BaseException) -> dict:
    return {"state": "error", "message": _short_error(exc)}


def _claude_probe() -> dict:
    try:
        found = _exe_version("claude")
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return _probe_error(exc)
    if not found:
        return {"state": "error", "message": "could not read the installed version"}
    version = _version_text(found)
    return {"installed": version, "latest": "", "state": "self", "message": f"Claude {version} updates itself"}


def _opencode_probe(check: bool) -> dict:
    try:
        result = opencode_update.update(check)
    except Exception as exc:
        return _probe_error(exc)
    if not isinstance(result, dict):
        return {"state": "error", "message": "unexpected answer"}
    out = {key: result[key] for key in ("installed", "latest", "state", "message")
           if isinstance(result.get(key), str)}
    if out.get("state") not in STATES:
        out["state"] = "error"
        out.setdefault("message", "unexpected answer")
    return out


def _npm_root() -> str:
    ran = _run("npm", "root", "--global")
    return (ran.stdout or "").strip() if ran.returncode == 0 else ""


def _from_npm() -> bool:
    root = _npm_root()
    return bool(root) and (Path(root) / "@openai" / "codex").is_dir()


def _processes(image: str) -> list[str]:
    """Executable paths of the running programs (Windows; elsewhere a running program can be replaced)."""
    if not WINDOWS:
        return []
    command = ("powershell", "-NoProfile", "-Command",
               "ConvertTo-Json -Compress @(Get-CimInstance Win32_Process -Filter "
               f"\"Name='{image}'\" -ErrorAction Stop | ForEach-Object {{ [string]$_.ExecutablePath }})")
    ran = _run(*command)
    if ran.returncode:
        raise OSError("could not list the running programs")
    try:
        data = json.loads((ran.stdout or "").strip() or "[]")
    except ValueError:
        raise OSError("could not list the running programs") from None
    if isinstance(data, str):
        return [data] if data else []
    if isinstance(data, list):
        return [str(item) for item in data if item]
    return []


def _codex_in_use() -> bool:
    executables = _processes("codex.exe")
    if not executables:
        return False
    root = _npm_root()
    return bool(root) and any(path_inside(exe, root) for exe in executables)


def _npm_install_codex(version: str) -> bool:
    return _run("npm", "install", "--global", f"{CODEX_PACKAGE}@{version}", timeout=600).returncode == 0


def _codex_works(version: str) -> bool:
    try:
        return _exe_version("codex") == _stable_version(version) and _run("codex", "login", "status").returncode == 0
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return False


def _codex_probe(check: bool) -> dict:
    try:
        installed = _exe_version("codex")
        if not installed:
            return {"state": "error", "message": "could not read the installed version"}
        latest_run = _run("npm", "view", CODEX_PACKAGE, "version")
        latest = _stable_version(latest_run.stdout) if latest_run.returncode == 0 else None
        if not latest:
            return {"state": "error", "message": "could not read the latest version"}
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return _probe_error(exc)
    now, new = _version_text(installed), _version_text(latest)
    out = {"installed": now, "latest": new}
    if latest <= installed:
        return {**out, "state": "current", "message": f"Codex {now} is the latest version"}
    if latest[0] != installed[0]:
        return {**out, "state": "major",
                "message": f"Codex {new} is a new major version: check that AiDW supports it, "
                           f"then `npm install --global {CODEX_PACKAGE}@{new}`"}
    try:
        from_npm = _from_npm()
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return {**out, "state": "error", "message": _short_error(exc)}
    if not from_npm:
        return {**out, "state": "available",
                "message": f"Codex {now} → {new} available: run `codex update`"}
    if check:
        return {**out, "state": "available", "message": f"Codex {now} → {new} available"}
    try:
        in_use = _codex_in_use()
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return {**out, "state": "error", "message": _short_error(exc)}
    if in_use:
        return {**out, "state": "waiting", "message": f"Codex {new} waits: Codex is in use"}
    try:
        if _npm_install_codex(new) and _codex_works(new):
            return {**out, "installed": new, "state": "updated", "message": f"Codex updated: {now} → {new}"}
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        back = _npm_install_codex(now) and _codex_works(now)
    except (OSError, subprocess.TimeoutExpired):
        back = False
    message = f"Codex {new} did not install or did not answer; " + (
        f"back to {now}" if back else f"going back failed: run `npm install --global {CODEX_PACKAGE}@{now}`")
    return {**out, "state": "error", "message": message}


def _atomic_copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    try:
        shutil.copy2(source, temp)
        os.replace(temp, target)
    except OSError:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _backup_agy(exe: Path) -> None:
    _atomic_copy(exe, AGY_PREVIOUS)


def _restore_agy(exe: Path) -> bool:
    temp = exe.with_name(f"{exe.name}.{os.getpid()}.restore")
    try:
        shutil.copy2(AGY_PREVIOUS, temp)
        os.replace(temp, exe)
        return True
    except OSError:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def _remove_agy_backup() -> None:
    try:
        AGY_PREVIOUS.unlink(missing_ok=True)
    except OSError:
        pass


def _agy_in_use() -> bool:
    return bool(_processes("agy.exe"))


def _agy_probe(check: bool) -> dict:
    try:
        installed = _exe_version("agy")
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return _probe_error(exc)
    if not installed:
        return {"state": "error", "message": "could not read the installed version"}
    now = _version_text(installed)
    if check:
        return {"installed": now, "latest": "", "state": "unknown",
                "message": f"Antigravity {now}: latest version unknown"}
    exe = shutil.which("agy")
    if not exe:
        return {"state": "error", "message": "command not found"}
    out = {"installed": now, "latest": ""}
    try:
        in_use = _agy_in_use()
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return {**out, "state": "error", "message": _short_error(exc)}
    if in_use:
        return {**out, "state": "waiting", "message": "Antigravity update waits: Antigravity is in use"}
    try:
        _backup_agy(Path(exe))
    except OSError:
        return {**out, "state": "error", "message": "could not back up the executable"}
    updated = None
    try:
        ran = _run("agy", "update", timeout=600)
        if ran.returncode == 0:
            updated = _exe_version("agy")
        if updated is not None:
            models = _run("agy", "models")
            ok = models.returncode == 0
        else:
            ok = False
    except (OSError, subprocess.TimeoutExpired, ValueError):
        updated, ok = None, False
    if not ok or updated is None:
        restored = _restore_agy(Path(exe))
        if restored:
            _remove_agy_backup()
        message = "Antigravity update failed; " + (
            f"back to {now}" if restored else "could not restore the previous executable")
        return {**out, "state": "error", "message": message}
    _remove_agy_backup()
    new = _version_text(updated)
    if new != now:
        return {"installed": new, "latest": "", "state": "updated",
                "message": f"Antigravity updated: {now} → {new}"}
    return {"installed": now, "latest": "", "state": "current", "message": f"Antigravity {now} is current"}


def _probe(name: str, action: str) -> dict:
    if name == "claude":
        return _claude_probe()
    if name == "opencode":
        return _opencode_probe(action == "check")
    if name == "codex":
        return _codex_probe(action == "check")
    return _agy_probe(action == "check")


def _compose(previous: dict, version: dict, families: list[dict], new_models: list[dict]) -> dict:
    state = version.get("state") if version.get("state") in STATES else "error"
    installed = version.get("installed") or previous.get("installed", "")
    latest = version.get("latest")
    if not latest:
        latest = previous.get("latest", "") if state in ("error", "waiting") else ""
    return {
        "installed": str(installed or ""),
        "latest": str(latest or ""),
        "state": state,
        "message": str(version.get("message", "")),
        "at": _now().isoformat(timespec="seconds"),
        "families": families,
        "new_models": new_models,
    }


def _compose_models(previous: dict, families: list[dict], new_models: list[dict]) -> dict:
    state = previous.get("state") if previous.get("state") in STATES else "unknown"
    return {
        "installed": str(previous.get("installed", "") or ""),
        "latest": str(previous.get("latest", "") or ""),
        "state": state,
        "message": str(previous.get("message", "") or ""),
        "at": str(previous.get("at", "") or _now().isoformat(timespec="seconds")),
        "families": families,
        "new_models": new_models,
    }


def _error_entry(previous: dict, exc: BaseException) -> dict:
    families = [dict(item) for item in previous.get("families", []) if isinstance(item, dict)] \
        if isinstance(previous.get("families"), list) else []
    new_models = _prune_new(previous.get("new_models"), _today())
    return {
        "installed": str(previous.get("installed", "") or ""),
        "latest": str(previous.get("latest", "") or ""),
        "state": "error",
        "message": _short_error(exc),
        "at": _now().isoformat(timespec="seconds"),
        "families": families,
        "new_models": new_models,
    }


def _run_provider(name: str, action: str, previous: dict) -> dict:
    if not _acquire_lock(name):
        return {"state": "waiting", "message": "another update is running"}
    try:
        families, new_models = _families_for(name, previous)
        if action == "models":
            entry = _compose_models(previous, families, new_models)
        else:
            entry = _compose(previous, _probe(name, action), families, new_models)
        _save_provider(name, entry)
        return entry
    finally:
        _release_lock(name)


def _cli_available(name: str) -> bool:
    return bool(shutil.which(PROVIDERS[name]["cli"]))


def _schtasks_error(ran) -> str:
    return ((ran.stderr or ran.stdout or "").strip() or "schtasks failed")[:200]


def is_scheduled() -> bool:
    if not WINDOWS:
        return False
    try:
        return _run("schtasks", "/Query", "/TN", TASK).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _schedule(on: bool) -> str:
    if not WINDOWS:
        return ("scheduling is only for Windows: add `aidw.py updates run` to cron every 4 hours" if on
                else "scheduling is only for Windows: remove the cron entry for `aidw.py updates run`")
    if on:
        python = Path(sys.executable).with_name("pythonw.exe")
        action = f'"{python if python.is_file() else sys.executable}" "{ROOT / "aidw.py"}" updates run'
        try:
            created = _run("schtasks", "/Create", "/F", "/TN", TASK, "/SC", "HOURLY", "/MO", str(EVERY_HOURS),
                           "/TR", action)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return _short_error(exc)
        if created.returncode != 0:
            return _schtasks_error(created)
        try:
            _run("schtasks", "/Delete", "/F", "/TN", LEGACY_TASK)
        except (OSError, subprocess.TimeoutExpired):
            pass
        return ""
    error = ""
    try:
        removed = _run("schtasks", "/Delete", "/F", "/TN", TASK)
        if removed.returncode != 0:
            error = _schtasks_error(removed)
    except (OSError, subprocess.TimeoutExpired) as exc:
        error = _short_error(exc)
    try:
        _run("schtasks", "/Delete", "/F", "/TN", LEGACY_TASK)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return error


def _format_entry(name: str, entry: dict, action: str | None) -> str:
    label = PROVIDERS[name]["label"]
    state = str(entry.get("state", "unknown"))
    message = str(entry.get("message", ""))
    if action == "models" or not message:
        families = entry.get("families") if isinstance(entry.get("families"), list) else []
        new = entry.get("new_models") if isinstance(entry.get("new_models"), list) else []
        message = f"{len(families)} model families" + (f", {len(new)} new" if new else "")
    return f"  {label:<12} {state:<10} {message}".rstrip()


def _emit(providers: dict, error: str, action: str | None, as_json: bool) -> None:
    if as_json:
        _write(json.dumps({"providers": providers, "error": error}, ensure_ascii=False))
        return
    if error:
        _write(f"[error] {error}")
    for name, entry in providers.items():
        if isinstance(entry, dict):
            _write(_format_entry(name, entry, action))
    if not error and not providers:
        _write("no provider update results yet" if action is None else "no provider CLI found in PATH")


def updates_command(action: str | None, name: str = "", as_json: bool = False) -> int:
    name = name or ""
    if name and name not in PROVIDERS:
        error = f"unknown provider {name!r} (valid: {', '.join(PROVIDERS)})"
        _emit({}, error, action, as_json)
        return 1
    if action is None:
        providers = _cache_providers(read_updates())
        if name:
            providers = {name: providers[name]} if name in providers else {}
        _emit(providers, "", None, as_json)
        return 0
    if action in ("schedule", "unschedule"):
        error = _schedule(action == "schedule")
        if as_json:
            _emit(_cache_providers(read_updates()), error, action, True)
        elif error:
            _write(f"[error] {error}")
        else:
            _write("[ok] checks every 4 h" if action == "schedule" else "[ok] schedule removed")
        return 1 if error else 0
    if action not in ("check", "run", "models"):
        error = f"unknown action {action!r}"
        _emit({}, error, action, as_json)
        return 2
    if name and not _cli_available(name):
        error = f"{PROVIDERS[name]['label']} is not installed: {PROVIDERS[name]['cli']} not found in PATH"
        _emit({}, error, action, as_json)
        return 1
    selected = [name] if name else [item for item in PROVIDERS if _cli_available(item)]
    previous_cache = _cache_providers(read_updates())
    results = {}
    for provider in selected:
        previous = previous_cache.get(provider) if isinstance(previous_cache.get(provider), dict) else {}
        try:
            results[provider] = _run_provider(provider, action, previous)
        except Exception as exc:
            entry = _error_entry(previous, exc)
            try:
                _save_provider(provider, entry)
            except Exception:
                pass
            results[provider] = entry
    _emit(results, "", action, as_json)
    failed = action in ("check", "run") and any(entry.get("state") == "error" for entry in results.values())
    return 1 if failed else 0
