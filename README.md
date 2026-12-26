# AiDW

[Português (Brasil)](README.pt-BR.md)

**AiDW** (AI Development Workflow) is a **multi-provider agentic development** workflow for **T3 Code**, **Claude Code**,
**Codex**, **Gemini CLI** and **Antigravity**: a workflow, a team of agents and a set of skills. You talk to **one chat**,
the **orchestrator**, the way you would talk to a tech lead. It understands the request, sends a cheap agent to read the
code, orders a short self-contained plan, brings the plan to you for approval, delegates the code, the review and the
tests, and calls you at the points that are yours: the plan, the review findings, your code review, the manual test
steps and the OK for the PR.

```text
 You ─► /aidw go 1234
           │
           ▼
     orchestrator ── understands ─► explorer reads the code ─► planner writes the plan ─► you approve
           │
           ▼
     coder implements (isolated worktree)  ‖  documenter creates the Tasks  ‖  qa writes the test script and data
           │
           ▼
     reviewer (quality, bugs, security) ─► you decide the findings ─► coder fixes ⇄ reviewer
           │
           ▼
     your code review ─► qa tests (API, browser) + you run the manual steps ─► PR with one OK ─► done
```

> **Multi-provider by design.** Works inside **T3 Code** (cross-provider `delegate_task` + diff panel per demand
> thread), **Claude Code** (`aidw` plugin with hooks, permission rules, `/aidw diff` and optional CLI providers
> OpenCode, Codex and Antigravity), **Codex CLI** (`install
> --provider codex`, agents and `~/.agents/skills/aidw-*` skills — also discovered by **Antigravity**), and
> **Gemini CLI** (`install --provider gemini` extension). Outside T3 Code, `aidw.py delegate --provider` bridges
> providers. See [docs/claude-and-codex.md](docs/claude-and-codex.md).

## Why

| Without AiDW | With AiDW |
|---|---|
| One chat does everything. | Native CLI uses chat-provider agents; Claude Code can turn on OpenCode, Codex and Antigravity for their roles; T3 uses the chat for planner and reviewer and DeepSeek Flash High (OpenCode Go) for the other roles. |
| The same expensive model reads files and decides architecture. | **Model, effort and provider per delegation**: `aidw.py route` picks tier and effort from each delivery's complexity signals and the host policy. |
| You review what the model wrote, alone. | The **reviewer** covers quality, bugs and security; you decide each finding. In T3 this review runs inline in the chat. |
| Team rules repeated in every prompt. | A **context** keeps systems, build commands, conventions and policies; every agent gets them. |
| The model decides what is safe. | **The model is never the last barrier**: CLI permissions, hooks and validators block what is risky. |
| Close the chat, lose the thread. | Each demand has a folder, a state and metrics: you **resume** where you stopped and see what each step cost. |

## Contents

1. [Install](#1-install)
2. [Use](#2-use)
3. [What comes included](#3-what-comes-included)
4. [Configure](#4-configure)
5. [Security](#5-security)
6. [Documentation](#6-documentation)

## 1. Install

### Prerequisites

| Tool | For | Install (Windows) |
|---|---|---|
| **Python 3.11+** | `aidw.py` (standard library only, no `pip install`) | `winget install Python.Python.3.13` (`setup.ps1` offers it) |
| **Git** | repositories, worktrees and AiDW itself | `winget install Git.Git` |
| **Node.js LTS** | local MCP servers through `npx` | `winget install OpenJS.NodeJS.LTS` |
| **Claude Code** | orchestrator, native subagents, hooks, mods, `/aidw diff` and permission rules | `irm https://claude.ai/install.ps1 \| iex` |
| **T3 Code** (optional) | multi-provider desktop UI (Claude, Codex, Gemini/Antigravity) with per-demand threads and diff panel | — |
| **Gemini CLI / Antigravity** (optional) | CLI provider in Claude Code (web research) or skills via `~/.agents/skills`; Gemini CLI extension | provider: the Antigravity CLI (`agy`), signed in; extension: `npm i -g @google/gemini-cli` |
| **Codex CLI** (optional) | standalone provider, second opinion in Claude Code, agents (`~/.codex/agents`) and skills (`~/.agents/skills`) | `npm i -g @openai/codex` |

No API key is needed: everything runs on the CLI login (Claude subscription, OpenCode, Google/Antigravity or ChatGPT account).

### Steps

Log in to Claude Code once before the setup (run `claude` and authenticate). Then:

```powershell
git clone https://github.com/felipeazl/AI-DEV.git C:\AiDW
cd C:\AiDW
git clone <your context url> contexts\<name>    # optional: your team's rules (docs/contexts.md)
.\setup.ps1                                     # Linux/macOS: ./setup.sh
python aidw.py install                          # makes /aidw available in any folder
.\doctor.ps1                                    # confirms everything; ends with READY or NOT READY
```

| Step | What it does |
|---|---|
| `setup` | Makes sure Python is there, runs the **wizard** and writes `aidw.config.toml`. Checks Git, Node, the CLIs and the login (offers to install what is missing), creates missing folders, installs the plugin, offers to register the context's MCPs and ends with `doctor`. |
| `install` | Builds the **`aidw`** plugin (7 base agents, skills, commands, hooks) and the **`aidw-mods`** plugin ([mods](docs/mods.md)) and installs both in Claude Code (CLI and desktop app). Adds AiDW's own rules to `~/.claude/settings.json`, only its items. Also updates Codex and Gemini when previously installed (or with `--provider gemini\|codex\|all`). |
| `install --provider codex \| gemini` | Optional. Installs the `aidw-*` agents and skills for Codex and Antigravity (`~/.codex/agents`, `~/.agents/skills`) or the Gemini CLI extension (`~/.gemini/extensions/aidw/`). |
| `doctor` | Checks core, CLIs, login, the active CLI providers, context, environment variables, MCPs, folders and install. Changes nothing. |
| `providers [on\|off <name>]` | Optional. Turns OpenCode, Codex or Antigravity on or off in Claude Code for this machine (checks CLI and login); `providers --usage` shows the active plan quotas. |

**The wizard**, on a first install, offers the **recommended setup** (Claude Code, the default models and agents):
answer `y` and it only asks four things:

1. **Your projects' folders** — the folder(s) that hold your Git repositories, e.g. `C:/Repos`.
2. **MCPs** — Enter keeps all of them (browser, Chrome DevTools, Figma, library docs).
3. **Language** of the conversation.
4. **Context** — your team's rules. Your team has one: clone it into `contexts/<name>/` before the setup. None yet:
   pick *none*; later, in a Claude Code chat, `/aidw context create` reads your repositories, asks you about them and
   builds one ([docs/contexts.md](docs/contexts.md#create-a-context)).

Everything can be changed later with `python aidw.py configure` (the full wizard: each agent's model and effort,
agents to disable, names).

After `install`, **open a new chat**: `/aidw` shows up in any folder. A cheap first try that changes nothing, in a
repository folder: `/aidw ask how is X implemented?`.

- **Update:** `git pull` in AiDW (and in the context), then `python aidw.py install` and a new chat.
- **Another machine:** clone AiDW and the context, run `setup` and `install`. `aidw.config.toml` and the generated
  files are not versioned; `aidw.config.example.toml` is the template.
- **Uninstall:** `python aidw.py uninstall` removes only what `install` added.

## 2. Use

Open a Claude Code chat, preferably in the repository folder, and call `/aidw` with what you want. When the first
word is a mode, it goes straight to it; otherwise AiDW suggests the mode for the text and asks you, suggestion first:

```text
/aidw 1234                    ← card id or link: suggests go (implement it); a description of what to do works too
/aidw go 1234                 ← straight to the mode: go
/aidw go                      ← no argument: resume this folder's demand
/aidw pr-review 5678          ← review someone else's PR (no implementation)
/aidw survey 1234             ← survey: validate the card in the code and estimate (no implementation)
/aidw fix us-1234 bug 5678    ← a bug the QA returned: the short path on the demand
/aidw how does X work?        ← a question: suggests ask, answered with file:line
/aidw investigate <error>     ← root cause of a problem and, if it is a defect, the Bug drafted
/aidw refine 1234 1235        ← prepares the refinement: each card explained, ready or not, and the questions
/aidw explain 1234            ← explains a demand (or a flow) end to end, to understand it or take it over
```

The orchestrator detects the project, opens the demand (or **resumes from the recorded step**), creates the worktree,
moves the chat into it and drives the flow to the PR. It runs on its own between your fixed points (plan, review
findings, your code review, manual steps, PR), locked actions, real doubts and anything outside the plan.

### Chat commands

| Claude | Codex | What it does |
|---|---|---|
| `/aidw <mode or text>` | `$aidw <mode or text>` | The single entry. Modes: `go`, `fix`, `survey`, `pr-review`, `ask`, `investigate`, `card`, `kb-review`, `refine`, `explain`, `exit`, `diff` (Claude), `knowledge`, `context`, `providers` and the ones the active context adds |
| `/aidw:list` | `$aidw-list` | Lists the open demands, grouped by whose turn it is |
| `/aidw:done` | `$aidw-done` | Closes the task: writes what it learned into the context and commits the context |
| `/strip` · `/panel [tab]` · `/metrics` · `/review-tests` | — | Mods: hide/show the demand strip; open the General, Metrics and Tests and Review panels |
| `/providers` | — | Mods: opens the Providers panel, with the CLI providers of this machine, on/off switches and plan quotas |

What each mode does, and every command and flag: [docs/commands.md](docs/commands.md).

### Talking to the orchestrator

| You want | Say |
|---|---|
| Where it is | "Which step are we in?" |
| Another model for one task | "Use Opus for the coder on this one" |
| Lower cost | "This fix is small, use the coder medium" |
| The diff of another repository | "Show me the front-end diff" |
| An answer, no flow | "Just answer, don't delegate" |

Each agent result is shown with its **measured** header and summary (never estimated):

```text
## Coder - claude-sonnet High
Coder (e1-r1) | Claude Sonnet | effort high | 67,448 tokens | 156 s
```

### Where things live

- **Worktrees:** `<worktree root>/<demand>/<repo>` (default `C:/wt` on Windows, `~/wt` elsewhere), one per repository,
  each on its own branch. Your working copy is never touched.
- **Artifacts:** `<state dir>/<demand>/` — card summary, exploration, plan, diffs, reviews, your decisions, the test
  script, the PR text, `metrics.md` and `demand.json` (the state to resume).

## 3. What comes included

### Workflows

| Workflow | For | File |
|---|---|---|
| `development` | Feature, improvement, bug, technical debt or urgent fix, from the card to the PR | `workflows/development.yaml` |
| `pr-review` | Reviewing someone else's PR; the author fixes, you choose what is published | `workflows/pr-review.yaml` |
| `survey` | Estimating a demand before anyone implements it; read-only | `workflows/survey.yaml` |

Step by step: [docs/workflow.md](docs/workflow.md).

### Agents and per-delegation routing

AiDW defines **6 delegated agents** (`explorer`, `planner`, `coder`, `reviewer`, `qa`, `documenter`) plus the
`orchestrator` (the main chat):

| Agent | Does | Light / Standard | Complex |
|---|---|---|---|
| `orchestrator` | Main chat: drives, reads the plan, delegates, brings decisions to you, opens the PR with your OK | chat model & effort | — |
| `explorer` | Reads code and environment and answers numbered questions with `file:line` | `fast` (Haiku / Hydrogen) · `medium` | `mid` · `high` |
| `planner` | Writes the plan (`Complexity:` block per delivery); adjusts when you ask | `mid` (Sonnet / Neon) · `high` (**floor**) | `top` · `high` |
| `coder` | Implements one delivery at a time: code, tests, build | `mid` · `medium` (light) / `high` (standard) | `top` · `medium` |
| `reviewer` | Reviews the diff against the plan (quality, bugs, security); fix round → `mid` `low`/`medium` | `mid` (Gemini Neon or Claude Sonnet) · `high` (**floor** r1) | `top` · `high` |
| `qa` | Test script and data in parallel with code; then runs automated tests | `mid` · `medium` | `mid` · `high` |
| `documenter` | Demand README, Tasks on the board, and the PR text | `fast` (Gemini Hydrogen or Claude Haiku) · `medium` | `fast` · `medium` |

- Before every delegation, `aidw.py route` combines the delivery's `Complexity:` signals (`files`, `systems`, `signals`
  in `plan-<id>.md`), `[routing.matrix]` (`orchestrator/config/routing.toml`), the host policy
  and the **model family ruler** (`config/models.toml`, resolved to the
  newest available version via `aidw.py models`).
How routing, the family ruler, and overrides work: [docs/agents.md](docs/agents.md#models-and-routing).

In T3 Code, the chat owns QA criteria, the test plan, manual test steps, and evidence collection with you. DeepSeek Flash High (OpenCode Go) is delegated only to find authorized test data and run automated backend or web checks (`--role qa --qa-task data|automated`). The default `--qa-task plan` stays in chat; `manual` also stays in chat.

In Claude Code the chat orchestrates. With **OpenCode** on (turned on with `/aidw providers` or the Providers panel), the chat also keeps planning, review and QA planning inline, while OpenCode runs exploration, code, documentation and automated tests; **Codex** gives the reviewer a second opinion on standard and complex deliveries, and **Antigravity** does web research. With OpenCode off, the planner, reviewer and the other roles run as native Claude agents; Codex and Antigravity keep their roles when on.

### Skills

`to-spec` (planner), `code-review` (reviewer), `verify-premise`, `prepare-worktree`, `database-safe`, plus the modes
and commands `go`, `survey`, `fix`, `pr-review`, `ask`, `investigate`, `card`, `kb-review`, `refine`, `explain`, `exit`,
`diff`, `done`, `knowledge`, `context`, `providers`. See [docs/skills.md](docs/skills.md).

### Contexts

AiDW is **context-independent**. A **context** is a team's rule package in a private Git repository under
`contexts/<name>/`: systems and their build/test commands, rules per agent, policies, permissions, MCPs, skills,
validators and a knowledge base. Without one, AiDW runs on its generic rules. See [docs/contexts.md](docs/contexts.md).

## 4. Configure

Three layers, each one on top of the previous:

| Layer | Where | Versioned | Who changes it |
|---|---|---|---|
| **Core** | this repository: agents, skills, workflow, routing, model catalog, generic policies | yes | AiDW maintainers |
| **Context** | `contexts/<name>/`: systems, team rules, permissions, MCPs | yes (team repo) | the team |
| **Machine** | `aidw.config.toml`: your profile | no | you |

```toml
[ui]
language = "en"                     # language of the chat (BCP-47: "en", "pt-BR", ...)

[workspace]
project_dirs = ["C:/Repos"]         # where your repositories live



[agents.coder]                      # optional custom display name
name = "Dev"
```

The active context is kept in `state/config.json` via `python aidw.py context use <name>` (not in `aidw.config.toml`).
`python aidw.py configure` reruns the wizard; or edit by hand, run `python aidw.py install` and open a new chat. Field
by field, language settings, and host routing:
[docs/configuration.md](docs/configuration.md).

## 5. Security

**The model is never the last barrier.** On Claude Code:

- **CLI rules:** force push, `reset --hard`, `clean -f` and reading `.env` are always denied; what the context or your
  config marks as `ask` (commit, push, write SQL…) always asks for your OK.
- **Worktree and guard:** agents work in the worktree; hooks stop native agents from editing the main working copy,
  `aidw.py guard` snapshots and verifies read-only cross-provider agents (`state: "agent_wrote"` triggers approval),
  and commits with a leftover test adjustment are refused.
- **Privacy guard:** a context can declare `[privacy] terms` in `context.toml`; `doctor`, `context check`, and tests
  fail if any sensitive term appears in tracked AiDW files.
- **Per-agent scope:** each role has only the tools and MCP servers it needs.
- **Context validators:** risky operations go through scripts that refuse what is not allowed.
- **Locked actions become proposals:** the agent returns the exact command, the orchestrator asks for your OK once.
- **CLI providers:** OpenCode edits only the demand folder (and the coder's working directory) and blocks commit, push and policy denials; Codex's second opinion runs in its read-only sandbox; Antigravity denies writes and terminal. Quotas carry no account data.

On Codex as the host, AiDW installs none of this: only Codex's own approvals apply. Details: [docs/security.md](docs/security.md).

## 6. Documentation

| Document | Content |
|---|---|
| [docs/workflow.md](docs/workflow.md) | The flow step by step, where you decide, states, review, tests, PR, PR review, survey, artifacts |
| [docs/agents.md](docs/agents.md) | Each agent, routing matrix, complexity levels, model family ruler, output contract, creating an agent |
| [docs/configuration.md](docs/configuration.md) | `aidw.config.toml` field by field, language, host routing, core config files |
| [docs/commands.md](docs/commands.md) | Every chat command and every `aidw.py` command |
| [docs/contexts.md](docs/contexts.md) | A context's structure, `context.toml`, policies, knowledge base, `[privacy]`, creating one |
| [docs/demands-and-worktrees.md](docs/demands-and-worktrees.md) | Demand folder, worktrees, several repositories, `/aidw diff`, resume and clean up |
| [docs/skills.md](docs/skills.md) | Each skill, `skills` × `preload`, context skills, writing one |
| [docs/security.md](docs/security.md) | The protection layers, cross-provider guard, privacy guard, and core policies |
| [docs/mods.md](docs/mods.md) | The Claude Code mods (`aidw-mods`): strip, metrics, `routes.json` delegation locks, secret filter |
| [docs/panel.md](docs/panel.md) | What each panel shows and where its data comes from |
| [docs/claude-and-codex.md](docs/claude-and-codex.md) | T3 Code, Claude Code, Codex CLI, Gemini CLI, Antigravity, cross-provider delegation, and generated files |
| [docs/troubleshooting.md](docs/troubleshooting.md) | Common symptoms and fixes |

## Development and tests

The public entry is `aidw.py`; implementation modules live in `aidw_core/`, and `aidw_guard.py` remains a standalone hook. Paths resolve from the repository root, regardless of the current working directory. See [scripts, package map and test commands](docs/commands.md#scripts-and-tests) for suite selection and where to add tests.
