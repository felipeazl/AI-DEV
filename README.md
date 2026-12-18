# AiDW

[Português (Brasil)](README.pt-BR.md)

**AiDW** (AI Development Workflow) is an **agentic development** plugin for **Claude Code**: a workflow, a team of
agents and a set of skills. You talk to **one chat**, the **orchestrator**, the way you would talk to a tech lead. It
understands the request, sends a cheap agent to read the code, orders a short self-contained plan, brings the plan to
you for approval, delegates the code, the review and the tests, and calls you at the points that are yours: the plan,
the review findings, your code review, the manual test steps and the OK for the PR.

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

> **Built for Claude Code and multi-provider execution.** Claude Code is the primary platform (with full hooks, mods,
> and permission rules). AiDW also supports **Gemini CLI** (`install --provider gemini`), **Codex CLI**
> (`install --provider codex`, agents and skills only), and cross-provider routing inside **T3 Code** (`delegate_task`)
> or outside T3 (`aidw.py delegate --provider`). See [docs/claude-and-codex.md](docs/claude-and-codex.md).

## Why

| Without AiDW | With AiDW |
|---|---|
| One chat does everything: reads hundreds of lines, plans, codes and reviews itself. The context fills up and quality drops. | Each step runs in a **fresh agent** with only what it needs. The orchestrator's chat stays small for the whole demand. |
| The same expensive model reads files and decides architecture. | **Model, effort and provider per delegation**: `aidw.py route` picks tier and effort from each delivery's complexity signals and your local profile (e.g. Claude for coding, Gemini for review and docs). |
| You review what the model wrote, alone. | An independent **reviewer** covers quality, bugs and security in one pass, with IDs, severity and a keep/discard recommendation; **you decide** each finding. |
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
| **Claude Code** | primary chat, orchestrator, native subagents and mods | `irm https://claude.ai/install.ps1 \| iex` |
| **Gemini CLI** (optional) | secondary provider (review and docs) | `npm i -g @google/gemini-cli` |
| **Codex CLI** (optional) | fallback provider / standalone agents and skills | `npm i -g @openai/codex` |

No API key is needed: everything runs on the CLI login (Claude subscription, Google/Gemini account, or ChatGPT account).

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
| `install --provider codex \| gemini` | Optional. Installs the `aidw-*` agents and skills for Codex (`~/.codex/agents`, `~/.agents/skills`) or the Gemini CLI extension (`~/.gemini/extensions/aidw/`). |
| `doctor` | Checks core, CLIs, login, context, environment variables, MCPs, folders and install. Changes nothing. |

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
| `/aidw <mode or text>` | `$aidw <mode or text>` | The single entry. Modes: `go`, `fix`, `survey`, `pr-review`, `ask`, `investigate`, `card`, `kb-review`, `refine`, `explain`, `exit`, `diff` (Claude), `knowledge`, `context` and the ones the active context adds |
| `/aidw:list` | `$aidw-list` | Lists the open demands, grouped by whose turn it is |
| `/aidw:done` | `$aidw-done` | Closes the task: writes what it learned into the context and commits the context |
| `/strip` · `/panel [tab]` · `/metrics` · `/review-tests` | — | Mods: hide/show the demand strip; open the General, Metrics and Tests and Review panels |

What each mode does, and every command and flag: [docs/commands.md](docs/commands.md). Before v4 each mode was a
command of its own (`/aidw:go`, `/aidw:survey`…): now `/aidw go`, `/aidw survey`…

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
  in `plan-<id>.md`), `[routing.matrix]` (`orchestrator/config/routing.toml`), your local `[execution]` profile
  (`native`, `work`, `personal`, `custom`), and the **model family ruler** (`config/models.toml`, resolved to the
  newest available version via `aidw.py models`).
- In profile **`work`**, Claude is primary (`planner`, `coder`, `explorer`, `qa`), Gemini is secondary (`reviewer`,
  `documenter` for cross-provider review and docs), and Codex enters only as a fallback if both Claude and Gemini fail.
- **The orchestrator always runs with the model and effort of the chat it is opened in**; chat-only families (`fable`,
  `astra`) are never selected for delegated agents.

How routing, the family ruler, and overrides work: [docs/agents.md](docs/agents.md#models-and-effort).

### Skills

`to-spec` (planner), `code-review` (reviewer), `verify-premise`, `prepare-worktree`, `database-safe`, plus the modes
and commands `go`, `survey`, `fix`, `pr-review`, `ask`, `investigate`, `card`, `kb-review`, `refine`, `explain`, `exit`,
`diff`, `done`, `knowledge`, `context`. See [docs/skills.md](docs/skills.md).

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
language = "en"                     # language of the chat and the mods (BCP-47: "en", "pt-BR", ...)

[workspace]
project_dirs = ["C:/Repos"]         # where your repositories live

[execution]
profile = "work"                    # native | work | personal | custom (local only)
providers = ["claude", "gemini", "codex"]

[agents.coder]                      # optional custom display name
name = "Dev"
```

The active context is kept in `state/config.json` via `python aidw.py context use <name>` (not in `aidw.config.toml`).
`python aidw.py configure` reruns the wizard; or edit by hand, run `python aidw.py install` and open a new chat. Field
by field, language settings, and execution profiles:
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

On Codex, AiDW installs none of this: only Codex's own approvals apply. Details: [docs/security.md](docs/security.md).

## 6. Documentation

| Document | Content |
|---|---|
| [docs/workflow.md](docs/workflow.md) | The flow step by step, where you decide, states, review, tests, PR, PR review, survey, artifacts |
| [docs/agents.md](docs/agents.md) | Each agent, routing matrix, complexity levels, model family ruler, output contract, creating an agent |
| [docs/configuration.md](docs/configuration.md) | `aidw.config.toml` field by field, language, execution profiles, core config files |
| [docs/commands.md](docs/commands.md) | Every chat command and every `aidw.py` command |
| [docs/contexts.md](docs/contexts.md) | A context's structure, `context.toml`, policies, knowledge base, `[privacy]`, creating one |
| [docs/demands-and-worktrees.md](docs/demands-and-worktrees.md) | Demand folder, worktrees, several repositories, `/aidw diff`, resume and clean up |
| [docs/skills.md](docs/skills.md) | Each skill, `skills` × `preload`, context skills, writing one |
| [docs/mods.md](docs/mods.md) | The Claude Code mods (`aidw-mods`): strip, metrics, `routes.json` delegation locks, secret filter |
| [docs/panel.md](docs/panel.md) | What each panel shows and where its data comes from |
| [docs/security.md](docs/security.md) | The protection layers, cross-provider guard, privacy guard, and core policies |
| [docs/claude-and-codex.md](docs/claude-and-codex.md) | Claude Code, Codex CLI, Gemini CLI, T3 Code cross-provider delegation, and generated files |
| [docs/troubleshooting.md](docs/troubleshooting.md) | Common symptoms and fixes |
