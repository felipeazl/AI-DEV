---
title: AiDW fix (short path)
summary: Fix after delivery on a demand that has code (short path): a bug the QA returned, the PR's comments or an adjustment.
args: <demand> <what>
base: go
---

**Fix (short path):** this call is a fix after delivery, on a demand that already exists — a bug the QA team returned,
a change the team's code review asked for on the PR, or a small adjustment the user asks. Read the reference
*short-path* now, before anything else, and follow it: no new plan and no new Task. The request is `<demand> <what>`:
`bug <n>` (or a Bug card link), `pr` (the comments on the demand's open PR) or the adjustment's text; when the demand
is missing, it is the folder's or this session's. This replaces the resume of step 3: start the short path from the
demand's current state (its worktree, branch and PR). A demand that does not exist, or never had code (no worktree, no
branch): it is not a fix — say so and suggest `/aidw go <id>`.
