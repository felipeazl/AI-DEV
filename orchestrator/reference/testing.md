---
when: the test step (TEST, TEST_ADJUST, MANUAL_TEST) and the check that the test adjustments are gone before the commit
---

# Testing — adjustments, manual steps and the check before the commit

- **Approvals first:** the script's *Approvals* go to the user in one batch while the code is being written (block by
  block, as the active context says); the qa task lists what was approved, so the run never stops halfway.
- **Adjustments** (`TEST_ADJUST`): temporary code changes only for testing (bypass, flag, mock, DEV/QA pointing),
  requested by the qa. A coder (the exception for small changes) with `task-coder-test-adjust-<n>.md` (the
  adjustments, the patch `test-env-<id>.patch`), then a fresh qa that continues from the last report. They exist
  only while testing: revert them when a test step ends (`git -C <wt> apply -R <patch>`), re-apply to test again
  (`git -C <wt> apply <patch>`; if it no longer applies, `TEST_ADJUST` again). Review and commit never see them.
- **Manual test** (`MANUAL_TEST`): the manual steps of `test-script-<id>.md`, with the user. Re-apply the
  adjustments they need and start their servers as background tasks of this session. Show **one step at a time**,
  verbatim: what to do, the expected result, the evidence to send. Compare the evidence with the expected result,
  record ✅/❌ and a one-line description in the step's `Result` (never a secret or personal data), show the next
  step. On a ❌, record it and go on with the steps that do not depend on it. At the end, revert the adjustments and
  stop the servers; all ✅ → `PR`; any ❌ → `CODER_FIX` with the failing steps and their evidence.
- **The browser is the qa's, never this chat's:** do not drive a browser here (no navigate, click, screenshot or page
  script) — every screenshot and page text stays in this context and is re-read on every action. A step the qa left
  `manual` only because no browser connected (`browser_unavailable`), once the user connects it (signs in, enables the
  extension), goes back to a fresh qa that continues from the last report with only those steps; the user keeps only
  what needs a person (desktop/WPF, hardware, a visual judgment) and sends the evidence here.
- **Before the commit**, prove the adjustments are gone: `git -C <wt> grep -n -I -F --untracked AIDW-TEST` prints
  nothing and `git -C <wt> diff <base> --stat` matches the last reviewed patch. The guard hook also refuses a
  `git commit` in a demand worktree that still has `AIDW-TEST`.

## T3 QA routing

On T3 the current chat defines criteria, script, expected results and coverage; guides the user through manual steps one at a time; the user operates the interface and sends evidence, and the chat records it in the script and validates every result. The routed QA agent gathers authorized test data and executes automated backend or web checks, returning evidence for the chat to validate. Mixed flows combine both. Use `route --role qa --qa-task plan|manual|data|automated` (default `plan`): plan and manual are inline, data and automated are delegated when capabilities allow. Existing approval and environment rules still apply. Evidence is recorded in the script; the chat does not publish it to external systems such as Gedar. The browser restriction above also applies to T3 manual QA.

After `TEST_ADJUST` on T3, resume from the recorded script and evidence: route only remaining automated work as `automated`, and continue manual steps in the current chat. Do not repeat passed steps without a reason. If the script has only manual steps, proceed directly to `MANUAL_TEST`; no automated QA delegation is required. Restore temporary adjustments as described above.
