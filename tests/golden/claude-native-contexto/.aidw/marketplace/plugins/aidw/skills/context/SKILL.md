---
name: context
description: "[AiDW] AiDW administration. List, activate or create an AiDW work context on request, including /aidw context. For questions about a system in the active context, use knowledge."
argument-hint: "[list | use <name> | create]"
user-invocable: false
---

# context

`aidw.py` lives in `<ROOT>` (the AiDW root). The user's request (may be empty): $ARGUMENTS

**Language:** talk to the user in the AiDW UI language (`[ui] language`, shown by `python "<ROOT>/aidw.py" show`);
write a context's content in that context's language (`language` in its `context.toml`; when absent, the UI language).

## Which subcommand

By the first word of the request (case-insensitive; the same words in the user's language also count, e.g. `listar`,
`usar`, `criar`):

| Request | Subcommand | Procedure (read the whole file and follow it) |
|---|---|---|
| empty, `list`, "show the contexts" | `list` | `references/list.md` |
| `use <name>`, "switch to", "activate" | `use` | `references/use.md` |
| `create`, "build a context" | `create` | `references/create.md` |

The files are in this skill's folder (next to this `SKILL.md`). With no clear subcommand, run `list` and finish by
saying that `use <name>` switches the active context and `create` builds a new one.
