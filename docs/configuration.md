# Configuration

What you can configure and where: your machine's `aidw.config.toml`, the team's context and the AiDW core; then the
language settings and ready-made profiles.

## The three layers

| Layer | Where | Versioned | Who changes it | What it defines |
|---|---|---|---|---|
| **Core** | this repository | yes | AiDW maintainers | agents, skills, workflow, `state` rules, effort exceptions, model and MCP catalogs, generic policies |
| **Context** | `contexts/<name>/` | yes, the team's repo | the team | systems, rules per agent, policies, permissions, required MCPs, branch prefix, the context's language ([contexts.md](contexts.md)) |
| **Machine** | `aidw.config.toml` | **no** | you | project folders, execution profile, UI language and optional agent names |

Rule of thumb: what is only yours goes in `aidw.config.toml`; what the whole team must follow goes in the context; what
is valid for any team goes in the core.

After changing any layer:

```powershell
python aidw.py install    # the global Claude plugin (and Codex, if you installed it)
```

Then open a new chat. To redo the file through the wizard: `python aidw.py configure` (it rewrites the file; your own
comments are lost). `python aidw.py configure --defaults [--language pt-BR]` writes the default config without asking.

## `aidw.config.toml` field by field

The template is `aidw.config.example.toml`; `setup` creates yours through the wizard, which asks for the execution
profile and its providers, the project folders, the language, the agents' names (optional) and the context. The file
has only these keys:

| Key | Default |
|---|---|
| `[ui] language` | `"en"` |
| `[workspace] project_dirs` | `[]` |
| `[execution] profile` and `providers` | `"native"`, `[]` (the chat's provider) |
| `[agents.<role>] name` (optional) | the role |

Every other setting has its default in code. The sections below marked **advanced** are still read, so an older
config keeps working unchanged; `python aidw.py doctor` (and `apply --dry-run`) lists the lines equal to the default,
which can go. The **active context** is not in this file: `python aidw.py context use <name>` records it in
`state/config.json` (an older config's `[context] active` is read until then).

### Execution profile

```toml
[execution]
profile = "native"              # native | work | personal | custom
providers = ["claude"]          # the providers this machine may use: claude, codex, gemini, opencode
```

| Profile | When to use it |
|---|---|
| `native` | One tool: the chat's provider runs every step. The default. |
| `work` | A Claude chat with a second contracted provider for some roles (e.g. review on another provider). |
| `personal` | A Codex chat with other providers authorized on that machine. |
| `custom` | Another combination, set explicitly. |

The profile lives **only in the local config** (`aidw.config.toml` is not versioned; the template only shows the key).
It describes this machine, never a team or a person. An unknown profile or provider is an error. Today the profile is
stored, validated and shown by `status`; **routing by profile arrives in a later version** — until then every role
runs as configured below.

### `[workspace]`, and `[worktree]` (advanced)

```toml
[workspace]
project_dirs = ["C:/Repos", "C:/Legacy"]   # your repositories; open to the orchestrator and every agent

[worktree]
root = "C:/wt"            # advanced: <root>/<demand>/<repo>; short and outside any repository
```

The default root is `C:/wt` on Windows and `~/wt` elsewhere. A short path avoids Windows' 260-character limit in .NET
and Node projects.

### `[mcp]` (advanced)

```toml
[mcp]
enabled = ["playwright", "chrome-devtools", "figma", "context7"]   # keys of config/mcp.toml (this is the default)
```

The MCPs a context requires (`required_mcp`) are checked by `doctor` regardless of this list.

### `[ui]` — language

```toml
[ui]
language = "en"           # BCP-47 tag: "en", "pt-BR", "es"... Default "en"
```

### Language

Two settings, one inheriting the other:

| Setting | Where | Default | Controls |
|---|---|---|---|
| `[ui] language` | `aidw.config.toml` | `en` | the language the orchestrator talks to you in, and the `aidw-mods` strip and panels (any `pt*` tag shows them in Portuguese; anything else in English) |
| `language` | top level of `contexts/<name>/context.toml` | the `[ui] language` | the content of the context and of the demand artifacts (plans, reports, reviews, task files) |

- **File names are always English** (`plan-<id>.md`, `metrics.md`…), whatever the language.
- The wizard asks the UI language (step 3, before the context, so a context created there inherits it);
  `python aidw.py context create <name> --language <tag>` sets a context's language.
- `python aidw.py status --agents` prints both, e.g. ``Language: UI English (`en`); demand artifacts Portuguese (Brazil) (`pt-BR`)``.
- After changing either: `install` and a new chat.

### `[policies]` (advanced)

```toml
[policies]
deny = ["Bash(git push --force *)", "Read(**/.env)"]   # always blocked (replaces the default list)
ask = ["Bash(npm publish *)"]                           # always asks for OK (beats any allow)
```

They add up with the context's rules. The default `deny` list blocks force push, `reset --hard`, `clean -f` and
reading `.env` files, in Bash and PowerShell. Setting `deny` **replaces** that list: keep the default entries (they are
in `aidw.config.example.toml`) and add yours.

### `[agents.<role>]`

```toml
[agents.reviewer]
name = "reviewer"         # name shown in the chat (accents and spaces allowed); without it, the role
# advanced — only to differ from the role's default:
enabled = true            # false = the orchestrator never delegates to it
model = "sonnet"          # key of config/models.toml; without it, the role's default tier
effort = "high"           # default effort; the exceptions live in [effort.variants] of routing.toml
skills = ["code-review", "verify-premise"]
preload = ["code-review"]
```

| Role | Default tier (Claude model) | Default effort |
|---|---|---|
| `orchestrator` | the chat's model — it is never overridden by an agent setting | the chat's effort |
| `planner` | `mid` (Sonnet) | high |
| `explorer` | `fast` (Haiku) | low |
| `coder` | `mid` (Sonnet) | high |
| `reviewer` | `mid` (Sonnet) | high |
| `qa` | `mid` (Sonnet) | medium |
| `documenter` | `fast` (Haiku) | medium |

These come from `DEFAULT_AGENTS` in `aidw.py` and `config/models.toml`
([agents.md](agents.md#where-the-defaults-live)).

- Each `[agents.<role>]` goes on top of that role's default: a config that names one agent keeps every other agent with
  its default. A removed role (`api-db`, `bug-hunter`, `security`) is an error: `python aidw.py migrate --apply`
  removes it once.
- Old core skill names (`verificar-premissa`, `preparar-worktree`) are no longer read: `python aidw.py migrate --apply` rewrites them once.
- Names that collide with the CLI's agents (`plan`, `explore`, `default`…) are refused.

## Profiles

### Default

What the wizard writes. Nothing to change: each agent's default and the exceptions already balance cost and quality.

### Save the session (smaller plan)

```toml
[agents.coder]
effort = "medium"

[agents.reviewer]
effort = "medium"
```

And, day to day: "this fix is small, use the coder medium". `metrics.md` and `orchestrator-metrics.md` show where the
usage goes — usually the orchestrator's chat; a cheaper chat model is the biggest saving.

### Front end

```toml
[mcp]
enabled = ["playwright", "chrome-devtools", "figma", "context7"]
```

Figma needs authentication once (Claude: `/mcp` → figma → Authenticate; Codex: `codex mcp login figma`).

### Your own names and language

```toml
[ui]
language = "pt-BR"

[agents.coder]
name = "Dev"

[agents.reviewer]
name = "Code Reviewer"
```

Context texts use `{{agent:<role>}}` and follow the new name.

## The core configuration files

Changes here apply to everyone who uses AiDW: do them by PR.

| File | What it defines |
|---|---|
| `config/models.toml` | Model catalog per provider: `model_id` (on Claude, the alias), `label`, `tiers` (`top`/`mid`/`fast`), accepted `efforts`, `min_cli`, `alias` |
| `orchestrator/config/routing.toml` | `[rules]` (`state` → action) and `[[effort.variants.<role>]]` (the exceptions: `effort`, optional `model`, `when`) |
| `config/mcp.toml` | MCP catalog: command or URL, `auth`, `allow`, the roles that may use each (`agents`), `use_when` and `triggers` |
| `orchestrator/ORCHESTRATOR.md` · `FIX.md` · `SURVEY.md` · `ASK.md` · `INVESTIGATE.md` · `CARD.md` · `KB_REVIEW.md` · `REFINE.md` · `EXPLAIN.md` | One per mode of `/aidw` (`MODE_SOURCES` in `aidw.py`): the orchestrator's core (`go`), the short path (`fix`) and the lean orchestrators of `survey`, `ask`, `investigate`, `card`, `kb-review`, `refine` and `explain`. The frontmatter has the title, the router table's summary and usage, the roles a lean mode delegates to and the references it includes; the text before the first heading is the mode's intro. `install` renders each as `skills/aidw/modes/<mode>.md`, and the shared part (runtime, delegation, skills, systems, policies) once in `skills/aidw/SKILL.md` |
| `orchestrator/reference/` | What the orchestrator reads on demand (`short-path`, `testing`, `pr-review`, `pr-triage`, `survey`) |
| `orchestrator/policies/` | Generic policies: git, database, production, secrets, permissions |
| `agents/`, `skills/`, `workflows/` | Agents, skills and workflows |

## What stays outside AiDW

`install` adds to `~/.claude/settings.json` only AiDW's items (permission rules, allowed folders, environment
variables) and removes only what it wrote itself. It does **not** write `model` or `effortLevel`: the chat's model is
the one you pick. Your `~/.claude/CLAUDE.md` and personal CLI settings stay yours.
