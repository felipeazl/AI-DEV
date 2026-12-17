# Providers & T3 Code (Claude Code, Codex, Gemini)

AiDW is built **first for Claude Code**, with multi-provider support for **Gemini CLI**, **Codex CLI**, and
cross-provider execution inside **T3 Code** (or via CLI adapters outside T3).

> **Claude Code is the full environment.** Hooks, `aidw-mods` strip/panels, route locks, secret filter, and permission
> rules all run natively in Claude Code. On **Codex CLI** (`install --provider codex`) and **Gemini CLI**
> (`install --provider gemini`), AiDW installs agents, skills/modes, and extension wiring — CLI permissions and
> sandboxing stay with each CLI.

## Comparison

| | Claude Code | Gemini CLI | Codex |
|---|---|---|---|
| What `install` delivers | `aidw` plugin (6 base agents, skills, modes, hooks), `aidw-mods` plugin, `~/.claude/settings.json` rules | `~/.gemini/extensions/aidw/` extension (`gemini-extension.json`, `GEMINI.md`, 6 subagents, modes, skills, references) | **only** 6 `aidw-*` agents (`~/.codex/agents/aidw-<name>.toml`) and `aidw-*` skills (`~/.agents/skills`) |
| Calling the orchestrator | `/aidw <mode or text>`, `/aidw:list`, `/aidw:done` | `GEMINI.md` + `/aidw` mode instructions | `$aidw <mode or text>`, `$aidw-list`, `$aidw-done` |
| User commands | only the 3 above in `/` menu (`knowledge`, `context`, and agent skills hidden) | extension modes and skills | every `$aidw-*` skill shows up (Codex does not hide skills) |
| Agents | 6 base agents `aidw:<name>` (model and effort routed per delegation) | 6 base agents `aidw-<name>` | 6 base agents `aidw-<name>` (`model` and `model_reasoning_effort` per TOML) |
| Models | aliases `opus`, `sonnet`, `haiku` (newest per family) | `carbon`, `neon`, `hydrogen` family ruler from cache/T3 | `sol`, `terra`, `luna` from `~/.codex/models_cache.json` / T3 |
| Workflows (`development`, `pr-review`, `survey`), QA, review | ✅ | ✅ (via modes & skills) | ✅ (via skills) |
| Open and resume a demand | ✅ | ✅ | ✅ |
| A worktree per demand (also `--pr`) | ✅ | ✅ | ✅ (sandbox asks approval on `worktree create`) |
| AiDW permission rules (`~/.claude/settings.json`) | ✅ | — (`--approval-mode plan` for read-only) | — (Codex sandbox and approvals) |
| Guard: read-only worktree & `AIDW-TEST` | ✅ plugin hooks + `aidw.py guard` | ✅ `aidw.py guard` on cross-provider runs | ✅ `aidw.py guard` on cross-provider runs |
| MCP and tools limited per agent | ✅ subagent `tools`/`disallowedTools` | — (`~/.gemini` config) | — (`~/.codex/config.toml`) |
| Mods: strip and panels, automatic metrics, `routes.json` locks, secret filter | ✅ `aidw-mods` | — | — (`record --codex-task`) |
| Moving the chat to the worktree (`/aidw diff`) | ✅ | — | — (`python aidw.py open --provider codex --demand <id>`) |

## Cross-provider execution (inside T3 Code vs outside T3)

`aidw.py route` decides the provider, model, effort and method (`native`, `t3`, or `executor`) before every delegation:

- **Same provider as chat (`native`):** runs as the CLI's native subagent (`Agent` on Claude with `model`/`effort`
  parameters, `spawn_agent` on Codex, subagent on Gemini). On Claude, `aidw-mods` records `metrics.md` automatically and
  verifies the delegation against `<demand>/routes.json`.
- **Another provider inside T3 Code (`t3`):**
  1. The `SessionStart` hook runs `aidw.py host` (detecting `t3-code` on `startup`, or on `compact`/`resume` only when in orchestrator mode).
  2. `orchestrator_capabilities` is cached to `state/t3-capabilities.json`, which `aidw.py models` and `aidw.py route` read automatically.
  3. For read-only roles (`explorer`, `planner`, `reviewer`, `qa`), the orchestrator takes `aidw.py guard snapshot` before `delegate_task` and runs `aidw.py guard check` after — if modified, it returns `state: "agent_wrote"` (`HUMAN_APPROVAL`).
  4. `aidw.py record --host t3 --t3-task <id> --provider <p>` records the delegation in `metrics.md`.
  5. `worktree create`, `worktree remove`, and `worktree sync-t3` sync the demand's worktrees (front, back, etc.) into
     the T3 project's `trackedFolders` so live diffs appear in T3 Code's sidebar without opening another editor.
- **Another provider outside T3 Code (`executor`):**
  The orchestrator runs `aidw.py delegate --provider <claude|codex|gemini> --worktree <wt> ...`. Uniform provider
  adapters execute `claude -p --disallowedTools ...`, `codex exec -s read-only`, or `gemini -p --approval-mode plan`,
  running `aidw.py guard` automatically for read-only roles and recording `metrics.md`.

### Using Gemini CLI

```powershell
python aidw.py install --provider gemini
```

This installs the AiDW extension into `~/.gemini/extensions/aidw/` (`gemini-extension.json`, `GEMINI.md`, the 6 base
agents, modes, skills, and references). `aidw.py uninstall --provider gemini` cleanly removes only what `install` added.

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

### Agents and effort

`install` generates only the **6 base agents** (`~/.codex/agents/aidw-<name>.toml` on Codex, `aidw:<name>` on Claude,
`aidw-<name>` on Gemini). Each Codex TOML pins the tier equivalent from `config/models.toml` and default effort, while
`aidw.py route` supplies the resolved `model` and `effort` dynamically per delegation when running inside Claude,
T3 Code, or the CLI executor.

### Old installs

Earlier installs put into Codex the `aidw` profile (`~/.codex/aidw.config.toml`), the rules
(`~/.codex/rules/aidw.rules`) and AiDW hooks in `~/.codex/hooks.json`. Today's `install --provider codex` removes all
three (in `hooks.json`, only AiDW's groups), and `doctor` warns if any is left.

- **Native delegation (`native`):** when the role runs on the chat's own provider:
  - **Claude:** the `Agent` tool targeting one of the 6 base agents (`aidw:<name>`), passing `model` and `effort`
    chosen by `aidw.py route`. `omitClaudeMd` prevents loading unrelated orchestrator instructions, and `aidw-mods`
    verifies the call against `<demand>/routes.json` and records `metrics.md` automatically.
  - **Codex:** `spawn_agent` with the base role (`aidw-<name>`), requiring `multi_agent_v2`; the orchestrator runs
    `aidw.py record --codex-task`.
  - **Gemini CLI:** native subagent defined in `~/.gemini/extensions/aidw/agents/`.

## Executor mode (`executor`)

When a role uses another provider outside T3 Code, AiDW runs `aidw.py delegate --provider <claude|codex|gemini>` with a
uniform adapter per provider (`run_cli_adapter` / `ADAPTERS`). Each adapter enforces read-only boundaries on
read-only roles (`--disallowedTools` on Claude, `-s read-only` on Codex, `--approval-mode plan` on Gemini), runs
`aidw.py guard` around `--worktree`, parses structured JSON output, and records `metrics.md`.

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
| `.aidw/marketplace/plugins/aidw/` | `install` | The plugin: 6 base agents, skills, the entry `skills/aidw` (router + `modes/`) and `list`, references, hooks (including `SessionStart` T3 host hook) |
| `.aidw/marketplace/plugins/aidw-mods/` | `install` | The Claude Code mods, copied from `mods/aidw-mods` (without tests) with this machine's AiDW root |
| `.aidw/install-manifest.json` | `install` | What install added in Claude, Codex and Gemini (so `uninstall` removes only that) |
| `~/.claude/settings.json` (merge) | `install` | `deny`/`ask`/`allow` rules, allowed folders and `env`, only AiDW's items |
| `~/.gemini/extensions/aidw/` | `install --provider gemini` | Gemini CLI extension (`gemini-extension.json`, `GEMINI.md`, 6 agents, modes, skills, references) |
| `~/.codex/agents/aidw-*.toml`, `~/.agents/skills/aidw-*` | `install --provider codex` | 6 base agents and skills — and only that |
| `state/worktrees.json`, `state/sessions.json`, `state/t3-capabilities.json`, `<demand>/routes.json` | commands and hooks | Worktree registry, orchestrator-mode sessions, cached T3 capabilities, and per-delegation routing decisions |

Guarantees: everything is validated before writing; with no change, nothing is written; only files generated by AiDW
are removed; a generated file edited by hand stops `install` (unless `--force`).
