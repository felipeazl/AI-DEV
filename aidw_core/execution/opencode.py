"""OpenCode Go CLI transport. Keep the native host and checkout unchanged."""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from pathlib import Path
import shutil
import subprocess
import time
import urllib.request

from aidw_core.config.defaults import READ_ONLY_ROLES
from aidw_core.execution.live import LiveRun, action_of, step_tokens, run_streaming
from aidw_core.execution.opencode_update import wait_for_update
from aidw_core.execution.task_headers import task_headers
from aidw_core.installation.render_mcp import opencode_mcp
from aidw_core.installation.render_sections import systems_section
from aidw_core.routing.models import CLI_EFFORTS, resolve_t3_flash_capability

# `Bash(git push *)` → (Bash, git push *): the policies and the context write their rules in Claude's form.
MCP_RULE_RE = re.compile(r"mcp__(.+?)(?:__(.+))?")
# The other skills are the chat's: the board, the pull request, the demand's steps.
WORKER_SKILLS = ("aidw-database-safe", "aidw-verify-premise")
WORKER_NOTE = """You are running as a CLI worker, with no screen and nobody to answer you. This wins over what your
definition says about tools:

- MCP servers you have: {servers}. You have no others: the board (Azure DevOps) and Figma are the chat's. Do not reach
  them by script or API either; use the demand folder's files and, when something is missing, say so in your result.
- There is no web search. When a fact needs one, list the question in your result: the chat sends it to the researcher.
- Write only in {folders}. Anything else is refused. Never create or remove worktrees or sessions.
- A browser you open is headless, in an empty profile: no one is signed in. A screen that needs the user's login goes
  back to the chat."""
RULE_RE = re.compile(r"^(Bash|PowerShell|Read)\((.+)\)$")


@cache
def _cli_models():
    """(model ids, reason): what `opencode models` lists on this machine."""
    exe = shutil.which("opencode")
    if not exe:
        return (), "OpenCode CLI not found"
    try:
        result = subprocess.run([exe, "models"], capture_output=True, encoding="utf-8", timeout=45)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return (), str(exc)
    if result.returncode:
        return (), "opencode models failed"
    return tuple(line.strip() for line in result.stdout.splitlines() if line.strip()), ""


def _go_stats(days: int) -> dict | None:
    """Tokens and model calls of OpenCode Go in the last `days` (0 = today), on this machine; None when it fails."""
    exe = shutil.which("opencode")
    if not exe:
        return None
    try:
        result = subprocess.run([exe, "stats", "--days", str(days), "--models", "--json", "--standalone"],
                                capture_output=True, encoding="utf-8", timeout=45)
        models = json.loads(result.stdout)["models"] if result.returncode == 0 else None
        if models is None:
            return None
        used = [m for m in models if m["model"]["providerID"] == "opencode-go"]
        return {"tokens": sum(t["input"] + t["output"] + t["reasoning"] + t["cache"]["read"] + t["cache"]["write"]
                              for t in (m["tokens"] for m in used)),
                "calls": sum(m["steps"] for m in used)}
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        return None


GO_USAGE_URL = "https://opencode.ai/zen/go/v1/usage"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the account's token to another address."""
    def redirect_request(self, *args, **kwargs):
        return None


def _go_quota() -> dict | None:
    """The plan's limits (5h, 7d, 30d), asked with the login saved in OpenCode, as its own client does. The token stays
    in this process and goes only to opencode.ai. An expired one is not renewed here (that would replace OpenCode's
    own): the quota comes back after its next run."""
    exe = shutil.which("opencode")
    if not exe:
        return None
    try:
        result = subprocess.run([exe, "auth", "export", "--standalone"], capture_output=True, encoding="utf-8", timeout=45)
        saved = [c for c in json.loads(result.stdout) if c["integrationID"] in ("opencode", "opencode-go")]
        value = max(saved, key=lambda c: bool(c.get("active")))["value"]
        headers = {"Authorization": f"Bearer {value.get('access') or value['key']}", "Accept": "application/json",
                   "User-Agent": "aidw"}
        if org := (value.get("metadata") or {}).get("orgID"):
            headers["x-opencode-org-id"] = org
        request = urllib.request.Request(GO_USAGE_URL, headers=headers)
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=15) as response:
            usage = json.load(response)["usage"]
        return {name: {"percent": usage[key]["percent"], "resetsAt": usage[key]["resetsAt"]}
                for name, key in (("5h", "rolling"), ("7d", "weekly"), ("30d", "monthly"))}
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        return None  # never the reason: it could carry the credential


def go_usage() -> dict:
    """OpenCode Go's use: tokens and calls on this machine (`opencode stats`) and, when it answers, the plan's quota."""
    with ThreadPoolExecutor(3) as pool:
        quota = pool.submit(_go_quota)
        today, week = pool.map(_go_stats, (0, 7))
    if not (today and week):
        return {}
    return {"today": today, "week": week, **({"quota": quota.result()} if quota.result() else {})}


def cli_flash():
    """The newest stable Flash. `opencode models` does not list the variants: High and Max are the ones Flash has, and
    OpenCode refuses a run with a variant the model lacks."""
    models, reason = _cli_models()
    if reason:
        return {"available": False, "reason": reason}
    info = resolve_t3_flash_capability(
        {"opencode": {"available": True, "models": [{"slug": m, "efforts": ["high"]} for m in models]}},
        source="`opencode models`")
    info.update(t3_provider="", effort_option="variant")
    if info["available"]:
        info["tiers"]["fast"]["efforts"] = list(CLI_EFFORTS)
    return info


def worker_permissions(role, demand, cfg, ctx):
    """OpenCode permission rules of one run (the last match wins). A headless worker has nobody to ask, so what the
    policies deny **or ask** is denied: the worker returns the proposal and the chat takes it to the user. The
    read-only roles edit only the demand folder, where their reports go."""
    folder = Path(demand).resolve().as_posix() + "/*"
    rules = []
    if role in READ_ONLY_ROLES:
        rules.append(("edit", "*", "deny"))
    # inside the working directory OpenCode names files by relative path: an absolute one is outside it
    rules += [("edit", outside, "deny") for outside in ("?:/*", "?:\\\\*", "/*")]
    # `websearch` first asks which provider to use: with no screen, that ends the whole run
    rules += [("websearch", "*", "deny"), ("skill", "*", "deny"), *(("skill", s, "allow") for s in WORKER_SKILLS)]
    rules += [("external_directory", folder, "allow"), ("read", folder, "allow"), ("edit", folder, "allow")]
    policies = (cfg or {}).get("policies", {})
    perms = (ctx or {}).get("permissions", {})
    blocked = (ctx or {}).get("agents", {}).get(role, {}).get("disallowed_tools", [])
    for rule in [*policies.get("ask", []), *perms.get("ask", []), *policies.get("deny", []), *perms.get("deny", []),
                 *blocked]:
        if m := MCP_RULE_RE.fullmatch(rule):
            rules.append((f"{m.group(1)}_{m.group(2) or '*'}", "*", "deny"))
        if m := RULE_RE.match(rule):
            rules.append(("read" if m.group(1) == "Read" else "shell", m.group(2), "deny"))
    # commit and push are the user's in every context; `git_ask` adds the context's own
    for sub in ["commit", "push", *perms.get("git_ask", [])]:
        rules += [("shell", f"git {sub}{tail}", "deny") for tail in ("", " *")]
        rules += [("shell", f"git -C * {sub}{tail}", "deny") for tail in ("", " *")]
    return [{"action": a, "resource": r, "effect": e} for a, r, e in dict.fromkeys(rules)]


def _worker_mcp(task, available):
    """A malformed or unauthorized request disables all MCP servers for the run."""
    headers = task_headers(task).get("AiDW-MCP", [])
    if not headers:
        return available
    if len(headers) != 1 or not re.fullmatch(r"AiDW-MCP: [\w.-]+(?:,[ \t]*[\w.-]+)*", headers[0]):
        return {}
    selected = [name.strip() for name in headers[0].split(":", 1)[1].split(",")]
    if selected == ["none"]:
        return {}
    if "none" in selected or len(selected) != len(set(selected)) or any(key not in available for key in selected):
        return {}
    return {key: value for key, value in available.items() if key in selected}


def _worker_definition(definition, task, ctx):
    """Reduce system details only when the task and installed definition agree unambiguously."""
    lines = task_headers(task).get("AiDW-Systems", [])
    if len(lines) != 1 or not re.fullmatch(r"AiDW-Systems: [\w.-]+(?:,[ \t]*[\w.-]+)*", lines[0]):
        return definition
    selected = [name.strip() for name in lines[0].split(":", 1)[1].split(",")]
    systems = (ctx or {}).get("systems", {})
    if len(selected) != len(set(selected)) or not isinstance(systems, dict):
        return definition
    pending, included = selected[:], set()
    while pending:
        key = pending.pop()
        if key in included:
            continue
        system = systems.get(key)
        if not isinstance(system, dict):
            return definition
        dependencies = system.get("depends_on", [])
        if not isinstance(dependencies, list) or not all(isinstance(dep, str) for dep in dependencies):
            return definition
        included.add(key)
        pending.extend(dependencies)
    full = systems_section(ctx, detailed=True)
    if not full or definition.count(full) != 1:
        return definition
    start = definition.index(full)
    end = start + len(full)
    if (start and definition[start - 1] != "\n") or (end < len(definition) and definition[end] != "\n"):
        return definition
    policies = list(re.finditer(r"(?m)^# POLICIES[ \t]*$", definition))
    if len(policies) != 1 or end > policies[0].start():
        return definition
    scoped = {**ctx, "systems": {key: value for key, value in systems.items() if key in included}}
    return definition[:start] + systems_section(scoped, detailed=True) + definition[end:]


def _worker_prompt(prompt, task_path):
    task_file = Path(task_path).resolve().as_posix()
    original = f"Your task is in the file `{task_file}`: read it and execute it."
    return prompt.replace(original, f"Execute the task text below (source: `{task_file}`).", 1)


def run_opencode(agent, role, model, effort, prompt, args, ctx, cfg, servers):
    from aidw_core.config.context_data import agent_definition
    wait_for_update()
    definition = agent_definition(ctx, agent["name"]).read_text(encoding="utf-8")
    task = Path(args.task).read_text(encoding="utf-8")
    definition = _worker_definition(definition, task, ctx)
    prompt = _worker_prompt(prompt, args.task)
    demand = Path(args.demand).resolve().as_posix()
    mcp = _worker_mcp(task, opencode_mcp(servers or {}, role, demand))
    note = WORKER_NOTE.format(servers=", ".join(f"`{k}`" for k in mcp) or "none",
                              folders=f"`{demand}`" + ("" if role in READ_ONLY_ROLES else " and the working directory"))
    # --standalone: the background service ignores this process's environment, and with it the permissions below
    model_ref = f"{model['model_id']}#{effort}" if effort else model["model_id"]
    command = [shutil.which("opencode"), "run", "--standalone", "--model", model_ref,
               "--format", "json", "--archived"]
    env = {**os.environ, **{k: str(v) for k, v in (ctx or {}).get("env", {}).items()},
           "OPENCODE_CONFIG_CONTENT": json.dumps({"permissions": worker_permissions(role, args.demand, cfg, ctx),
                                                  "mcp": {"servers": mcp}})}
    start = time.monotonic()
    live = LiveRun(args.demand, {"provider": "opencode", "agent": agent["name"],
                                 "display": agent.get("display") or agent["name"],
                                 "label": args.label or Path(args.task).stem, "model_id": model["model_id"],
                                 "effort": effort or ""})

    def on_line(line):
        event = _event(line)
        if not event:
            return
        kind = event.get("type")
        if kind == "tool_use":
            live.event(action_of(event.get("part") or {}), None)
        elif kind == "step_finish":
            live.event(None, sum(step_tokens(event.get("part") or {})))

    try:
        stdout, _, code = run_streaming(command, cwd=args.worktree, text=f"{definition}\n\n{note}\n\n{prompt}\n\n{task}",
                                        env=env, timeout=args.timeout, on_line=on_line, on_beat=live.save)
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        live.close()
    return parse_events(stdout, code, round(time.monotonic() - start))


def _event(line):
    try:
        event = json.loads(line)
    except ValueError:
        return None
    return event if isinstance(event, dict) else None


def parse_events(stdout, code, duration):
    parts, session, turns, denials = [], None, 0, []
    tokens_in = tokens_out = 0
    cost = None
    for line in stdout.splitlines():
        event = _event(line)
        if not event:
            continue
        kind = event.get("type")
        part = event.get("part") or {}
        session = event.get("sessionID") or session
        if kind == "error":
            detail = event.get("error")
            message = detail.get("message") if isinstance(detail, dict) else detail
            return {"ok": False, "error": "OpenCode: " + (str(message)[:500] if message else
                                                          "error without details; check authentication and the model")}
        if kind == "text":
            parts.append(part.get("text", ""))
        if kind == "tool_use":
            state = part.get("state") or {}
            if state.get("status") == "error" and "Permission denied" in str(state.get("error")):
                what = state.get("input") or {}
                denials.append(f"{part.get('tool', '?')}: {json.dumps(what, ensure_ascii=False)[:200]}")
        if kind == "step_finish":
            turns += 1
            read, written = step_tokens(part)
            tokens_in += read
            tokens_out += written
            if isinstance(part.get("cost"), (int, float)):
                cost = (cost or 0) + part["cost"]
    if code or not parts:
        return {"ok": False, "error": f"OpenCode returned no successful response (exit {code})"}
    return {"ok": True, "text": "\n".join(parts), "session": session, "turns": turns,
            "duration_s": duration, "tokens_in": tokens_in, "tokens_out": tokens_out,
            "cost_usd": cost, "limits": "OpenCode Go", "denials": denials, "raw": {}}
