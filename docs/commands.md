# Commands

Every command AiDW gives you: the ones you type in the chat, and the `python aidw.py` command line (install,
diagnosis, demand state, worktrees, contexts and the knowledge base).

## In the chat

Everything goes through **one entry**, `/aidw` (Codex: `$aidw`), plus two commands of their own that run at other
moments: `/aidw:list` and `/aidw:done`.

| Claude | Codex | What it does |
|---|---|---|
| `/aidw <text>` | `$aidw <text>` | The entry: when the first word is a mode (below), it goes straight to it; otherwise it suggests the most likely mode for the text (a card id → `go`, "estimate" → `survey`, a PR link → `pr-review`, a question → `ask`, an error → `investigate`…) and asks you, with the suggestion first. With no text, `go` resumes this folder's demand |
| `/aidw go [demand]` | `$aidw go` | Takes over the chat as the orchestrator: detects the project, opens or resumes the demand, creates the worktree and drives the flow. `pr <n>` after the demand reviews someone else's PR. Runs only when you call it |
| `/aidw pr-review <PR link or number>` | `$aidw pr-review` | Reviews someone else's PR (workflow `pr-review`): no plan or implementation; you choose what is published on the PR. The same as `/aidw go <demand> pr <n>` |
| `/aidw survey <card or text>` | `$aidw survey` | Survey before implementing (workflow `survey`, read-only): validates each point of the card in the code, maps the flow and writes `survey-<id>.md` with hours, story points, complexity and open questions ([workflow.md](workflow.md#survey-survey)) |
| `/aidw fix <demand> <what>` | `$aidw fix` | Fix after delivery on a demand that already has code (short path): `bug <n>` (a Bug the QA team returned), `pr` (the comments on the demand's PR) or the adjustment's text; the fix, a review of only the fix and a retest of the affected steps, with no new plan or Task |
| `/aidw ask <question>` | `$aidw ask` | A question about the code, a contract or the environment, outside a demand: the explorer answers with `file:line` in `answer-<id>.md` (demand `ask-<slug>`); read-only |
| `/aidw investigate <error, log or record>` | `$aidw investigate` | Investigates a problem before there is a card: the explorer proves the root cause, `investigation-<id>.md` gives the diagnosis and the options and, if it is a defect, the documenter drafts the Bug or the technical debt (demand `inv-<slug>`); created only with your OK |
| `/aidw card <idea or problem>` | `$aidw card` | Drafts a User Story or a technical debt grounded in the code (`workitem-<id>.md`, demand `card-<slug>`); created on the board only with your OK of the fields |
| `/aidw kb-review [system, note or number]` | `$aidw kb-review` | Rechecks the knowledge base against the code: `kb check`, the oldest notes (or those named), each fact confirmed or corrected with `file:line`; the notes change only with your OK (demand `kb-review-<date>`) |
| `/aidw refine <card, cards or sprint> [deep]` | `$aidw refine` | Prepares the refinement of future demands: explains each card in plain words, checks what it assumes against the code, says whether it is ready and raises the questions for product, the Tech Lead or another team (`refine-<card>.md`, an index for a batch; demand `ref-<card or slug>`); light by default, `deep` maps the flow; no estimate, read-only |
| `/aidw explain <card(s) or flow> [light]` | `$aidw explain` | Explains a demand or a flow — a card to take over from someone else, a card to understand, how a flow works today: the flow end to end with `file:line`, the business rules, the work already done (Tasks, branch, PR), *To take it over* and the open questions (`explain-<topic>.md`, demand `exp-<card or slug>`); read-only |
| `/aidw exit` | `$aidw exit` | Records the step and the next action (`paused`) and returns the chat to normal |
| `/aidw diff [repo\|exit]` | — | Moves the session to a demand repository's worktree; the diff panel follows ([demands-and-worktrees.md](demands-and-worktrees.md#see-each-repositorys-diff)) |
| `/aidw knowledge [topic]` | `$aidw knowledge` | Queries the context's knowledge base: a system, contract, concept or demand note, with its links and who cites it; fixes a note when you ask ([contexts.md](contexts.md#knowledge-base)) |
| `/aidw context [list]` | `$aidw context` | Contexts, which one is active, repository, systems, plugin status |
| `/aidw context use <name>` | `$aidw context use <name>` | Validates and activates a context and regenerates the environment |
| `/aidw context create` | `$aidw context create` | Creates a new context (analysis of the repositories + at least 10 questions) |
| `/aidw <context mode> …` | `$aidw <context mode> …` | A mode the active context adds: one of its skills with `user-invocable: true` (e.g. a support-ticket mode); the router lists it with the others ([skills.md](skills.md)) |
| `/aidw:list [all\|<days>\|drop <id>…]` | `$aidw-list` | The open demands of the active context (not closed by `/aidw:done` nor `dropped`), grouped: your turn, waiting outside AiDW (code review, QA, UX), paused, idle for more than 14 days; with the PRs and how to resume. Offers to close abandoned ones and tests as `dropped`, only with your OK. Does not enter orchestrator mode |
| `/aidw:done` | `$aidw-done` | Closes the task: writes what it learned into the context (the demand's note and the knowledge notes it touched; build and environment in `context.toml`), validates, reinstalls, commits and pushes only the context repository and marks the demand `done` |
| `/strip` | — | Hides or shows the demand strip above the prompt (mod, [mods.md](mods.md)) |
| `/panel [tab]` | — | Opens the General panel, or the panel that has the tab ([panel.md](panel.md)) |
| `/metrics` | — | Opens the Metrics panel |
| `/review-tests` | — | Opens the Tests and Review panel (Questions in a survey); read-only |

`/aidw`, `/aidw:list` and `/aidw:done` run only when you call them, and they are the only AiDW entries in the `/`
menu on Claude: the skills the modes call (`knowledge`, `context`, a context's) and the ones the agents use are hidden
(`user-invocable: false`); Codex shows every `$aidw-*` skill. Before v4 each mode was a command of its own
(`/aidw:go`, `/aidw:survey`, `/aidw:fix`…, Codex `$aidw-go`…): now `/aidw go`, `/aidw survey`, `/aidw fix`…

## Command line (`python aidw.py …`)

With no command, `aidw.py` runs `setup`. Commands that take `--json` print machine-readable output.

### Install and diagnosis

| Command | What it does |
|---|---|
| `setup [--reconfigure] [--skip-tools]` | Prerequisites, wizard (only when there is no config, or with `--reconfigure`), folders, plugin installation, MCP registration and `doctor`. `setup.ps1`/`setup.sh` call it |
| `configure [--defaults [--language <tag>]]` | Only the wizard; rewrites `aidw.config.toml`. `--defaults` writes the default config without asking |
| `install [--provider claude\|codex\|gemini\|all] [--dry-run] [--force] [--mcp]` | Claude (default): the `aidw` and `aidw-mods` plugins and AiDW's rules in `~/.claude/settings.json`; `--mcp` also registers the catalog MCPs in user scope. Codex: **only** the `aidw-*` agents and skills. Gemini: the `~/.gemini/extensions/aidw/` extension. Without `--provider`: Claude, plus Codex/Gemini when previously installed. `--force` overwrites a generated file edited by hand |
| `uninstall [--provider claude\|codex\|gemini\|all] [--dry-run]` | Removes only what `install` added (default `all`) |
| `apply [--dry-run]` | Validates `aidw.config.toml`, the context and every prompt, and writes only the run-time state under `.aidw/` (`runtime.json`, the agents' definitions for `delegate`); also removes what the old project mode generated at the root. Generates no chat environment: the product is `install`, which runs it too |
| `doctor` | Core, CLIs and login, context (including `[privacy] terms` leak scan), variables, MCPs, folders, install, the config lines equal to the default and the run-time state; ends with **READY** or **NOT READY** |
| `status [--json]` | Quick view without calling the CLIs: context, execution profile, install, active demands with step and worktree, and what needs attention |
| `status --agents` | Name, display name, role, model, effort and kind of each agent, the state folder and the languages |
| `migrate [--apply]` | One-shot migration of the old (Portuguese, pre-flow-v3) names to the current ones in `aidw.config.toml`, each context (`context.toml`, workflow files) and its demand folders (`demand.json` steps, artifact file names and the references to them in the demand's own artifacts, the old Level column of `metrics.md`), plus the Codex leftovers of old installs. Dry run by default: prints each change; `--apply` writes. A naming conflict blocks every write until it is settled. Before changing `aidw.config.toml`, it creates a unique `before-migrate` backup. Idempotent |

### Day to day

| Command | What it does |
|---|---|
| `open [--provider claude\|codex] [--demand <id> [--repo <repo>] \| --path <dir>] [--no-orchestrate] [--print] [--app]` | Opens the CLI in the demand's worktree (or a folder), already calling the orchestrator. `--print` only shows the command; `--app` (Codex) opens the Codex desktop app |
| `project detect [--path <dir>] [--json]` | A folder's repository, context system and demand |
| `demand set <id> [--step S] [--status active\|paused\|done\|dropped] [--title t] [--note n] [--summary s] [--pr REPO=N] [--task TICKET=ID] [--loop ID\|-] [--extra-step STEP]` | Writes the demand state (see below) |
| `demand show <id>` · `demand list [--active] [--stale-days N]` | Read the state; `--active` groups the unfinished ones (your turn, waiting outside AiDW, paused, idle for more than N days, default 14) |
| `session bind [--mode <mode>] [--request <text>] [--demand <id>]` · `session unbind` | Puts this Claude Code session into (or out of) orchestrator mode and binds the demand it drives; the `/aidw` router runs it with the mode it chose (the session resumes with that mode after a compaction); `--session` overrides `$CLAUDE_CODE_SESSION_ID` |
| `worktree create --repo <dir> --demand <id> [--slug s] [--base b] [--pr n]` | The demand's worktree, branch and junctions (idempotent); `--pr` makes a read-only worktree of someone else's PR |
| `worktree list` · `inspect <id or path>` · `remove <id or path>` · `cleanup` | Status, safe removal (`--repo` when the demand has several) and registry cleanup |
| `worktree t3-launch --demand <id> --repo <dir> [--repo …] [--mode go\|fix\|pr-review] [--slug s] [--base b] [--base-for <repo>=<base>] [--pr n] [--project-id id]` | T3 Code: the `t3_thread_launch` JSON that opens the demand in its own thread, on worktrees T3 creates (same branch and base rules as `create`) |
| `worktree adopt --demand <id> [--pr n] [--path dir]` | T3 Code, in the demand's thread: registers T3's worktrees, junctions and `demand.json` (idempotent); `--pr` brings the PR in as pending changes on `review/pr-<n>` |
| `worktree t3-migrate --demand <id> [--mode go\|fix]` | T3 Code: moves an in-progress demand to its own thread — backs up the uncommitted changes in `state/migrations/`, frees the branch; `adopt` restores them |
| `t3 project` | T3 Code: ensures the context's project (its repositories and demand folder as `trackedFolders`) and drops demand worktrees an older AiDW attached to the current project |

`demand set` options:

| Option | Effect |
|---|---|
| `--step` | Current step: `UNDERSTAND`, an action of the routing (`PLAN`, `REVIEW`, `TEST`, `PR`, `DONE`…), `CODE_REVIEW`/`QA_TEST` or an outside step the context declares |
| `--status` | `active`, `paused`, `done` or `dropped` (abandoned or a test: closed without `/aidw:done`, so no knowledge note and no commit; `--status active` reopens it) |
| `--title`, `--note` | Card title; where it stopped / next step (the panel shows the note) |
| `--summary` | What the demand is about, up to 4 lines (the panel's demand map) |
| `--pr REPO=N` | The open PR of one of the demand's repositories (repeatable) |
| `--task TICKET=ID` | The work item created for a delivery, e.g. `E1=5001` (repeatable) |
| `--loop ID` | A fix loop after delivery (e.g. `bug-1234`): its review rounds count from 1; `-` clears it |
| `--extra-step STEP` | An outside step of the context the demand goes through (repeatable; `-STEP` removes it) |

### Contexts

| Command | What it does |
|---|---|
| `context list` | Lists the contexts |
| `context check [<name>] [--no-fetch]` | Validates a context as if it were active (default: the active one): full build, own Git repository, ignored by AiDW, exclusive state folder, `[privacy] terms` leak guard, knowledge base, upstreams (fetched first, unless `--no-fetch`) |
| `context check --upstream [--no-fetch]` | Only the active context's upstreams: fetches them and warns when the copies (`synced`) or the local checkout fell behind the remote; silent when up to date; run at the start of every workflow |
| `context use [<name>] [--skip-install]` | Activates it (empty name = none) and, if installed, refreshes the plugin |
| `context create <name> [--description d] [--mcp a,b] [--env A,B] [--language <tag>]` | Creates `contexts/<name>/` with the minimal structure and its own Git repository |

### Knowledge base

| Command | What it does |
|---|---|
| `kb show <system\|note> [--brief] [--json]` | A note, its links and who cites it (system key, name, alias or title). `--brief`: only the note |
| `kb search <words> [--limit n] [--json]` | Notes with all the words, accent- and case-insensitive; title and keywords weigh more |
| `kb check [--json]` | Broken links, repeated names, frontmatter, unknown systems, systems without a note, orphans, secret-looking text; warns on notes over 150 lines or unchecked for 6 months (also runs in `context check`) |
| `kb index` | Regenerates `index.md`: notes by type and the concepts glossary |
| `kb collect <demand> [--json]` | Gathers what the demand learned (the reports' *Knowledge base* sections, `learnings-<id>.md`, the summary's notes, the plan's decisions, the answered questions of a survey, refinement or explanation) into `collect-<id>.md`, for `/aidw:done` |

### Routing, models and host (v4)

| Command | What it does |
|---|---|
| `models [--capabilities <file>] [--json]` | Shows the model family ruler (`config/models.toml`), newest resolved models per provider (`claude`, `codex`, `gemini`), chat-only families (`fable`, `astra`) and warnings for unknown families |
| `route --role <r> [--demand <d>] [--delivery E1] [--round N] [--kind k] [--signal s] [--raise-to lvl --reason r] [--dev-provider p] [--host h] [--chat-provider p] [--capabilities f] [--no-save] [--json]` | Resolves complexity level, tier, effort, provider, model and method (`native` \| `t3` \| `executor`) before a delegation and saves `<demand>/routes.json` |
| `route --session [--json]` | Prints the current session routing table for all 6 delegated roles |
| `route --report [--json]` | Calibration report across demands: level × provider × delegations × kept/discarded findings × cost |
| `host [--json]` | Detects the current host (`t3-code`, `claude-code`, `codex`, `gemini`) and chat provider |
| `guard snapshot\|check --worktree <dir> --demand <d> [--label x] [--json]` | Snapshots the worktree before a read-only cross-provider agent runs and verifies nothing changed (`state: "agent_wrote"` if modified) |

### Used by the orchestrator and the mods

| Command | What it does |
|---|---|
| `record --agent <name> [--effort e] --label <x> --demand <dir> [--state s] [--provider p] [--host h] [--t3-task id] [--model m] [--level l] [--signals s] (--tokens N --tool-uses N --duration-ms N \| --codex-task <t>)` | Records a delegation in `metrics.md` (with `Level` and `Signals`) and prints the header and summary |
| `record --orchestrator --demand <dir> --session <id> [--model m] [--step S] …` | Adds a turn of the main chat to `orchestrator-metrics.md` (run by the mod) |
| `delegate [--provider claude\|codex\|gemini] --agent <a> --task <file> --demand <dir> [--worktree <dir>] [--effort e] [--model m] [--label x] [--max-turns n] [--timeout s]` | Cross-provider executor outside T3 Code: runs the provider adapter with automatic read-only `guard` when `--worktree` is passed. `AIDW_DEBUG=1` writes a debug log in the demand |

## Scripts and tests

```powershell
.\setup.ps1                              # ./setup.sh on Linux/macOS
.\doctor.ps1                             # ./doctor.sh — checks only, changes nothing
python tests/run.py                      # the Python tests, in parallel (~1–2 min); one class: python tests/run.py WorktreeTest
python tests/test_apply.py --update      # rewrites the golden reference files when a prompt change is intended
claude plugin validate mods/aidw-mods    # validates the Claude Code mods plugin manifest
claude plugin test mods/aidw-mods        # runs the 115 mod tests (run separately from tests/run.py)
```
