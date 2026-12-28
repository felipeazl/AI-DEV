---
name: done
description: Close a finished task by recording durable verified knowledge in the active context, validating and reinstalling AiDW, then committing and pushing the context repository. Use only when the user calls it.
aidw: admin
disable-model-invocation: true
---

# done

Run AiDW only as `python "{{root}}/aidw.py" ...` (quoted; this is the permitted form). Speak in `[ui] language` from `show`; write context content in its `context.toml` `language`, falling back to UI language.

Calling this skill authorizes commit and push of the **current branch of the context repository only**, including `main`; it authorizes no commit, push or merge in product repositories. The user request, if any, is the message that called the skill.

## 1. Gather only what matters

- Get this demand's context with `python "{{root}}/aidw.py" status --json` → `context.name` (the session's; with the demand known, `python "{{root}}/aidw.py" demand show <id>` → `context`); it is `{{root}}/contexts/<name>`. Every command below runs in that context; it may not be the machine's default. **`null` = no context** (`/aidw -NC`): record nothing anywhere — no note, no commit, no push, and never in another context. Skip sections 1 and 2, only do *Close* of section 3 (`demand set … --status done`, `worktree inspect`, `session unbind`) and report in two lines what was delivered and that nothing was recorded.
- Use this session's demand/request. If unclear, use `python "{{root}}/aidw.py" project detect --json` (`demand`) and `python "{{root}}/aidw.py" demand list --active --json`. Maintenance and investigation without a demand use the conversation.
- Read `[knowledge] dir` in the context `context.toml`; its conventions are in `<context>/<dir>/README.md`. Without `[knowledge]`, use `context.toml` and `reference/` as below.
- Start with `python "{{root}}/aidw.py" kb collect <id>` and this conversation. Open a full exploration/plan/review/survey only to add needed context; inspect only relevant worktree diffs. Use `python "{{root}}/aidw.py" kb show <note> --brief` before its full version.
- Before writing notes, run `python "{{root}}/aidw.py" kb affected --demand <id>` and review those notes first. A new or rechecked note that describes code behavior gets `python "{{root}}/aidw.py" kb stamp <note> <repo:path> [<repo:path>…]` with the 1 to 5 files that support the fact (not every cited file). A file not merged into the base branch yet makes `kb stamp` fail: leave the note without the stamp and say so in the report.

Keep a fact only when it is useful to a later demand, verified (`file:line`, query or run), new/corrective after `kb search`/`kb show`, and concise. Record system facts as facts, not recommendations; team rules belong in `shared/` or `policies/`. Never record secrets, connection strings, PINs, personal/customer data, including from the card.

| Fact | Destination |
|---|---|
| Repository, stack, build, test, dependency | `context.toml`, `[systems.<key>]` (`repos`, `stack`, `build`, `test`, `depends_on`) |
| Environment blocker/unblocker | system `notes`, dated `(checked YYYY-MM-DD)` |
| Relative neighboring repository | `worktree_link` |
| System behavior, location or trap | system/component note |
| Cross-system contract | `integracoes/`, linked to both systems |
| Rule/term; environment operation; durable user/PO/TL decision | `conceitos/`; `ambiente/`; `decisoes/` (author/date) |
| Demand itself | `demandas/<id>.md` |
| Review checklist candidate | context reviewer checklist, only with user approval |
| Repeatable procedure | propose a context skill; ask before creating |
| AiDW improvement | report as a suggestion; do not edit it |

Without a knowledge base, put note rows in system `notes` or topic `reference/`.

### Demand note and links

For every closed demand except `ask-*`, `kb-review-*`, `ref-*` and `exp-*`, write/update `demandas/<id>.md` in the base README format, normally ≤20 lines: ask, result/files, decisions, learned facts linked to their notes, and PR. For PR review, include the PR, durable findings and approval state; survey: estimate/open doubts; `inv-*`: symptom and proven/unproven cause; `card-*`: created item/source. Those four excluded kinds put facts directly in their rightful notes (a knowledge review only needs a clean `kb check`).

- High confidence only: facts need evidence; *Not confirmed* never enters the base.
- Link, do not copy: one note owns each fact; other notes use `[[links]]`. Touched notes get `fontes:` demand id and current `atualizado:` date.
- A new note needs the right folder/type, unique name, `resumo`, `fontes`, `palavras-chave` when technical, and a link to/from another note. Add searchable identifiers to its keywords.

### Survey calibration and review escapes

If collect includes *Effort (calibration of the survey)*, update—not duplicate—one row in the estimation rubric's *Calibration* table (skip if no rubric): survey estimate, planning points if supplied, collect's real days/hours/rounds, post-PR result, and one-line explanation. Never ask the user for hours. Report recurring drift as a proposed rubric adjustment; do not change ranges.

For a collect *Checklist candidate*, use `agents/reviewer.md` only when present. Propose only candidates visible in the original diff, non-duplicate and general. Ask the user once for all candidates, each as `ID`, trigger, check, origin and add/discard (or the sharper existing item). Write only approved items, in context language and after their group's last number. Runtime/data/environment-only candidates are reported, not added.

## 2. Record, validate, install

1. Edit context files, preserving neighboring comments/style. If nothing changed, say so; skip validation and commit/push, but still close the demand.
2. With a base, run `python "{{root}}/aidw.py" kb index`, then `python "{{root}}/aidw.py" kb check`; fix broken links, repeated names, frontmatter and secrets. Link any orphan you created. Split a touched note over 150 lines; if this demand rechecked a note older than six months, update `atualizado:`. Report other warnings.
3. Run `python "{{root}}/aidw.py" context check <name>` and fix errors. Never commit a broken context. It must contain no code: a `.git`, nested repo/gitlink or junction/symlink in its demand folder is an error; remove only that link or move code out as the error directs, never through the link.
4. Run `python "{{root}}/aidw.py" apply`, then `python "{{root}}/aidw.py" status --json`; run `python "{{root}}/aidw.py" install` when `claude.installed`, and `python "{{root}}/aidw.py" install --provider codex` when `codex.installed`.

## 3. Commit and close

- Run `git -C "<context folder>" status --short`; stage **only files changed here**, never the context `state_dir` (for example `<context>/demandas/`) or anyone else's file. Base notes, including its `demandas/<id>.md`, are staged.
- Commit a short “what was learned / demand” message ending with the session co-author line, then `git -C "<context folder>" push` on the current branch. On no remote/permission/protected-branch/behind failure, show it and stop: never force, rebase or create another branch.
- With a demand, run `python "{{root}}/aidw.py" demand set <id> --status done --note "<one-line delivery>"`; show `python "{{root}}/aidw.py" worktree inspect <id>`. If clean/published, suggest `python "{{root}}/aidw.py" worktree remove <id>` but never remove it unless asked.
- Last, run `python "{{root}}/aidw.py" session unbind` to end orchestrator mode (the terminal hook does not receive `/aidw:done`).

## 4. Report

Report each changed context file and fact; what was excluded (unverified, delivery-only or sensitive); commit hash/push result; AiDW suggestions; whether installation ran; and that new rules apply in a new chat.
