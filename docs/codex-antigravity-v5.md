# Providers & T3 Code (T3 Code, Claude Code, Codex, Gemini, Antigravity)

AiDW is a multi-provider workflow supporting **T3 Code** (cross-provider orchestration and per-demand diff panel),
**Claude Code**, **Codex CLI** and **Antigravity** (plus CLI adapters outside T3).

> **What each environment provides.** **Claude Code** runs the `aidw` plugin with native hooks, permission rules
> (`~/.claude/settings.json`), and `/aidw diff`. **T3 Code** adds cross-provider routing (`delegate_task`) across
> Claude, Codex, and Gemini/Antigravity, with a dedicated thread and diff panel per demand. On **Codex CLI** (`install
> --provider codex`) and **Antigravity** (`install --provider antigravity`, a plugin read by the app and by `agy`), AiDW
> installs its agents and skills — permissions and sandboxing stay with each tool. Inside T3 Code, Antigravity is the
> `gemini` provider (`provider_instance_id: "antigravity"`).

## Host routing

In T3 the chat plans, reviews, defines QA criteria and guides manual testing. The same functions, active providers and chosen models as the panel apply, with the model coming from the provider's capabilities; planner, reviewer and QA planning stay inline. With only OpenCode on and nothing chosen, delegated work uses DeepSeek Flash through OpenCode Go at `variant=high`, moving to `variant=max` after 2 consecutive failures when the catalog offers it (otherwise it stays on High with a warning). A disabled provider or one missing from capabilities stops the route with its name.

In Codex and Antigravity the host chat plans, designs and reviews. They use only their own models: planner, reviewer and QA planning stay inline, every delegated role is capped at `mid` (never the chat's top family), and complexity raises the effort. The coder runs `fast`/`mid`/`mid` with efforts `medium`/`high`/`xhigh` — Luna/Terra on Codex and Helium on Antigravity, clamped to what the model accepts. The chat orchestrates, designs and reviews; the heavy work goes to the agents, in models cheaper than the chat's.

On Claude Code the chat orchestrates. Three CLI providers can be turned on for the machine with `/aidw providers` (or `python aidw.py providers on <name>`, or the Providers panel):

- **OpenCode** runs the explorer, coder, documenter and the QA's test data and automated tests, on DeepSeek Flash High (Max after 2 consecutive failures of the role on the same delivery). With it on, the chat also keeps planning, review and QA planning inline. Each accepted delivery has its usage and cost in `delivery-metrics.md` (`record --accepted --delivery E1`).
- **Codex** gives the reviewer a second opinion on standard and complex deliveries: once per delivery, first round, read-only, in parallel with the review.
- **Antigravity** does the researcher's web research, read-only (`agy`).

With OpenCode off, the planner, reviewer and the other roles run as native Claude agents; Codex and Antigravity still take their roles when on, and without Antigravity the researcher runs on a cheaper Claude model. A change applies to every Claude Code chat on the machine at the next delegation, and what is already running finishes normally. Quotas of the active providers are in `providers --usage` and in the Providers panel ([commands.md](commands.md#providers-in-claude-code)).

Each function chooses its provider with `python aidw.py providers assign <function> <provider>` (a CLI provider is turned on in the same command); `providers --json` lists each function's effective provider and options:

| Function | Role | Options | Default |
|---|---|---|---|
| `explore` | explorer | `claude`, `opencode`, `codex`, `antigravity` | `opencode` |
| `code` | coder | `claude`, `opencode`, `codex` | `opencode` |
| `docs` | documenter | `claude`, `opencode`, `codex` | `opencode` |
| `tests` | QA with `--qa-task data\|automated` | `claude`, `opencode`, `codex` | `opencode` |
| `research` | researcher | `claude`, `antigravity` | `antigravity` |
| `second_opinion` | reviewer with `--second-opinion` | `none`, `codex`, `antigravity` | `codex` |

A saved choice falls back to `claude` (`none` for `second_opinion`) while its provider is off, blocked or excluded with `--without`, and applies again when turned back on. Each function also has a model family (`python aidw.py providers model <function> <family|auto>`): `auto` keeps today's rules; a chosen family replaces the tier's family on the effective provider and keeps the effort (clamped to the model's efforts). Prompt text and the details are in [commands.md](commands.md#providers-in-claude-code).


## Comparison

| | Claude Code | Antigravity | Codex |
|---|---|---|---|
| What `install` delivers | `aidw` plugin (7 base agents, skills, modes, hooks), `~/.claude/settings.json` rules | the `aidw` plugin in `~/.gemini/config/plugins/aidw/`: 5 subagents, the `aidw` skill (modes, references, and the planner and reviewer instructions for the chat), `aidw-*` skills and MCP servers | **only** 7 `aidw-*` agents (`~/.codex/agents/aidw-<name>.toml`) and `aidw-*` skills (`~/.agents/skills`) |
| Calling the orchestrator | `/aidw <mode or text>`, `/aidw:list`, `/aidw:done` | `/aidw <mode or text>`, `/aidw-list`, `/aidw-done` | `$aidw <mode or text>`, `$aidw-list`, `$aidw-done` |
| User commands | only the 3 above in `/` menu (`knowledge`, `context`, and agent skills hidden) | the plugin's `aidw*` skills | every `$aidw-*` skill shows up (Codex does not hide skills) |
| Agents | 7 base agents `aidw:<name>` (model and effort routed per delegation) | 5 subagents `aidw-<name>`; the chat plans and reviews | 7 base agents `aidw-<name>` (`model` and `model_reasoning_effort` per TOML) |
| Models | aliases `opus`, `sonnet`, `haiku`, `fable` (newest per family; a family can be chosen per function) | Gemini families from `agy models`; the exact model goes in each `invoke_subagent`, delegated roles capped at `mid` | `terra`, `luna` from `~/.codex/models_cache.json` (delegated roles capped at `mid`, never `sol`/`astra`) |
| Workflows (`development`, `pr-review`, `survey`), QA, review | ✅ | ✅ (via modes & skills) | ✅ (via skills) |
| Open and resume a demand | ✅ | ✅ | ✅ |
| A worktree per demand (also `--pr`) | ✅ | ✅ | ✅ (sandbox asks approval on `worktree create`) |
| AiDW permission rules (`~/.claude/settings.json`) | ✅ | — (`--settings` denies `write_file(*)` and `command(*)` for read-only roles) | — (Codex sandbox and approvals) |
| Guard: read-only worktree & `AIDW-TEST` | ✅ plugin hooks + `aidw.py guard` | ✅ `aidw.py guard` on cross-provider runs | ✅ `aidw.py guard` on cross-provider runs |
| MCP and tools limited per agent | ✅ subagent `tools`/`disallowedTools` | — (`~/.gemini` config) | — (`~/.codex/config.toml`) |
| Metrics (`metrics.md`) | ✅ `aidw.py record` | ✅ `aidw.py record` (no tokens: Antigravity does not report them) | ✅ `aidw.py record --codex-task` |
| Mods: strip and panels, automatic metrics, `routes.json` locks, secret filter | ✅ `aidw-mods` ([mods.md](mods.md)) | — | — |
| Moving the chat to the worktree (`/aidw diff`) | ✅ | — (T3 Code diff panel when in T3) | — (`python aidw.py open --provider codex --demand <id>`, or T3 diff panel) |

### Using Antigravity

```powershell
python aidw.py install --provider antigravity
```

This installs the AiDW plugin into `~/.gemini/config/plugins/aidw/`, read by the Antigravity app and by `agy`. The older
Gemini CLI extension (`~/.gemini/extensions/aidw/`), which Antigravity never read, is no longer generated and is removed
by this install. `aidw.py uninstall --provider antigravity` removes only what `install` added.

- Inside **T3 Code**, Antigravity can be the chat; delegated work uses the provider and model selected for each
  function, as in Claude Code.
- Standalone, everything runs on Antigravity's own models and subagents.
- Antigravity loads only the first 24,000 bytes of a skill, so the systems, the policies and the context's rules sit in
  `skills/aidw/reference/context-rules.md`, which the `aidw` skill tells the chat to read first.
- Antigravity also lists the skills installed for Codex in `~/.agents/skills/aidw-*`. Codex's `aidw` skill sends an
  Antigravity chat to the plugin.
- Turned on as a provider in Claude Code, **Antigravity** runs the researcher on `agy` read-only: write and terminal
  are denied.

## Using AiDW on Codex

```powershell
python aidw.py install --provider codex              # aidw-* agents and skills
python aidw.py open --provider codex --demand 1234   # the session in the demand's worktree
```

- **`multi_agent_v2`:** the orchestrator calls the agents with `spawn_agent`, which needs this feature.
  `python aidw.py open --provider codex` passes `--enable multi_agent_v2`; if you open Codex another way, turn it on in your
  `~/.codex/config.toml` (`[features]` → `multi_agent_v2 = true`). `install` and `doctor` warn when it is missing.
- **Folders:** `python aidw.py open` starts Codex in the demand's worktree (`-C`) and adds the AiDW folder (`--add-dir`), where
  the demand artifacts live. Writing anywhere else asks for the sandbox's approval.
- **Worktree:** `worktree create` writes to the repository's `.git`, which the Codex sandbox leaves read-only: approve
  that command. The agents do not commit (you do).
- **Protection:** without AiDW's rules and hooks, only Codex's approvals apply. Check commit, push, write SQL and every
  locked action carefully before approving.
- **MCPs:** the agents use the MCPs you registered in Codex (`codex mcp add …`), with no per-agent limit.
- **Metrics:** the orchestrator runs `aidw.py record --codex-task <task_name>`, which reads the sub-agent session's
  real token usage.

### Native Antigravity catalog

Check a native route with `python aidw.py route --host antigravity --role coder --no-save --json`.
Explicit Gemini capabilities take precedence. AiDW then checks `~/.gemini/models_cache.json`,
the comma-separated `AIDW_GEMINI_MODELS` list and, for the default profile, `agy models`.
With a custom `GEMINI_HOME`, supply that profile's catalog.

When Antigravity lists effort variants, the route uses the full ID advertised by the CLI,
such as `gemini-4-hydrogen-high`. T3 still passes the model and `thought_level` separately.
`install --provider gemini` uses each role's standard route. Installation stops before writing
if the catalog or a required family is unavailable. Check `agy models` and `[models.gemini]`.

### Agents and effort

`install` generates only the **7 base agents** (`~/.codex/agents/aidw-<name>.toml` on Codex, `aidw:<name>` on Claude,
`aidw-<name>` on Gemini). Codex writes role defaults at installation time.
Installation reads `~/.codex/models_cache.json` and uses the local catalog when the cache is missing.
Each role uses the context's `standard` route, including its floor and supported efforts.
An explicit Codex model on the agent takes precedence. If the cache lacks a required family,
installation stops before writing agents.
`aidw.py route` computes the choice for each task. If the host fixes model and effort by role,
a different route cannot guarantee an override. Preview changes with `install --provider codex --dry-run`
and reinstall after catalog or configuration changes.

### Old installs

Earlier installs put into Codex the `aidw` profile (`~/.codex/aidw.config.toml`), the rules
(`~/.codex/rules/aidw.rules`) and AiDW hooks in `~/.codex/hooks.json`. Today's `install --provider codex` removes all
three (in `hooks.json`, only AiDW's groups), and `doctor` warns if any is left.

- **Native delegation (`native`):** when the role runs on the chat's own provider:
  - **Claude:** the `Agent` tool targeting one of the 7 base agents (`aidw:<name>`), passing `model` and `effort`
    chosen by `aidw.py route`. `omitClaudeMd` prevents loading unrelated orchestrator instructions, and the
    orchestrator runs `aidw.py record` after each delegation.
  - **Codex:** `spawn_agent` with the base role (`aidw-<name>`), requiring `multi_agent_v2`; the orchestrator runs
    `aidw.py record --codex-task`.
  - **Antigravity:** `invoke_subagent` with `TypeName` = `route.subagent_type` (`aidw-<name>`) and `Model` =
    `route.subagent_model`; the orchestrator runs `aidw.py record` without tokens.

## Browser

- **Claude:** the qa tests with the Playwright or Chrome DevTools MCP first (a clean browser, signed in with the test
  user); Claude in Chrome (your Chrome, already logged in) only when neither works, with the reason in the step.
- **Codex:** in the desktop app, `@Chrome` (Codex's extension in your Chrome, logged in) and `@Browser` (the app's
  browser, for local and public pages); in the CLI, Playwright, if it is in your Codex.
- qa uses what it has; if the subagent cannot use any, it returns the criterion to the orchestrator, which tests it in
  its own browser and discusses the result with you.

## Codex limits

Besides what is Claude Code only (above):

- There is no tool to change the session folder or add one mid-conversation: `/aidw diff` and the session folders do
  not exist there. `python aidw.py open --provider codex` opens already in the worktree (with `--app`, in the desktop app).
- The worktrees the Codex app creates are its own (`$CODEX_HOME/worktrees`); the demand's are AiDW's and open through
  `python aidw.py open`.
- If the `node` on your PATH lives in your user profile (e.g. nvm), the Codex sandbox cannot read it: install Node
  outside the profile (e.g. Program Files) for the builds.

## What is generated

None of this is versioned.

| File | Made by | Content |
|---|---|---|
| `.aidw/marketplace/plugins/aidw/` | `install` | The plugin: 7 base agents, skills, the entry `skills/aidw` (router + `modes/`) and `list`, references, hooks (including `SessionStart` T3 host hook) |
| `.aidw/contexts/<name>/` | `install` | The rules of each context, and `no-context/`: orchestrator, modes, references, agents, systems, skills |
| `.aidw/install-manifest.json` | `install` | What install added in Claude, Codex and Gemini (so `uninstall` removes only that) |
| `~/.claude/settings.json` (merge) | `install` | `deny`/`ask`/`allow` rules, allowed folders and `env`, only AiDW's items |
| `~/.gemini/config/plugins/aidw/` | `install --provider antigravity` | Antigravity plugin (`plugin.json`, `mcp_config.json`, 5 agents, skills; modes, references and the planner and reviewer instructions inside `skills/aidw`) |
| `~/.codex/agents/aidw-*.toml`, `~/.agents/skills/aidw-*` | `install --provider codex` | 7 base agents and skills — and only that |
| `state/worktrees.json`, `state/sessions.json`, `state/t3-capabilities.json`, `<demand>/routes.json` | commands and hooks | Worktree registry, orchestrator-mode sessions, cached T3 capabilities, and per-delegation routing decisions |

Guarantees: everything is validated before writing; with no change, nothing is written; only files generated by AiDW
are removed; a generated file edited by hand stops `install` (unless `--force`).

Existing destinations without a manifest entry block installation even when identical. `--force` overwrites modified or untracked destinations and registers them for removal by `uninstall` if unchanged. Back up manual files first. An invalid manifest or a link in a destination path blocks installation even with `--force`.
