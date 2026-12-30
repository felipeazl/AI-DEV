"""Describe delegation, effort and routing rules: Claude's native subagents and T3 Code."""

from __future__ import annotations

from aidw_core.config.defaults import EXPLORER, ORCHESTRATOR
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


def record_hint(global_mode: bool = False) -> str:
    usage = "--tokens <subagent_tokens> --tool-uses <tool_uses> --duration-ms <duration_ms>"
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


def t3_delegation_section(global_mode: bool = False) -> str:
    cmd = aidw_command(global_mode)
    return "\n".join([
        "### Host routing", "",
        "Who performs each function (`explore`, `code`, `docs`, `tests`, `research`) in T3 Code comes from "
        "`functions` in `aidw.py providers --json`; the route decides. "
        "Always run route before delegation. Its method overrides native instructions. For inline, execute the role "
        "in this chat. "
        "The chat plans, reviews, defines QA criteria and guides manual QA. Workers only receive approved tasks. "
        "Workers start on DeepSeek Flash High; after consecutive failures on the same delivery (a run in error or "
        "without a valid result, or work you sent back) `route` moves to DeepSeek Flash Max by itself. So route again "
        "before every run, with the same `--delivery`, and use `--kind fix` whenever you send work back. When `route` "
        "warns that Max keeps failing, stop and take it to the user.",
        "On Claude Code keep native agents. On T3, planner and reviewer run inline in the current chat, "
        "including review rounds; do not spawn them. Read the installed role contract (portable T3: .aidw/t3/agents/<route.agent>.md) and follow "
        "its role instructions and output contract.",
        "On T3, for QA use --qa-task plan|manual|data|automated (default plan): plan and manual run in the current chat; "
        "data and automated use the routed worker. T3 workers use the provider, model and effort `route` selects for "
        "each function (OpenCode Go DeepSeek Flash High when nothing is chosen), moving within the model's efforts "
        "after consecutive failures on the same delivery via `route`. For T3 delegation obtain orchestrator_capabilities and save its JSON to "
        "<State dir>/t3-capabilities.json before routing. Call delegate_task with "
        "target.providerInstanceId=route.t3_provider and target.model=route.model_id. When effort is supplied set "
        "target.options[route.effort_option]=route.effort; otherwise omit options.",
        "When capabilities or the routed model are unavailable, stop and report the error. Never swap providers "
        "silently.",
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


def delegation_section(cfg: dict, resolved: dict, global_mode: bool = False) -> str:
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
        "", "```", record_hint(global_mode=global_mode), "```", "",
        "  `--agent` is the `subagent_type` you used; the numbers are the "
        "ones in the Agent result (`subagent_tokens`, `tool_uses`, `duration_ms`). Never estimate.",
        "- With the `aidw-mods` plugin loaded (Claude Code only, on in orchestrator mode; docs/mods.md):",
        "  - The record is automatic: the Agent result (or, for a background agent, a note when it finishes) "
        "carries `AiDW: delegation recorded…` with the `header` and `summary` to show. Then do **not** run "
        "`record` for it; run it yourself only when that line is missing or says the mod could not record.",
        "  - An Agent call that breaks the delegation rules (missing `route`, `model`/`effort` that disagrees with "
        "`route`, a role `route` keeps in the chat or sends to T3, disabled/unknown agent, missing folder, a "
        "pasted input) comes back denied with `AiDW (delegation lock)` and the reason: fix the call, never work "
        "around it.",
        "  - The AiDW panels (`/panel`, `/metrics`, `/review-tests`) only show the demand: every decision "
        "(findings, manual steps, what to publish, PR approval, doubts) is asked and answered in chat.",
        explore_line(resolved),
        "", t3_delegation_section(global_mode),
    ]
    return "\n".join(lines)
