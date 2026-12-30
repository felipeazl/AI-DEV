---
name: providers
description: T3 Code only. List the providers, turn them on or off, and choose the provider and model family of each function, including /aidw providers.
argument-hint: "[list | on <name> | off <name> | assign <function> <provider> | model <function> <family|auto>]"
aidw: admin
---

# providers

Only T3 Code uses other providers; Claude Code always works with Claude models. Run
`python "{{root}}/aidw.py" providers <request> --json`, with no request to list:

- `on <name>` / `off <name>`: `opencode`, `codex` or `antigravity`; `claude` is always on.
- `assign <function> <provider>`: who does `explore`, `code` and `review`. It also turns the provider on. `review chat`
  keeps the review in the T3 chat.
- `model <function> <family|auto>`: the model family of a function; `auto` returns to the automatic choice.

Change only what the user asked. If a name is missing or unknown, list and ask. Show the result as a short table; a
change applies from the next delegation.
