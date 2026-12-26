---
name: verify-premise
description: "[AiDW] Only inside a demand run by the AiDW orchestrator. Verify a decision-making claim with first-hand evidence before accepting it. Use before triaging, planning or reporting claims such as \"it can't be fixed here\", \"this covers every case\", \"it's the convention\", \"that value never happens\", or \"the other system already does X\"."
user-invocable: false
---

# verify-premise

Use this whenever an unverified claim affects a decision. A premise is not evidence.

1. State it as a testable sentence: `Status is never 0 when this runs`, not “the flow is safe”.
2. Seek the cheapest evidence that could refute it:
   - **Code path:** follow every relevant branch, exception and early return at `file:line`; “every case” needs a path per case.
   - **Convention:** count repository usages and cite 2–3; one occurrence is not a convention.
   - **Data:** use only a read-only validator `SELECT` in DEV/QA (`COUNT`/distribution). Test data may not represent production.
   - **Contract:** inspect the other system's code or documentation named in *Systems*, never just the caller's assumption.
   - **Business intent:** inspect the work item, its comments and linked items.
3. Give one verdict: `confirmed` (evidence), `refuted` (evidence and what is true instead), or `not verifiable here` (what would prove it and who can). Only `confirmed` supports a decision; the last becomes a user doubt.
4. Record `premise · evidence (file:line/query/count) · verdict` where the decision lives (for example *Premises verified*, triage, or review finding).

Typical triggers: putting a finding out of scope, lowering `CRITICO`/`IMPORTANTE`, accepting “not a regression”, or planning against another system's value, state or behavior.
