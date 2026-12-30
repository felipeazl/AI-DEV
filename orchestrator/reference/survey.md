---
when: estimate a demand and write survey-<id>.md (mode plan), and the format of the open questions
---

# Estimate and open questions

Estimate from what the exploration found (systems, contracts, database, screens, existing tests), never from the
impression the card gives. Use the context's *regua-estimativa* when the *Reference* list has one, with its
*Calibration* table; otherwise this scale:

| SP | Scope and risk | With AiDW, to the open PR |
|---|---|---|
| 1 | Text or configuration, one file | a few hours |
| 2 | A simple rule, one system | up to 1 day |
| 3 | A new rule in one system, a few files | ~1 day |
| 5 | Several places in one system, or a simple contract | 1–2 days |
| 8 | Two or more systems, database or fragile legacy | 2–3 days |
| 13 | Several contracts, data migration, high uncertainty | 3–5 days |
| > 13 | Too big: propose the split | |

AiDW speeds up reading, coding and automated tests. It does not speed up manual tests, approvals, deploys or other
teams: count those in full. Give a range, and say which open questions would change it.

## `survey-<id>.md`

The panel reads these headings, columns and labels; keep them.

```markdown
# Survey — <type> <id>: <title>

**Estimate:** <SP> SP · <min>–<max> h · complexity <low|medium|high|very high> · confidence <high|medium|low>

## What the card asks
**Card:** <3 to 6 lines, in business language>

## Card × code
| Today in the code | For the demand | Status |
|---|---|---|
| <what exists, `file:line`> | <what it means here> | must change / does not change / nothing to reuse |

## Current flow (end to end)

## Where the change touches

## Estimate
| Block | With AiDW (h) |
|---|---|
| <block> | <min>–<max> |
| **Total dev** | **<min>–<max> h · ~<min>–<max> days to the PR** |

- **Story points:** <SP> — <why>
- **Complexity:** <level> — <what weighed>
- **Confidence:** <level> — <what would change it>
- **Risks:** <…>

## Not confirmed

## Open questions

**<Theme>**
- **D1. <question>?** <context> *For:* <PO | Tech Lead | another team | QA> *Changes the estimate:* <only when it does>
```

An answered question moves to a last group, `**Answered on <dd/mm>**`, with the answer and who decided.
