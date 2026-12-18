# Agents

An agent is a **role** with a definition (`agents/<role>/AGENT.md`), tools and skills. The orchestrator is the main
chat; the others are **7 base delegated agents** (`explorer`, `researcher`, `planner`, `coder`, `reviewer`, `qa`,
`documenter`), run
either as the chat provider's native subagents (`Agent` on Claude, `spawn_agent` on Codex, subagent on Gemini) or
cross-provider via T3 Code (`delegate_task`) or `aidw.py delegate --provider`. There are no variant copies.

There are eight roles in all: orchestrator, explorer, researcher, planner, coder, reviewer, qa and documenter.

## Role and name

The **role** is fixed and is what AiDW uses internally (`coder`, `reviewer`…). The **name** is what you see and can be
changed in `aidw.config.toml` (by default it equals the role). In Claude Code the 7 agents are called `aidw:<name>`; on
Codex, `aidw-<name>`; on Gemini CLI, `aidw-<name>`.

| Role | Tools | Writes code? |
|---|---|---|
| `orchestrator` | the chat's | no (only when you ask, or when maintaining AiDW itself) |
| `explorer` | read, shell (SELECT through the context's validator), writes its report | no |
| `researcher` | read, web search/fetch (`WebSearch`, `WebFetch`), `Context7`, writes its report | no |
| `planner` | read, shell, writes the plan | no |
| `coder` | read, edit, shell | **yes**, only in the worktree |
| `reviewer` | read, shell, writes the review | no |
| `qa` | read, shell, browser (Playwright, Chrome DevTools; Claude in Chrome as a fallback), writes the script and report | no (asks the coder for adjustments) |
| `documenter` | read, edit, shell, board | only text (Tasks, PR) |

Each role also gets the MCP servers `config/mcp.toml` allows it, minus the tools the context blocks for it
(`disallowed_tools`).

## What each one does

**Orchestrator** — drives the demand end to end: understands the card, orders the exploration and the plan, **reads the
plan** and brings it to your approval, starts the code, the Tasks and the test script in parallel, brings you the
review findings, runs the manual test steps with you and, with your OK, commits, pushes and opens the PR. It never
reads code or drives a browser itself: finding a cause is the explorer's job, the browser is qa's.

**Explorer** — the cheap reader. Gets numbered questions ("where is the validation?", "what is the contract of endpoint
X?") and answers with `file:line` or the query that proves it: ids, enums, real data through the context's SELECT
validator, read-only API calls. Does not design the solution or change anything. Its report
`exploration-<topic>.md` is reused by the plan. In **survey mode** it validates each point of the card and maps the flow
end to end. It is also the agent behind `/aidw ask`, `/aidw investigate`, `/aidw card`, `/aidw kb-review`, `/aidw refine` and `/aidw explain`.

**Researcher** — optional auxiliary to the explorer. Invoked only when code, environment reads and the knowledge base
alone leave gaps below high confidence (external APIs, library/framework versions, runtime/OS behavior, standards/RFCs
or internal documentation outside the explored repo). Searches internal docs, `Context7`, official docs, GitHub issues
and repos, technical articles and videos (stripping secrets and internal context names before any web query), writing
`research-<topic>.md` with cited sources. Never called by default when the explorer already has high confidence.

**Planner** — writes `plan-<id>.md` (skill `to-spec`, preloaded): a **spec-driven, short, self-contained** plan —
verified premises, current and desired behavior, the card's acceptance criteria and business rules (`CA1`, `RN1`), and
the **deliveries** `E1`, `E2`… Each delivery is what one coder finishes in one pass: the files and what changes in each,
the criteria it covers, the code tests it needs, the repository docs it makes stale, and the build. In **fix mode** it
applies the adjustments you asked for. If it needs code it does not know, it returns `plan_needs_exploration`.

**Coder** — implements **one delivery at a time** in the worktree, follows the project's conventions, runs only the
plan's build and test commands, reviews its own diff and saves the patch. On an environment block it reports the exact
command and error and stops. It never commits: the work stays in the worktree until the PR step. Code tests only where
end-to-end testing cannot see (a calculation, a mapping, a state transition…). **Test adjustment** (asked by qa): a
temporary change marked `AIDW-TEST`, in its own patch; the review and the commit never see it.

**Reviewer** — reviews each delivery's **diff** against the plan in one pass (skill `code-review`, preloaded):
quality (the team's guide and the repository's conventions), **bugs** (each with a failure scenario) and **security**
(each with an attack path). Each finding has a stable ID, severity, category, the minimal fix, the code before and
after, and a **recommendation** (keep or discard, and why). When the context has a review checklist, it runs only the items
whose trigger appears in the diff. Reviewing the fix of an **escape** (a bug QA returned, a change the team's review
asked for), it also drafts a *checklist candidate* for `/aidw:done`. In **PR mode** (someone else's PR) each finding worth telling
the author comes with a draft comment; it never comments, approves or completes a PR.

**QA** — two moments:
1. **Script and data** (`plan` mode, in parallel with the coder): `test-script-<id>.md` with each `CA`/`RN`, steps,
   expected result, evidence and how to prove it (`auto-api`, `auto-browser`, `auto-suite` or `manual`), and the test
   data, listing under *Approvals* what must be created or changed.
2. **Test** (`test` mode, after your code review): checks the script against the final diff, runs the approved writes
   and the automatic steps and marks ✅/❌ with evidence. Manual steps are left for you and the orchestrator. A browser
   step it cannot run because no browser connects becomes `manual` with the note `browser_unavailable`, so a new qa can
   run it once you connect the browser.

**Documenter** — after the plan approval, writes the demand's README (`readme-<id>.md`: what the card delivers, in
plain words, without the plan's technical detail or your decisions), attaches it to the card when the context says
so and creates one Task per delivery; the plan stays in the demand folder as the agents' spec. After the tests, it updates the README with what was
done and tested and writes `pr-<id>.md` (commit message, title, description, work items, pending items for QA). The
orchestrator commits, pushes, opens the PR and swaps the README on the card with your OK. In **work item** mode
(`/aidw investigate`, `/aidw card`) it drafts a User Story or technical debt, created only with your OK of the
fields.

## Models and effort

AiDW routes **every delegation dynamically** with `aidw.py route` before spawning the agent. Each role has a
complexity matrix, optional floors, a model family ruler per provider and a local execution profile.

| Role | Light | Standard | Complex | Floor |
|---|---|---|---|---|
| `orchestrator` | chat model & effort (never overridden) | — | — | — |
| `explorer` | `fast` · medium | `fast` · medium | `mid` · high | — |
| `researcher` | `fast` · medium | `mid` · medium | `top` · high | — |
| `planner` | `mid` · high | `mid` · high | `top` · high | `mid` · high |
| `coder` | `mid` · medium | `mid` · high | `top` · medium | — |
| `reviewer` | `mid` · high | `mid` · high | `top` · high | `mid` · high (r1) |
| `reviewer` (fix / trivial) | `mid` · low | `mid` · medium | `mid` · medium | — |
| `qa` | `mid` · medium | `mid` · medium | `mid` · high | — |
| `documenter` | `fast` · medium | `fast` · medium | `fast` · medium | — |

### How `aidw.py route` decides

1. **Complexity level (`light | standard | complex`):** computed from the delivery's structured `- Complexity: files=<N>,
   systems=<N>, signals=[...]` block (written by `planner` in `plan-<id>.md`), card type, survey SP and round. High-risk
   signals (`contract`, `migration`, `sql_write`, `concurrency`, `performance`, `auth`, `legacy_no_tests`) raise the level.
   The orchestrator can raise **at most one level** with `--raise-to` and a named `--reason`, and can never lower it or
   drop below a floor.
2. **Execution profile & provider:** reads `[execution] profile` and `providers` from `aidw.config.toml`:
   - `native`: uses the chat's provider for every role.
   - `work`: primary **Claude** (`planner`, `coder`, `explorer`, `qa`), secondary **Gemini** (`reviewer`, `documenter`, `researcher`),
     and **Codex** fallback only if both Claude and Gemini fail. Keeps round-1 provider stickiness on re-reviews.
   - `personal`: **Codex** primary, **Gemini** (`reviewer`, `documenter`, `researcher`); **never Claude**.
   - `custom`: reads explicit per-role lists from `[routing]` in `aidw.config.toml`.
3. **Model family ruler (`config/models.toml` + `aidw.py models`):** resolves each tier to the newest model version of that
   family available in the live catalog (or `t3-capabilities.json`). Chat-only families (`fable`, `astra`) are **never**
   picked for agents. `aidw.py route` writes the decision into `<demand>/routes.json` (which `aidw-mods` validates).

**The orchestrator runs with the model and effort of the chat it is opened in — `[agents.orchestrator]` only sets
the recommendation shown in the Runtime section.**

### Where the defaults live

| What | Where |
|---|---|
| Complexity matrix (`light`/`standard`/`complex`), `floor` and `[rules]` | `[routing.matrix.<role>]` in `orchestrator/config/routing.toml` |
| Role defaults (`enabled`, `model` tier, `effort`) | `DEFAULT_AGENTS` in `aidw.py` |
| Provider family ruler (`top`/`mid`/`fast`, `chat_only`) and catalog | `[providers.<p>]` and `[models.*]` in `config/models.toml` |
| Your local profile, model ruler overrides and agent names | `[execution]`, `[routing]`, `[models.<p>]`, `[agents.<role>]` in `aidw.config.toml` |
| A team's overrides of rules and routing matrix | `contexts/<name>/routing.toml` (merged on top of the core file) |

`python aidw.py status --agents` prints the resolved base agents, and `python aidw.py route --session` shows the active
session's routed provider, model, tier and method per role.

### Change model and effort

**By profile (recommended)** — set `[execution]` in `aidw.config.toml` (`work`, `personal`, `native` or `custom`), then
run `python aidw.py install` and open a new chat.

**Per-role override** — in `aidw.config.toml`, then `python aidw.py install`:

```toml
[agents.coder]
model = "opus"            # a key of config/models.toml; without it, `aidw.py route` selects by tier
effort = "medium"         # overrides default effort

[routing]
reviewer = ["gemini", "claude", "codex", "chat"]   # custom provider priority for one role
```

**When a provider ships a new model family** — `aidw.py models` warns and shows how to assign it in `[models.<p>]`
inside `aidw.config.toml` (`top = "<family>"`, `mid = ...`, `fast = ...`, or `chat_only = [...]`).

**The orchestrator** — pick the model and effort in the chat itself (Claude Code's model picker or `/model`).

**For one task** — tell the orchestrator ("use Opus for the coder on this ticket"). It passes `model` in that
delegation only because you asked; the `aidw-mods` lock checks `routes.json` and rejects unrequested model overrides.

### Model family equivalence

`config/models.toml` uses Claude as the reference ruler and maps each tier to equivalent families across providers:

| Tier | Claude (`claude`) | Gemini (`gemini`) | Codex (`codex`) |
|---|---|---|---|
| `top` | `opus` | `carbon` | `sol` |
| `mid` | `sonnet` | `neon` | `terra` |
| `fast` | `haiku` | `hydrogen` | `luna` |
| `chat_only` (orchestrator only) | `fable` | — | `astra` |

On Claude, `model_id` is the self-resolving alias (`opus`, `sonnet`, `haiku`). On Codex and Gemini, `aidw.py models`
picks the newest version matching the family from `~/.codex/models_cache.json`, `~/.gemini/`, or `state/t3-capabilities.json`.

## Output contract

Every agent ends with **one** JSON block:

```json
{
  "state": "<one of the agent's states>",
  "files_changed": [],
  "commands": ["<exact commands it ran>"],
  "errors": [],
  "questions": [],
  "approvals": [],
  "notes": []
}
```

`state` decides the next step ([workflow.md](workflow.md#how-the-next-step-is-chosen)). `questions`: what blocks, with
options. `approvals`: locked actions proposed (exact command or text) for the orchestrator to ask your OK.

| Agent | States |
|---|---|
| explorer | `exploration_complete`, `environment_blocked` |
| researcher | `research_complete`, `environment_blocked` |
| planner | `plan_ready`, `plan_has_open_questions`, `plan_needs_exploration` |
| coder | `implementation_complete`, `implementation_failed`, `environment_blocked`, `implementation_has_open_questions`, `policy_requires_approval` |
| reviewer | `review_findings`, `review_approved`, `pr_review_done` (PR mode), `agent_wrote` (if a read-only cross-provider reviewer edited a file) |
| qa | `test_plan_ready`, `test_plan_has_open_questions` (plan); `tests_passed`, `tests_failed`, `manual_test_required`, `test_adjustment_needed`, `environment_blocked`, `policy_requires_approval` (test) |
| documenter | `task_complete`, `pr_ready`, `environment_blocked`, `policy_requires_approval` |

## What an agent receives

`install` assembles each agent's definition in layers:

1. `agents/<role>/AGENT.md` from the core: ROLE, INPUT, PROCESS, OUTPUT and RULES.
2. The core policies (`orchestrator/policies/`) and the context's (`contexts/<name>/policies/`).
3. What the context includes for the role (`[agents.<role>] include`).
4. The role's reference list (`reference`), with when to read each; the content is **not** in the prompt.
5. The context's *Systems*: repositories, stack, build and test commands.
6. The role's skills (core and context); the `preload` ones come already loaded.
7. The language rule: reports are written in the context's language.

At delegation time the orchestrator passes only paths: the plan and the delivery, the previous report, a short task
file when there is one. The less an agent has to search, the less it spends.

## Turn agents on and off

```toml
[agents.qa]
enabled = false           # the orchestrator never delegates to it and does its step cheaply, or skips it
```

With the explorer or planner off, the orchestrator does that step itself. The orchestrator cannot be turned off. An old
config with `[agents.api-db]`, `[agents.bug-hunter]` or `[agents.security]` (removed roles) is accepted with a warning.
Names that collide with the CLI's own agents (`plan`, `explore`, `default`, `general-purpose`…) are refused.

## Create an agent

1. `agents/<role>/AGENT.md` with frontmatter `tools` and `description`, and the sections ROLE, INPUT, PROCESS, OUTPUT
   (with its `state` values) and RULES.
2. The new states in `[rules]` of `orchestrator/config/routing.toml`.
3. The role in `DEFAULT_AGENTS`, `DEFAULT_NAMES`, `DELEGATED_ROLES`, `PROFILE_PREFERENCES` and `RUN_PROFILE` in `aidw.py`.
4. Its complexity matrix in `[routing.matrix.<role>]` of `orchestrator/config/routing.toml`.
5. `[agents.<role>]` in `aidw.config.example.toml` and, if needed, the MCPs in `config/mcp.toml`.
6. `python tests/run.py` and `python aidw.py install`.
