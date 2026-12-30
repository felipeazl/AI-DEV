"""Generate skill entry points, mode instructions and command references."""

from __future__ import annotations

import json
import re
from pathlib import Path

from aidw_core.config.defaults import (
    ADMIN_GUARD, GENERATED_MARK, GENERATED_MODES, MODE_ALIASES, ORCHESTRATOR, PLUGIN_GUARD, ROUTER_RULES,
    mode_name,
)
from aidw_core.config.paths import MODE_SOURCES, ROOT
from aidw_core.config.base import DEFAULT_LANGUAGE, language_label
from aidw_core.config.context_data import read_frontmatter
from aidw_core.installation.render_sections import aidw_command


def sha(content: bytes) -> str:
    import hashlib
    return hashlib.sha256(content).hexdigest()


def is_admin_skill(path: Path) -> bool:
    return read_frontmatter(path)[0].get("aidw") == "admin"


def shipped_skills(b: dict) -> dict[str, Path]:
    """The skills the install ships: the orchestrator's, the enabled agents' and the `aidw: admin` ones."""
    resolved = b["resolved"]
    used = set(resolved[ORCHESTRATOR]["skills"]) | {n for a in resolved.values() if a["enabled"] for n in a["skills"]}
    used |= {n for n, d in b["skills"].items() if is_admin_skill(d / "SKILL.md")}
    return {n: b["skills"][n] for n in sorted(used & set(b["skills"]))}


def skill_modes(skills: dict[str, Path]) -> dict[str, dict]:
    """The skills that are modes of `/aidw`: the ones a user calls (`aidw: admin`, like `knowledge` and `context`, or
    a context's with `user-invocable: true`), except the commands of their own (`disable-model-invocation: true`,
    like `done`: the model cannot call them). {name: {summary, args}}, by name."""
    modes = {}
    for name, d in sorted(skills.items()):
        meta = read_frontmatter(d / "SKILL.md")[0]
        if (meta.get("aidw") == "admin" or meta.get("user-invocable") == "true") and \
                meta.get("disable-model-invocation") != "true" and name not in (*MODE_SOURCES, *MODE_ALIASES):
            description = meta.get("description", "").strip().strip("\"'")
            modes[name] = {"summary": re.split(r"(?<=\.)\s| — ", description, maxsplit=1)[0],
                           "args": meta.get("argument-hint", "").strip().strip("\"'")}
    return modes


def guard_skill(text: str) -> str:
    """Puts the AiDW notice at the start of the SKILL.md description, removes the `aidw:` mark from the frontmatter
    and resolves `{{root}}` (the skill runs in any folder and calls aidw.py by absolute path). Only a skill with
    `disable-model-invocation: true` (`done`) stays in the `/` menu: the user's single entry is `/aidw`, which calls
    the other skills a user may want (`aidw: admin`, a context's `user-invocable: true`) as its modes; the rest are
    tools for the agents and the orchestrator. The others get `user-invocable: false` (the model still calls them
    through the Skill tool)."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return text
    end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), len(lines))
    front = lines[1:end]
    admin = any(line.strip() == "aidw: admin" for line in front)
    command = any(line.strip() == "disable-model-invocation: true" for line in front)
    guard = ADMIN_GUARD if admin else PLUGIN_GUARD
    for i, line in enumerate(front):
        if line.startswith("description:"):
            value = line[len("description:"):].strip()
            if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
                try:
                    value = json.loads(value)
                except ValueError:
                    value = value[1:-1]
            elif len(value) >= 2 and value[0] == "'" and value[-1] == "'":
                value = value[1:-1].replace("''", "'")
            front[i] = f"description: {json.dumps(f'{guard} {value}', ensure_ascii=False)}"
    front = [line for line in front if not line.startswith(("aidw:", "user-invocable:"))]
    if not command:
        front.append("user-invocable: false")
    return "\n".join([lines[0], *front, *lines[end:]]).replace("{{root}}", ROOT.as_posix())


def entry_commands(plugin: str, provider: str) -> dict[str, str]:
    """How the user calls AiDW in the chat: the entry and the two commands of their own (`codex`: the T3 profile)."""
    return ({"aidw": "$aidw", "done": "$aidw-done", "list": "$aidw-list"} if provider == "codex" else
            {"aidw": f"/{plugin}", "done": f"/{plugin}:done", "list": f"/{plugin}:list"})


def host_commands(text: str, provider: str) -> str:
    """The Claude command names of the sources (`/aidw go`, `/aidw:done`) in the host's form (Codex: `$aidw go`)."""
    if provider == "claude":
        return text
    return re.sub(r"/aidw:(done|list)\b", r"$aidw-\1", re.sub(r"(?<![\w/])/aidw(?=[\s`])", "$aidw", text))


def mode_rows(b: dict, cmd: str, claude: bool = True) -> list[tuple[str, str, str]]:
    """(mode, usage, summary) of every mode, in the router's order: AiDW's, then the skills'."""
    rows = []
    for m in MODE_SOURCES:
        if not claude and m == "diff":  # Claude only
            continue
        args, summary = (GENERATED_MODES[m] if m in GENERATED_MODES else
                         (b["modes"][m].get("args", ""), b["modes"][m].get("summary", "")))
        rows.append((m, f"{cmd} {m} {args}".strip(), summary))
    for name, s in skill_modes(shipped_skills(b)).items():
        rows.append((name, f"{cmd} {name} {s['args']}".strip(), s["summary"]))
    return rows


def suggest_mode(text: str, modes: tuple[str, ...] | list[str] = ()) -> tuple[str, bool]:
    """The router of `/aidw <text>`, as the `aidw` skill describes it: (mode, direct). `direct` when the first word
    is a mode (the request is the rest) or the text is empty (`go` resumes); otherwise the suggestion the router
    asks the user to confirm. `modes`: every mode of this install (default: AiDW's own)."""
    modes = list(modes or MODE_SOURCES)
    words = text.split(maxsplit=1)
    if not words:
        return "go", True
    first = mode_name(words[0])
    if first in modes:
        return first, True
    low = text.lower()
    for name in modes:  # a skill mode named in the text (e.g. a context's)
        if name not in MODE_SOURCES and re.search(rf"\b{re.escape(name)}\b", low):
            return name, False
    for mode, pattern, _ in ROUTER_RULES:
        if mode in modes and re.search(pattern, low):
            return mode, False
    return "go", False


def aidw_skill(plugin: str, b: dict, skill_dir: Path) -> str:
    """The single entry `/aidw <text>`: the router, which sends to the context's package."""
    c = entry_commands(plugin, "claude")
    rows = mode_rows(b, c["aidw"])
    skills = [m for m, *_ in rows if m not in MODE_SOURCES]
    description = (f"{PLUGIN_GUARD} The AiDW entry: `{c['aidw']} <mode> <request>` starts that mode (go, ask, "
                   "plan, review…); `" + c["aidw"] + " <text>` suggests the mode and asks.")
    rules = [f"   {i}. {why} → `{mode}`" for i, (mode, _, why) in enumerate(
        (r for r in ROUTER_RULES if r[0] in MODE_SOURCES or r[0] in skills), 2)]
    ask = "AskUserQuestion (if it is deferred, load it with ToolSearch `select:AskUserQuestion`)"
    skill_call = f"call the skill `{plugin}:<name>` with the Skill tool, the request as its `args`"
    return claude_router(plugin, rows, rules, ask, skills, skill_call, description, skill_dir)


def claude_router(plugin: str, rows: list, rules: list[str], ask: str, skills: list[str], skill_call: str,
                  description: str, skill_dir: Path) -> str:
    """`/aidw` in Claude Code: neutral. It finds the context and the mode; the instructions come from the context's
    package, which `session bind` names."""
    c, aidw = entry_commands(plugin, "claude"), aidw_command(True)
    context_skill = (skill_dir.parent / "context" / "references" / "create.md").as_posix()
    return "\n".join([
        "---", "name: aidw", f"description: {json.dumps(description, ensure_ascii=False)}",
        'argument-hint: "[mode] [-<context> | -NC] <request>"', "disable-model-invocation: true", "---", "",
        f"<!-- {GENERATED_MARK} install; do not edit: change the sources and run `python aidw.py install`. -->", "",
        "# AiDW", "", "User request (may be empty): $ARGUMENTS", "",
        "## 1. Context", "",
        f"A word starting with `-` and stuck to a name, right before or right after the mode, chooses the context of "
        f"this chat only: `{c['aidw']} go -Acme <request>`, `{c['aidw']} -NC <request>` (`-NC`: no context). Any case. "
        "Take it out of the request and add `--context <name>` (without the dash) to the first command below. Without "
        "it, add nothing: AiDW uses the demand's context, this chat's or the default. A `-` followed by a space, or "
        "later in the text, is part of the request. This choice never changes the default (`context use` does).", "",
        "When a command answers `\"ok\": false`:",
        f"- `unknown_context`: ask the user with {ask}: use `suggestion` (when there is one, first), create the "
        f"context `<name>`, or go on without a context (`-NC`). Create: read `{context_skill}` and follow it, "
        "including *Called from a demand*; then come back here with the same request. Never create it without the "
        "answer.",
        "- `demand_context`: the demand belongs to another context. Say so and ask: go on in the demand's context, or "
        "open a new demand in the one asked for. Never move a demand.",
        "- `contexts` alone: the demand exists in more than one. Ask which.", "",
        "## 2. Choose the mode", "",
        "| Mode | Call | What it does |", "|---|---|---|",
        *["| `{}` | `{}` | {} |".format(m, usage.replace("|", "\\|"), summary.replace("|", "\\|"))
          for m, usage, summary in rows], "",
        "- **The first word is a mode** of the table (any case): go straight to it; the request is the rest.",
        "- **Old names** are modes too: " + ", ".join(f"`{a}` = `{m}`" for a, m in MODE_ALIASES.items())
        + ". `survey` is `plan` with the word `estimate` in the request.",
        "- **No request:** `go` (it resumes the demand of this folder or session, or asks which).",
        f"- **Otherwise,** run `{aidw} session rules --request \"<the request, up to 200 characters, without "
        "quotes>\"` (with `--context`, if chosen): it lists the context's own modes. The first word is one of them: go "
        "straight to it. If not, suggest the mode by the first of these that matches the request:",
        "   1. the name of one of the context's modes → that mode",
        *rules,
        f"   {len(rules) + 2}. anything else (a task to implement) → `go`",
        f"  Then ask the user with {ask}: the suggestion first (recommended), then the two next most likely modes, "
        "each with a short line; the user may name another mode. The request stays the whole text. Do not start "
        "anything before the answer.", "",
        "## 3. Start the mode", "",
        "- **Orchestrator modes** (" + ", ".join(f"`{m}`" for m in MODE_SOURCES if m not in ("exit", "diff")) + "): "
        f"`{aidw} session bind --mode <mode> --request \"<the request, up to 200 characters, without quotes>\"` "
        "(with `--context`, if chosen). It turns on orchestrator mode and prints the files to **read now, whole, in "
        "the same turn**: the shared instructions of the context and the mode's. They are your instructions from "
        "here on; follow the mode's with the request. A line `ask the user` comes before any work. No file printed: tell the user to run "
        f"`{aidw} install`, and stop.",
        f"- **`exit` and `diff`:** read `{(skill_dir / 'modes').as_posix()}/<mode>.md` and follow it; they do not "
        "enter orchestrator mode.",
        f"- **AiDW's skill modes** ({', '.join(f'`{s}`' for s in skills)}): {skill_call}. No orchestrator mode.",
        "- **The context's modes:** read the file `session rules` gave for it and follow it, with the request. No "
        "orchestrator mode.",
        f"- `{c['list']}` and `{c['done']}` are commands of their own, not modes.", "",
    ])


def mode_file(mode: str, plugin: str, b: dict, skill_dir: Path, provider: str = "claude",
              language: str = DEFAULT_LANGUAGE, shared: Path | None = None) -> str:
    """`modes/<mode>.md` of the `aidw` skill: what the mode adds to the shared instructions (`shared`: where these are
    when the plugin is neutral, in the context's package)."""
    claude, codex = provider == "claude", provider == "codex"
    c = entry_commands(plugin, provider)
    aidw = aidw_command(True)
    path = skill_dir / "modes" / f"{mode}.md"
    head = f"<!-- {GENERATED_MARK} install; do not edit: change the sources and run `python aidw.py install`. -->"
    if mode == "exit":
        text = "\n".join([
            head, "", "# Leave orchestrator mode", "",
            "Leave AiDW orchestrator mode. If a demand is open in this session, record where it stopped: "
            f"`{aidw} demand set <id> --status paused --note \"<next step>\"` and, if it helps, a short `state.md` "
            "in its folder. "
            + ("" if not claude else f"Finally, `{aidw} session unbind`, which takes the session out of the mode (in the "
               "terminal, the hook does not receive the slash command). ")
            + f"Then answer normally, without the orchestrator rules, until `{c['aidw']}` is called again "
            f"(`{c['aidw']} go` resumes from the recorded step). Answer the user in {language_label(language)}.", ""])
        return host_commands(text, provider)
    if mode == "diff":
        return diff_mode(plugin, language)
    m = b["modes"][mode]
    lines = [
        head, "", f"# {m['title']}", "",
        f"You are the AiDW orchestrator until the user calls `{c['aidw']} exit` or `{c['done']}`, or asks to stop. "
        "The request is the text the router gave this mode (may be empty).", "",
        *([m["intro"], ""] if m["intro"] else []),
        f"After a conversation compaction, reread `{(shared or skill_dir / 'SKILL.md').as_posix()}` and this file "
        f"(`{path.as_posix()}`).", "",
        "## Open or resume the demand", "",
        f"1. Run `{aidw} project detect --json` and `{aidw} demand list --active --json`."
        + ("" if not claude else f" Once chosen, `{aidw} session bind --demand <id>` (`demand set` already binds)."),
        "2. The demand is the one the request names (`1234` is `us-1234`), else the folder's, else the only active "
        "one here; several or none, ask. Without a card the id is `<type>-<slug>` (`feat`, `fix`, `chore`...).",
        f"3. Run `{aidw} demand show <id>`, follow `workspace.action` and resume from the recorded step, reading "
        f"what the folder already has. A new one: `{aidw} demand set <id> --status active --step UNDERSTAND --title "
        "\"<title>\"`.",
        *([] if mode != "go" or not claude else [
            "4. Outside T3 Code, after creating the worktree move there: `mcp__ccd_directory__change_directory` in "
            "the desktop app (then `request_directory` for the *Session folders*), `EnterWorktree` in the "
            f"terminal. `{c['aidw']} diff` switches repositories."]),
        "", m["md"].strip(), "",
    ]
    return host_commands("\n".join(lines), provider)


def list_skill(plugin: str, language: str = DEFAULT_LANGUAGE) -> str:
    """`/aidw:list`: the unfinished demands of the active context, grouped, and closing the abandoned ones (dropped).
    Outside orchestrator mode: no agent, no flow; it only reads demand.json and, with the user's OK, sets a status."""
    c = entry_commands(plugin, "claude")
    aidw = aidw_command(True)
    go = f"{c['aidw']} go"
    done = c["done"]
    description = (f"{PLUGIN_GUARD} Lists the unfinished demands (not closed by done or "
                   "dropped), grouped by whose turn it is, and closes the abandoned ones as dropped with the user's OK.")
    return "\n".join([
        "---", "name: list",
        f"description: {json.dumps(description, ensure_ascii=False)}",
        "disable-model-invocation: true", "---", "",
        f"<!-- {GENERATED_MARK} install; do not edit: change the sources and run `python aidw.py install`. -->", "",
        "# Open demands", "",
        "Request (may be empty): $ARGUMENTS", "",
        "This command does not enter orchestrator mode and delegates to no agent: it reads the demands and, only "
        "with the user's OK, closes some of them.", "",
        "In the commands below, add `--all-contexts` to `demand list`: it covers every context and the demands "
        "without one, and says whose each is.", "",
        f"1. **List.** Empty request: `{aidw} demand list --active` (already grouped: your turn, waiting outside "
        f"AiDW, paused, idle). `all`: `{aidw} demand list` (every demand, flat). A number of days "
        f"(`30`): `{aidw} demand list --active --stale-days 30`. Show the output as a short table per group, the "
        "headings in the user's language, keeping each id, step, idle days, title (shortened if long), PRs, "
        f"note and T3 thread link (`continue in <link>`, as a clickable link); no extra commentary. Nothing open: say so in one line.",
        f"2. **Next step per group**, one line under the table: *your turn* and *idle* resume with `{go} <id>`; "
        "*waiting outside AiDW* (code review, QA, UX) waits for the team, and the user moves it when it comes back; "
        f"*paused* resumes with `{go} <id>`.",
        "3. **Closing.** Demands that look abandoned — idle ones, and tests or smoke runs (an id or title that says "
        "so) — go into **one** question: which to close as `dropped` (none is the default). Never close on your "
        f"own. `drop <id> [<id>…] [reason]` in the request is that OK already. For each chosen id: "
        f"`{aidw} demand set <id> --status dropped --note \"<reason, or 'dropped from the list'>\"`. `dropped` "
        f"closes without `{done}`: no knowledge note and no commit of the context; a demand whose learnings "
        f"matter goes through `{done}` instead (say so when the demand has a `learnings-*.md` in its folder). An "
        f"active worktree of a dropped demand stays where it is: say `{aidw} worktree remove <id>` and leave it "
        f"to the user. Reopening is `{aidw} demand set <id> --status active`.",
        f"Answer the user in {language_label(language)}.", "",
    ])


def diff_mode(plugin: str, language: str = DEFAULT_LANGUAGE) -> str:
    """`/aidw diff`, Claude only: the diff panel follows the session folder, and Codex has no `EnterWorktree`. It
    does not leave the chat or orchestrator mode."""
    aidw = aidw_command(True)
    return "\n".join([
        f"<!-- {GENERATED_MARK} install; do not edit: change the sources and run `python aidw.py install`. -->", "",
        "# Diff per demand repository", "",
        "The request is the text after `diff` (may be empty).", "",
        f"1. **Where the chat is:** `{aidw} project detect --json` in the current folder. `demand` is the demand (in "
        "the worktree or the demand folder); otherwise, this session's demand; otherwise `demand list --active "
        "--json`, and ask if there is more than one.",
        f"2. **Worktrees:** `{aidw} worktree list --json`, the `active` ones of that demand, in list order (creation "
        "order). Each has `folder` (the repository, e.g. `App.Front`), `branch`, `base` and `path`. "
        f"With none (repositories used in place, as in an imported demand): the `repos` of `{aidw} demand show "
        "<id>`, in order; `folder` is the last part of the `path`.",
        "3. **Target:**",
        "   - empty: the repository **after** the one the chat is in, wrapping to the first after the last; outside "
        "all of them (in the demand folder, for example), the first;",
        "   - `exit`: the demand folder (the parent folder of its worktrees; with no worktree, the state folder, the "
        "`folder` of `demand show`);",
        "   - a name: the `folder` that matches it, case-insensitive; a fragment works (`front`). None or "
        "more than one: list the `folder`s and ask.",
        "   With a single worktree, empty and its name both lead to it; if the chat is already there, say so and stop.",
        "4. **Change the session folder.** The Claude desktop app has the tool "
        "`mcp__ccd_directory__change_directory` (if it is deferred, load it with ToolSearch "
        "`select:mcp__ccd_directory__change_directory`): call it with `path` = the target worktree's `path`, or the "
        "demand folder for `exit`. It is what takes the diff panel along; the folder changes when this answer ends, "
        "and the user may have to approve the folder. Do not use `EnterWorktree` in the app: it changes only Claude "
        "Code's folder and the panel stays behind.",
        "5. **Without that tool (terminal):** if the session entered a worktree with `EnterWorktree`, leave with "
        "`ExitWorktree` and `action: \"keep\"`, never `remove`; it returns to the folder where the session opened. "
        "For `exit`, stop there. Then `EnterWorktree` with "
        "`name: \"<demand>/<folder>\"` (e.g. `us-123/App.Front`); the AiDW hook returns the "
        "path. Do not use `path`: Claude only accepts a worktree of the repository where the chat opened.",
        "   - **In T3 Code:** there is no `change_directory` and no need: the demand's own thread already shows "
        "every repository of its task folder in the diff panel. From another thread, give the user the demand's "
        "T3 link (`continue in <link>` from `session bind --demand <id>`).",
        f"6. Answer in {language_label(language)}, in up to 3 lines: where the chat is now (repository and branch, or the demand folder), "
        "`git -C <path> diff --stat <base>...HEAD` summarized and the next one in the cycle (`/" + plugin + " diff`). "
        "The diff panel shows that repository; in the demand folder it is empty. Orchestrator mode continues: the "
        "adjustments the user points out enter the flow as always (triage and a task for the agent, with the "
        "absolute path).",
        "",
    ])
