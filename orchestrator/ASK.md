---
title: AiDW ask
summary: Answers a question, explains a flow or card, or finds the root cause of an error. Read-only.
args: <question, card, flow or error>
roles: explorer
---

Read-only: no worktree, no code, nothing written to an environment or a board. The demand is `ask-<slug>`, or
`inv-<slug>` for an error or a wrong record.

# STEPS

1. **`UNDERSTAND`** — say what would answer the request. Run `python "{{root}}/aidw.py" kb search <2–3 terms>`: a recent
   note with evidence may already answer it. Write `summary-<id>.md` with the question and the notes' paths. For an
   error, keep the evidence without secrets or personal data and record the environment; an unknown one is production.
2. **`ANSWER`** — look it up yourself when it takes a few reads. Send a wide search to the {{agent:explorer}} with
   numbered questions; several independent topics go in parallel. Write `answer-<id>.md` and give the user the short
   answer first, then the evidence (`file:line`, query or log) and what remains open. The demand stays here for
   follow-ups.

What a good answer has, by kind:
- **Question:** the answer in up to 5 lines, then each point with its evidence.
- **Explanation of a flow or card:** one sentence on what it is for; the flow in numbered steps with `file:line`; the
  business rules; the state of any existing work; the traps. One Mermaid diagram only when two or more systems talk.
- **Error:** whether the cause is proven, the evidence, who else is affected and since when, the options to fix it with
  their risk, and a workaround. Without proof, say so and give the next hypothesis; never present a guess as a cause.

If it turns into work, suggest `/aidw go` to fix it or `/aidw plan` to write the card.
