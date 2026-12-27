"""Describe delegation, effort and routing rules for native and headless execution."""

from __future__ import annotations



from aidw_core.config.base import prompt_host
from aidw_core.config.defaults import CODEX_NS, EXPLORER, ORCHESTRATOR
from aidw_core.config.paths import ROOT
from aidw_core.routing.config import routing_matrix
from aidw_core.installation.render_sections import aidw_command


def effort_table(resolved: dict, routing: dict, cfg: dict, ns: str = "") -> str:
    """*Agents and effort*: per-delegation tier and effort matrix by complexity level, with floors."""
    roles = [r for r, a in resolved.items() if r != ORCHESTRATOR and a["enabled"]]
    if not roles:
        return ""
    matrix = routing_matrix(routing)
    cmd = aidw_command(bool(ns))

    def fmt(spec: dict | None) -> str:
        if not spec:
            return "—"
        return f"`{spec['tier']}` {spec['effort']}"

    rows = ["| Agent | Role | Light | Standard | Complex | Floor |", "|---|---|---|---|---|---|"]
    for r in roles:
        a = resolved[r]
        row = matrix.get(r, {})
        rows.append(f"| `{ns}{a['name']}` | `{r}` | {fmt(row.get('light'))} | {fmt(row.get('standard'))} | "
                    f"{fmt(row.get('complex'))} | {fmt(row.get('floor'))} |")
        if r == "reviewer" and "reviewer_fix" in matrix:
            frow = matrix["reviewer_fix"]
            rows.append(f"| `{ns}{a['name']}` (fix re-review) | `reviewer` | {fmt(frow.get('light'))} | "
                        f"{fmt(frow.get('standard'))} | {fmt(frow.get('complex'))} | {fmt(frow.get('floor'))} |")
    return "\n".join([
        "## Agents and effort", "",
        f"Before **every** delegation, run `{cmd} route --role <role> --demand <demand dir> [--delivery E1] "
        "[--round N]` — it computes the complexity level from the delivery's *Complexity* block, applies the local "
        "execution profile and floor, resolves the provider's newest model for the tier and saves the decision to "
        "`routes.json`.", "",
        "This table shows native defaults. T3 workers use the model `route` selects for each function (OpenCode by "
        "default), moving within the model's efforts after consecutive failures on the same delivery via `route`. "
        "Inline tasks keep the chat settings.", "",
        *rows, "",
        f"Pass the `model` and `effort` returned by `route` to the base agent (`{len(roles)}` agents total; no variant copies). "
        "You may raise at most **one** level with `--raise-to <level> --reason \"<why>\"` and never go below the "
        "floor. Each agent runs **once per step**: a new round needs a named reason (the user's adjustment, a finding "
        "kept, a test that failed, a result that made no sense)."])


def variant_cells(resolved: dict) -> dict[str, list[str]]:
    """{agent name: [allowed subagent_types, without namespace]}: the 7 base agents."""
    return {a["name"]: [a["name"]] for r, a in resolved.items() if r != ORCHESTRATOR and a["enabled"]}


def explore_line(resolved: dict, fallback: str = "the built-in `Explore` subagent (read-only), "
                 "asking for `file:line` pointers") -> str:
    ex = resolved.get(EXPLORER)
    if not ex or not ex["enabled"]:
        return f"- Code exploration: {fallback}."
    return (f"- Code exploration: the `{ex['name']}` agent (*Agents and effort*), not this chat and "
            "not a generic "
            "explorer — it knows *Systems* and the policies, writes `exploration-<topic>.md` in the demand folder "
            "(the plan and the tickets reuse it) and answers numbered questions with `file:line`. Ask only what the "
            "next step needs; one exploration per topic, reused, not repeated.")


def record_hint(codex: bool, global_mode: bool = False) -> str:
    usage = ("--codex-task <task_name>" if codex else
             "--tokens <subagent_tokens> --tool-uses <tool_uses> --duration-ms <duration_ms>")
    return (f"{aidw_command(global_mode)} record --agent <name> --model <route.model_id> [--effort <route.effort>] "
            "[--executed-model <observed ID>] [--executed-effort <observed effort>] --label <label> "
            f"--demand <demand dir> --state <state> {usage}")


def t3_demand_steps(aidw: str) -> str:
    """T3 Code: a code demand runs in its own thread, on the worktrees T3 creates (the only ones its diff panel
    shows). Shared by the delegation section and the `go` mode."""
    return (
        "In T3 Code (host `t3-code`), a code demand (go, fix, pr-review) runs in its own T3 thread, on worktrees T3 "
        "creates (the only ones its diff panel shows). Instead of `worktree create`, run "
        f"`{aidw} worktree t3-launch --demand <id> --mode <go|fix|pr-review> --repo <main checkout>` (one `--repo` "
        "per repository; `--slug`, `--base`, `--base-for <repo folder>=<base>` and `--pr <n>` as in "
        "`worktree create`) and act on its answer: `already_here` — this thread is the demand's: "
        f"`{aidw} worktree adopt --demand <id>` (again whenever T3 adds a repository) and continue here; "
        "`existing_thread` — the demand already has its thread: give the user that link and stop here; "
        "`t3_migrate` — the demand has AiDW worktrees from before: ask the user (even when the current step "
        f"changes no code) and, on yes, run `{aidw} worktree t3-migrate --demand <id>` (it backs up the uncommitted "
        "changes and frees the branch) and launch its JSON instead; otherwise follow any `[action] T3 Code:` it prints for the context project, call "
        "`t3_thread_launch` (Claude: `mcp__t3-code__t3_thread_launch`) with its `launch` JSON (the context "
        "project's id in `projectId`), give the user the returned `link` and stop working on the demand in this "
        "chat. A repository needed later: ask the user to add it in the thread's T3 panel (\"Other "
        "repositories…\") and rerun `adopt`; if unavailable, report the blocker without creating a separate worktree. "
        "Always link every `.md` you create or change by its absolute path: it opens in T3 (the demand "
        "folder is a tracked folder of the context project).")


DEEPSEEK_WORK = """### Working with DeepSeek CLI workers

Only when `route` answers `cli`. The chat owns architecture and review. Workers handle delegated execution.
These rules replace "each agent runs once".

- **Delegate:** use as many workers as the work needs, each with a question or delivery and a clear end. Delegate code,
  data and documentation. Split unknowns by system, flow, contract or hypothesis and explore in parallel. Send a blind
  second explorer on the plan's most important dependency; verify disagreements in code and ask another round for gaps.
- **Brief them fully:** give the goal, `file:line`, exact change, criteria, example to follow, exclusions, build/test
  command and concise evidence required. Avoid copying whole files or logs. Fix a bad brief before retrying.
  For the OpenCode CLI, when all relevant system IDs are known, put `AiDW-Systems: id1, id2` as the first line of
  the task file, using actual context IDs. Omit it when unsure. Detailed system context then includes those systems and
  their transitive dependencies. The short index and permissions are unchanged.
  In the same initial metadata block, use `AiDW-MCP: none` for self-contained work with no MCP, or list actual
  role-authorized server IDs as `AiDW-MCP: context7, playwright`. Include all tools required by the task or policy.
  Omit the line when unsure. Invalid, duplicate or unauthorized selections expose no MCP servers. References remain
  on demand. A contract validation error requires correction before acceptance.
  For headless Claude CLI, only explicit `AiDW-MCP: none` disables MCP loading via `--strict-mcp-config`.
  Named lists do not change Claude CLI loading; native Claude chat is unaffected.
  When a patch is needed, give its path. In the coder's JSON, `tests` lists changed test files, `commands` lists
  executed commands, `validation.tests` records the result, and `diff_file` is empty if no requested patch was produced.
- **Parallel:** a different `--delivery` for each coder and a different `--label` for each run. One coder at a time per
  worktree; coders in different repositories run together. A read-only worker (explorer, documenter, qa)
  next to a running coder gets `--worktree <the repository's main checkout>`, never the coder's worktree: its guard
  would return `agent_wrote` for the coder's changes. If the provider starts refusing runs, make the wave smaller.
- **Splitting a delivery** (only the wide and loose ones, see step *Implement*): list the files of each part first; two
  parts of the same wave never share one. As many coders at a time as there are
  independent parts: there is no fixed limit. Each part gets its own route, `--delivery E1-P1` and label, and its own
  worktree next to the demand's: `git worktree add --detach <demand worktree>-p1 HEAD`; when the demand's worktree
  already has changes, apply its `git diff --binary` there with `git apply --index` (`git add -N .` first, so new files
  enter the diff). The task tells the coder to touch only its files and to stop if it needs another one. Read each
  diff, then join without committing: `git add -N .` and `git diff --binary` in the part, `git apply --check` and
  `git apply` in the demand's worktree. Build and test the joined result once, with no coder running, and review the
  delivery as a whole; fixes go to one coder. Two parts that need the same file were tied: stop and give the rest to
  one coder. Remove the parts' worktrees after joining. In T3 Code, do not split.
- **Do not trust the report, check the work.** Read the whole diff of each delivery yourself, against the plan, and
  confirm the build and tests by their real output. Before your review, send explorers over the diff (callers of what
  changed, similar places left out, criteria with no code or test): they bring leads and you confirm each one in the
  code before it becomes a finding.
- **Done means proven:** every `CA`/`RN` has code and evidence, build and tests pass on the final diff, no kept finding
  is open and the temporary adjustments are gone. Send back what is missing (`--kind fix`) and check again; the user's
  approvals stay as they are. What cannot be proven here goes to the user by name, never as done."""


def cross_provider_delegation_section(global_mode: bool = False) -> str:
    cmd = aidw_command(global_mode)
    return "\n".join([
        "### Host routing", "",
        "Who performs each function (`explore`, `code`, `docs`, `tests`, `research`, `second_opinion`) comes from "
        "`functions` in `aidw.py providers --json`; the route decides. "
        "Always run route before delegation. Its method overrides native instructions. For inline, execute the role "
        "in this chat. For cli, use the native host folder workflow and run "
        f"`{cmd} delegate --provider <route.provider> --agent <role> --task <task.md> --demand <dir> --worktree <path> "
        "[--delivery E1]` in the background (it takes minutes); it records the metrics itself, so do not run `record`. "
        "Pass `--delivery` whenever the route had one. "
        "The chat plans, reviews, defines QA criteria and guides manual QA. Workers only receive approved tasks. "
        "CLI workers have the documentation and browser servers of their role (Context7; Playwright and Chrome DevTools "
        "for the coder and the qa, headless and with nobody signed in): the coder checks its own screen and the qa runs "
        "the automated UI steps. The board, Figma and screens that need the user's login stay in this chat: put in the "
        "task what the worker needs from them. They have no web search: `route --role researcher` answers `cli` "
        "with its `--provider <route.provider>` (check that each source is the original page) or `native`, a Claude "
        "agent on a cheaper model, so call it as a subagent. Commit, "
        "push and whatever the policies ask or deny are blocked for them (`denials` in the result): take the "
        "proposal to the user. "
        "Second opinion: only when `functions` in `aidw.py providers --json` gives `second_opinion` a provider and the "
        "delivery's level is standard or complex; once per delivery, on the first round, in parallel with your own "
        "review, never on fixes. Route it "
        "with `route --role reviewer --second-opinion`, run it read-only with `delegate --second-opinion --provider "
        "<route.provider> --agent reviewer --task <task.md> --demand <dir> --worktree <the delivery's worktree>` (no "
        "coder running there); the task gives the plan, the delivery and the diff file. Its findings are leads: open "
        "the code, confirm or discard each one, and only confirmed ones enter the review file, marked as coming from "
        "<provider>. "
        "Workers start on DeepSeek Flash High; after consecutive failures on the same delivery (a run in error or "
        "without a valid result, or work you sent back) `route` moves to DeepSeek Flash Max by itself. So route again "
        "before every run, with the same `--delivery`, and use `--kind fix` whenever you send work back. When `route` "
        "warns that Max keeps failing, stop and take it to the user. "
        "For Antigravity inline roles read roles/<agent-name>.md in the installed aidw skill. For Codex implementation use a worker with fork_turns=none and the routed model and effort when the installed agent pins a different model. Include its generated role contract and task file.",
        "On Claude Code with native workers keep native agents. On Codex, Antigravity and T3, planner and reviewer run inline in the current chat, "
        "including review rounds; do not spawn them. Read the installed role contract (portable T3: .aidw/t3/agents/<route.agent>.md) and follow "
        "its role instructions and output contract.",
        "On T3 or with DeepSeek CLI workers, for QA use --qa-task plan|manual|data|automated (default plan): plan and manual run in the current chat; "
        "data and automated use the routed worker. T3 workers use the provider, model and effort `route` selects for "
        "each function (OpenCode Go DeepSeek Flash High when nothing is chosen), moving within the model's efforts "
        "after consecutive failures on the same delivery via `route`. For T3 delegation obtain orchestrator_capabilities and save its JSON to "
        "<State dir>/t3-capabilities.json before routing. Call delegate_task with "
        "target.providerInstanceId=route.t3_provider and target.model=route.model_id. When effort is supplied set "
        "target.options[route.effort_option]=route.effort; otherwise omit options.",
        "", DEEPSEEK_WORK, "",
        "When capabilities or the routed model are unavailable, stop and report the error. On a quota or login "
        "failure: for the researcher run `route --role researcher --without antigravity` and continue, telling the "
        "user; for the second opinion skip it and say so; for a work function (`explore`, `code`, `docs`, `tests`) on "
        "OpenCode, Codex or Antigravity stop and tell the user. Never swap providers silently.",
        f"For read-only roles run `{cmd} guard snapshot --worktree <wt> --demand <demand dir>` before and "
        f"`{cmd} guard check --worktree <wt> --demand <demand dir>` after delegation. If changed, stop for "
        "HUMAN_APPROVAL and show the diff.",
        f"Give the child its standing instructions, task file, demand and worktree paths and required output. "
        f"Record actual metrics using `{cmd} record --agent <name> --provider <route.provider> --model "
        "<route.model_id> [--effort <route.effort>] --host t3 --t3-task <taskId> "
        "[--executed-model <executedModel>] --demand <demand dir> --label <label> --delivery <E1> "
        "--state <state>`. Use executedModel from the completed task. `--state` is the state of the result, or "
        "`failed` when the task brought no valid JSON; it feeds the High to Max escalation on that delivery. Omit "
        "unconfirmed values. Request options do not confirm execution. Report mismatches from execution in the record "
        "result. Never estimate tokens.",
        "", "**Demand threads in T3 Code:** " + t3_demand_steps(cmd),
    ])


def antigravity_delegation_section(resolved: dict) -> str:
    cmd = aidw_command(True)
    return "\n".join([
        "## How to delegate", "",
        "The agents are **native Antigravity subagents** that this plugin brings (`aidw-<name>`, one per role): call "
        "them with `invoke_subagent`. Never create one with `define_subagent` for a role of the *Team* table.", "",
        "The chat orchestrates, designs and reviews; the heavy work goes to the agents, on Antigravity's own models "
        "and in models cheaper than the chat's (never the top family).", "",
        f"- First, run `{cmd} route --role <role> --demand <demand dir> [--delivery E1] [--round N]` to resolve the "
        "model, effort and delegation method for this task (saved to `routes.json` in the demand folder).",
        "- `method` `inline` (planner, reviewer and QA planning): do it yourself in this chat, following "
        "`roles/<agent>.md` of the `aidw` skill. Do not call a subagent for it.",
        "- `method` `native`: `TypeName` = `route.subagent_type`; `Model` = `route.subagent_model`, exactly as "
        "returned (it carries the effort; without it the subagent uses another model); `Role` = the display name; "
        "`Workspace` = `inherit`.",
        "- `Prompt`: `Task: <task file>. Demand folder: <demand dir>. Worktree: <path>. Finish by sending the JSON of "
        "your OUTPUT section.` plus the MCP choice (see *MCP tools*). Use absolute paths.",
        "- Parallel tasks: one `invoke_subagent` per task; the result comes back as a message. Wait for it, do not "
        "guess it.",
        "- After **every** subagent returns, record it — this appends `metrics.md` (with level and signals) and "
        "prints the `header` and `summary` you must show (*SHOWING RESULTS*):", "",
        "```",
        f"{cmd} record --agent <name> --provider gemini --host antigravity --model <route.model_id> "
        "--effort <route.effort> --label <label> --demand <demand dir> --state <state>",
        "```", "",
        "  Antigravity does not report the subagent's tokens: leave them out, never estimate.",
        "- Everything runs on the models of Antigravity; `providers` and the second opinion belong to Claude Code: "
        "never call another provider's CLI on your own.",
        "- For read-only roles run "
        f"`{cmd} guard snapshot --worktree <wt> --demand <demand dir>` before and "
        f"`{cmd} guard check --worktree <wt> --demand <demand dir>` after delegation. If changed, stop for "
        "HUMAN_APPROVAL and show the diff.",
        explore_line(resolved),
    ])


def delegation_section(cfg: dict, resolved: dict, global_mode: bool = False) -> str:
    provider, mode = prompt_host(cfg), cfg["delegation"]["mode"]
    agents = [a for r, a in resolved.items() if r != ORCHESTRATOR and a["enabled"]]
    example = agents[0]["name"] if agents else "coder"
    if mode == "headless":
        return headless_delegation_section(provider, example)
    if provider == "antigravity":
        return antigravity_delegation_section(resolved)
    if provider == "claude":
        route_cmd = f"{aidw_command(global_mode)} route --role <role> --demand <demand dir> [--delivery E1] [--round N]"
        lines = [
            "## How to delegate", "",
            "The agents are **native Claude Code subagents** (one per role): call them with the `Agent` tool.", "",
            f"- First, run `{route_cmd}` to resolve the model, effort and delegation method for this task (saved to "
            "`routes.json` in the demand folder).",
            "- `subagent_type`: the base agent from *Agents and effort* (e.g. `aidw:coder`).",
            "- `model` and `effort`: pass the values returned by `route` (or omit when they match the agent's default). "
            "Never pick another model on your own — only via `route` or when the user asks.",
            "- `prompt`: `Task: <task file>. Demand folder: <demand dir>.` plus the MCP "
            "choice (see *MCP tools*).",
            "- Parallel tickets: several `Agent` calls in the same message, or `run_in_background`.",
            "- After **every** subagent returns, record it — this appends `metrics.md` (with level and signals) and "
            "prints the `header` and `summary` you must show (*SHOWING RESULTS*):",
            "", "```", record_hint(codex=False, global_mode=global_mode), "```", "",
            "  `--agent` is the `subagent_type` you used; the numbers are the "
            "ones in the Agent result (`subagent_tokens`, `tool_uses`, `duration_ms`). Never estimate.",
            "- With the `aidw-mods` plugin loaded (Claude Code only, on in orchestrator mode; docs/mods.md):",
            "  - The record is automatic: the Agent result (or, for a background agent, a note when it finishes) "
            "carries `AiDW: delegation recorded…` with the `header` and `summary` to show. Then do **not** run "
            "`record` for it; run it yourself only when that line is missing or says the mod could not record.",
            "  - An Agent call that breaks the delegation rules (missing `route`, `model`/`effort` that disagrees with "
            "`route`, a role `route` keeps in the chat or sends to the CLI, disabled/unknown agent, missing folder, a "
            "pasted input) comes back denied with `AiDW (delegation lock)` and the reason: fix the call, never work "
            "around it.",
            "  - The AiDW panels (`/panel`, `/metrics`, `/review-tests`) only show the demand: every decision "
            "(findings, manual steps, what to publish, PR approval, doubts) is asked and answered in chat.",
            explore_line(resolved),
            "", cross_provider_delegation_section(global_mode),
        ]
        return "\n".join(lines)
    if global_mode:
        route_cmd = f"{aidw_command(True)} route --role <role> --demand <demand dir> [--delivery E1] [--round N]"
        return "\n".join([
            "## How to delegate", "",
            "The agents are **native Codex sub-agents** installed as roles (`~/.codex/agents/aidw-*.toml`, one per "
            "role): spawn them with `spawn_agent`.", "",
            "The chat orchestrates, designs and reviews; the heavy work goes to the agents, on Codex's own models "
            "and in models cheaper than the chat's (never the top family).", "",
            f"- First, run `{route_cmd}` to resolve the model and reasoning effort for this task.",
            "- `method` `inline` (planner, reviewer and QA planning): do it yourself in this chat, following the "
            "instructions of that role in `~/.codex/agents/aidw-<role's agent>.toml`. Do not spawn it.",
            "- Everything runs on Codex's models; `providers` and the second opinion belong to Claude Code: never call "
            "another provider's CLI on your own. Inside T3 Code, follow the AiDW T3 profile instead.",
            "- Set `agent_type` to `route.subagent_type`. When the role accepts overrides, set `model` to "
            "`route.model` and pass `route.effort` as `reasoning_effort` only when nonempty. If the role fixes "
            "these values, report any mismatch before delegating. Never claim an unverified override took effect.",
            "- `fork_turns: \"none\"` (a full-history fork rejects `agent_type`).",
            "- `task_name`: `<agent>_<label>` (e.g. `coder_e1_r1`), unique in the demand: Codex only accepts lowercase letters, digits and underscores.",
            "- `message`: `Task: <task file>. Demand folder: <demand dir>. Worktree: <path>. Finish with the JSON "
            "of your OUTPUT section.` plus the MCP choice.",
            "- Sub-agents inherit your sandbox, rules and MCP servers. The writable folders are this session's folder "
            "and its `--add-dir` folders (`python aidw.py open --provider codex --demand <id>` opens the session in the "
            "demand's worktree and adds the AiDW root); writing anywhere else asks for the sandbox's approval. Only "
            "the agents allowed to edit code may edit it (their definition says so).",
            "- Wait for the sub-agent to finish. Then record it — this reads the real token usage of the sub-agent "
            "session, appends `metrics.md` and prints the `header` and `summary` you must show:",
            "", "```", record_hint(codex=True, global_mode=True), "```", "",
            "- For read-only roles run "
            f"`{aidw_command(True)} guard snapshot --worktree <wt> --demand <demand dir>` before and "
            f"`{aidw_command(True)} guard check --worktree <wt> --demand <demand dir>` after delegation. If changed, "
            "stop for HUMAN_APPROVAL and show the diff.",
            explore_line(resolved, fallback=f"spawn `{CODEX_NS}{example}` (its lowest-effort route) "
                         "asking for `file:line` pointers, or read short excerpts yourself"),
        ])
    lines = [
        "## How to delegate", "",
        "The agents are **native Codex sub-agents**: spawn them with `spawn_agent` (multi-agent).", "",
        "The chat orchestrates, designs and reviews; the heavy work goes to the agents, on Codex's own models and in "
        "models cheaper than the chat's (never the top family).", "",
        "- `task_name`: `<agent>_<label>` (e.g. `coder_t1_r1`), unique in the demand: Codex only accepts lowercase letters, digits and underscores.",
        "- Agent type/role: the agent's default from *Agents and effort*, or one of its exceptions when its reason "
        "applies — each role in `.codex/agents/` has its model and effort pinned. That is how you choose the "
        "effort: never pass `model` or `reasoning_effort` (another model only when the user asks for it).",
        "- `message` (always this shape): `You are the AiDW agent <name>. Your standing instructions are "
        "in <definition file> — read that file first and follow it; ignore the orchestrator instructions "
        "(AGENTS.md) you may have inherited. Task: <task file>. Demand folder: <demand dir>. Finish "
        "with the JSON of your OUTPUT section.` plus the MCP choice.",
        "- If your spawn tool takes an agent type/role, pass that name (the cell of *Agents and effort*); "
        "the definition file is the base agent's, the same for its exceptions.",
        "- Sub-agents inherit your sandbox, rules and MCP servers: the task must say which MCP to use, and "
        "only the agents allowed to edit code may edit it (their definition says so).",
        "- Wait for the sub-agent to finish. Then record it — this reads the real token usage of the "
        "sub-agent session, appends `metrics.md` and prints the `header` and `summary` you must show:",
        "", "```", record_hint(codex=True, global_mode=global_mode), "```", "",
        f"- There is no exploration role: for broad code exploration spawn `{example}` (its lowest-effort exception, if any) "
        "asking for `file:line` pointers, or read short excerpts yourself.",
        "- Your own skills: see the *Skills* section — read each `SKILL.md` and follow it when the "
        "workflow or a trigger says to use it.",
    ]
    return "\n".join(lines)


def headless_delegation_section(provider: str, example: str) -> str:
    lines = [
        "## How to delegate", "",
        "Every agent runs headless, one process per task, in the same provider as you. Always run from "
        f"the AiDW root (`{ROOT.as_posix()}`), exactly in this form (the permission rules match it):",
        "",
        "```",
        "python aidw.py delegate --agent <name> --effort <low|medium|high|xhigh|max> "
        "--task <task.md> --demand <demand dir> [--label <step>-r<N>]",
        "```",
        "",
        f"- `--agent`: the agent name from the Team table (e.g. `{example}`) or its role.",
        "- `--effort`: the agent's default in *Agents and effort*, or an exception when its reason applies. Omit "
        "it only for models marked `—`.",
        "- `--model <key>`: only for an exception whose cell names a model, or when the user asked for another "
        "model for this task.",
        "- The command prints one JSON line: `header`, `summary`, `state`, `output` (the agent's final "
        "JSON), `result_file`, `denials`, tokens and duration. The full answer is in `result_file` — read "
        "it only when needed. The same JSON is saved next to it (`resultado-<agent>-<label>.json`): if you "
        "lost the command output, read it from there.",
        "- Usage is appended to `metrics.md` in the demand folder automatically; never estimate it.",
        "- Never call the provider CLI (`claude -p`, `codex exec`) yourself: the delegate sets the "
        "agent's instructions, model, effort, sandbox and MCPs.",
    ]
    if provider == "claude":
        lines += [
            "- A delegation can take many minutes: run it with the Bash/PowerShell tool in the "
            "**background** (`run_in_background: true`) and continue when it notifies you; parallel "
            "tickets are parallel background commands.",
            "- Cheap exploration: the built-in `Explore` subagent (read-only) is fine for sweeping code "
            "and returning `file:line` pointers. The AiDW agents are **not** subagents in this mode — "
            "reach them only through the delegate.",
        ]
    else:
        lines += [
            "- A delegation can take many minutes: give the shell command a long timeout (at least "
            "3600000 ms). If the tool returns while the process is still running, keep polling that same "
            "process until it exits — never conclude before the JSON line appears (or read it from the "
            "`.json` file above once the process ended).",
            "- The delegate starts another Codex process; if your sandbox blocks it (no network), rerun "
            "it asking for escalated permissions — the project rules allow this command.",
            "- There is no exploration subagent: for broad code exploration delegate a read-only task to "
            f"`{example}` with its lowest effort asking for `file:line` pointers, or read short excerpts yourself.",
            "- Your own skills: see the *Skills* section — read each `SKILL.md` and follow it when the "
            "workflow or a trigger says to use it.",
        ]
    return "\n".join(lines)
