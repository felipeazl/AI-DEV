"""AiDW plugin hooks, in a single script (fast: standard library only; any error lets the session through).

- PreToolUse (Edit/Write/MultiEdit/NotebookEdit) — guard: an AiDW agent does not write to the main working copy
  of a repository that has an active demand worktree (state/worktrees.json); it works in the worktree. A file of
  another git repository nested in it (e.g. contexts/<name>) does not count. The main conversation has no rule:
  the user stays free in their own working copy.
- PreToolUse (Bash/PowerShell) — `git commit` in an active demand worktree that still has the `AIDW-TEST` mark
  (temporary test adjustment; the old `AIDW-TESTE` matches too) is refused, for any session: the adjustment is
  reverted before the commit.
  It is also refused while the worktree's system has build/test/verify commands and the current content has no
  passing result of `aidw.py verify <demand>` (verification.json in the demand folder; `[verify] commit_gate`).
  `git commit`/`git push` on a T3 review branch (`review/pr-<n>`, someone else's PR as pending changes) is refused.
- PreToolUse (a tool some context blocks for a role) — refused when the session's context is that one.
- SubagentStart (`aidw:*`) — gives the agent the rules of the session's context (`.aidw/contexts/<name>/`): the text
  itself when it is short, or the file to read first. The plugin's agents carry no context of their own.
- UserPromptSubmit — takes out of orchestrator mode the session that left it (`/aidw exit` or `/aidw:done` on
  Claude, `$aidw exit` or `$aidw-done` on Codex), in state/sessions.json. The mode is turned on by the `/aidw` router
  itself, once it has chosen the mode (`aidw.py session bind --mode <mode>`). On any other message it only matches
  the text and returns.
- SessionStart (compact|resume) — in a session in orchestrator mode, reminds it to re-read the skill and the
  demand.json (Claude puts back only the start of the skill after a compaction).
- StopFailure — in an orchestrator-mode session with a demand (`state/sessions.json`, `folder`), a `rate_limit`,
  `billing_error` or `server_error` records `<folder>/interruption.json` (time, session prefix, provider, error,
  step). Only the minimal fields are written: never `error_details` or `last_assistant_message`.
- PreCompact — in an orchestrator-mode session, prints a plain-text instruction (UTF-8, at most 1500 characters)
  for the compaction summary to preserve the demand id and folder, the step, the user's decisions, the dead ends,
  the open questions and the delegations in progress. Outside the mode it prints nothing.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REGISTRY = ROOT / "state" / "worktrees.json"
SESSIONS = ROOT / "state" / "sessions.json"
RUNTIME = ROOT / ".aidw" / "runtime.json"
CONTEXT_RULES = ROOT / ".aidw" / "contexts"
CONFIG_STATE = ROOT / "state" / "config.json"
NO_CONTEXT = "no-context"
INLINE_LIMIT = 9000  # Claude Code moves a longer additionalContext to a file and shows only its start (10,000)
CODEX_SKILLS = Path(os.environ.get("AIDW_CODEX_SKILLS_DIR") or Path.home() / ".agents" / "skills")
# What ends orchestrator mode: Claude `/aidw exit` (also `/aidw:aidw exit`) or `/aidw:done`; Codex `$aidw exit` or
# `$aidw-done`. The old `/aidw:exit` too.
LEAVE_RE = re.compile(r"^\s*(?:/aidw[\w-]*(?::aidw)?\s+exit|/aidw[\w-]*:(?:exit|done)|\$aidw(?:\s+exit|-exit|-done))"
                      r"(?![\w-])", re.I)
PATCH_FILE_RE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$|^\*\*\* Move to: (.+)$", re.M)
# `git [options] commit|push`, with any global option (`-C <dir>`, `-c k=v`, `--no-pager`) or as `git.exe`
QUOTED = r"(?:\"[^\"]*\"|'[^']*'|[^\s;&|)]+)"
GIT_WRITE_RE = re.compile(rf"\bgit(?:\.exe)?[\"']?((?:\s+(?:-[Cc]\s+{QUOTED}|--?[\w-]+(?:={QUOTED})?))*)\s+(commit|push)\b")
GIT_DIR_RE = re.compile(rf"-C\s+({QUOTED})")
# a folder change earlier in the same command: `cd <dir> && git commit`
CD_RE = re.compile(rf"(?:^|[;&|(\n{{])\s*(?:cd|chdir|pushd|sl|Set-Location|Push-Location)\s+"
                   rf"(?:(?:-LiteralPath|-Path|/d|--)\s+)?({QUOTED})", re.I)
REVIEW_PREFIX = "review/"
# mark of the temporary test adjustments (coder, test-adjust mode); a fixed-string grep for it also matches the
# old mark `AIDW-TESTE`, so worktrees adjusted before the rename are still caught
TEST_MARK = "AIDW-TEST"
VERIFY_KINDS = ("build", "test", "verify")  # the commands of a system in context.toml that prove a change
# a part of a command someone has to fill in (`<project>`); `<repo>` is the one `verify` fills in by itself
PLACEHOLDER_RE = re.compile(r"<(?!repo>)[^\s<>](?:[^<>]*[^\s<>])?>")


def norm(p: str) -> str:
    return os.path.normcase(os.path.abspath(p))


def inside(child: str, parent: str) -> bool:
    c, p = norm(child), norm(parent)
    return c == p or c.startswith(p.rstrip("\\/") + os.sep)


def in_nested_repo(target: str, repo: str) -> bool:
    """The file lives in another git repository nested in the repo (e.g. contexts/<name> inside AiDW)."""
    root, d = norm(repo), os.path.dirname(norm(target))
    while d != root and inside(d, root):
        if os.path.exists(os.path.join(d, ".git")):
            return True
        d = os.path.dirname(d)
    return False


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def is_aidw_agent(agent: str) -> bool:
    """Claude: `aidw:<agent>`. Codex: `aidw-<agent>`. Project mode: the agent's name (or variant) from the runtime."""
    if ":" in agent:
        return agent.split(":", 1)[0].startswith("aidw")
    if agent.startswith("aidw-"):
        return True
    try:
        names = [a["name"] for a in read_json(RUNTIME, {})["agents"].values()]
    except (KeyError, TypeError, AttributeError):
        return False
    return any(agent == n or agent.startswith(n + "-") for n in names)


def deny(reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def git_writes(cmd: str, cwd: str | None) -> list[tuple[str, str | None]]:
    """(subcommand, folder) of each `git commit`/`git push` in the command; None when the folder is only known at run
    time (a variable)."""
    out = []
    for m in GIT_WRITE_RE.finditer(cmd):
        folder = cwd or ""
        for step in [*CD_RE.findall(cmd[:m.start()]), *GIT_DIR_RE.findall(m.group(1))]:
            step = step.strip("\"'")
            if folder is None and not os.path.isabs(step):
                continue
            if step == "-" or re.search(r"[$`%]", step):
                folder = None
                continue
            if os.name == "nt":
                step = re.sub(r"^/([A-Za-z])(?=/|$)", r"\1:/", step)  # Git Bash: /c/wt
            folder = os.path.join(folder or "", os.path.expanduser(step))
        out.append((m.group(2), folder))
    return out


def review_guard(cmd: str, data: dict) -> dict | None:
    """Refuses `git commit`/`git push` on a T3 review branch (`review/pr-<n>`): it holds someone else's PR as pending
    changes, for reading only."""
    if re.search(r"\bgit\b[^\n;&|]*\bpush\b[^\n;&|]*" + re.escape(REVIEW_PREFIX), cmd):
        return deny("AiDW: review/* branches only hold someone else's PR for review; never push them.")
    entries = read_json(REGISTRY, {}).get("worktrees", [])
    for _, repo in git_writes(cmd, data.get("cwd")):
        if not repo:
            continue
        e = next((e for e in entries if e.get("status") == "active" and inside(repo, e["path"])), None)
        branch = e.get("branch", "") if e else ""
        if not e:
            try:
                branch = subprocess.run(["git", "-C", repo, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True,
                                        text=True, timeout=15).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                branch = ""
        if branch.startswith(REVIEW_PREFIX):
            return deny(f"AiDW: {branch} is a review branch (someone else's PR as pending changes): commit and push "
                        "are blocked. Findings go to the review report, never to the PR's code.")
    return None


def tree_id(worktree: str) -> str:
    """The id of the worktree's whole content (tracked and untracked, without the ignored files) as a git tree, built
    in a temporary index: the same before and after `git add`, and `HEAD^{tree}` once everything is committed. The
    user's index is not touched."""
    with tempfile.TemporaryDirectory(prefix="aidw-tree-") as tmp:
        env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}

        def git(*args: str) -> str:
            return subprocess.run(["git", "-C", str(worktree), *args], env=env, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=300, check=True).stdout.strip()

        # starts from a copy of the real index: git then reads only the changed files, and force-added ignored files
        # and sparse checkouts stay as they are. copy2 keeps the date git uses to spot a file changed just now
        real = os.path.join(str(worktree), git("rev-parse", "--git-path", "index"))
        env["GIT_INDEX_FILE"] = os.path.join(tmp, "index")
        if os.path.isfile(real):
            shutil.copy2(real, env["GIT_INDEX_FILE"])
        git("add", "-A")
        return git("write-tree")


def runnable(command) -> bool:
    """Whether `verify` can run a system's command as it is: there is one and nothing in it is left to fill in."""
    command = str(command or "").strip()
    return bool(command) and not PLACEHOLDER_RE.search(command)


def unproven(entry: dict) -> bool:
    """True when the worktree's system has commands `verify` can run and `verification.json` of the demand has no
    passing result for the current content of the worktree."""
    if read_json(RUNTIME, {}).get("commit_gate", True) is False:
        return False
    name = entry["context"] if "context" in entry else (read_json(CONFIG_STATE, {}).get("context") or {}).get("active")
    if not name:  # without a context there are no systems, so no commands
        return False
    import tomllib  # only here: the other hooks do not pay for it
    context = ROOT / "contexts" / name
    with (context / "context.toml").open("rb") as f:
        data = tomllib.load(f)

    def expand(value: str) -> str:
        return value.replace("{{root}}", str(ROOT)).replace("{{context}}", str(context))

    repo = norm(entry["repo"])
    if not any(runnable(system.get(kind)) for system in data.get("systems", {}).values()
               if repo in {norm(expand(r)) for r in system.get("repos") or []} for kind in VERIFY_KINDS):
        return False
    folder = ROOT / expand(data.get("state_dir", "state")) / entry["demand"]
    for w in read_json(folder / "verification.json", {}).get("worktrees", []):
        if norm(w["path"]) == norm(entry["path"]) and w.get("result") == "passed":
            return w.get("tree") != tree_id(entry["path"])
    return True


def commit_guard(data: dict) -> dict | None:
    """Refuses `git commit` in an active demand worktree that still has a test adjustment (mark AIDW-TEST/AIDW-TESTE)
    or whose content is not verified, and `git commit`/`git push` on a review branch."""
    cmd = str((data.get("tool_input") or {}).get("command") or "")
    if "commit" not in cmd and "push" not in cmd:
        return None
    if blocked := review_guard(cmd, data):
        return blocked
    if "commit" not in cmd:
        return None
    active = [e for e in read_json(REGISTRY, {}).get("worktrees", []) if e.get("status") == "active"]
    for sub, repo in git_writes(cmd, data.get("cwd")) if active else ():
        if sub != "commit" or repo == "":
            continue
        if repo is None:
            return deny("AiDW: cannot tell which folder this commit is for. Write the path in full: "
                        "`git -C <folder> commit`, without variables.")
        e = next((e for e in active if inside(repo, e["path"])), None)
        if not e:
            continue
        found = subprocess.run(["git", "-C", e["path"], "grep", "-l", "-I", "-F", "--untracked", TEST_MARK],
                               capture_output=True, text=True, timeout=15).stdout.split()
        if found:
            return deny(f"AiDW: the worktree of demand {e['demand']} still has a temporary test adjustment ({TEST_MARK}) "
                        f"in {', '.join(found[:5])}. Revert the adjustments (git -C <worktree> apply -R "
                        "test-env-<id>.patch) before the commit.")
        if unproven(e):
            return deny(f"AiDW: the current content of the worktree of demand {e['demand']} has no passing "
                        f'verification; run `python "{ROOT.as_posix()}/aidw.py" verify {e["demand"]}` and commit '
                        "again.")
    return None


def session_rules_dir(session: str) -> Path:
    """The rules folder of the session's context: the one it was bound to or, without one, the machine's default."""
    entry = read_json(SESSIONS, {}).get(session or "")
    if isinstance(entry, dict) and "context" in entry:
        name = entry["context"]
    else:
        name = (read_json(CONFIG_STATE, {}).get("context") or {}).get("active")
    return CONTEXT_RULES / (name or NO_CONTEXT)


def agent_role(agent: str, runtime: dict) -> str:
    """The role of `aidw:<agent>` (or one of its variants), "" when it is not an AiDW agent."""
    base = agent.split(":", 1)[-1]
    names = {a["name"]: role for role, a in (runtime.get("agents") or {}).items()}
    hits = [n for n in names if base == n or base.startswith(n + "-")]
    return names[max(hits, key=len)] if hits else ""


def demand_systems(folder: str, systems: dict) -> list[str]:
    """The systems of the demand's repositories (demand.json)."""
    demand = read_json(Path(folder) / "demand.json", {}) if folder else {}
    repos = {norm(r["repo"]) for r in demand.get("repos") or [] if r.get("repo")}
    return [k for k, s in systems.items() if repos & {norm(r) for r in s.get("repos") or []}]


def agent_rules(rules: Path, role: str, folder: str = "") -> str:
    """The context's part of the agent: its rules, whole, and the systems — in full only the demand's, for the roles
    that build and plan; the others are one line each, with the file to read."""
    text = (rules / "agents" / f"{role}.md").read_text(encoding="utf-8").rstrip()
    systems = read_json(rules / "systems.json", {})
    mode = (read_json(rules / "runtime.json", {}).get("systems_by_role") or {}).get(role, "none")
    if not systems or mode == "none":
        return text + "\n"
    mine = demand_systems(folder, systems) if mode == "full" else []
    parts = [text, *[(rules / "systems" / f"{k}.md").read_text(encoding="utf-8").rstrip() for k in mine]]
    rest = [f"- {s['name']} (`{k}`): {', '.join(f'`{r}`' for r in s.get('repos') or []) or 'no repository'} — "
            f"`{(rules / 'systems' / f'{k}.md').as_posix()}`" for k, s in systems.items() if k not in mine]
    if rest:
        parts.append(f"### {'Other systems' if mine else 'The systems'}\n\nWhen the task touches one of these, read its "
                     "file first (knowledge note, stack, dependencies, build and test).\n\n" + "\n".join(rest))
    return "\n\n".join(parts) + "\n"


def composed_rules(rules: Path, role: str, folder: str = "") -> tuple[str, Path]:
    """(the agent's rules, the file that holds them): one file per role and demand, so that it is a single read."""
    text = agent_rules(rules, role, folder)
    path = rules / "composed" / f"{Path(folder).name if folder else 'default'}-{role}.md"
    try:
        same = path.read_text(encoding="utf-8") == text
    except OSError:
        same = False
    if not same:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    return text, path


def subagent_start(data: dict) -> dict | None:
    session = str(data.get("session_id") or "")
    rules = session_rules_dir(session)
    role = agent_role(str(data.get("agent_type") or ""), read_json(rules / "runtime.json", {}))
    if not role:
        return None
    entry = read_json(SESSIONS, {}).get(session) or {}
    text, path = composed_rules(rules, role, str(entry.get("folder") or ""))
    if len(text) <= INLINE_LIMIT:
        note = f"# AiDW context rules\n\nPart of your definition.\n\n{text}"
    else:
        note = (f"# AiDW context rules\n\nBefore anything else, read the whole file `{path.as_posix()}` (one Read, no "
                "limit): it is part of your definition — folders, language, systems, policies and the team's rules. "
                "Then do the task and end with the JSON of your OUTPUT.")
    return {"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": note}}


def context_block(data: dict, agent: str) -> dict | None:
    """A tool the session's context blocks for the agent's role."""
    runtime = read_json(session_rules_dir(str(data.get("session_id") or "")) / "runtime.json", {})
    if data.get("tool_name") in (runtime.get("disallowed") or {}).get(agent_role(agent, runtime), []):
        return deny(f"AiDW: {data['tool_name']} is blocked for agent {agent} in context {runtime.get('context')}. "
                    "Propose the action and return `policy_requires_approval`; the orchestrator runs it, with the "
                    "user's OK.")
    return None


def agent_policy(agent: str) -> tuple[dict, set]:
    """(the runtime's `tools` for the agent — `aidw:coder-high`, `aidw-coder` or `coder-high` —, the MCPs AiDW
    distributes among the roles). A server outside that set belongs to the CLI itself and is not judged here."""
    base = agent.split(":", 1)[1] if ":" in agent else agent[5:] if agent.startswith("aidw-") else agent
    agents = [a for a in (read_json(RUNTIME, {}).get("agents") or {}).values() if isinstance(a, dict) and a.get("name")]
    managed = {s for a in agents for s in ((a.get("tools") or {}).get("mcp") or [])}
    hits = [a for a in agents if base == a["name"] or base.startswith(a["name"] + "-")]
    return (max(hits, key=lambda a: len(a["name"])).get("tools") or {}) if hits else {}, managed


def mcp_guard(agent: str, tool: str) -> dict | None:
    """MCP tool outside the agent's role. Claude already enforces it through the subagent; Codex does not limit MCP
    per agent (this hook is what enforces it there)."""
    policy, managed = agent_policy(agent)
    parts = tool.split("__", 2)
    server = parts[1] if len(parts) == 3 else ""
    if tool in policy.get("deny_tools", []):
        return deny(f"AiDW: {tool} is blocked for agent {agent}. Propose the action and return "
                    "`policy_requires_approval`; the orchestrator runs it, with the user's OK.")
    if policy.get("mcp") is not None and server in managed and server not in policy["mcp"]:
        return deny(f"AiDW: the MCP {server} is not part of agent {agent}'s role (allowed: "
                    f"{', '.join(policy['mcp']) or 'none'}). Ask the orchestrator if you need it.")
    return None


def pre_tool_use(data: dict) -> dict | None:
    agent = data.get("agent_type") or ""
    if agent and is_aidw_agent(agent) and (blocked := context_block(data, agent)):
        return blocked
    if data.get("tool_name") in ("Bash", "PowerShell"):
        return commit_guard(data)
    if not agent or not is_aidw_agent(agent):
        return None
    if str(data.get("tool_name") or "").startswith("mcp__"):
        return mcp_guard(agent, data["tool_name"])
    ti = data.get("tool_input") or {}
    if data.get("tool_name") == "apply_patch":  # Codex: the paths come in the patch lines
        targets = [(a or b).strip() for a, b in PATCH_FILE_RE.findall(str(ti.get("command") or ""))]
    else:
        targets = [ti.get("file_path") or ti.get("notebook_path")]
    targets = [x for x in targets if x]
    if not targets:
        return None
    resolved = []
    for target in targets:
        if not os.path.isabs(target):
            if not data.get("cwd"):
                print("AiDW guard: relative path with no cwd in the payload; nothing checked", file=sys.stderr)
                return None
            target = os.path.join(data["cwd"], target)
        resolved.append(target)
    for e in read_json(REGISTRY, {}).get("worktrees", []):
        if e.get("status") == "active" and any(inside(x, e["repo"]) and not inside(x, e["path"])
                                               and not in_nested_repo(x, e["repo"]) for x in resolved):
            return deny(f"AiDW: {e['repo']} has the worktree of demand {e['demand']} at {e['path']} "
                        f"(branch {e['branch']}). Edit the matching file in the worktree, not in the main working "
                        "copy.")
    return None


def update_sessions(change) -> dict:
    """Applies `change(sessions)` to state/sessions.json under the cross-session lock and returns the saved record.
    Used by the hook (/aidw:go, /aidw:exit) and by `aidw.py session bind`."""
    SESSIONS.parent.mkdir(parents=True, exist_ok=True)
    lock = SESSIONS.with_name("sessions.lock")
    for _ in range(40):  # light cross-session lock (~2 s); without it, saves anyway
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            time.sleep(0.05)
    else:
        fd = None
    try:
        sessions = read_json(SESSIONS, {})
        cutoff = (datetime.datetime.now() - datetime.timedelta(days=14)).isoformat(timespec="seconds")
        sessions = {k: v for k, v in sessions.items() if v.get("since", "") >= cutoff}  # old sessions are dropped
        change(sessions)
        tmp = SESSIONS.with_name(f"sessions.json.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(sessions, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, SESSIONS)
    finally:
        if fd is not None:
            os.close(fd)
            os.unlink(lock)
    return sessions


def user_prompt_submit(data: dict) -> None:
    session = data.get("session_id")
    if not session or not LEAVE_RE.match(data.get("prompt") or ""):
        return None
    if session in read_json(SESSIONS, {}):
        update_sessions(lambda sessions: sessions.pop(session, None))
    return None


def mode_of_demand(demand: str) -> str:
    """The mode a session bound without `mode` resumes with (an older `session bind`): the read-only modes have their
    own demand prefix; anything else is `go`."""
    for mode, prefixes in (("ask", ("ask-", "inv-", "exp-")), ("plan", ("plan-", "card-", "ref-", "kb-review-")),
                           ("review", ("pr-",))):
        if demand.startswith(prefixes):
            return mode
    return "go"


def session_start(data: dict) -> dict | None:
    parts: list[str] = []
    source = str(data.get("source") or "").lower()
    entry = read_json(SESSIONS, {}).get(data.get("session_id") or "")
    in_t3 = bool(os.environ.get("T3CODE_THREAD_ID") or os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "t3-code")
    if in_t3 and (source == "startup" or entry):
        state_dir = read_json(RUNTIME, {}).get("state_dir") or (ROOT / "state").as_posix()
        caps_path = f"{state_dir}/t3-capabilities.json"
        parts.append(
            f"AiDW host: T3 Code — cross-provider routes (Gemini/Codex) read {caps_path}: if missing, call "
            f"`mcp__t3-code__orchestrator_capabilities` (or `orchestrator_capabilities`) and save it there BEFORE "
            f"the first `aidw.py route`. A code demand (go, review) runs in its own T3 thread: "
            f"`aidw.py worktree t3-launch` + `mcp__t3-code__t3_thread_launch` (see \"In T3 Code\"), then "
            f"`worktree adopt` in that thread. Link every .md you create or change by its absolute path."
        )
    if source in ("compact", "resume", "") and entry:
        codex = entry.get("provider") == "codex"
        rules = session_rules_dir(data.get("session_id") or "")
        from aidw_core.config.defaults import mode_name

        mode = mode_name(str(entry.get("mode") or ""))  # a session bound by an older version has an old name
        if not re.fullmatch(r"[\w-]+", mode):
            mode = mode_of_demand(entry.get("demand") or "")
        shared, modes = ((CODEX_SKILLS / "aidw" / "SKILL.md", CODEX_SKILLS / "aidw" / "modes") if codex else
                         (rules / "orchestrator.md", rules / "modes"))
        skill = f"{shared.as_posix()} and {(modes / f'{mode}.md').as_posix()}"
        leave = "$aidw exit" if codex else f"/{entry['plugin']} exit"
        arg = f' (the user\'s literal request: "{entry["argument"]}")' if entry.get("argument") else ""
        if entry.get("demand"):
            arg += f", on demand {entry['demand']} of context {entry.get('context') or NO_CONTEXT} ({entry.get('folder')})"
        parts.append(
            f"AiDW: this session has been in orchestrator mode{arg} since {entry['since']}. Before going on, "
            f"re-read {skill} and the demand's demand.json (python \"{ROOT.as_posix()}/aidw.py\" demand list "
            f"--active) and resume from the recorded step. {leave} ends the mode."
        )
    if not parts:
        return None
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "\n".join(parts)}}


SESSION_ERRORS = {"rate_limit", "billing_error", "server_error"}
COMPACT_LIMIT = 1500


def session_with_demand(session: str) -> dict | None:
    """The orchestrator-mode registry entry of the session when it has a demand folder."""
    entry = read_json(SESSIONS, {}).get(session) if session else None
    return entry if isinstance(entry, dict) and entry.get("folder") else None


def stop_failure(data: dict) -> None:
    """Records an interruption only in an orchestrator-mode session with a demand. The detailed error and the last
    assistant message never leave the hook."""
    error = str(data.get("error") or "")
    if error not in SESSION_ERRORS:
        return None
    session = str(data.get("session_id") or "")
    entry = session_with_demand(session)
    if not entry:
        return None
    folder = Path(str(entry["folder"]))
    if not folder.is_dir():
        return None
    demand = read_json(folder / "demand.json", {})
    step = demand.get("step") if isinstance(demand, dict) else None
    record = {"at": datetime.datetime.now().isoformat(timespec="seconds"), "session": session[:8],
              "provider": "claude", "error": error, "step": step}
    path = folder / "interruption.json"
    tmp = path.with_name(f"interruption.json.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)
    return None


def compact_texts(demand: dict, key: str) -> list[str]:
    items = demand.get(key)
    if not isinstance(items, list):
        return []
    out = []
    for item in items:
        text = item.get("text") if isinstance(item, dict) else item
        text = " ".join(str(text).split()) if text is not None else ""
        if text:
            out.append(text)
    return out[::-1]  # the most recent first: the limit cuts the oldest


def compact_full(label: str, items: list[str]) -> str:
    return f"\n{label}:\n" + "\n".join(f"- {text}" for text in items)


def compact_fit(label: str, items: list[str], budget: int) -> str:
    prefix = f"\n{label}:\n"
    if not items or budget <= len(prefix):
        return ""
    out = prefix
    for i, text in enumerate(items):
        lead = "" if i == 0 else "\n"
        room = budget - len(out) - len(lead) - 2  # "- " prefix
        if room <= 0:
            break
        if len(text) <= room:
            out += f"{lead}- {text}"
        else:
            out += f"{lead}- {text[:max(room - 1, 0)].rstrip()}…"
            break
    return out


def pre_compact(data: dict) -> str | None:
    """Plain-text instruction for the compaction summary (stdout of a PreCompact hook) in orchestrator mode."""
    session = str(data.get("session_id") or "")
    entry = session_with_demand(session)
    if not entry:
        return None
    folder = str(entry["folder"])
    folder_path = Path(folder)
    if not folder_path.is_dir():
        return None
    demand = read_json(folder_path / "demand.json", {})
    if not isinstance(demand, dict):
        demand = {}
    demand_id = str(demand.get("id") or entry.get("demand") or folder_path.name)
    from aidw_core.config.defaults import step_name

    step = str(step_name(demand.get("step"), demand.get("history")) or "?")
    head = (f"AiDW compaction: keep in the summary the demand {demand_id} (folder {folder}), the current step "
            f"{step}, the user's decisions, the dead ends, the open questions and the delegations in progress.")
    if len(head) >= COMPACT_LIMIT:
        return head[:COMPACT_LIMIT - 1] + "…"
    sections = []
    for label, key in (("Dead ends", "dead_ends"), ("Open questions", "open_questions")):
        items = compact_texts(demand, key)
        if items:
            sections.append((label, items))
    if not sections:
        return head
    remaining = COMPACT_LIMIT - len(head)
    if len(sections) == 1:
        body = compact_fit(*sections[0], remaining)
    else:
        (label1, items1), (label2, items2) = sections
        full1, full2 = compact_full(label1, items1), compact_full(label2, items2)
        if len(full1) + len(full2) <= remaining:
            body = full1 + full2
        else:
            half = remaining // 2
            if len(full1) <= half:
                body = full1 + compact_fit(label2, items2, remaining - len(full1))
            elif len(full2) <= half:
                body = compact_fit(label1, items1, remaining - len(full2)) + full2
            else:
                first = compact_fit(label1, items1, half)
                body = first + compact_fit(label2, items2, remaining - len(first))
    return head + body


def main() -> int:
    try:
        # Claude Code sends UTF-8; Windows stdin would decode it with the console code page (cp1252)
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        event = data.get("hook_event_name")
        handler = {"PreToolUse": pre_tool_use, "UserPromptSubmit": user_prompt_submit,
                   "SessionStart": session_start, "StopFailure": stop_failure,
                   "PreCompact": pre_compact, "SubagentStart": subagent_start}.get(event)
        result = handler(data) if handler else None
    except Exception:  # the hooks never block the session
        return 0
    if isinstance(result, str):
        if result:
            payload = (result + "\n").encode("utf-8")
            buf = getattr(sys.stdout, "buffer", None)
            if buf is not None:
                buf.write(payload)
                buf.flush()
            else:
                sys.stdout.write(result + "\n")
    elif result:
        print(json.dumps(result))  # pure ASCII: independent of the console encoding
    return 0


if __name__ == "__main__":
    sys.exit(main())
