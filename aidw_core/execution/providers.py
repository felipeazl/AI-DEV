"""Headless provider adapters and delegation."""

from __future__ import annotations

import time
import subprocess
import shutil
import tempfile
import re
import os
import json
from datetime import datetime
import argparse
from aidw_core.execution import provider_updates
from aidw_core.execution.opencode import run_opencode
from aidw_core.execution.contracts import contract_error
from aidw_core.execution.task_headers import task_headers
from aidw_core.execution.live import (
    LiveRun, agy_tokens, antigravity_live_event, codex_live_event, run_streaming,
)
from pathlib import Path
from datetime import date

from aidw_core.config.agents import attach_variants, resolve
from aidw_core.config.base import slugify
from aidw_core.config.catalog import resolve_provider_models
from aidw_core.config.context_data import (
    agent_definition, available_skills, claude_agents_file, code_dirs, load_context,
)
from aidw_core.config.serialization import toml_value
from aidw_core.routing.config import escalate_after, load_routing
from aidw_core.infra.guard import guard_check, guard_snapshot, snapshot_file
from aidw_core.execution.metrics import append_delivery_usage, append_metrics, claude_limits, codex_limits
from aidw_core.routing.models import EFFORTS
from aidw_core.config.paths import (
    ROOT,
    ROOT_CLAUDE_MD_EXCLUDE,
)
from aidw_core.config.defaults import (
    DEFAULT_AGENTS,
    ORCHESTRATOR,
    READ_ONLY_ROLES,
    RUN_PROFILE,
)
from aidw_core.installation.render_mcp import codex_mcp_table, mcp_for_role, resolve_mcp
from aidw_core.infra.report import Report, header, model_tag, rel
from aidw_core.routing.state import load_demand_routes, record_worker_run, route_for


def debug_dump(demand: Path, name: str, cmd: list[str], proc: subprocess.CompletedProcess) -> None:
    """With AIDW_DEBUG=1, saves the command, the stdout (events) and the stderr of the run in the demand."""
    if not os.environ.get("AIDW_DEBUG"):
        return
    stamp = datetime.now().strftime("%H%M%S")
    (demand / f"debug-{name}-{stamp}.log").write_text(
        "CMD: " + json.dumps(cmd, ensure_ascii=False) + "\n\n--- STDOUT ---\n" + (proc.stdout or "")
        + "\n--- STDERR ---\n" + (proc.stderr or ""), encoding="utf-8", newline="\n")


READ_ONLY_NOTE = ("You cannot write files. Put the full report in your final answer, before the final JSON; the "
                  "harness saves it, so leave file fields such as `report_file` or `review_file` null. Cite the original "
                  "page URL, never a search-redirect link (vertexaisearch.cloud.google.com).")

AGY_SETTINGS = '{"permissions":{"deny":["write_file(*)","command(*)"]}}'

QUOTA_RE = re.compile(r"\b(?:quota|rate[\s_-]?limit\w*|usage\s+limit|limit\s+(?:reached|exceeded)|too\s+many\s+requests|"
                      r"429|insufficient[\s_-]?quota|credits?\s+(?:exhausted|depleted))\b", re.I)
LOGIN_RE = re.compile(r"\b(?:log\s?in|sign\s?in|not\s+logged\s+in|unauthenticated|unauthori[sz]ed|authenticat\w+|401|"
                      r"session\s+expired|token\s+expired)\b", re.I)


def failure_reason(*texts: str) -> str:
    """Ours for a failed run: `quota`, `login` or `error`, from what the CLI answered."""
    text = re.sub(r"_+", " ", " ".join(str(t) for t in texts if t))
    if not text.strip():
        return "error"
    if QUOTA_RE.search(text):
        return "quota"
    if LOGIN_RE.search(text):
        return "login"
    return "error"


CODEX_READ_ONLY_ROLES = tuple(role for role in READ_ONLY_ROLES if role not in ("qa", "documenter"))
ANTIGRAVITY_ROLES = tuple(role for role in READ_ONLY_ROLES if role not in ("qa", "documenter"))


def with_read_only_note(role: str, prompt: str) -> str:
    return f"{prompt}\n\n{READ_ONLY_NOTE}" if role in CODEX_READ_ONLY_ROLES else prompt


def provider_key(name: str | None) -> str:
    """Internal adapter name: the public `antigravity` is the `gemini` adapter."""
    key = str(name or "").strip().lower()
    return "gemini" if key == "antigravity" else key


def public_provider(key: str | None) -> str:
    key = str(key or "").strip().lower()
    return "antigravity" if key == "gemini" else key


def _json_line(line: str) -> dict | None:
    try:
        event = json.loads(line)
    except (ValueError, TypeError):
        return None
    return event if isinstance(event, dict) else None


def pid_alive(pid: int) -> bool:
    """True when the process exists. On Windows `os.kill(pid, 0)` would end the process, so use the Win32 API."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # access denied: it exists
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _lock_part(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text)).strip("._")[:80] or "x"


def run_lock_path(demand: Path, agent: str, label: str) -> Path:
    return Path(demand) / f".lock-{_lock_part(agent)}-{_lock_part(label)}"


LOCK_PID_WAIT = 2.0  # seconds given to the owner of a lock that exists but has no PID yet


def _read_lock_pid(path: Path) -> int | None:
    try:
        head = path.read_text(encoding="utf-8").strip().split()
        return int(head[0]) if head else None
    except (OSError, ValueError):
        return None


def _wait_lock_pid(path: Path) -> int | None:
    """The PID is written an instant after the file is created: an empty lock is only dead after LOCK_PID_WAIT."""
    end = time.monotonic() + LOCK_PID_WAIT
    while (pid := _read_lock_pid(path)) is None and path.exists() and time.monotonic() < end:
        time.sleep(0.05)
    return pid


def acquire_run_lock(demand: Path, agent: str, label: str) -> tuple[Path | None, int | None]:
    """Creates the demand/agent/label lock with O_EXCL and its PID. A lock whose process died is taken over."""
    path = run_lock_path(demand, agent, label)
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(3):
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            pid = _wait_lock_pid(path)
            if pid is not None and pid_alive(pid):
                return None, pid
            try:
                path.unlink()
            except FileNotFoundError:
                continue
            except OSError:
                pid = _read_lock_pid(path)
                if pid is not None and pid_alive(pid):
                    return None, pid
                return None, pid
            continue
        except OSError:
            return None, _read_lock_pid(path)
        try:
            os.write(fd, str(os.getpid()).encode("ascii"))
        finally:
            os.close(fd)
        return path, None
    return None, _read_lock_pid(path)


def release_run_lock(path: Path | None) -> None:
    if path is None:
        return
    for _ in range(20):  # Windows refuses the delete while another run reads the PID
        try:
            path.unlink(missing_ok=True)
            return
        except OSError:
            time.sleep(0.05)


# ---------------------------------------------------------------------------
# Provider adapters for the cross-provider executor outside T3
# ---------------------------------------------------------------------------

def build_claude_cmd(a: dict, role: str, model: dict, effort: str, prompt: str, args, ctx, cfg, servers,
                     exe: str | None = None) -> tuple[list[str], str, Path | None]:
    settings = {"claudeMdExcludes": [ROOT_CLAUDE_MD_EXCLUDE]}
    profile = RUN_PROFILE.get(role, {})
    cmd = [exe or shutil.which("claude") or "claude", "-p", "--agents", str(claude_agents_file(ctx)),
           "--agent", a["name"], "--model", model["model_id"], "--output-format", "stream-json", "--verbose",
           "--settings", json.dumps(settings),
           "--permission-mode", profile.get("claude_mode", "default"),
           "--max-turns", str(getattr(args, "max_turns", None) or profile.get("max_turns", 40))]
    if effort:
        cmd += ["--effort", effort]
    if role in READ_ONLY_ROLES:
        cmd += ["--disallowedTools", "Edit,Write,MultiEdit,NotebookEdit"]
    task_path = getattr(args, "task", None)
    if task_path:
        try:
            headers = task_headers(Path(task_path).read_text(encoding="utf-8"))
        except (OSError, UnicodeError):
            headers = {}
        if headers.get("AiDW-MCP") == ["AiDW-MCP: none"]:
            cmd.append("--strict-mcp-config")
    return cmd, prompt, None


def parse_claude_output(stdout: str, stderr: str, returncode: int, duration_s: int,
                        last_file: Path | None = None) -> dict:
    events = []
    for line in stdout.splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    data = next((e for e in reversed(events) if e.get("type") == "result"), None)
    if data is None:
        return {"ok": False, "error": "claude output has no result event", "stderr": stderr[-1500:],
                "stdout": stdout[-800:]}
    u = data.get("usage", {})
    return {
        "ok": not data.get("is_error"), "text": data.get("result") or "", "raw": data,
        "turns": data.get("num_turns", 0),
        "duration_s": round(data.get("duration_ms", duration_s * 1000) / 1000),
        "tokens_in": u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
                     + u.get("cache_read_input_tokens", 0),
        "tokens_out": u.get("output_tokens", 0), "cost_usd": data.get("total_cost_usd", 0.0),
        "denials": [d.get("tool_name", "?") + (f": {json.dumps(d.get('tool_input'), ensure_ascii=False)[:200]}"
                                               if d.get("tool_input") else "")
                    for d in data.get("permission_denials", [])],
        "session": data.get("session_id"), "limits": claude_limits(events),
    }


def run_claude(a: dict, role: str, model: dict, effort: str, prompt: str, args, ctx, cfg=None, servers=None) -> dict:
    cmd, stdin, _ = build_claude_cmd(a, role, model, effort, prompt, args, ctx, cfg or {}, servers or {})
    started = time.time()
    proc = subprocess.run(cmd, input=stdin, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=args.timeout)
    duration = round(time.time() - started)
    debug_dump(Path(args.demand).resolve(), a["name"], cmd, proc)
    return parse_claude_output(proc.stdout, proc.stderr, proc.returncode, duration)


# git turns a push to any of these into an address that does not exist: the worker never publishes.
PUSH_BLOCKED = ("https://", "http://", "ssh://", "git@", "file://")


def codex_git_env(cfg: dict, ctx: dict | None, worktree: Path | None = None) -> dict[str, str]:
    """The Codex sandbox on Windows runs commands under another identity and git refuses the
    repositories ("dubious ownership"). Allows safe.directory only for the AiDW and project folders,
    and only in the Codex commands (GIT_CONFIG_* variables, without touching .gitconfig)."""
    dirs = [ROOT.as_posix(), *code_dirs(cfg, ctx)]
    values = [d.rstrip("/") + "/*" for d in dirs] + [ROOT.as_posix()] + ([worktree.as_posix()] if worktree else [])
    pairs = [("safe.directory", v) for v in values]
    pairs += [("url.aidw-push-blocked://.pushInsteadOf", prefix) for prefix in PUSH_BLOCKED]
    env = {"GIT_CONFIG_COUNT": str(len(pairs))}
    for i, (key, value) in enumerate(pairs):
        env[f"GIT_CONFIG_KEY_{i}"] = key
        env[f"GIT_CONFIG_VALUE_{i}"] = value
    return env


def codex_role_overrides(role: str, ctx: dict | None, servers: dict) -> list[str]:
    """Codex -c: the role's MCPs on, the others off, tools blocked by the context."""
    out = []
    mine = mcp_for_role(servers, role)
    for key, s in servers.items():
        if key in mine:
            out += ["-c", f"mcp_servers.{key}={toml_value(codex_mcp_table(s))}"]
    blocked: dict[str, list[str]] = {}
    ctx_agent = ctx.get("agents", {}).get(role, {}) if ctx else {}
    for t in ctx_agent.get("disallowed_tools", []):
        m = re.fullmatch(r"mcp__([^_]+(?:_[^_]+)*?)__(.+)", t)
        if m:
            blocked.setdefault(m.group(1), []).append(m.group(2))
    for server, tools in blocked.items():
        out += ["-c", f"mcp_servers.{server}.disabled_tools={toml_value(tools)}"]
    return out


def _codex_cwd(role: str, args) -> Path:
    if role == "documenter":
        return Path(args.demand).resolve()
    return Path(args.worktree).resolve() if getattr(args, "worktree", None) else ROOT


def build_codex_cmd(a: dict, role: str, model: dict, effort: str, prompt: str, args, ctx, cfg, servers,
                    exe: str | None = None) -> tuple[list[str], str, Path | None]:
    profile = RUN_PROFILE.get(role, {})
    definition = agent_definition(ctx, a["name"]).read_text(encoding="utf-8")
    last = Path(args.demand).resolve() / f".last-{a['name']}-{os.getpid()}.txt"
    sandbox = "read-only" if role in CODEX_READ_ONLY_ROLES else "workspace-write"
    cwd = _codex_cwd(role, args)
    cmd = [exe or shutil.which("codex") or "codex", "exec", "-m", model["model_id"], "-c", "project_doc_max_bytes=0",
           "-c", 'approval_policy="never"', "-s", sandbox, "-C", str(cwd), "--skip-git-repo-check", "--ephemeral",
           "--json", "-o", str(last)]
    if effort:
        cmd += ["-c", f'model_reasoning_effort="{effort}"']
    if sandbox == "workspace-write":
        if profile.get("network"):
            cmd += ["-c", "sandbox_workspace_write.network_access=true"]
        # The working folder (-C) and the demand folder, never the other projects.
        demand = Path(args.demand).resolve()
        if demand.is_dir():
            cmd += ["--add-dir", str(demand)]
    cmd += codex_role_overrides(role, ctx, servers)
    env = {**({k: str(v) for k, v in ctx.get("env", {}).items()} if ctx else {}),
           **codex_git_env(cfg, ctx, Path(args.worktree).resolve() if getattr(args, "worktree", None) else None)}
    for k, v in env.items():
        cmd += ["-c", f"shell_environment_policy.set.{k}={toml_value(v)}"]
    cmd.append("-")
    stdin = (f"# Agent definition\n\nThese are your standing instructions for this whole session.\n\n"
             f"{definition}\n\n# Task\n\n{with_read_only_note(role, prompt)}")
    return cmd, stdin, last


def parse_codex_output(stdout: str, stderr: str, returncode: int, duration_s: int,
                       last_file: Path | None = None) -> dict:
    tokens_in = tokens_out = turns = 0
    thread, failed, messages = None, None, []
    for line in stdout.splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("type") == "thread.started":
            thread = e.get("thread_id")
        elif e.get("type") == "turn.completed":
            turns += 1
            u = e.get("usage") or {}
            tokens_in += u.get("input_tokens", 0)
            tokens_out += u.get("output_tokens", 0) + u.get("reasoning_output_tokens", 0)
        elif e.get("type") in ("turn.failed", "error"):
            failed = (e.get("error") or {}).get("message") or e.get("message") or json.dumps(e)[:300]
        elif (e.get("item") or {}).get("type") == "agent_message":
            messages.append(e["item"].get("text", ""))
    text = last_file.read_text(encoding="utf-8") if last_file and last_file.exists() else (messages[-1] if messages else "")
    if last_file:
        last_file.unlink(missing_ok=True)
    denials = list(dict.fromkeys(m.group(1) for m in re.finditer(r'Rejected\(\\?"(.+?)\\?"\)', stderr)))
    if not text and (failed or returncode != 0):
        return {"ok": False, "error": failed or f"codex exec exited with code {returncode}",
                "reason": failure_reason(str(failed or stderr)), "stderr": stderr[-1500:]}
    return {"ok": returncode == 0 and not failed, "text": text, "raw": {"thread_id": thread,
            "returncode": returncode, "error": failed, "stderr_tail": stderr[-4000:]},
            "turns": turns, "duration_s": duration_s,
            "tokens_in": tokens_in, "tokens_out": tokens_out, "cost_usd": None, "denials": denials,
            "session": thread, "limits": codex_limits()}


CODEX_START_WAIT = 180.0  # seconds a run waits for the previous Codex to get its sandbox ready


def codex_start_turn(on_wait=None, folder: Path | None = None) -> Path | None:
    """On Windows, Codex prepares its sandbox on the first command, and runs that do it together fail
    (`orchestrator_helper_incomplete`). One run at a time on the machine goes through that point; the
    others wait here. None when nobody has to wait (other systems) or the wait is over."""
    if os.name != "nt" and folder is None:
        return None
    end = time.monotonic() + CODEX_START_WAIT
    while True:
        lock, _ = acquire_run_lock(folder or Path(tempfile.gettempdir()), "aidw-codex", "start")
        if lock or time.monotonic() >= end:
            return lock
        if on_wait:
            on_wait()
        time.sleep(0.5)


def run_codex(a: dict, role: str, model: dict, effort: str, prompt: str, args, ctx, cfg, servers) -> dict:
    provider_updates.wait_for_update("codex")
    cmd, stdin, last = build_codex_cmd(a, role, model, effort, prompt, args, ctx, cfg, servers)
    demand = Path(args.demand).resolve()
    cwd = _codex_cwd(role, args)
    demand.mkdir(parents=True, exist_ok=True)
    live = LiveRun(demand, {"provider": "codex", "agent": a["name"], "display": a.get("display") or a["name"],
                            "label": getattr(args, "label", None) or Path(args.task).stem,
                            "model_id": model["model_id"], "effort": effort or ""})

    turn: list[Path | None] = [None]

    def free_turn() -> None:
        release_run_lock(turn[0])
        turn[0] = None

    def on_line(line: str) -> None:
        event = _json_line(line)
        if event:
            if event.get("type") == "item.completed" and (event.get("item") or {}).get("type") == "command_execution":
                free_turn()
            action, tokens = codex_live_event(event)
            live.event(action, tokens)

    started = time.monotonic()
    try:
        turn[0] = codex_start_turn(live.save)
        started = time.monotonic()
        stdout, stderr, code = run_streaming(cmd, cwd=cwd, text=stdin, env=dict(os.environ), timeout=args.timeout,
                                             on_line=on_line, on_beat=live.save)
    except OSError as exc:
        if last:
            last.unlink(missing_ok=True)
        return {"ok": False, "error": str(exc)}
    except BaseException:
        if last:
            last.unlink(missing_ok=True)
        raise
    finally:
        free_turn()
        live.close()
    duration = round(time.monotonic() - started)
    debug_dump(demand, a["name"], cmd, subprocess.CompletedProcess(cmd, code, stdout, stderr))
    return parse_codex_output(stdout, stderr, code, duration, last)


def build_gemini_cmd(a: dict, role: str, model: dict, effort: str, prompt: str, args, ctx, cfg, servers,
                     exe: str | None = None) -> tuple[list[str], str, Path | None]:
    """Antigravity (`agy`) read-only CLI. Definition and task go in a demand temp file (Windows command-line limit);
    returns (command, file content, temp file path). The instruction only tells the CLI to read and run that file."""
    if role not in ANTIGRAVITY_ROLES:
        raise ValueError(f"antigravity only runs read-only roles ({', '.join(ANTIGRAVITY_ROLES)}): {role} is not allowed")
    demand = Path(args.demand).resolve()
    prompt_file = demand / f".prompt-{a['name']}-{os.getpid()}.md"
    definition = agent_definition(ctx, a["name"]).read_text(encoding="utf-8")
    task_path = getattr(args, "task", None)
    task_text = Path(task_path).read_text(encoding="utf-8") if task_path and Path(task_path).is_file() else ""
    content = (f"# Agent definition\n\n{definition}\n\n# Task\n\n{with_read_only_note(role, prompt)}\n\n{task_text}")
    instruction = f"Read the file `{prompt_file.as_posix()}` and execute it."
    cmd = [exe or shutil.which("agy") or "agy", "--model", model["model_id"], "--output-format", "stream-json",
           "--print-timeout", f"{args.timeout}s", "--settings", AGY_SETTINGS]
    worktree = getattr(args, "worktree", None)
    if worktree:
        cmd += ["--add-dir", str(Path(worktree).resolve())]
    cmd.append(f"-p={instruction}")
    return cmd, content, prompt_file


def parse_gemini_output(stdout: str, stderr: str, returncode: int, duration_s: int,
                        last_file: Path | None = None) -> dict:
    """Antigravity `stream-json`: step updates carry progress; the last `result` carries status, answer and usage."""
    events = [e for line in stdout.splitlines() if (e := _json_line(line))]
    result, step_in, step_out, turns = None, 0, 0, 0
    for event in events:
        if event.get("event") == "step_update":
            step = event.get("step_update") or {}
            if step.get("step_type") == "agent_response" and step.get("state") == "DONE":
                step_tokens_in, step_tokens_out = agy_tokens(step.get("usage"))
                step_in += step_tokens_in
                step_out += step_tokens_out
                turns += 1
        elif event.get("event") == "result" and isinstance(event.get("result"), dict):
            result = event["result"]
    if result is None:
        return {"ok": False, "error": f"antigravity output has no result event (exit {returncode})",
                "reason": failure_reason(stderr)}
    status = str(result.get("status") or "")
    if status.upper() != "SUCCESS" or returncode != 0:
        reason = failure_reason(status, str(result.get("error") or ""), str(result.get("response") or ""), stderr)
        detail = {"quota": "quota limit", "login": "login required"}.get(reason, "unsuccessful status")
        return {"ok": False, "error": f"antigravity failed: {detail} (exit {returncode})", "reason": reason}
    usage = result.get("usage")
    if isinstance(usage, dict) and any(k in usage for k in ("input_tokens", "output_tokens", "cache_read_tokens")):
        tokens_in, tokens_out = agy_tokens(usage)
    else:
        tokens_in, tokens_out = step_in, step_out
    response = result.get("response")
    text = response if isinstance(response, str) else ("" if response is None else str(response))
    denied_actions = result.get("denied_actions")
    denials = []
    if isinstance(denied_actions, list):
        denials = [d if isinstance(d, str) else json.dumps(d, ensure_ascii=False)[:200] for d in denied_actions]
    return {"ok": True, "text": text, "raw": {"status": status}, "turns": max(turns, 1), "duration_s": duration_s,
            "tokens_in": tokens_in, "tokens_out": tokens_out, "cost_usd": None, "denials": denials,
            "session": result.get("session_id"), "limits": "—"}


def run_gemini(a: dict, role: str, model: dict, effort: str, prompt: str, args, ctx, cfg, servers) -> dict:
    if role not in ANTIGRAVITY_ROLES:
        return {"ok": False, "reason": "error",
                "error": f"antigravity only runs read-only roles ({', '.join(ANTIGRAVITY_ROLES)}): {role} is not allowed"}
    provider_updates.wait_for_update("antigravity")
    demand = Path(args.demand).resolve()
    demand.mkdir(parents=True, exist_ok=True)
    cmd, content, prompt_file = build_gemini_cmd(a, role, model, effort, prompt, args, ctx, cfg, servers)
    live = LiveRun(demand, {"provider": "antigravity", "agent": a["name"],
                            "display": a.get("display") or a["name"],
                            "label": getattr(args, "label", None) or Path(args.task).stem,
                            "model_id": model["model_id"], "effort": effort or ""})

    def on_line(line: str) -> None:
        event = _json_line(line)
        if event:
            action, tokens = antigravity_live_event(event)
            live.event(action, tokens)

    started = time.monotonic()
    try:
        prompt_file.write_text(content, encoding="utf-8", newline="\n")
        stdout, stderr, code = run_streaming(cmd, cwd=demand, text="", env=dict(os.environ), timeout=args.timeout,
                                             on_line=on_line, on_beat=live.save)
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        try:
            prompt_file.unlink(missing_ok=True)
        except OSError:
            pass
        live.close()
    duration = round(time.monotonic() - started)
    debug_dump(demand, a["name"], cmd, subprocess.CompletedProcess(cmd, code, stdout, stderr))
    return parse_gemini_output(stdout, stderr, code, duration)


build_antigravity_cmd = build_gemini_cmd
parse_antigravity_output = parse_gemini_output
run_antigravity = run_gemini


# Uniform provider adapter registry: discovery, command builder, parser, executor, install.


def delegate(cfg: dict, catalog: dict, args: argparse.Namespace) -> int:
    rep = Report(quiet=True)
    ctx = load_context(cfg, rep)
    skills = available_skills(ctx, rep)
    resolved = resolve(cfg, catalog, ctx, skills, rep)
    routing = load_routing(rep, ctx)
    servers = resolve_mcp(cfg, rep)

    by_name = {a["name"]: r for r, a in resolved.items()}
    role = args.agent if args.agent in resolved else by_name.get(slugify(args.agent))
    a = resolved.get(role) if role else None
    if a is None or role == ORCHESTRATOR or not a["enabled"]:
        valid = ", ".join(x["name"] for r, x in resolved.items() if r != ORCHESTRATOR and x["enabled"])
        rep.error(f"agent {args.agent!r} does not exist, is disabled or is the orchestrator (valid: {valid})")
    task, demand = Path(args.task).resolve(), Path(args.demand).resolve()
    delivery = getattr(args, "delivery", None) or ""
    second_opinion = bool(getattr(args, "second_opinion", False))
    if second_opinion and role != "reviewer":
        rep.error("--second-opinion is only for the reviewer role")
    route_role = "reviewer:second-opinion" if second_opinion else role
    active_route = route_for(demand, route_role, delivery) if role else {}
    if second_opinion and role == "reviewer" and not active_route:
        rep.error("Run route --role reviewer --second-opinion for this delivery first")
    elif role and delivery and not active_route and not getattr(args, "provider", None) \
            and load_demand_routes(demand).get("history"):
        # never fall back in silence to the chat's provider: it is another model, with another cost
        rep.error(f"no route saved for {role} on delivery {delivery}: run route --role {role} --delivery {delivery} "
                  "first, or pass --provider")
    requested_provider = (getattr(args, "provider", None) or active_route.get("provider")
                          or cfg["provider"]["name"]).strip().lower()
    provider = provider_key(requested_provider)
    pub_provider = public_provider(provider)
    route_provider = provider_key(active_route.get("provider") or "")
    if provider not in ADAPTERS:
        rep.error(f"unsupported executor provider {requested_provider!r} (valid: {', '.join((*ADAPTERS, 'antigravity'))})")

    if provider == "opencode":
        route_model = str(active_route.get("model_id") or "")
        if not route_model.startswith("opencode-go/") or len(route_model) <= len("opencode-go/"):
            rep.error("Expected an OpenCode Go model route")
        if active_route.get("effort") and active_route.get("effort") not in EFFORTS:
            rep.error("Expected a valid OpenCode Go effort route")
        if active_route.get("method") != "cli" or route_provider != provider:
            rep.error("Run route with OpenCode as the provider for this role first")
        if not args.worktree or not Path(args.worktree).is_dir():
            rep.error("OpenCode requires an explicit existing --worktree")
        if (args.model and args.model != active_route.get("model_id")) or (
                args.effort and args.effort != active_route.get("effort")):
            rep.error("OpenCode must use the routed model and effort")
    if provider == "gemini" and role not in ANTIGRAVITY_ROLES:
        rep.error(f"antigravity only runs read-only roles ({', '.join(ANTIGRAVITY_ROLES)}): {role} is not allowed")
    if provider == "codex" and role in ("coder", "qa"):
        if not getattr(args, "worktree", None) or not Path(args.worktree).is_dir():
            rep.error(f"Codex requires an explicit existing --worktree for writing role {role}")
    attach_variants(resolved, routing, catalog, rep)
    model = a["model"] if a else {}
    req_model = args.model or (active_route.get("model_id") if route_provider == provider else None)
    if a and req_model:
        m = catalog.get(req_model) or next((dict(v, key=k) for k, v in catalog.items()
                                            if v["model_id"] == req_model and v["provider"] == provider), None)
        if m is not None and m["provider"] == provider:
            model = {**m, "key": m.get("key", req_model)}
        elif provider == cfg["provider"]["name"] and args.model:
            rep.error(f"--model {args.model!r} is not a {provider} model of config/models.toml")
        else:
            model = {"key": req_model, "provider": provider, "model_id": req_model,
                     "name": f"{provider.capitalize()} {req_model}", "label": f"{provider} {req_model}",
                     "efforts": list(EFFORTS)}
    elif a and provider not in (cfg["provider"]["name"], "opencode"):  # opencode only runs a routed model
        pm = resolve_provider_models(provider, cfg, catalog, chat_provider=cfg["provider"]["name"])
        tier = DEFAULT_AGENTS.get(role, {}).get("tier", "mid")
        tm = pm["tiers"].get(tier)
        if tm:
            model = {"key": tm["model_id"], "provider": provider, "model_id": tm["model_id"],
                     "name": tm["name"], "label": tm["label"], "efforts": tm["efforts"]}
        else:
            rep.error(f"no resolved {provider} model for tier {tier!r} (pass --model or authenticate {provider})")

    if provider == "opencode" and route_provider == provider and active_route:
        effort = args.effort or (active_route.get("effort") or "")
    else:
        effort = args.effort or (active_route.get("effort") if route_provider == provider else "") \
            or (a["effort"] if a else "")
    if effort and effort not in EFFORTS:
        rep.error(f"invalid --effort {effort!r} (valid: {', '.join(EFFORTS)})")
    if model and not model.get("efforts"):
        effort = ""
    elif model and effort and effort not in model["efforts"]:
        rep.error(f"{model['name']} does not accept effort {effort!r}")
    if not task.is_file():
        rep.error(f"task file does not exist: {task}")
    adapter = ADAPTERS.get(provider)
    if adapter and not shutil.which(adapter["cli"]):
        rep.error(f"CLI `{adapter['cli']}` not found in PATH")
    gen = agent_definition(ctx, a["name"]) if a else None
    if gen and not gen.exists():
        rep.error(f"{rel(gen)} does not exist — run `python aidw.py apply` (or `install`)")
    if provider == "claude" and not claude_agents_file(ctx).exists():
        rep.error(f"{rel(claude_agents_file(ctx))} does not exist — run `python aidw.py apply` (or `install`)")
    if rep.errors:
        print(json.dumps({"state": "environment_blocked", "error": "; ".join(rep.errors)}, ensure_ascii=False))
        return 2

    shown = {**a, "model": model}
    head = header(shown, effort)
    label = args.label or (task.stem + (f"-{pub_provider}" if second_opinion else ""))
    args.label = label
    effort_txt = f"effort **{effort}**" if effort else "no effort setting"
    wt_path = Path(args.worktree).resolve() if getattr(args, "worktree", None) else None
    wt_line = f" Worktree: `{wt_path.as_posix()}`." if wt_path else ""
    prompt = (f"Model for this task: {model['name']} (`{model_tag(model)}`), {effort_txt}.\n\n"
              f"Your task is in the file `{task.as_posix()}`: read it and execute it. Demand folder: "
              f"`{demand.as_posix()}`.{wt_line} Finish with the JSON of the OUTPUT section of your definition, "
              "with `state`.")
    demand.mkdir(parents=True, exist_ok=True)
    lock_path, other_pid = acquire_run_lock(demand, a["name"], label)
    if lock_path is None:
        print(json.dumps({"state": "environment_blocked",
                          "error": f"already running: {a['name']} {label} (pid {other_pid})"}, ensure_ascii=False))
        return 2
    guard_label = f"exec-{a['name']}-{label}"
    guard_res = None
    try:
        use_guard = bool(wt_path and role in READ_ONLY_ROLES)
        if use_guard:
            guard_snapshot(wt_path, demand, label=guard_label)
        try:
            res = adapter["run"](a, role, model, effort, prompt, args, ctx, cfg, servers)
        except subprocess.TimeoutExpired:
            res = {"ok": False, "error": f"timeout of {args.timeout}s", "reason": "error"}

        guard_res = guard_check(wt_path, demand, label=guard_label) if use_guard else None
        if use_guard:
            snapshot_file(demand, guard_label, wt_path).unlink(missing_ok=True)
        output = final_json(res["text"]) if "text" in res else None
        expected_delivery = (delivery or active_route.get("delivery") or "").strip().upper()
        invalid = (contract_error(role, output, expected_delivery) if "text" in res and res["ok"]
                   and not (guard_res and guard_res.get("changed")) else "")
        if provider in ("opencode", "codex", "gemini"):  # OpenCode escalation and the providers' failures panel
            state = ("implementation_failed" if role == "coder" else "environment_blocked") if invalid else (output or {}).get("state")
            record_worker_run(demand, {
                "role": role, "agent": a["display"], "delivery": active_route.get("delivery") or "",
                "kind": active_route.get("kind") or "default", "provider": pub_provider,
                "model_id": model["model_id"], "label": label, "state": state or "",
                "ok": bool(res["ok"] and not invalid and not (guard_res and guard_res.get("changed")) and state and state != "implementation_failed"),
                **({"error": f"Invalid agent output: {invalid}"} if invalid else
                   {"error": res["error"]} if res.get("error") else {})},
                escalate_after(routing))
        if "text" not in res:
            if guard_res and guard_res.get("changed"):
                print(json.dumps({"state": "agent_wrote", "guard": guard_res, "error": res.get("error")}))
                return 1
            # A run that died brings no usage, but it still counts as a failed run of the delivery.
            append_delivery_usage(demand, {"agent": a["name"], "model": model["model_id"], "label": label,
                                           "state": "failed", "delivery": expected_delivery,
                                           "kind": active_route.get("kind") or "default"})
            reason = res.get("reason") or failure_reason(str(res.get("error") or ""),
                                                         str(res.get("stderr") or ""))
            print(json.dumps({"header": head, "state": "environment_blocked", "agent": a["name"],
                              "provider": pub_provider, "error": res.get("error"), "reason": reason,
                              "stderr": res.get("stderr", ""), "stdout": res.get("stdout", "")},
                             ensure_ascii=False))
            return 1

        base = f"resultado-{a['name']}-{label}"
        (demand / f"{base}.md").write_text(f"{head}\n\n{res['text']}", encoding="utf-8", newline="\n")
        if guard_res and guard_res.get("changed"):
            state = "agent_wrote"
        elif invalid:
            state = "implementation_failed" if role == "coder" else "environment_blocked"
        else:
            state = (output or {}).get("state") or ("implementation_failed" if not res["ok"] else "missing_state")
        row = {"date": date.today().isoformat(), "agent": a["name"], "model": model["model_id"],
               "effort": effort, "label": label, "state": state, "turns": res["turns"],
               "duration_s": res["duration_s"], "tokens_in": res["tokens_in"], "tokens_out": res["tokens_out"],
               "cost_usd": res["cost_usd"], "limits": res["limits"],
               "level": active_route.get("level") or "", "signals": active_route.get("signals") or [],
               "delivery": expected_delivery, "kind": active_route.get("kind") or "default"}
        append_metrics(demand, row)
        cost = f"US$ {res['cost_usd']:.2f}" if res["cost_usd"] is not None else "subscription"
        resumo = " | ".join([f"{a['display']} ({label})", model["name"], f"effort {effort or '—'}",
                             f"{res['tokens_in']:,} input tokens + {res['tokens_out']:,} output",
                             f"{res['duration_s']} s", cost, res["limits"]])
        summary = {"header": head, "resumo": resumo, **row, "provider": pub_provider, "output": None if invalid else output,
                   "result_file": (demand / f"{base}.md").as_posix(), "denials": res["denials"],
                   "session": res["session"], "is_error": (not res["ok"]) or bool(invalid) or bool(guard_res and guard_res.get("changed")),
                   **({"error": f"Invalid agent output: {invalid}"} if invalid else {}),
                   **({"guard": guard_res} if guard_res else {})}
        # The same printed JSON stays on disk: if the chat loses the command output, it reads it from here.
        (demand / f"{base}.json").write_text(json.dumps({**summary, "raw": res["raw"]}, indent=2, ensure_ascii=False),
                                             encoding="utf-8", newline="\n")
        print(json.dumps(summary, ensure_ascii=False))
        return 0 if not summary["is_error"] else 1
    finally:
        release_run_lock(lock_path)


def final_json(text: str) -> dict | None:
    """The agent's final JSON: the top-level object with `state` that ends last
    (inner items, like those of `operations`, do not count)."""
    decoder = json.JSONDecoder()
    found = []
    for m in re.finditer(r"\{", text):
        try:
            obj, end = decoder.raw_decode(text, m.start())
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            found.append((m.start(), end, obj))
    top = [f for f in found if not any(o[0] < f[0] and f[1] <= o[1] for o in found)]
    with_state = [f for f in top if "state" in f[2]]
    pick = (with_state or top)
    return max(pick, key=lambda f: f[1])[2] if pick else None


ADAPTERS: dict[str, dict] = {
    "opencode": {"cli": "opencode", "run": run_opencode, "read_only": "plan"},
    "claude": {"cli": "claude", "build_cmd": build_claude_cmd, "parse_output": parse_claude_output, "run": run_claude,
               "read_only": "disallowedTools"},
    "codex": {"cli": "codex", "build_cmd": build_codex_cmd, "parse_output": parse_codex_output, "run": run_codex,
              "read_only": "sandbox read-only"},
    "gemini": {"cli": "agy", "build_cmd": build_gemini_cmd, "parse_output": parse_gemini_output, "run": run_gemini,
               "read_only": "permissions deny write_file(*) command(*)"},
}
