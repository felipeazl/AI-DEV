---
name: to-spec
description: "[AiDW] Only inside a demand run by the AiDW orchestrator. Turn a request into a persistent, self-contained SDD specification that is the source of truth for the task and the coder's delivery. Use at the start of a feature, bugfix or refactor, and to adjust an existing plan."
user-invocable: false
---

# to-spec

1. Restate the request in one sentence. Check the work-item state, child tasks, linked PRs, attachments, branches, comments and linked items; their decisions override the description. If work exists, distinguish continuation, fix or redo.
2. Start with `exploration-*.md` in the demand folder. Read code only to verify a premise or close a small gap; for a large unknown area, request focused exploration instead of sweeping. *Systems* already gives repositories, stacks and commands.
3. Inspect every consumed dependency (API, library, shared model): contract, enums, events and error responses. Describe current behavior from code, not assumptions.
4. Write the spec to `<state dir>/specs/<slug>.md`, or the location defined by the context (such as `plan-<id>.md`). Stop only for a real doubt or more than one valid path; give options and a recommendation. Otherwise it is ready for approval.

## Checks required in every spec

- Every handled enum/state value, including `0`, default and unknown, has explicit behavior.
- Loops, polling, retries and timers define bounds, cancellation, late responses and cleanup on normal, cancel and exception exits.
- The UI thread is not blocked; state how a synchronous API is isolated.
- Each external call defines timeout, error-status and empty-response behavior.
- Each exclusion is justified, and every acceptance criterion is QA-verifiable.
- An unconfirmed premise (a limit, a configuration value, data, another system's rule) that can change what a user or a consumer can do is an open question, never only a line in *Risks*: say what happens if the real value is lower and if it is higher (or absent) than assumed, who can confirm it, and your recommendation.
- *Desired behavior* lists what is accepted or works today and stops being so. A new limit or block is compared with the one already enforced (server, configuration), not only with the card's number.

## Template

```markdown
# <Title> — v<N>

(from v2 on: what changed since the previous version)

## Decisions made
| # | Topic | Decision | Who / when |

## Premises verified
| Premise (card) | What the code/card showed (`file:line`) | Status ✅/⚠️ |

## Objective

## Current behavior

## Desired behavior
(end with: what works today and will stop working, or none)

## Acceptance criteria
- CA1: <the card's text>
- CA2 (plan): <added by a decision or by the code, and why>

## Business rules
- RN1: <the card's text, or a rule the change must keep or introduce, with its source>

## Dependencies inspected

## Checklists
(enum/state values · limits · UI thread · errors)

## Deliveries
### E1 — <system>: <what it delivers, plain words>
- Covers: CA1, RN2 · Depends on: — · Worktree: <path> · Build: `<ready command>`
- Complexity: files=<N>, systems=<N>, signals=[none | contract, migration, sql_write, concurrency, performance, auth, legacy_no_tests]
- Files: `path/File.cs:42` — <what changes>; `path/Other.cs` (new) — <what it holds>
- Inputs/outputs: <inputs consumed → outputs produced>
- Constraints/precedence: <limits and which rule wins when rules conflict>
- Boundary example: <edge input → expected result>
- Write scope: <allowed paths and excluded paths or behaviors>
- Test command: `<exact command>` → <expected observable result>
- Tests: <only internal steps an end-to-end test would not show> | none
- Docs: <README/ARCHITECTURE/API doc made stale> | none

## Out of scope (and why)

## Branch and PR (base, target; dependency on unmerged work)

## Risks

## Open questions (only if any; includes every unconfirmed premise that changes behavior)
```

## Deliveries

- Each delivery covers at least one `CA` and names affected `RN`; it is one cohesive, executable technical change, normally one system/repository. Split only independent parts or required predecessors—never by file, method, criterion, test or documentation. In a wide delivery (many files), *Files* groups the ones that can change without the others and names what they share: the orchestrator decides from it whether one coder or several do it.
- A coder with no conversation must have `file:line`, the requested change, criteria, worktree, and ready build/test command. Order by dependency; deliveries touching the same files are sequential. For an inapplicable field, write `n/a: <reason>`. Missing decisions are open questions.
- State objective complexity only: `files=<N>`, `systems=<N>`, and applicable signals: `contract`, `migration`, `sql_write`, `concurrency`, `performance`, `auth`, `legacy_no_tests`, or `none`. `aidw.py route` computes the level; do not guess one.

Finish with:

```json
{"state": "plan_ready | plan_has_open_questions", "spec": "<path>", "deliveries": ["E1"], "open_questions": []}
```
