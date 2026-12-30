---
name: knowledge
description: Answer from the active context's knowledge base, correct a note, or review old notes against the code. Use for /aidw knowledge and questions about documented decisions, systems or contracts.
argument-hint: "[topic | review [system]]"
aidw: admin
---

# knowledge

Commands are `python "{{root}}/aidw.py" …`. Talk in the UI language and write notes in the context's language. Without a
base, say that `[knowledge] dir = "<folder>"` in `context.toml` turns it on.

- **Answer:** `kb show <topic>` for a system, note or alias; `kb search <words>` for a subject. Follow a link only when
  the question needs it. Say what the base states, with the path and date of each note, and what it does not say.
- **Correct** (only when asked): change the note where the fact lives, following the base's `README.md`, with its source
  and today's `atualizado:`. Then run `kb index` and `kb check`.
- **Review:** take the notes the user named, or the first 8 of `kb stale`. Confirm each fact in the code; an explorer can do
  it. Show one line per note: holds, changed (old → new, with `file:line`) or gone. Change them only after the OK, then
  `kb stamp`, `kb index` and `kb check`. Business decisions are not checked against the code.

Do not commit: `/aidw:done` does it.
