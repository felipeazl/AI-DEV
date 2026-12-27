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
Codex, `aidw-<name>`; on Antigravity, `aidw-<name>`.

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
A premise it could not confirm and that can change what a user can do (a limit, a configuration value) comes to you as a
question before the approval, with the effect if the real value is lower and if it is higher.
When the task cites `PRODUCT.md`, `DESIGN.md` or `SECURITY.md`, it reads them before designing and the plan points to the
line that limits the solution ([contexts.md](contexts.md#product-design-and-security-models)).

**Coder** — implements **one delivery at a time** in the worktree, follows the project's conventions, runs only the
plan's build and test commands, reviews its own diff and saves the patch. On an environment block it reports the exact
command and error and stops. It never commits: the work stays in the worktree until the PR step. Code tests only where
end-to-end testing cannot see (a calculation, a mapping, a state transition…). **Test adjustment** (asked by qa): a
temporary change marked `AIDW-TEST`, in its own patch; the review and the commit never see it. When the system declares
`Verify`, it runs it after build and tests before `implementation_complete`, fixes a failure and never weakens the
reference it compares against (a wrong reference goes back as an open question), reporting `validation.verify`
([contexts.md](contexts.md#systems)).

**Reviewer** — reviews each delivery's **diff** against the plan in one pass (skill `code-review`, preloaded):
quality (the team's guide and the repository's conventions), **bugs** (each with a failure scenario) and **security**
(each with an attack path). Each finding has a stable ID, severity, category, the minimal fix, the code before and
after, and a **recommendation** (keep or discard, and why). When the context has a review checklist, it runs only the items
whose trigger appears in the diff. Reviewing the fix of an **escape** (a bug QA returned, a change the team's review
asked for), it also drafts a *checklist candidate* for `/aidw:done`. In **PR mode** (someone else's PR) each finding worth telling
the author comes with a draft comment; it never comments, approves or completes a PR. It checks `validation.verify`
(`skipped` without an acceptable reason is a finding) and flags changes to the reference `Verify` compares against.
When the task cites `SECURITY.md`, it is the threat model: a `CRITICO` security finding cites the `S<n>` line that makes
the threat real, or says `not in the threat model` / `no threat model`
([contexts.md](contexts.md#product-design-and-security-models)).

**QA** — the chat defines criteria, plans tests, and conducts manual steps with you, collecting evidence. In T3 Code,
`--role qa` defaults to `--qa-task plan`; `plan` and `manual` run in chat. With OpenCode on (T3 or Claude Code),
DeepSeek runs only authorized test data search (`--qa-task data`) and automated backend/web checks
(`--qa-task automated`); `plan` and `manual` stay in the chat.

**Documenter** — after the plan approval, writes the demand's README (`readme-<id>.md`: what the card delivers, in
plain words, without the plan's technical detail or your decisions), attaches it to the card when the context says
so and creates one Task per delivery; the plan stays in the demand folder as the agents' spec. After the tests, it updates the README with what was
done and tested and writes `pr-<id>.md` (commit message, title, description, work items, pending items for QA). The
orchestrator commits, pushes, opens the PR and swaps the README on the card with your OK. In **work item** mode
(`/aidw investigate`, `/aidw card`) it drafts a User Story or technical debt, created only with your OK of the
fields.

## Models and routing

In T3 the chat plans, reviews, defines QA criteria and guides manual testing. Search, research, documentation, implementation, test data and automation use DeepSeek Flash through OpenCode Go at `variant=high`; after 2 consecutive failures of the role on the same delivery `route` moves it to `variant=max` when the catalog offers it (otherwise it stays on High with a warning). Missing support stops delegation. In Codex and Antigravity the host chat plans and reviews. Codex routes implementation to Luna, Terra or Sol by increasing complexity. Antigravity uses Helium at medium or high.

On Claude Code the chat orchestrates. The providers are turned on in Claude Code for the machine with `/aidw providers`
(or the Providers panel). With **OpenCode** on, the chat also keeps planning, review and QA planning inline; **Codex**
gives the reviewer a second opinion on standard and complex deliveries (once per delivery, first round, read-only, in
parallel with the review) and **Antigravity** does the researcher's web research (read-only). OpenCode runs the
explorer, the coder, the documenter and the QA's test data and automated tests (DeepSeek Flash High; Max after 2
consecutive failures of the role on the same delivery). Each accepted delivery has its usage and cost in
`delivery-metrics.md` (`record --accepted --delivery E1`). With OpenCode off, the planner, reviewer and the other roles run
as native Claude agents; Codex and Antigravity still take their roles when on, and without Antigravity the researcher
runs on a cheaper Claude model. With OpenCode on, the orchestrator uses as many workers as the work asks for (parallel
explorers, one coder per worktree). It splits a delivery between coders (as many as there are independent parts, each in its own worktree)
only when it is wide and loose, with many changes in different files that do not depend on each other; a tied change
stays with one coder. It reads every diff itself and only calls a demand done when each criterion has
evidence. See [commands.md](commands.md#providers-in-claude-code).

Native hosts use the chat provider and the matrix below. In Claude, the `aidw-mods` lock checks `routes.json` and rejects a `model` you did not ask for.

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

Each agent starts without chat history. For implementation, the orchestrator identifies one approved delivery,
its CA/RN IDs, worktree, base revision, plan and output paths. The plan specifies interfaces, decisions, boundaries,
commands and expected results. Dependent deliveries and changes to shared files run sequentially.

If the code contradicts the plan, the agent returns `implementation_has_open_questions` with evidence and a question.
Only implemented criteria belong in `covers`. In `notes`, the agent links each criterion to changes, tests and
pending checks. Manual checks await the user's evidence.

For OpenCode CLI tasks, when all relevant systems are known, start the task file with
`AiDW-Systems: id1, id2`, using actual context IDs. The detailed system section then includes those systems and
their transitive dependencies. Omit the line when unsure. The short system index and permissions are unchanged.
Keep briefs focused and provide a patch path when a patch is needed.

OpenCode CLI tasks can also include `AiDW-MCP: context7, playwright` in the consecutive metadata lines at the
start of the task. Use actual server IDs authorized for the role, and include every server required by the task
or policy. Use `AiDW-MCP: none` for a self-contained task that needs no MCP. Omit the line when unsure to keep
the role's available servers. Malformed, duplicate or unauthorized selections expose no servers for that run.
References remain available to read when needed. A result rejected by contract validation requires correction
before acceptance.
For the headless Claude CLI, an explicit `AiDW-MCP: none` disables MCP loading using
`--strict-mcp-config`. Named server lists do not change Claude CLI loading. The native Claude chat is unaffected.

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
3. The role in `DEFAULT_AGENTS`, `DEFAULT_NAMES`, `DELEGATED_ROLES`, `RUN_PROFILE` in `aidw.py`.
4. Its complexity matrix in `[routing.matrix.<role>]` of `orchestrator/config/routing.toml`.
5. `[agents.<role>]` in `aidw.config.example.toml` and, if needed, the MCPs in `config/mcp.toml`.
6. `python tests/run.py` and `python aidw.py install`.
