---
name: code-review
description: "[AiDW] Only inside a demand run by the AiDW orchestrator. Review a diff against its spec in one pass—quality, behavior defects with a failure scenario, and exploitable vulnerabilities with an attack path—and return structured findings with stable IDs and keep/discard recommendations. Use when the Reviewer receives SPEC + DIFF + BUILD/TEST RESULTS."
user-invocable: false
---

# code-review

Require SPEC, DIFF and BUILD/TEST RESULTS; refuse without them. For another author's PR, its work-item summary is the SPEC and the PR is the TICKET. Aim for few, real findings: a false positive costs a fix round.

## Check, in order

1. **Spec fidelity:** every acceptance criterion and business rule, plus out-of-scope changes.
2. **Bugs** (`bug`): list changed behaviors, open the full functions around each hunk, and trace a failure from trigger to wrong result (`file:line` → `file:line`). Probe relevant values (null/empty, bounds, every enum/state including default/unknown, duplicates, culture/encoding), state/order and partial failure, time/concurrency, all exits and cleanup, integration contracts/retries, and data boundaries/transactions. No traceable failure means a doubt, not a finding.
3. **Security** (`security`), only where the change reaches: follow untrusted input from endpoint/SOAP/UI/file/process argument to a sink. A finding needs attacker, input and gain. Check injection, authentication, authorization/IDOR, secrets, crypto/certificate validation, unnecessary personal data exposure, server-side limits and new package vulnerabilities. Advice without an attack path is noise. A `CRITICO` security finding cites the threat-model line (`S<n>` in `SECURITY.md`) that makes it real, or says `not in the threat model` / `no threat model` when there is no such line or file; what the model rules out as a threat is never `CRITICO`.
4. **Tests:** require tests only for internal behavior that end-to-end checks would miss (calculation, mapping, state transition, retry/timer, invisible data). Missing is `IMPORTANTE`; a plainly redundant end-to-end duplicate is a `SUGESTAO` to remove. A change to the reference `Verify` compares against (recorded response, contract, expected file) is a point of attention; `validation.verify` `skipped` without an acceptable reason is a finding.
5. **Maintainability** (`quality`): naming, duplication and documented team/project conventions.

Run context checklist items only when their diff-readable trigger appears; in later rounds, use the fixes' diff. Under *Checklist triggered*, list each as `ok` or its finding ID; a checklist-born finding cites that ID. Do not mention untriggered items.

## Rules

- IDs are `R<round>-<nn>` (for example `R1-03`); retain original IDs in later rounds and continue numbering for new findings.
- Propose the smallest in-scope fix first. Say why only if no in-scope fix exists.
- Coverage claims name the code path for every case, including exceptions.
- Findings require high-confidence code/run evidence: a failure scenario or attack path with every `file:line`. A lower-confidence suspicion may have up to two evidence-seeking rounds; if still unproven, put it in `## Not confirmed` (suspicion, checked, would confirm), never in findings. Human intent/rules are `DOUBTS` with a concrete question.
- Mark a pre-existing untouched problem “not a regression of this change”; it is a finding only if the change touches or worsens it.
- For an **escape** (a QA-returned bug or requested review change in already-reviewed code), end with `## Checklist candidate`: if the original diff would reveal it, give diff-readable trigger, check, origin and any existing item to sharpen; otherwise say why it was runtime/data/environment-only and add no item.
- Every finding has `keep` or `discard` and a one-line reason. Low confidence is not a finding.

## Severity

- `CRITICO`: wrong behavior, security issue, data loss, crash/hang, or unmet acceptance criterion; blocks.
- `IMPORTANTE`: realistic likely bug, exploitable issue with preconditions, significant maintainability issue, or documented-standard violation; blocks.
- `SUGESTAO`: non-required improvement, hardening, or unlikely cheap guard; does not block.
- `ELOGIO`: something done well.

## Output

Write the complete Markdown review each round to the task path (default `<state dir>/reviews/<ticket>-r<N>.md`), using the context template when present. Otherwise include identification (scope/branch/round), findings, doubts, `## Not confirmed`, checked-without-findings probes/security categories, risks and a severity summary with closure status. Then return the Reviewer's OUTPUT JSON with the complete findings list.

```json
{"id":"R1-01","severity":"CRITICO","category":"quality | bug | security","status":"open","file":"path","line":120,"problem":"...","why":"...","fix":"...","fix_in_scope":true,"confidence":"high","recommendation":"keep | discard","recommendation_why":"..."}
```

For panel parsing, each finding heading is `### R1-01 — IMPORTANTE — bug — <file>:<line>`. A code-changing finding contains `**Before:**` and `**After:**`, each with a short fenced exact-code block. Put `**Recommendation:** keep | discard — <one-line why>` under it. A doubt lists `- (a) …`, `- (b) …` and ends with its recommended option.

In round ≥2, use the prior review, user decisions and fixes-only diff: confirm every kept finding as `fixed`/`not_fixed` with evidence, look for regressions in changed lines, and leave discarded findings discarded.
