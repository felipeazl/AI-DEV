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
providers = ["claude"]          # providers this machine may use: claude, codex, gemini ([] = chat provider)
```

| Profile | When to use it |
|---|---|
| `native` | One tool: the chat's provider runs every step (default). |
| `work` | Primary **Claude** (`planner`, `coder`, `explorer`, `qa`), secondary **Gemini** (`reviewer`, `documenter`), **Codex** fallback only if both fail. |
| `personal` | **Codex** primary, **Gemini** secondary (`reviewer`, `documenter`); never selects Claude. |
| `custom` | Explicit per-role provider order set in `[routing]`. |

The profile lives **only in the local config** (`aidw.config.toml` is not versioned; the template only shows comments
and examples). It describes this machine, never a team or a person. An unknown profile or provider is an error.
`aidw.py route` applies the active profile together with the delivery's `Complexity:` signals, the role floors, and the
model family ruler (`aidw.py models`). Inside T3 Code, available providers and models come from `state/t3-capabilities.json`
(populated from `orchestrator_capabilities`).

Optional per-machine overrides in `aidw.config.toml`:

```toml
[models.codex]
top = "sol"                     # override a tier family in the ruler (`aidw.py models` warns on new families)

[routing]
reviewer = ["gemini", "claude", "codex", "chat"]   # custom provider preference for a role (or profile = "custom")
```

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
# advanced — only to differ from the role's routing matrix default:
enabled = true            # false = the orchestrator never delegates to it
model = "sonnet"          # key of config/models.toml; without it, `aidw.py route` picks tier and model from complexity
effort = "high"           # override default effort when `aidw.py route` is bypassed
skills = ["code-review", "verify-premise"]
preload = ["code-review"]
```

| Role | Default tier (light / standard / complex) | Default effort |
|---|---|---|
| `orchestrator` | the chat's model — never overridden by an agent setting | the chat's effort |
| `planner` | `mid` / `mid` / `top` (**floor:** `mid high`) | `high` |
| `explorer` | `fast` / `fast` / `mid` | `medium` / `medium` / `high` |
| `coder` | `mid` / `mid` / `top` | `medium` / `high` / `medium` |
| `reviewer` | `mid` / `mid` / `top` (**floor:** `mid high` r1) | `high` (fix round: `mid low`/`medium`) |
| `qa` | `mid` / `mid` / `mid` | `medium` / `medium` / `high` |
| `documenter` | `fast` / `fast` / `fast` | `medium` |

These come from `[routing.matrix]` in `orchestrator/config/routing.toml` and the family ruler in `config/models.toml`
([agents.md](agents.md#where-the-defaults-live)).

- Each `[agents.<role>]` goes on top of that role's default: a config that names one agent keeps every other agent with
  its default. A removed role (`api-db`, `bug-hunter`, `security`) is an error: `python aidw.py migrate --apply`
  removes it once.
- Old core skill names (`verificar-premissa`, `preparar-worktree`) are no longer read: `python aidw.py migrate --apply` rewrites them once.
- Names that collide with the CLI's agents (`plan`, `explore`, `default`…) are refused.

## Profiles

### Default

What the wizard writes (`profile = "native"`), or `work` (primary Claude, secondary Gemini for review and docs,
Codex fallback after both fail). `aidw.py route` balances cost and quality per delegation without extra config.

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
| `config/models.toml` | Model catalog and **provider family ruler**: `[providers.<p>]` (`top`/`mid`/`fast` families, `chat_only`), `[models.*]` (`model_id`, `label`, `tiers`, `efforts`, `min_cli`, `alias`) |
| `orchestrator/config/routing.toml` | `[rules]` (`state` → action, including `agent_wrote`) and `[routing.matrix.<role>]` (`light`, `standard`, `complex`, and optional `floor`) |
| `config/mcp.toml` | MCP catalog: command or URL, `auth`, `allow`, the roles that may use each (`agents`), `use_when` and `triggers` |
| `orchestrator/ORCHESTRATOR.md` · `FIX.md` · `SURVEY.md` · `ASK.md` · `INVESTIGATE.md` · `CARD.md` · `KB_REVIEW.md` · `REFINE.md` · `EXPLAIN.md` | One per mode of `/aidw` (`MODE_SOURCES` in `aidw.py`): the orchestrator's core (`go`), the short path (`fix`) and the lean orchestrators of `survey`, `ask`, `investigate`, `card`, `kb-review`, `refine` and `explain`. The frontmatter has the title, the router table's summary and usage, the roles a lean mode delegates to and the references it includes; the text before the first heading is the mode's intro. `install` renders each as `skills/aidw/modes/<mode>.md`, and the shared part (runtime, delegation, skills, systems, policies) once in `skills/aidw/SKILL.md` |
| `orchestrator/reference/` | What the orchestrator reads on demand (`short-path`, `testing`, `pr-review`, `pr-triage`, `survey`) |
| `orchestrator/policies/` | Generic policies: git, database, production, secrets, permissions |
| `agents/`, `skills/`, `workflows/` | Agents, skills and workflows |

## What stays outside AiDW

`install` adds to `~/.claude/settings.json` only AiDW's items (permission rules, allowed folders, environment
variables) and removes only what it wrote itself. It does **not** write `model` or `effortLevel`: the chat's model is
the one you pick. Your `~/.claude/CLAUDE.md` and personal CLI settings stay yours.
