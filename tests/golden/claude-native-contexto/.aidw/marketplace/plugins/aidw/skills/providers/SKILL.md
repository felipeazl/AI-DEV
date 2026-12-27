---
name: providers
description: "[AiDW] AiDW administration. List, turn on or off the CLI providers of Claude Code, choose the provider of each function and its model family, and manage provider updates, including /aidw providers."
argument-hint: "[list | on <name> | off <name> | assign <function> <provider> | model <function> <family|auto>] | updates"
user-invocable: false
---

# providers

`aidw.py` lives in `<ROOT>` (the AiDW root). Run the commands exactly as `python "<ROOT>/aidw.py" ...`, with the
quotes: that is the form the permission rules allow.

**Language:** talk to the user in the AiDW UI language (`[ui] language`, shown by `python "<ROOT>/aidw.py" show`).

## Which subcommand

By the first word of the request (case-insensitive; the same words in the user's language also count, e.g. `listar`,
`ligar`, `desligar`, `provedores`):

| Request | Command |
|---|---|
| empty, `list`, "which providers are on" | `python "<ROOT>/aidw.py" providers --json` |
| `on <name>`, "turn on", "enable" | `python "<ROOT>/aidw.py" providers on <name> --usage --json` |
| `off <name>`, "turn off", "disable" | `python "<ROOT>/aidw.py" providers off <name> --json` |
| `assign <function> <provider>`, "who does", "hand the code to Codex" | `python "<ROOT>/aidw.py" providers assign <function> <provider> --json` |
| `model <function> <family\|auto>`, "use Opus for code", "set Kimi Pro Fast" | `python "<ROOT>/aidw.py" providers model <function> <family\|auto> --json` |
| `updates`, "update the providers", "check versions" | `python "<ROOT>/aidw.py" updates [check\|run\|models\|schedule\|unschedule] [--provider <p>] [--json]` |

The names are `opencode`, `codex` and `antigravity`; `claude` is always on and has no switch. Quotas come from the
same command with `--usage`: plan windows (`5h`, `7d`, `30d`) and when each one resets. One provider without quota
data does not hide the others. **Never turn on or off a provider the user did not ask for:** if the name is missing or
unknown, list them and ask which one. **Never choose a model for the user:** `providers model` runs only when the user
asks for that model or `auto`; without a choice the route uses the automatic rules.

## Functions

`assign` chooses who performs each function; assigning a CLI provider also turns it on in the same command (with the
same CLI and login check as `on`, and nothing changes when the check fails):

| Function | Options | What it does |
|---|---|---|
| `explore` | `claude`, `opencode`, `codex`, `antigravity` | exploration (`explorer`) |
| `code` | `claude`, `opencode`, `codex` | implementation (`coder`) |
| `docs` | `claude`, `opencode`, `codex` | documentation (`documenter`) |
| `tests` | `claude`, `opencode`, `codex` | QA test data and automated tests |
| `research` | `claude`, `antigravity` | web research (`researcher`) |
| `second_opinion` | `none`, `codex`, `antigravity` | the reviewer's second opinion |

A saved choice is kept when its provider is turned off and applies again when it is turned on. Ask the user which
function and provider when the request is ambiguous; never choose a function's provider on your own.

`model` chooses the model family of a function on its effective provider (`--provider <p>` for another option); `auto`
returns to the automatic rule. The valid families are the providers' family lists (`providers --json`, `families`);
an unknown family is refused listing the valid ones and nothing changes. `second_opinion` without any provider needs
one assigned first. The choice stores the family, so a new version of the model is used automatically.

`updates` checks, installs or schedules the provider CLIs and refreshes their model families; `--json` gives the
result as data. Show the per-provider state, installed and latest version and new models briefly.

## Show the result

Show the answer as a short table in the user's language: provider, state (on, off, blocked by the context or not
installed) and the reason when there is one, then the effective provider and model of each function (`auto` when
automatic). With `--usage`, add one line per window: percent used and when it resets, or why the quota is unavailable.
If the command answers an error, say what it says and stop; nothing changed.

After a change, say that:

- it applies to every Claude Code chat on this machine, already on the next delegation (no install and no new chat);
- what is already running finishes normally;
- the **Providers** panel (`/providers`) does the same without spending tokens.
