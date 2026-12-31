---
when: write or change plan-<id>.md (step PLAN)
---

# The plan

A coder who never saw this chat must be able to work from it, and the user must be able to approve it in a few minutes.
Write only what changes a decision; leave local details to whoever codes.

```markdown
# <Title>

## Objective
## Current behavior
<what the code does today, with `file:line`>
## Desired behavior
<end with what works today and will stop working, or "nothing">
## Acceptance criteria
- CA1: <the card's text>
## Business rules
- RN1: <the card's text, or a rule the change must keep>
## Decisions
<choice, why, and who decided>
## Deliveries
### E1 — <system>: <what it delivers>
- Covers: CA1, RN1 · Depends on: — · Worktree: <path>
- Files: `path/File.cs:42` — <what changes>
- Risk: none | contract, migration, sql_write, concurrency, auth
- Example at the limit: <input → expected result>
- Tests: <what to prove, or "none" and why>
## Out of scope
## Risks
## Open questions
```

- One delivery is one coherent change that can be checked alone. Prefer few.
- In a file over about 500 lines, `Files` gives the lines of every place to change and of the code it depends on
  (`path/File.cs:1052-1080`). The coder and the reviewer start there instead of reading the file.
- Say what happens with empty, unknown and repeated values, errors and timeouts, wherever the change touches them.
- An unconfirmed premise that changes what a user can do is an open question, not a risk.
