---
name: done
description: Close a finished demand by saving what was learned in the active context, then committing and pushing the context repository. Use only when the user calls it.
aidw: admin
disable-model-invocation: true
---

# done

Calling this skill authorizes a commit and push of the **context repository's current branch only**. It authorizes
nothing in product repositories. Every command is `python "{{root}}/aidw.py" …`. Talk in the UI language and write notes
in the context's language.

## 1. Gather

- `status --json` gives `context.name`; with a known demand, `demand show <id>` gives its context. The folder is
  `{{root}}/contexts/<name>`. **No context (`null`):** save nothing anywhere and go to step 3.
- `kb collect <id>` gathers what the reports and this chat recorded. `kb affected --demand <id>` lists the notes this
  demand may have made stale: check them first.

Keep a fact only when it is **proven, durable, new and useful to another demand**. Never save secrets, personal data or
anything listed as *Not confirmed*.

| Fact | Where |
|---|---|
| Repository, build, test, dependency | `context.toml`, `[systems.<key>]` |
| How a system behaves, a trap, where something lives | the system's or component's note |
| A contract between systems | `integracoes/` |
| A business term or rule | `conceitos/` |
| How to operate an environment | `ambiente/` |
| A lasting decision, with author and date | `decisoes/` |
| The demand itself, up to 20 lines: request, result, decisions, PR | `demandas/<id>.md` (not for `ask-*` and `plan-*`) |
| Estimate against what it really took | the *Calibration* table of the context's scale, when there is one |

## 2. Save

1. Follow the base's `README.md` for the format. Each fact lives in one note; the others link to it with `[[note]]`.
   Update `atualizado:` and `fontes:` in each note you touch.
2. `kb stamp <note> <repo:path>…` with the 1 to 5 files that prove a fact about the code. A file not merged yet makes it
   fail: leave the note without the stamp and say so.
3. `kb index`, `kb check` and `context check <name>`. Fix the errors; never commit a broken context.
4. If something changed, run `install`.
5. In the context folder, stage **only the files changed here**, never its `state_dir`. Commit and push the current
   branch. If the push fails, show the error and stop: never force, rebase or create a branch.

## 3. Close

- `demand set <id> --status done --note "<what was delivered, in one line>"`.
- `worktree inspect <id>`: when it is clean and published, suggest `worktree remove <id>`; remove it only if asked.
- `session unbind`, last.

Report in a few lines: what was saved and where, what was left out and why, the commit, and any AiDW improvement worth
making. New rules apply in a new chat.
