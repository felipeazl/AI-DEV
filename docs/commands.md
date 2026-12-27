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
| `/aidw [mode] -<context> <request>` · `/aidw [mode] -NC <request>` | — | Any mode, in another context or in none (`-NC`), for this chat and demand only; the default does not change ([contexts.md](contexts.md#one-context-per-demand)) |
| `/aidw context [list]` | `$aidw context` | Contexts, which one is active, repository, systems, plugin status |
| `/aidw context use <name>` | `$aidw context use <name>` | Validates a context, makes it the default and regenerates the environment |
| `/aidw context create` | `$aidw context create` | Creates a new context (analysis of the repositories + at least 10 questions) |
| `/aidw providers [list \| on <name> \| off <name> \| assign <function> <provider> \| model <function> <family\|auto>]` | `$aidw providers` | Lists, turns on or off the CLI providers of Claude Code (`opencode`, `codex`, `antigravity`), assigns a function to a provider or picks its model family, and shows plan quotas; never turns one on by itself ([Providers in Claude Code](#providers-in-claude-code)) |
| `/aidw <context mode> …` | `$aidw <context mode> …` | A mode the chat's context adds: one of its skills with `user-invocable: true` (e.g. a support-ticket mode); the router lists it with the others ([skills.md](skills.md)) |
| `/aidw:list [all\|<days>\|drop <id>…]` | `$aidw-list` | The open demands of every context, each with its own (not closed by `/aidw:done` nor `dropped`), grouped: your turn, waiting outside AiDW (code review, QA, UX), paused, idle for more than 14 days; with the PRs and how to resume. Offers to close abandoned ones and tests as `dropped`, only with your OK. Does not enter orchestrator mode |
| `/aidw:done` | `$aidw-done` | Closes the task: writes what it learned into the context (the demand's note and the knowledge notes it touched; build and environment in `context.toml`), validates, reinstalls, commits and pushes only the context repository and marks the demand `done` |
| `/strip` | — | Hides or shows the demand strip above the prompt (mod, [mods.md](mods.md)) |
| `/panel [tab]` | — | Opens the General panel, or the panel that has the tab ([panel.md](panel.md)) |
| `/providers` | — | Opens the Providers panel: the CLI providers of this machine, on/off switches and plan quotas ([panel.md](panel.md#providers)) |
| `/metrics` | — | Opens the Metrics panel |
| `/review-tests` | — | Opens the Tests and Review panel (Questions in a survey); read-only |

`/aidw`, `/aidw:list` and `/aidw:done` run only when you call them, and they are the only AiDW entries in the `/`
menu on Claude: the skills the modes call (`knowledge`, `context`, `providers`, a context's) and the ones the agents use are hidden
(`user-invocable: false`); Codex shows every `$aidw-*` skill.

## Command line (`python aidw.py …`)

With no command, `aidw.py` runs `setup`. Commands that take `--json` print machine-readable output.

### Installation profiles

Run `python aidw.py install --profile claude --profile t3` to combine workflows. Other choices are `codex` and `antigravity` (Gemini installer). Repeat `--profile` with `uninstall` to remove selected profiles. Preview with `--dry-run`. Legacy `--provider` selects native integrations only and cannot be combined with `--profile`.

With T3 installed, plain `install` refreshes T3 and installed native profiles. Plain `uninstall` removes all profiles. For T3 alone run `python aidw.py install --profile t3`. The message generated by `worktree t3-launch` points to `.aidw/t3/AGENTS.md`. In a manually opened initial chat, ask the chat to read that file by absolute path and specify the mode and demand.

The session host controls folders. T3 tools manage project folders and create worktrees in the thread. AiDW registers them through `worktree adopt`. Claude Code, Codex and Antigravity retain their native workflows outside T3 even when installed alongside it.

### Providers in Claude Code

On Claude Code the chat orchestrates; with OpenCode on it also keeps planning, review and QA planning inline. The extra CLI providers (`opencode`, `codex`, `antigravity`) are turned on or off for the whole machine, not per chat:

| Command | What it does |
|---|---|
| `providers [--usage] [--json]` | Lists Claude and the three providers with state: on, off, blocked by the context or not installed. Each provider carries `families`, `version` and `new_models` from the updates cache (empty/null without it). `--usage` adds each active provider's plan windows (`5h`, `7d`, `30d`, as % used and when they reset); `--json` gives the same as data |
| `providers on <name>` | Turns one provider on after checking its CLI is in PATH and logged in; refuses without writing when it is not ready or the context blocks it |
| `providers off <name>` | Turns it off, keeping the others |
| `providers assign <function> <provider>` | Chooses which provider performs a function; a CLI provider is turned on in the same command (same CLI and login check as `on`; nothing changes when the check fails) |
| `providers model <function> <family\|auto> [--provider <p>]` | Chooses the model family of a function on its effective provider (or the one given); `auto` returns to the default rule. An unknown family is refused listing the valid ones |
| `updates [check\|run\|models\|schedule\|unschedule] [--provider <p>] [--json]` | Checks, installs or schedules the provider CLI updates and refreshes their model families |
| `workers [native\|deepseek]` | Legacy switch for old chats: `deepseek` turns `opencode` on and `native` turns it off (`--usage` returns the OpenCode quota JSON); Codex and Antigravity refuse `deepseek` |

A change applies to every Claude Code chat on the machine at its next delegation: no install and no new chat, and anything already running finishes normally. `/aidw providers` (skill) and the Providers panel (`/providers`) do the same; the panel spends no tokens. The state lives in `.aidw/providers-claude.json`; the active context can restrict providers with `[execution] providers` in `context.toml` ([configuration.md](configuration.md#execution-providers-in-the-context)), and `doctor` checks the CLI and the login of each active one.

| Provider | When on | When off |
|---|---|---|
| Claude | orchestrator; planner, reviewer and QA planning stay in the chat when OpenCode is on | — |
| OpenCode | explorer, coder, documenter, test data and automated tests, on DeepSeek Flash High (Max after 2 consecutive failures of the role on the same delivery); planner, reviewer and QA planning stay in the chat | the delegated roles go to native Claude agents |
| Codex | reviewer's second opinion on standard and complex deliveries: once per delivery, first round, read-only, in parallel with the review; the reviewer confirms every finding before it enters the review | no second opinion |
| Antigravity | web research: the `researcher` role runs on `agy`, read-only | native Claude researcher on a cheaper model (Haiku or Sonnet) |

Each function chooses its provider with `providers assign <function> <provider>` and its model family with `providers model <function> <family|auto>`; `providers --json` lists each function's effective provider, chosen `model` (`auto` when none) and options (without the blocked or not installed providers). A saved choice falls back to `claude` (`none` for `second_opinion`) while its provider is off, blocked or excluded with `--without`, and applies again when turned back on. The choice keeps the family, not the version.

| Function | Role | Options | Default |
|---|---|---|---|
| `explore` | explorer | `claude`, `opencode`, `codex`, `antigravity` | `opencode` |
| `code` | coder | `claude`, `opencode`, `codex` | `opencode` |
| `docs` | documenter | `claude`, `opencode`, `codex` | `opencode` |
| `tests` | QA with `--qa-task data\|automated` | `claude`, `opencode`, `codex` | `opencode` |
| `research` | researcher | `claude`, `antigravity` | `antigravity` |
| `second_opinion` | reviewer with `--second-opinion` | `none`, `codex`, `antigravity` | `codex` |

With `functions` absent every function uses its default. Planner, reviewer and QA planning stay inline when any of `explore`, `code`, `docs` or `tests` runs on a CLI provider; otherwise they use native Claude agents. Codex or Antigravity in a work function uses the role matrix for tier and effort; the Codex second opinion and Antigravity research keep `[routing.providers.*]`, and an Antigravity second opinion uses the reviewer matrix. A chosen family replaces the tier's family on the effective provider and the effort is clamped to what the model accepts; on OpenCode the chosen model starts at `high` (nearest supported level otherwise) and moves to `max` or `xhigh` after failures. Without a choice every route is unchanged. On T3 the same functions, active providers, models and capabilities apply (`method: t3`); a disabled provider or one absent from capabilities is refused with its name. Codex and Antigravity hosts use only their own models: planner, reviewer and QA planning stay inline, delegated roles are capped at `mid` and the coder runs `fast`/`mid`/`mid` with efforts `medium`/`high`/`xhigh` (Helium on Antigravity).

**Codex as a worker:** it writes only in the delivery's worktree and in the demand folder (the documenter, only in the demand), `git push` is blocked in its runs, and coder and QA require `--worktree`. On Windows, runs started together take turns until each one's first command ends, because its sandbox fails when several prepare it at once; after that they run in parallel.

`route` reads the active set on every delegation. A failure is a run that ends in error, times out or brings no valid result, or work sent back (`--kind fix` after a run that had ended well). A new task that ends well clears the count; a delivery that reached Max stays on it. The limit is `[routing.workers] escalate_after` in `orchestrator/config/routing.toml` (a context can override it). The runs are in `<demand>/worker-runs.jsonl`. `route` picks the newest stable `deepseek-v*-flash` listed by `opencode models` when no model family was chosen; with a chosen family it uses that family's newest stable model, and when it is unavailable it stops with the reason and the command to choose another, without swapping models. T3 workers follow the same High to Max escalation per delivery; when the catalog does not offer Max, they stay on High with a warning.

**Provider updates:** `python aidw.py updates schedule` creates the single Windows task "AiDW provider updates", every 4 hours, which runs `aidw.py updates run` with pythonw and no window (`unschedule` removes it and the old OpenCode task). `updates check` only checks, `updates run` checks and installs, `updates models` refreshes only the model families, `--provider <name>` limits to one provider and `--json` prints JSON only. `updates` with no action shows the last result stored in `state/provider-updates.json`, read by the panel. Only providers whose CLI is in PATH are checked. Claude only reports that it updates itself. OpenCode and Codex update through npm when the new version is a stable release; while a worker or the program is running the update waits, a new major version is only reported, and when the new version does not answer the previous one comes back (a Codex installed outside npm reports `codex update`). Antigravity cannot know the latest version: `updates run` saves a copy of `agy`, runs `agy update`, checks `agy --version` and `agy models`, and restores the copy on failure. Each check also refreshes the model families and lists models that appeared in the last 7 days; an empty list keeps the previous ones and a network failure keeps the previous versions.

For one delivery use `python aidw.py route --role coder --demand <dir> --delivery E1 --json`, then `python aidw.py delegate --provider opencode --agent coder --task <task.md> --demand <dir> --delivery E1 --worktree <worktree>`. For the second opinion, `route --role reviewer --second-opinion` and `delegate --second-opinion --provider codex --agent reviewer …`; for research, `route --role researcher` (`--provider antigravity` when it is on). A saved route is required. Route again after switching hosts. OpenCode Go receives the role contract and the task and can read the working directory: use authorized data only. Each run has its own permissions: read-only roles write only in the demand folder, and commit, push and whatever the policies ask or deny are blocked. A shell command can still write files, so the read-only guard keeps checking the worktree. Outside the demand folder and, for the coder, the working directory, the edit tools are refused.

**Worker MCPs:** each run gets the local servers `config/mcp.toml` allows its role: Context7 for all; Playwright and Chrome DevTools for the coder and the qa, with no window and in an empty profile (`worker_args`). There is nothing to configure in OpenCode. The board, Figma and screens that need your login stay with the chat. Web search and the orchestration skills are blocked; `database-safe` and `verify-premise` remain. The context's `disallowed_tools` and the policies' `mcp__` rules apply too.

On resume, run `demand show <id>`. The `workspace` field gives the current host, folders and next action. Native clients reuse existing folders. T3 reuses the demand thread and asks before migrating worktrees. Closed demands skip adaptation.

### Install and diagnosis

| Command | What it does |
|---|---|
| `setup [--reconfigure] [--skip-tools]` | Prerequisites, wizard (only when there is no config, or with `--reconfigure`), folders, plugin installation, MCP registration and `doctor`. `setup.ps1`/`setup.sh` call it |
| `configure [--defaults [--language <tag>]]` | Only the wizard; rewrites `aidw.config.toml`. `--defaults` writes the default config without asking |
| `install [--provider claude\|codex\|antigravity\|all] [--dry-run] [--force] [--mcp]` | Claude (default): the `aidw` and `aidw-mods` plugins and AiDW's rules in `~/.claude/settings.json`; `--mcp` also registers the catalog MCPs in user scope. Codex: **only** the `aidw-*` agents and skills (`~/.agents/skills`). Antigravity: the `~/.gemini/config/plugins/aidw/` plugin. Without `--provider`: Claude, plus Codex/Antigravity when previously installed. Existing destinations without a manifest entry block installation even when identical. `--force` overwrites modified or untracked destinations and registers them for removal by `uninstall` if unchanged. Back up manual files first. An invalid manifest or a link in a destination path blocks installation even with `--force`. |
| `uninstall [--provider claude\|codex\|gemini\|all] [--dry-run]` | Removes only what `install` added (default `all`) |
| `apply [--dry-run]` | Validates `aidw.config.toml`, the context and every prompt, and writes only the run-time state under `.aidw/` (`runtime.json`, the agents' definitions for `delegate`); also removes what the old project mode generated at the root. Generates no chat environment: the product is `install`, which runs it too |
| `doctor` | Core, CLIs and login, context (including `[privacy] terms` leak scan), variables, MCPs, folders, install, the config lines equal to the default and the run-time state; ends with **READY** or **NOT READY** |
| `status [--json]` | Quick view without calling the CLIs: context, host routing, install, active demands with step and worktree, and what needs attention |
| `status --agents` | Name, display name, role, model, effort and kind of each agent, the state folder and the languages |
| `migrate [--apply]` | One-shot migration of the old (Portuguese, pre-flow-v3) names to the current ones in `aidw.config.toml`, each context (`context.toml`, workflow files) and its demand folders (`demand.json` steps, artifact file names and the references to them in the demand's own artifacts, the old Level column of `metrics.md`), plus the Codex leftovers of old installs. Dry run by default: prints each change; `--apply` writes. A naming conflict blocks every write until it is settled. Before changing `aidw.config.toml`, it creates a unique `before-migrate` backup. Idempotent |

### Day to day

| Command | What it does |
|---|---|
| `open [--provider claude\|codex] [--demand <id> [--repo <repo>] \| --path <dir>] [--no-orchestrate] [--print] [--app]` | Opens the CLI in the demand's worktree (or a folder), already calling the orchestrator. `--print` only shows the command; `--app` (Codex) opens the Codex desktop app |
| `project detect [--path <dir>] [--json]` | A folder's repository, context system and demand |
| `demand set <id> [--step S] [--status active\|paused\|done\|dropped] [--title t] [--note n] [--summary s] [--pr REPO=N] [--task TICKET=ID] [--loop ID\|-] [--extra-step STEP] [--dead-end TEXT] [--open-question TEXT] [--answered TEXT]` | Writes the demand state (see below) |
| `demand show <id>` · `demand list [--active] [--stale-days N] [--all-contexts]` | Read the state; `show` includes dead ends, open questions and the interruption record; `list` omits them and `--active` groups the unfinished ones (your turn, waiting outside AiDW, paused, idle for more than N days, default 14) |
| `session bind [--mode <mode>] [--request <text>] [--demand <id>]` · `session unbind` | Puts this Claude Code session into (or out of) orchestrator mode and binds the demand it drives; the `/aidw` router runs it with the mode it chose (the session resumes with that mode after a compaction); `--session` overrides `$CLAUDE_CODE_SESSION_ID` |
| `worktree create --repo <dir> --demand <id> [--slug s] [--base b] [--pr n]` | The demand's worktree, branch and junctions (idempotent); `--pr` makes a read-only worktree of someone else's PR |
| `worktree list` · `inspect <id or path>` · `remove <id or path>` · `cleanup [--closed] [--older-than N] [--prune-build] [--dry-run]` | Status, safe removal (`--repo` when the demand has several), registry cleanup, safe removal of closed demands (`--closed`, optionally `--older-than N` days) and pruning of untracked/ignored `bin/` and `obj/` folders (`--prune-build`) |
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
| `--dead-end TEXT` | An approach tried that did not work (repeatable; deduplicated, up to 300 characters, the 20 most recent are kept) |
| `--open-question TEXT` | A question still open, shown on resume (repeatable; same limits as `--dead-end`) |
| `--answered TEXT` | Closes the open question with this exact text or with a unique prefix (repeatable); a non-match or ambiguous prefix fails without changing anything |

### Contexts

| Command | What it does |
|---|---|
| `context list` | Lists the contexts |
| `context check [<name>] [--no-fetch]` | Validates a context as if it were active (default: the active one): full build, own Git repository, ignored by AiDW, exclusive state folder, `[privacy] terms` leak guard, knowledge base, upstreams (fetched first, unless `--no-fetch`) |
| `context check --upstream [--no-fetch]` | Only the active context's upstreams: fetches them and warns when the copies (`synced`) or the local checkout fell behind the remote; silent when up to date; run at the start of every workflow |
| `<command> --context <name\|nc>` | Runs `worktree`, `demand`, `session`, `kb`, `project`, `route`, `guard`, `delegate`, `record`, `status` or `open` in that context. Without it: the demand's, then the session's, then the default |
| `session rules [--role <role>] [--request <text>]` | The rule files of this session's context |
| `context use [<name>] [--skip-install]` | Activates it (empty name = none) and, if installed, refreshes the plugin |
| `context create <name> [--description d] [--mcp a,b] [--env A,B] [--language <tag>]` | Creates `contexts/<name>/` with the minimal structure and its own Git repository |

### Knowledge base

| Command | What it does |
|---|---|
| `kb show <system\|note> [--brief] [--json]` | A note, its links and who cites it (system key, name, alias or title). `--brief`: only the note |
| `kb search <words> [--limit n] [--json]` | Notes with all the words, accent- and case-insensitive; title and keywords weigh more. When no note has all words and the term has two or more, returns the partial matches with the most words found, marked `partial` with the missing words (the CLI says so before listing) |
| `kb check [--json]` | Broken links, repeated names, frontmatter, malformed `codigo`, unknown systems, systems without a note, orphans, secret-looking text; warns on notes over 150 lines and notes without `codigo` unchecked for 6 months (also runs in `context check`) |
| `kb index` | Regenerates `index.md`: notes by type and the concepts glossary |
| `kb stamp <note> <repo:path>… [--json]` | Writes or updates the note's `codigo` frontmatter with those supporting files (1 to 5), hashed from the repository's base branch; fails without writing for a missing note, repository or file, or a path not merged yet |
| `kb stale [--json]` | Lists only notes with `codigo` that are not current (`changed`, `missing`, `unmerged`), with the reference and reason; `unknown` (repository absent or reference without hash) is a separate group and not a problem; ends with how many notes have and lack `codigo`, exit 0 |
| `kb affected --demand <id> [--json]` | Lists the notes that cite files changed in the demand (worktree diff against `base` plus untracked files, or `<base>...<branch>` without a worktree), with the files linking them; warns without failing when neither exists |
| `kb collect <demand> [--json]` | Gathers what the demand learned (the reports' *Knowledge base* sections, `learnings-<id>.md`, the summary's notes, the plan's decisions, the answered questions of a survey, refinement or explanation) into `collect-<id>.md`, for `/aidw:done`; masks secret-looking values in the gathered text and reports how many per file (a helper, not a guarantee) |

### Routing, models and host

| Command | What it does |
|---|---|
| `models [--capabilities <file>] [--json]` | Shows the model family ruler (`config/models.toml`), newest resolved models per provider (`claude`, `codex`, `gemini`), chat-only families (`fable`, `astra`) and warnings for unknown families |
| `route --role <r> [--demand <d>] [--delivery E1] [--round N] [--kind k] [--signal s] [--raise-to lvl --reason r] [--dev-provider p] [--host h] [--chat-provider p] [--capabilities f] [--no-save] [--json]` | Resolves complexity level, tier, effort, provider, model and method (`native` \| `t3` \| `inline`) before a delegation and saves `<demand>/routes.json`; decisions from a chosen model family carry `chosen_model: true` |
| `route --session [--json]` | Prints the current session routing table for all 6 delegated roles |
| `route --report [--json]` | Calibration report across demands: level × provider × delegations × kept/discarded findings × cost (API prices in `aidw_core/execution/metrics.py`, checked 2026-12-26) |
| `host [--json]` | Detects the current host (`t3-code`, `claude-code`, `codex`, `gemini`) and chat provider |
| `guard snapshot\|check --worktree <dir> --demand <d> [--label x] [--json]` | Snapshots the worktree before a read-only cross-provider agent runs and verifies nothing changed (`state: "agent_wrote"` if modified) |

### Used by the orchestrator

| Command | What it does |
|---|---|
| `record --agent <name> [--effort e] --label <x> --demand <dir> [--state s] [--provider p] [--host h] [--t3-task id] [--model m] [--executed-model id] [--executed-effort e] [--level l] [--signals s] [--delivery E1] [--tokens N --tool-uses N --duration-ms N \| --codex-task <t>]` | Records a delegation in `metrics.md` (with `Level` and `Signals`) and prints the header and summary. Each call appends an entry to `executions.jsonl` in the demand folder; with a delivery (from `--delivery`, the label, or the active route) it also appends the run to `delivery-usage.jsonl`. The JSON result compares requested and observed values in `execution` for model and effort separately (`match`, `mismatch`, `unknown`). Pass T3 `executedModel` only after completion. Omit unconfirmed fields. Request options alone cannot confirm effort. |
| `record --orchestrator --demand <dir> --session <id> [--model m] [--step S] …` | Adds a turn of the main chat to `orchestrator-metrics.md` |
| `record --accepted --delivery <E1> --demand <dir>` | Marks the delivery accepted (again after a later fix updates its line) and writes `delivery-metrics.md`: one row per accepted delivery (the parts of a split one, `E1-P1`, count for `E1`) with runs, fix runs, failed runs, agent time, tokens, cost and runs without a price. The chat cost from `orchestrator-metrics.md` is shown below, not divided by delivery. Errors without writing when the delivery has no recorded runs |
| `delegate [--provider claude\|codex\|opencode\|antigravity] --agent <a> --task <file> --demand <dir> [--worktree <dir>] [--effort e] [--model m] [--label x] [--second-opinion] [--max-turns n] [--timeout s]` | Cross-provider executor outside T3 Code: runs the provider adapter with automatic read-only `guard` when `--worktree` is passed. `AIDW_DEBUG=1` writes a debug log in the demand |

## Scripts and tests

```powershell
.\setup.ps1                         # ./setup.sh on Linux/macOS
.\doctor.ps1                        # ./doctor.sh on Linux/macOS
python tests/run.py                  # complete suite
python tests/run.py --suite unit     # pure unit tests
python tests/run.py --suite integration -j 4
python tests/run.py --suite integration -j 4 --profile
python tests/run.py --suite integration -j 4 --serialize-clones
python tests/run.py --suite architecture
python tests/run.py WorktreeTest.test_worktree_cycle
claude plugin validate mods/aidw-mods    # validates the Claude Code mods plugin
claude plugin test mods/aidw-mods        # runs the mod tests (separate from tests/run.py)
python -m unittest discover -s tests
python tests/test_apply.py --update  # update golden files for an intentional change
```

CI runs the full suite (`python tests/run.py -j 4`) on Linux (Ubuntu, Python 3.13 and 3.11), Windows and macOS (Python
3.13) in `.github/workflows/tests.yml`; a newer run cancels the previous one on the same ref.

The runner accepts class, method and qualified-name filters, and `-j` controls parallel processes. Unit tests run in the runner process with external I/O controls. Integration and architecture tests run in separate processes. A selection with no tests fails.

`--profile` reports helper timings, the ten slowest isolated cases and idle worker time at the end of the queue. Timings overlap. For example, CLI time includes Git calls made through Python's `subprocess.run`. Use unprofiled runs to compare elapsed time.

On Windows, try `--serialize-clones` if Git reports intermittent `sh.exe` errors involving `add_item`. This experimental option runs one test that clones a local repository at a time within this runner. Other tests can use the remaining slots. The limit covers the entire test, so running only clone tests may take longer. Failures are reported without retries.

`aidw.py` remains the public entry point and exports compatibility names; run it directly or with `python -m aidw` from the repository root. `aidw_guard.py` remains an independent hook. The internal `aidw_core/` package is organized as follows:

- `cli/`: entry composition, dispatch, status and guard commands.
- `config/`: settings, defaults, paths and contexts. `config/paths.py` derives the repository root from its own location, independent of the current working directory.
  Use `base.py` for defaults and execution checks, `store.py` for persistence, `serialization.py` for TOML output, `context_data.py` for context data, `catalog.py` for model discovery and `agents.py` for agent resolution. Routing overrides and validation live in `routing/config.py`. Existing imports through `config/settings.py` remain supported.
- `routing/`: models, routing rules, policy, state and commands.
- `workspace/`: demands, registry, worktrees, Git and T3.
  `worktrees.py` handles commands, project detection and the creation hook. The `worktree_*` modules own layout and links, creation and removal, cleanup, T3 launch, backup and restoration, migration and adoption. Import helpers from their owning modules. Existing imports through `worktrees.py` and `aidw.py` remain available.
- `execution/`: provider adapters and metrics.
- `installation/`: install, rendering, setup, doctor and migration.
  Provider-specific installation, removal and checks live in `install_claude.py`, `install_codex.py` and `install_gemini.py`. They share `install_manifest.py`. The original imports remain available through `install.py`.
  `render.py` coordinates in-memory builds and runtime updates. The `render_*` modules handle shared sections, MCP, agents, delegation, orchestration, skills and runtime files. Keep filesystem changes in `render_runtime.py` and use the owning modules for new imports.
- `knowledge/`: knowledge notes, commands and Markdown.
- `infra/`: filesystem, process, prompts, guard and reporting helpers.

Put pure, in-memory tests under `tests/unit/<domain>/`; put CLI, persistence, Git and hook tests under `tests/integration/`; put dependency and compatibility checks under `tests/architecture/`. Shared integration helpers belong in `tests/support/`; preserve `tests/fixtures/` and `tests/golden/` for data and reference outputs. Domain modules should not import the public entry point, and imports must remain acyclic.
