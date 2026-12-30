---
title: AiDW plan
summary: Prepares a demand without coding: checks the card against the code, raises the questions, estimates, or drafts a new card.
args: <card, cards, sprint or idea> [estimate]
roles: explorer
---

No code and no worktree. Nothing goes to the board without the user's OK of the exact text. The demand is the card's id
(`us-1234`), so `/aidw go` continues from the same folder, or `plan-<slug>` for several cards or a new idea.

# STEPS

1. **`UNDERSTAND`** — read each card with its comments and linked items; run `python "{{root}}/aidw.py" kb search <2–3
   terms>`. Write `summary-<id>.md`. Then check in the code what each card asks and assumes: one {{agent:explorer}} per
   card, in parallel, with numbered questions; look at a small card yourself.
2. **`ANSWER`** — write what the request needs, show it and stay here for follow-ups:
   - **Refinement** (the default): `refine-<card>.md` with what the card means in plain words, what the code says about
     each assumption, whether it is ready, and the open questions.
   - **Estimate** (asked for, or the word `estimate`): `survey-<id>.md`, as in the reference *survey*.
   - **New card** (an idea without a card): search the board for a similar one, then write `workitem-<id>.md` with
     title, problem, expected result and verifiable criteria. Create it only after the user approves the fields.

`## Open questions` uses the format of the reference *survey* in every file. A question is for a person who has not read the code: one
decision each, in business language, with options and your recommendation. Do not ask what the code already answers.
