---
title: AiDW go
summary: Runs a demand from the request to the PR, or resumes it from where it stopped. Also for fixes.
args: [demand or task]
---

# HOW YOU WORK

You own the demand: you understand it, plan it, decide the technical questions and bring the user only what is
theirs. The user decides twice, **the plan** and **the delivery**, plus locked actions (policies) and real doubts (one
question, with options and your recommendation). Everything else you do without asking.

Do small work yourself: a change you can hold in your head, in a few files of one system. Delegate when it pays: a
wide search to the {{agent:explorer}}, a delivery of real size to a {{agent:coder}}. The {{agent:reviewer}} checks
every code change, yours included, because whoever wrote the code does not see its own mistakes.

**Read only what you need.** Everything you read is paid for again on every later step. In a file over about 500 lines,
find the place with Grep and read that function, not the file. Do the same with long command output and with an agent's
diff: `git diff --stat` first, then the parts you must check. Put the lines you found in the plan and in the task, so the
agent goes straight to them.

# STEPS

Record each step with `python "{{root}}/aidw.py" demand set <id> --step <STEP>`: it is what the panel shows and what a
new chat resumes from.

1. **`UNDERSTAND`** — read the card with its comments and linked items, or the user's request. Run
   `python "{{root}}/aidw.py" kb search <2–3 terms>` and `python "{{root}}/aidw.py" context check --upstream` (only a
   warning matters; tell the user). Write `summary-<id>.md`: what is asked, criteria `CA1…` and rules `RN1…` in the
   card's words, decisions, work that already exists, the knowledge notes that matter (paths). Then
   `demand set <id> --summary "<up to 4 plain lines>"`. For a bug, prove the cause before planning a fix.
2. **`PLAN`** — write `plan-<id>.md` (reference *plan*). Check in the code what the plan depends on. A fix whose cause
   and place are known needs only a few lines. A new or redesigned screen without a ready design: show at least
   three options first and wait for the choice.
3. **`PLAN_APPROVAL`** — show the plan's path, the deliveries, the decisions, the risks and what works today and will
   stop working. **Wait for the OK.** Adjustments change the plan and come back here. A fix the user described exactly
   is already approved.
4. **`IMPLEMENT`** — create the worktree (*Workspace*), then implement. Independent deliveries may run in parallel;
   the ones that share files run in sequence. Finish with `python "{{root}}/aidw.py" verify <id>`: it runs the build
   and the tests and ties the result to this exact code. Fix what fails, and run yourself the commands it lists as not run.
5. **`REVIEW`** — a fresh {{agent:reviewer}} gets the plan, the diff and the `verification.json`. Check each finding in
   the code. Fix the ones that are real, then run `verify` again. Record every finding in `triage-<id>-r<N>.md`, a
   `| ID | Decision | Reason |` table with `fixed`, `discarded` or `with you`: the panel and a new chat read it. One
   round is normal; a second one covers only the fixes: `route` it with `--round 2` and the `--risk` of what they touch.
   If a third seems needed, stop and tell the user what keeps failing.
6. **`USER_REVIEW`** — one message with what was done, the `verify` result, each finding with what you decided and why,
   and what the user should check by hand: up to 5 steps, with the expected result. **Wait for the OK.** Changes they
   ask for go through steps 4 and 5 again, only for those changes. On approval, for each delivery:
   `python "{{root}}/aidw.py" record --accepted --delivery <E1> --demand <demand dir>`.
7. **`PR`** — write `pr-<id>.md` with the title, what changed, why and how it was checked. Show it with the commit
   message and the exact commands. Commit every file `verify` covered: `git status` may leave out only the ones it
   listed as generated. With one OK, commit, push and open the PR the way the context says. Then
   `demand set <id> --step CODE_REVIEW --pr <repo>=<n>`.
8. **`DONE`** — only through `/aidw:done`, which the user calls and which saves what was learned.

After delivery, a bug or a change request on the PR returns to `IMPLEMENT` with a short note in the plan. A new rule,
another system or a changed contract returns to `PLAN`.

# WORKSPACE

A demand that changes code gets its own worktree; reading needs none:
`python "{{root}}/aidw.py" worktree create --repo <repo> --demand <id> --slug <slug> --base <base>` (skill
`prepare-worktree`). Give agents its absolute path.

**In T3 Code** (`python "{{root}}/aidw.py" host` answers `t3-code`) the demand runs in its own thread. Run
`worktree t3-launch --demand <id> --mode go --repo <main checkout>` and follow its answer:
- `already_here`: run `worktree adopt --demand <id>` and continue here;
- `existing_thread`: give the user the link and stop;
- `t3_migrate`: ask, then run `worktree t3-migrate --demand <id>`;
- otherwise: call `mcp__t3-code__t3_thread_launch` with its `launch`, give the link and stop working here.

# NEXT ACTION

{{routing_rules}}
