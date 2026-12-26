---
name: providers
description: "[AiDW] AiDW administration. List, turn on or turn off the CLI providers of Claude Code on request, including /aidw providers."
argument-hint: "[list | on <name> | off <name>]"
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

The names are `opencode`, `codex` and `antigravity`; `claude` is always on and has no switch. Quotas come from the
same command with `--usage`: plan windows (`5h`, `7d`, `30d`) and when each one resets. One provider without quota
data does not hide the others. **Never turn on or off a provider the user did not ask for:** if the name is missing or
unknown, list them and ask which one.

## Show the result

Show the answer as a short table in the user's language: provider, state (on, off, blocked by the context or not
installed) and the reason when there is one. With `--usage`, add one line per window: percent used and when it resets,
or why the quota is unavailable. If the command answers an error, say what it says and stop; nothing changed.

After a change, say that:

- it applies to every Claude Code chat on this machine, already on the next delegation (no install and no new chat);
- what is already running finishes normally;
- the **Providers** panel (`/providers`) does the same without spending tokens.
