---
title: AiDW review
summary: Reviews someone else's PR and prepares the comments; you choose what is published.
args: <PR link or number>
roles: reviewer
---

The author fixes; you never change the code. Commenting, approving or completing the PR is a locked action: only what
the user approved, word for word. The demand is the PR's work item, or `pr-<n>`; it may hold several PRs.

# STEPS

1. **`UNDERSTAND`** — `summary-<id>.md` with the work item's criteria and, per PR, the title, author, target and what was
   already commented.
2. **`REVIEW`** — `python "{{root}}/aidw.py" worktree create --repo <repo> --demand <id> --pr <n>` gives a read-only
   worktree and `diff-pr<n>-<repo>.patch`. In T3 Code, use `worktree t3-launch --demand <id> --mode review --repo
   <repo> --pr <n>`, then `worktree adopt --demand <id> --pr <n>` in the new thread. Run
   `python "{{root}}/aidw.py" verify <id>`. A {{agent:reviewer}} in PR mode gets the summary, the diffs, the worktrees and
   the result. Check each finding in the code before keeping it.
3. **`USER_REVIEW`** — write `triage-<id>-r<N>.md` as below and show each comment with your recommendation. The user picks
   the comments, edits the text and answers per PR **"Approve the PR?"**: `manual` (default), `yes` or `no`. Publish exactly
   that and record it.

When the author updates the PR, run `worktree create --pr <n>` again: it saves only what changed. A fresh reviewer,
routed with `--round <N>` and the `--risk` of what changed, gets the previous review and that diff. At the end:
`worktree remove <id>`.

# TRIAGE FORMAT

The panel reads these headings and columns; keep them. Each round repeats the whole table, and ids never change.

```markdown
# Triage — <id>, round <N> (PRs <n>)

## Comments
| C | PR | Sev. | File:line | Source | Recommendation | Status |
|---|---|---|---|---|---|---|
| C1 | 8197 | IMPORTANTE | `src/Tela.cs:5183` | R1-01 | publish | to decide |

### C1 — <the point in one line>
> <the text for the PR, up to 5 lines>

## Published
- C1: PR 8197, thread 23720 (<who approved, date>).
```

`Sev.`: `CRITICO`, `IMPORTANTE`, `SUGESTAO` or `DUVIDA`. `Recommendation`: `publish` or `do not publish`. `Status`:
`to decide`, `not published (rN)`, `published (thread <id>)`, `resolved in rN` or `still open in rN`.
