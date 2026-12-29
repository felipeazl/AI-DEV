# Contexts

This page explains what a context is, every setting of its `context.toml`, how policies and the knowledge base work,
and how to create, activate and check a context.

The AiDW core knows **how** to work: the flow, the roles, the protections. It does not know **where**: which systems
you have, how each one builds, what your team considers good code, what needs approval. That is the **context**: a
company's or team's rule package, kept in a **private Git repository** under `contexts/<name>/`.

A context renames nothing. Commands, agents and the flow stay the same; what changes is the quality of the delivery,
because every agent already gets what the team knows.

## Why it pays off

- **Less exploration:** the agent already knows where each system lives, its stack and a ready build command.
- **Less rework:** the team's conventions reach the coder and the reviewer; the reviewer enforces the team's guide, not
  the model's opinion.
- **More safety:** the team's permissions and validators apply to every agent.
- **It learns:** `/aidw:done` writes into the context what each demand discovered.

## Structure

```text
contexts/<name>/
├── context.toml      systems, permissions, worktree, MCPs, language and what each agent gets
├── agents/           rules per role (orchestrator.md, coder.md, reviewer.md…)
├── policies/         the team's policies (approvals, environments, secrets, scope)
├── shared/           guides used by several agents (e.g. the team's code guide)
├── reference/        references read only when their topic comes up
├── skills/           the team's own skills
├── tools/            validators and wrappers (read-only SQL, filtered build)
├── workflows/        optional: workflows that replace or add to the core ones
├── routing.toml      optional: overrides of the core rules and effort exceptions
├── conhecimento/     knowledge base: notes linked by [[links]]
├── .obsidian/        the Obsidian vault is the context folder (graph and excluded folders versioned)
└── demandas/         the demands' state (ignored by the context's Git)
```

`context create` makes this layout. The knowledge base folder (`conhecimento/`) and the state folder (`demandas/`) are
the defaults; both are configurable. The context repository is **separate** from AiDW: AiDW's `.gitignore` ignores
`contexts/`, and `doctor` and `context check` report an error if that stops being true. So the core can be public or
shared between companies while each one's rules stay private.

## `context.toml`

Every section is optional except the identity. At a glance:

| Section | What it sets |
|---|---|
| [identity, language and folders](#identity-language-and-folders) | name, language, where demands live, extra folders, required variables and MCPs |
| [`[mcp.<name>]`](#the-teams-mcps) | the command that registers each MCP server the team needs |
| [`[worktree]`](#worktree) | branch prefix and the folders linked into each worktree |
| [`[environments]`](#environments) | environment order, where tests run, where the explorer reads |
| [`[permissions]`](#permissions) | what runs without asking, what always asks, what is blocked |
| [`[execution]`](#providers) | which CLI providers of Claude Code the context allows |
| [`[systems.<key>]`](#systems) | each system: repositories, stack, build, test, run and verify commands, dependencies |
| [`[workflows]`](#workflows-by-card-type) | which workflow each card type uses, and [outside steps](#outside-steps) |
| [`[mods]`](#panels) | turns the panels off |
| [`[agents.<role>]`](#what-each-agent-gets) | what each agent always reads, reads on demand, may use or may not use |
| [`[knowledge]`](#knowledge-base) | the knowledge base folder |
| [`[upstream.<name>]`](#upstream) | an outside repository the context summarizes, to detect when it changed |
| [`[privacy]`](#privacy-guard) | sensitive context terms that must never appear in versioned AiDW files |

After editing `context.toml` (or any file of the context), run `python aidw.py install` and open a new chat.

### Identity, language and folders

```toml
name = "my-team"
description = "Company X — Payments team"
language = "en"                              # content of the context and of the demand artifacts (BCP-47 tag,
                                             # e.g. "en", "pt-BR"); without it, the AiDW [ui] language applies

state_dir = "contexts/my-team/demandas"      # where the demand folders live (relative to the AiDW root)
additional_dirs = ["C:/Repos", "C:/Legacy"]  # folders the chat and the agents may use with this context

required_env = ["BOARD_TOKEN"]               # doctor checks they exist (never the value)
required_mcp = ["board"]                     # doctor checks they are registered

[env]
MCP_TIMEOUT = "60000"                        # variables passed to the sessions
```

File names are always English; `language` changes only what is written inside them
([configuration.md](configuration.md#language)).

### The team's MCPs

```toml
[mcp.board]
add = "claude mcp add --scope user board -- npx -y @company/board-mcp"
add_codex = "codex mcp add board -- npx -y @company/board-mcp"
```

`doctor` shows the command when the server is not registered, and `setup` offers to run it.

### Worktree

Each demand that changes code gets its own git worktree ([demands-and-worktrees.md](demands-and-worktrees.md)).

```toml
[worktree]
branch_prefix = "feature/"                   # branch <prefix><number>-<slug>; default "aidw/"
link = ["packages", "node_modules"]          # folders git does not track, linked into the worktree (this is the default)
```

The `link` folders come in by **junction** (a Windows folder link): the worktree uses the main working copy's
`packages/` or `node_modules/` instead of restoring them again.

### Environments

```toml
[environments]
order = ["DEV", "QA", "HML", "PROD"]   # from the furthest to the closest to production
test = "DEV"                           # where the qa tests by default
test_fallback = "QA"                   # only for a step the default cannot prove; you approve it, for that demand only
explore = ["DEV", "QA"]                # the explorer queries every one; when they disagree: more data, then closest to production
```

`test`, `test_fallback` and every `explore` entry must be in `order`. Every agent gets these lines in the *Runtime*
section of its prompt. Which environments a write may touch is still decided by the policies.

### Permissions

```toml
[permissions]
allow = [                                    # run without asking
    "Bash(git *)",
    'PowerShell({{context}}\tools\sql-read.ps1 *)',
    "Bash(dotnet build *)",
]
git_ask = ["commit", "push", "merge", "rebase", "reset", "checkout", "switch", "branch -D"]
ask = ["Bash(sqlcmd *)"]                     # always ask for OK
deny = []                                    # always blocked
```

- Precedence: **deny > ask > allow**.
- `git_ask` generates the rules for `git <sub>` and `git -C <dir> <sub>`, in Bash and PowerShell.
- The syntax is Claude Code's and the rules apply on Claude Code. Codex keeps its own permission and sandbox rules.

### Providers

```toml
[execution]
providers = ["claude", "opencode", "codex", "antigravity"]   # default: all
```

Limits which CLI providers may be turned on in Claude Code ([commands.md](commands.md#providers-in-claude-code)). A provider outside the list appears as blocked in `providers` and in the Providers panel, cannot be turned on and is not used by `route`; `claude` is always on. The names are public: `claude`, `opencode`, `codex` and `antigravity`.

### Systems

```toml
[systems.payments-api]
name = "Payments API"
repos = ["C:/Repos/Payments"]
stack = ".NET 8, Clean Architecture"
base = "develop"                             # optional: the branch the knowledge notes are checked against
depends_on = ["customers-api"]               # the plan inspects these contracts before planning
build = "dotnet build '<repo>' -v q -clp:ErrorsOnly"
test = "dotnet test '<repo>' -v q --nologo"
run = "dotnet run --project '<repo>/src/Api'"
verify = "dotnet test '<repo>/tests/EndToEnd' -v q --nologo"
worktree_link = ["../Shared"]                # neighbor folders the code reaches by relative path
notes = [
    "Verified facts every agent needs whenever it touches this system: build order, environment blocks.",
]
```

- `<repo>` is replaced by the demand's worktree.
- **Ready build and test commands with filtered output** are among the biggest savings: the agent does not hunt for a
  build tool or read a thousand lines of log.
- `run` starts the application locally. `verify` is one command that proves a change works end to end: it finishes on
  its own, exits 0 only if it passed, prints short output, touches neither production nor real data and compares with
  a reliable reference. Both are optional non-empty strings; `install` and `context check` refuse empty or non-string
  values.
- When a system declares `Verify`, the coder runs it before `implementation_complete` and the reviewer checks its
  result; what each one does with it is in [agents.md](agents.md#what-each-one-does).
- `base` is the branch `kb stamp` and `kb stale` read (`origin/<base>`, else the local branch). Without it they use the
  remote's default branch (`origin/HEAD`), which may be an old one. With several repositories, use one branch for all
  or a table by folder: `base = { Payments = "develop", Shared = "main" }` (a folder left out uses the default).
- `depends_on` must name other keys of `[systems]`; `install` warns otherwise.
- `worktree_link`: see [neighbor folders](demands-and-worktrees.md#neighbor-folders-worktree_link).
- `notes` are for what **every** agent needs whenever it touches the system. How the system works, contracts and code
  traps go to the [knowledge base](#knowledge-base), which the agent reads when the system is in the task.

### Product, design and security models

Each system can have three confirmed-fact models, written from the templates in `orchestrator/templates/`:

| File | Answers |
|---|---|
| `PRODUCT.md` | who it is for, what it solves, what it deliberately does not do, what must never break |
| `DESIGN.md` | the patterns and choices in force, where things live, what to avoid |
| `SECURITY.md` | who accesses it and from where, sensitive data, real threats, not-a-threat here, controls that exist; every fact is numbered `S1`, `S2`… and never renumbered |

They live in `docs/` of the product repository when the team versions them there; otherwise in `shared/<system-key>/`
of the context (when both exist, the product's copy wins). Only confirmed facts go in — answered by the team or
verified in the code; `context create` fills them from the analysis and its questions.

The orchestrator cites them by path in planner and reviewer tasks when they exist, never their content. The planner
reads them before designing and the plan points to the line that limits the solution; the reviewer reads them and uses
`SECURITY.md` as the threat model for security findings ([agents.md](agents.md#what-each-one-does)).

### Workflows by card type

```toml
[workflows]
by_type = { "User Story" = "development", "Bug" = "development" }
notes = ["One line the orchestrator reads with the workflows table."]
```

A file in `contexts/<name>/workflows/<name>.yaml` replaces the core workflow with the same name, or adds a new one.

### Outside steps

The core has two steps where the demand is with other people: `CODE_REVIEW` (the team reviews the PR) and `QA_TEST`
(QA tests). A context may add others before them or before the PR, e.g. a UX validation:

```toml
[[workflows.external_steps]]
step = "UX_VALIDATION"            # UPPERCASE_WITH_UNDERSCORES; becomes a `demand set --step` value
name = "UX validation"            # the name on the panel's progress bar (required)
before = "PR"                     # PR, CODE_REVIEW or QA_TEST
who = "UX"                        # shown as "with UX" on the status label
when = "when a demand goes through it and what happens before and after"   # goes to the orchestrator (required)
```

- `install` validates the declaration (a new step name, a valid `before`, `name` and `when` filled in) and puts the step
  in the orchestrator's *Workflows* section and in `runtime.json`.
- As with `CODE_REVIEW` and `QA_TEST`, only you move a demand into or out of it. A change requested there is handled as
  a fix (the short path: no new plan, a review of only the change).
- The progress bar shows the step only for a demand that goes through it: marked with
  `demand set <id> --extra-step UX_VALIDATION` (the orchestrator does it when the plan says so) or already in it.

### Panels

```toml
[mods]
panel = false                     # turns off the aidw-mods panels and the strip buttons (default: on)
```

The panels are on in every context; each tab only appears when its data exists. With `panel = false`, the context keeps
the strip and the other mods ([mods.md](mods.md#when-they-are-on)).

There is no vote scale to declare: in a PR review the only question is "Approve the PR?" (manual, yes, no); how to
approve in your tool goes in the context's PR review reference. A leftover `[[mods.votes]]` only produces a warning.

### What each agent gets

```toml
[agents.coder]
include = ["shared/team-guide.md", "agents/coder.md"]      # ALWAYS in the agent's prompt
skills = ["attach-file"]                                   # context skills available to it
preload = []                                               # context skills preloaded
disallowed_tools = ["mcp__board__comment"]                 # tools blocked for it
systems = "full"                                           # how much of [systems] it gets: full | short | none
reference = [                                              # read ONLY when the topic comes up
    { path = "reference/templates.md", when = "creating a Repository/Service/Controller from scratch" },
    { path = "reference/database.md", when = "creating or changing a table or SQL script" },
]

[agents.orchestrator]
include = ["agents/orchestrator.md"]                       # goes into the orchestrator (the `aidw` skill)
reference = [
    { path = "reference/ux-validation.md", when = "the plan says `UX validation: yes`" },
]
```

The roles are `orchestrator`, `explorer`, `planner`, `coder`, `reviewer`, `qa` and `documenter`. A missing `include`
or `reference` file is an error in `install`.

`systems`: `full` is the whole `[systems]` table with build, test and notes; `short` is one line per system (repos,
depends on, knowledge note); `none` leaves it out. The default is `full` for the explorer, planner and coder and `short`
for the others.

#### `include` × `reference`

The most important cost decision of a context:

| | `include` | `reference` |
|---|---|---|
| In the prompt | **always**, whole | only one line with the path and `when` |
| Cost | in every delegation of that role | only when the topic comes up |
| Use for | short rules valid for every task | long guides, templates, API docs |

Write `when` as a concrete trigger ("creating or changing an endpoint"), not a subject ("API").

### Variables

- In `context.toml` strings and in the context's `.md` files: `{{context}}` is the context folder and `{{root}}` the
  AiDW root.
- In `.md` files: `{{agent:<role>}}` becomes the agent's configured name (e.g. `{{agent:reviewer}}` → `reviewer`), so
  the text stays right when someone renames an agent. An unknown role is an error.

### Upstream

When the context summarizes an outside repository (e.g. the team's code guide), record the commit it reflects:

```toml
[upstream.code-guide]
repo = "C:/Repos/CodeGuide"
synced = "<hash>"                     # git -C <repo> log -1 --format=%H
covers = ["reference/guide/", "shared/team-guide.md"]
branch = "main"                       # optional: compared as origin/<branch>; default: the checkout's tracking branch
```

`python aidw.py context check --upstream` fetches each upstream and warns when:

- the remote has commits after `synced`: the context's copies are behind. Recheck what `covers` lists and update
  `synced`.
- the local checkout is behind the remote: agents reading its files read old rules. Pull it.

The orchestrator runs it at the start of every workflow; `doctor` and `context check` run the same check.

### Privacy guard

```toml
[privacy]
terms = ["CompanyName", "InternalApp"]   # sensitive words/identifiers that belong only to this context
ignore = []                              # optional: tracked AiDW relative paths exempt from the scan
```

Whenever a context defines `[privacy] terms`, `python aidw.py doctor`, `python aidw.py context check`, and
`python tests/run.py` scan every tracked file in AiDW (outside `contexts/`) and fail if any declared term appears.
Short alphanumeric terms (up to 4 characters) match on token boundaries to avoid false positives; longer terms match
case-insensitively anywhere in the line.

## Policies

A `.md` in `policies/` applies to the orchestrator and every agent. Two optional frontmatter keys narrow it:

- `roles`: only those roles get it. Every agent pays for each policy it gets on every run, so give a policy only to
  whoever acts on it.
- `orchestrator_when`: the orchestrator reads that policy only at that moment instead of always (the agents in `roles`
  still get it whole).

```markdown
---
roles: documenter, orchestrator
orchestrator_when: the PR step (commit, push and the pending-items comment)
---

# Policy — Cards on the board
...
```

The context's policies **add** to the core ones in `orchestrator/policies/`: git (coder and orchestrator), database and
production (explorer, coder, qa and orchestrator), secrets and permissions (everyone).

A policy says what to do; the CLI permission ([`[permissions]`](#permissions)) enforces it. For a rule that must not
fail, use both.

## Knowledge base

What the demands learned about the systems, in Markdown notes linked by `[[links]]`. Turn it on in `context.toml`:

```toml
[knowledge]
dir = "conhecimento"      # relative to the context folder
```

The **context folder** opens as an **Obsidian vault**, with the graph view: notes appear next to the policies, agents
and guides, and can cite them by `[[name]]`.

The rule that matters most: **each fact lives in one note**; whoever needs it links with `[[note-name]]`. Notes have a
frontmatter (`tipo`, `resumo`, `sistemas`, `fontes`, `atualizado`, optional `codigo` and, in technical notes, `palavras-chave` — the
identifiers and synonyms search weighs like the title) and live in their type's folder. The folder and key names are
fixed (in Portuguese):

| Folder | `tipo` | One note per |
|---|---|---|
| `sistemas/` | `sistema` | system of `context.toml` — the file name is the key (`[systems.payments-api]` → `sistemas/payments-api.md`) |
| `componentes/` | `componente` | shared library or project |
| `integracoes/` | `integracao` | contract between two sides: endpoint, SOAP, enum, event, shared config, external service |
| `conceitos/` | `conceito` | domain term; `evitar:` lists terms not to use (becomes the index glossary) |
| `normas/` | `norma` | law, regulation or standard the domain follows: version in force, what it requires, which system complies |
| `ambiente/` | `ambiente` | how to operate: hosts, authentication, database, recipes |
| `decisoes/` | `decisao` | a durable decision, with author and date |
| `demandas/` | `demanda` | a closed demand — development, PR review or survey |

The folder's `README.md` holds the team's conventions; `index.md` is generated (`python aidw.py kb index`).

**How AiDW uses it:**

- Each agent's *Systems* section points to the system's note (`Knowledge:`), and the *Runtime* section teaches
  `kb show` and `kb search`. Agents read the note before the code; when the code disagrees, the code wins and the
  difference comes back in the report.
- The orchestrator queries the base at the start, passes the paths in the tasks and keeps in `learnings-<id>.md` what
  was verified during the demand ([workflow.md](workflow.md#the-knowledge-base-in-the-flow)).
- `/aidw:done` creates the demand's note and updates the notes it touched, without duplicating.
- `/aidw knowledge <topic>` answers what the base knows, outside a demand.
- `kb check` (also run by `context check`) reports broken links, repeated names, missing frontmatter, malformed
  `codigo`, unknown systems, systems without a note, orphan notes and text that looks like a secret or a personal
  document number; it warns on notes over 150 lines and notes without `codigo` unchecked for more than 6 months.
- `kb search <words>` needs all the words (accent- and case-insensitive). When no note has them all and the term has
  two or more words, it returns the notes with the most words found, marked `partial` with the missing words, and the
  CLI says so before listing.
- `kb collect` masks secret-looking values in the text it gathers (passwords, tokens, keys, URL credentials, private
  keys, JWTs, CPFs) with `[REMOVED]` and reports how many per file. It is a safety net, not a guarantee: never put a
  secret in an artifact and rely on it.

**Notes linked to the code.** A note may carry an optional `codigo` list in its frontmatter: the 1 to 5 files that
support its facts, as `<repo>:<path>#<12-char content hash>` (for example
`Payments:src/OrderService.cs#3f9a2c2d1e4b`). The hash is the blob of a path on the repository's base branch
(`origin/HEAD`, else the current branch), not a commit, so it survives squash and rebase.

- `kb stamp <note> <repo:path>…` writes or updates only the `codigo` line with the current hashes; it refuses a
  missing note, repository or file (or a path not merged on the base branch) without writing anything. When two repositories share the
  folder name, write `Parent/Repo:path`.
- `kb stale` lists the notes whose `codigo` is not current (`changed`, `missing`, `unmerged`), with the reference and
  the reason; `unknown` (repository absent or reference without hash) is a separate group and is not a problem. It ends
  with how many notes have and lack `codigo`. A note updated in the last 14 days whose code changed is `unmerged`
  (maybe not merged yet); after that it is `changed`.
- `kb affected --demand <id>` lists the notes that cite files changed in the demand (worktree diff against its base
  plus untracked files, or `<base>...<branch>` without a worktree), with the files linking them; `/aidw:done` reviews
  those notes first.
- A note with valid `codigo` is rechecked when its code changes, not by the 180-day warning; a malformed `codigo` is
  an error in `kb check`. Notes without `codigo` keep the date warning.

**The base describes, the rules decide.** A note records how the code is today, legacy deviations included: a fact,
not a rule. Which pattern new code follows is decided by the team's guide and the context's policies, never by a note
alone. Team conventions do not go in the base (they go in `shared/` or `policies/`).

Version the Obsidian configuration (`.obsidian/graph.json`, with the colors per type, and `app.json`, which excludes
the demand state from the graph), not each machine's layout.

### Weekly review routine

`orchestrator/routines/kb-weekly.md` is a read-only routine for a scheduled task of the Claude desktop app; `install`
does not schedule it. Copy its text into the task, replacing `<aidw>` with the AiDW folder, on a machine with the
context and its repositories. It runs `kb check`, `kb stale --json` and `context check --upstream`, and reports up to
15 items to recheck in priority order: `kb check` problems, notes listed by `kb stale`, notes without `codigo` older
than 6 months by `atualizado`, and upstreams behind. It changes no note, code, board or Git state.

## Create a context

```text
/aidw context create
```

1. Asks for the name, the description, the language and the repositories.
2. Analyzes each repository in parallel: stack, real build and test commands, dependencies outside Git, conventions,
   git and PR, integrations, environments, database, risks — always with `file:line` evidence.
3. Asks **at least 10 questions**, with options and a recommendation taken from the analysis (what needs approval,
   which environments are allowed, where demands live, which MCPs are required…).
4. Generates the context, creates its own Git repository and runs `context check`.
5. Commit and push of the context repository ask for your OK.

From the command line, only the skeleton:
`python aidw.py context create <name> --description "..." [--language <tag>] [--mcp a,b] [--env X,Y]`.

## Activate, validate, list

```text
/aidw context use <name>                ← validates, makes it the default, regenerates; open a new chat
python aidw.py context check <name>     ← full build with the context, own repository, exclusive state folder, kb check
python aidw.py context list             ← (or /aidw context list)
```

One context is the **default**: the one used when you do not name another. Each context's state folder is exclusive: two
contexts never share demands.

## One context per demand

In Claude Code, an option right before or right after the mode chooses the context of that chat and its demand:

| You write | What happens |
|---|---|
| `/aidw go <request>` | The default context |
| `/aidw go -acme <request>` | The context `acme` (any case) |
| `/aidw go -NC <request>` | **No context**: the demand lives in `state/<id>/`; no knowledge base is read or written, and `/aidw:done` only closes the demand |
| `/aidw go -other <request>`, which does not exist | Nothing is created: it asks whether to create the context (and goes on with the request in it), use an existing one or go on with `-NC` |

- The **default never changes**, and chats in different contexts run at the same time. Only `/aidw context use` changes it.
- `demand.json` records the demand's context in `context` (`null` = none). Resuming a demand uses its own context, without
  the option; naming a different one is refused, and a demand is never moved.
- `nc`, `none` and `no-context` are reserved names.

**How it works.** The installed plugin has no context rules in it. `install` writes one package per context in
`.aidw/contexts/<name>/` (and `no-context/`); the orchestrator reads the one of its session, and a `SubagentStart` hook
hands each agent the rules of its role. Of the systems, only those whose repositories are in the demand go in full; the
others are one line with the path of their file. A context with an error that is not the default is left out of the
install with a warning.

**Limits.**

- `~/.claude/settings.json` is the machine's: the `allow` rules and `env` of the **default** context apply in every chat,
  `-NC` included. `ask`, `deny` and the folders are the sum of all contexts, so no protection is lost.
- An agent whose rules pass 9,000 characters spends one extra read when it starts.
- Codex, Antigravity and T3 as the main chat still use the default context. As providers called by Claude Code, they
  follow the demand's.

## Good practices

- **Facts, not opinions:** each rule with the file, commit or decision it came from. No invented examples.
- **Short in `include`, complete in `reference`.**
- **Ready commands:** exact build and test commands, with filtered output.
- **A risky rule is a permission, not text:** what must never happen goes in `deny`/`ask`.
- **Secrets are never written:** only the variable name. `doctor` checks presence, never the value.
- **Let the context learn:** run `/aidw:done` at the end of each task.
- **One fact, one place:** in the knowledge base, link with `[[link]]` instead of copying.
