"""How to delegate: Claude's native subagents and T3 Code."""

from __future__ import annotations

from aidw_core.config.defaults import ORCHESTRATOR
from aidw_core.installation.render_sections import aidw_command
from aidw_core.installation.t3_state import T3_PROFILE_DIR


def delegation_section(resolved: dict, ns: str = "") -> str:
    """The rules common to every mode: `route` first, the call, the record and what differs on T3 Code."""
    aidw = aidw_command()
    agents = [f"`{ns}{a['name']}`" + ("" if a["enabled"] else " (disabled: do not call)")
              for role, a in resolved.items() if role != ORCHESTRATOR]
    return "\n".join([
        "## Delegating", "",
        f"Agents: {', '.join(agents)}.", "",
        f"1. Run `{aidw} route --role <explorer|coder|reviewer> --demand <demand dir> [--delivery E1] "
        "[--failures N] [--round N] [--risk contract,migration,sql_write,concurrency,auth,complex]` before every delegation. "
        "`--failures`: how often this delivery failed or came back (Claude Code only). "
        "`--round`: the review round. From round 2 on the reviewer runs on a lighter model, so say in `--risk` what the "
        "fixes touch: `auth` (authentication or permission), `sql_write` (any database script, or code that writes "
        "data), `migration`, `complex` (very complex code). Any of these brings the stronger model back.",
        "2. On Claude Code, call the `Agent` tool with the agent's `subagent_type`, the route's `model` and `effort` "
        "and the prompt `Task: <file>. Demand folder: <dir>.`",
        "3. The aidw-mods mod records the run by itself. Only when its line `AiDW: delegation recorded` is missing, "
        f"run `{aidw} record --agent <name> --model <route.model_id> --effort <route.effort> --label <label> "
        "--demand <dir> --state <state>`.",
        "", "**T3 Code** (`route` answers `method` `t3` or `inline`):",
        f"- `inline`: do the role's work in this chat, following `{(T3_PROFILE_DIR / 'agents').as_posix()}/<agent>.md`.",
        "- `t3`: before routing, save `orchestrator_capabilities` to `<State dir>/t3-capabilities.json`. Call "
        "`delegate_task` with `target.providerInstanceId` = `route.t3_provider`, `target.model` = `route.model_id` "
        "and, when there is an effort, `target.options[route.effort_option]` = `route.effort`. Give the child the "
        "agent file, the task file and the demand and worktree paths.",
        f"- Around the explorer and the reviewer: `{aidw} guard snapshot --worktree <wt> --demand <dir>` before and "
        "`guard check` (same arguments) after. If it changed, stop and ask the user, with the diff.",
        f"- Record with `{aidw} record --agent <name> --provider <route.provider> --model <route.model_id> --effort "
        "<route.effort> --host t3 --t3-task <taskId> [--executed-model <executedModel>] --demand <dir> --label "
        "<label> --delivery <E1> --state <state>`; `--state failed` when no valid JSON came back.",
        "- A model or provider that is unavailable: stop and report it. Never swap providers.",
    ])
