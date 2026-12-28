# Panels and strip

What the strip above the prompt and the AiDW panels show, where each piece of data comes from, and what the agents
write for it (the `aidw-mods` mod, Claude Code only). The mods in general are in [mods.md](mods.md).

The strip works in every context. The panels and the strip buttons disappear in a context that turns them off
(`[mods] panel = false` in `context.toml`); inside them, each tab appears only when the file it reads exists.

## Principles

- **Simple and in the Claude app's style:** no frames except the provider cards; type size and space set the hierarchy, a hairline separates rows.
  Claude's orange only marks what is happening now or waits for you. Only the labels have a background.
- **Nothing opens by itself:** panels open by the strip button or the command. No toasts or notifications of their own.
- **Made for the desktop app.** The terminal gets the same information in a simpler drawing (▰▱ bars, keys).
- **The demand panels only inform:** every decision (keep or discard a finding, a manual step's result, what to
  publish, approving a PR, answering a question, commenting on a card) is made in the chat, with the orchestrator and
  the agent of the step. No demand panel has a decision button or an answer field. The Providers panel
  ([Providers](#providers)) is the exception: it has the on/off switch of the machine's CLI providers.
- **No token budget or round limit** on any screen: a demand iterates until it is done.
- **Colors** come from the Claude theme, so they follow light and dark mode: orange = now or waiting for you; blue =
  with the team, QA or UX (in the strip, orange is the demand's context and blue is what waits for you); yellow = attention (bars from 75%, returned from the team or QA, implemented without a test);
  red = from 90%, failed; green = covered, fixed, passed, done; purple = a question.

## Strip

```text
US 1234  Review  Acme  Waits for you              Context ▰▰▱▱▱ 41%, 82k   7d 58%   5h ▰▰▰▰▰ 91%, renews 16:40
──────────────────────────────────────────────────────────────────────────────────────────────────────────────
● Coder   Sonnet medium              fix r1                                                    184k, 2m10s
● Search  DeepSeek v4.1 Flash high   E2   edited calc.py                                         42k, 1m12s
                                                              Diff  General  Metrics  Tests and Review 4
```

1. **Demand and usage:** AiDW, the id, the current step (with the use in front when it is not development: "PR review ·
   Final review"), the **demand's context** (orange; gray **No context** with `-NC`) and, in blue, **Waits for you** when the step is yours (`HUMAN_APPROVAL`, plan approval, triage, your code
   review, manual test, PR, final review); on the other side, the context as a % of the window Claude compacts the conversation at (the same figure as the app's meter) with the
   tokens, and the 7d and 5h windows.
2. **Running agents**, one line each (name, model and effort, task label, tokens of the latest response, time), with
   the orange dot. When they do not fit in the height, the last line sums up the rest. With no agent, nothing is shown.
   With OpenCode on, each CLI run is a line too: the tokens are the total so far and the line also shows the last
   finished action ("edited calc.py"). It refreshes every 5 s.
3. **The buttons**, on one line to the right: **Diff** (when the demand has a repository: runs `/aidw diff`, the
   app's diff goes to the demand's next repository); **General**; **Metrics** (when a delegation or orchestrator turn is
   recorded); **Providers** (the CLI providers of the machine, in every demand); **Tests and Review** (when the demand
   has a review, a script or PR comments; **Questions** in a survey), with the number still waiting for a decision.

- Usage: grey up to 74% (only the context has a bar), yellow 75–89%, red from 90%. From 75% the 7d and 5h show the local time the window renews
  ("91%, renews 16:40"); at 100%, "limit, back 16:40". Besides Claude, an active CLI provider only appears on the strip when
  its worst quota window reaches 75% ("Codex 5h 82%"), in the level's color.
- **Providers on hover:** with any CLI provider on, the pointer over the usage shows one block per active provider, in the
  order OpenCode, Codex, Antigravity, with a hairline between them. OpenCode shows its Go plan quota (5h, 7d and month, as
  % used and when it renews, the "Renewal" header only on the first block) and the tokens of today and the last 7 days on
  this machine (`aidw.py providers --usage`, every 5 min). The others show the windows they have (5h, 7d, 30d); a provider
  without quota shows its name and a short reason. The OpenCode quota is asked from `opencode.ai` with the login saved in
  OpenCode (`opencode auth export`), which is never stored or shown. With an expired login, it leaves the card until
  OpenCode renews it on its next run. With no active provider there is no hover.
- Data: context and usage windows from the session (the windows only on a subscription); running agents from the mod; the
  OpenCode ones from the `worker-live-<pid>.json` that `delegate` keeps in the demand folder while it runs.
- Before a demand is chosen (`/aidw go` with a free request) the strip says "no demand yet"; it changes to the demand
  within 5 seconds of its creation.
- The strip disappears in `DONE`; **`/strip`** hides and shows it.

## Panels

| Panel | Button / command | Development | PR review | Survey |
|---|---|---|---|---|
| General | **General** · `/panel [tab]` | map, criteria and rules | map | map, card × code, estimate |
| Metrics | **Metrics** · `/metrics` | usage | usage | usage |
| Providers | **Providers** · `/providers` | the machine's CLI providers and quotas | same | same |
| Tests and Review | **Tests and Review** · `/review-tests` | tabs Review · Tests | Comments | becomes **Questions** |

The use (development, PR review, survey) comes from the demand's files; the lean modes (question, investigation, new
card, knowledge review), from the demand id's prefix (`ask-`, `inv-`, `card-`, `kb-review-`, `ref-`, `exp-`). A demand that finished
its survey and moved on already shows as development, even before the plan is written. The Providers panel needs no
demand and also opens outside orchestrator mode.

- **Each panel is its own pane** ("AiDW · General", "AiDW · Metrics", "AiDW · Providers", "AiDW · Tests and Review" or
  "AiDW · Questions");
  with two or more open, the app shows tabs between them. Leaving orchestrator mode closes the demand panels. In a window too
  narrow, the panel does not open and the command says why.
- **`/panel <tab>`** opens the panel that has the tab: `review`, `tests`, `comments`, `questions` open Tests and
  Review; `metrics` opens Metrics; anything else opens General. The old Portuguese tab names still work.
- **Single header:** type and number, the situation (`waits for you`, `Code review · with the team` in blue,
  `Paused`, `Done` in green) and the card title.
- **Tabs** (only in Tests and Review, only with two or more): next to the name, in orange, what still waits for a
  decision. A tab without data is hidden. The panel opens on the first tab with something pending. In the terminal,
  keys `1`, `2`… and `r` (refresh) work; in the app, tabs are click only.

### Steps

The progress has two groups: **AiDW** and **Team and QA**.

| Use | AiDW | Team and QA |
|---|---|---|
| Development | Understanding · Plan · Your approval · Implementation · Review · Your review · Tests · PR | the context's (e.g. UX validation) · Code review · QA tests · Done |
| PR review | Understanding · Preparation · Review · Final review · Done | — |
| Survey | Understanding · Exploration · Estimate · Final review · Done | — |
| Question, Investigation, New card, Knowledge review | Understanding · Exploration · Answer · Done | — |

Outside steps the context adds (`[[workflows.external_steps]]`) appear only in a demand that goes through them
(`demand set --extra-step`). Steps of the old flow fall into the equivalent phase.

## Providers

The CLI providers of this machine; it needs no demand and opens outside orchestrator mode too, unless the context sets
`[mods] panel = false`.

- **Cards:** one rounded card per provider, in a two-column grid that wraps to one column in a narrow panel. **Claude**
  has the orange border and no button. A provider that is on has the line border, its name, the **Turn off** button, the
  functions it currently does in small dim text (Claude starts with "orchestrate, plan and review" and adds its own;
  "no function" when it has none) and its quotas. A provider that is off is dimmed, keeps its version line, and shows
  only its name and **Turn on**; blocked or not installed shows the reason instead of the button.
- **Version and updates:** a small dim line per card shows the installed version. `available` shows
  `0.179.0 → 0.180.0` with **Update**; `waiting` says "updates when not in use"; `major` warns with no button; `error`
  shows the short reason in dim text with **Update**; `unknown` (Antigravity) shows the version and **Update**;
  `self`, `current` and `updated` show only the version; no version shows nothing. Models that appeared since the last
  check appear as `new: gpt-6.2-terra` (up to two, then `+N`) in a discreet highlight color.
- **Update** runs `aidw.py updates run --provider <name> --json` (10-minute limit, the host maximum), shows `updating…` in the card,
  does not block the other panel actions, and re-reads the list when it ends; one update per provider at a time. The
  footer shows the latest check time (**Last check: 22:40**) and **Check now** runs `aidw.py updates check --json`.
- **Who does what:** below the cards, the fixed line **Orchestrate, plan and review** with Claude, then one line per
  function — Explore the code, Write the code, Document, Test data and automated tests, Search the web, Second opinion in
  review — with its name on the left and a selector on the right. `Nobody` is an option; a provider that is off is marked
  ` (turn on)` and choosing it turns it on. Choosing another provider runs `aidw.py providers assign <function>
  <provider>`; only one provider action runs at a time (the selector shows `…` while it runs, and other clicks are
  ignored), a failure leaves the reason in red on the function line and the selector on the real value, and choosing the
  current value calls nothing. Without `functions` in the answer (an older AiDW) the section does not appear.
- **Model per function:** each function line has a second selector, to the right of the provider, with `Automatic`
  and the families of the effective provider in the order received; the value is `functions[].model`. A chosen family
  shows its name, and the `model_id` in use appears below the row in small dim text. A chosen family missing from the
  list appears with ` (unavailable)`. Without families only `Automatic` is shown; `Nobody` has no model selector.
  Choosing runs `aidw.py providers model <function> <family|auto> --provider <effective> --json` with the same lock and
  error rules as the provider selector; choosing the current value calls nothing. In a narrow panel both selectors move
  to the line below the name.
- **On/off button** for each provider except Claude: runs `aidw.py providers on|off <name>`; while it runs the button
  shows `…`, and an error stays in red under the provider. The change applies to every Claude Code chat on the machine
  at the next delegation; what is running finishes normally.
- **Quotas** of each active provider: Claude from the session (5h and 7d); OpenCode, Codex and Antigravity from
  `aidw.py providers --usage --json`, the plan windows (`5h`, `7d`, `30d` as % used and when each one resets).
  OpenCode also shows its tokens today and in the last 7 days on this machine. Without measurement or data it says
  why ("quota unavailable · no data", "not installed", "not signed in", "timed out").
- Data: `aidw.py providers --json` every 5 s while the panel draws (providers, functions, families, versions and new
  models) and `providers --usage --json` every 5 min and on opening or toggling; the same answer feeds the strip's
  provider hover. Toggling, assigning, choosing a model or updating does not spend tokens.

## General

One page, no tabs:

1. **Demand map:** the summary (up to 4 lines) and the **progress** in both groups, with the current step's name. When
   the team or QA returns the demand, the outside step turns yellow with "↩ back from QA tests"; a counter keeps the
   returns per step.
2. **Numbers:** delegations, tokens and time of the agents; in a PR review, the PRs and the published comments; in a survey, the
   open questions.
3. **Next step:** the note of `demand.json` (`demand set --note`), when there is one.
4. **The use's block:** development → **Criteria and rules**; survey → **Card × code** and **Estimate**.

Data: the summary is `demand.json` → `summary`, written by the orchestrator when it understands the card; the outside
steps are written by the orchestrator **when you tell it** in the chat.

### Criteria and rules (development)

- Three sections, each with its coverage on the right ("2 of 5 covered, 3 not tested"): **Acceptance criteria** (`CA1…`), **Business rules** (`RN1…`) and
  **Scenarios** (`CN1…`), one line per item with the id, the text and the status.
- **Status by our code and our tests** (code review and QA do not count):
  - **Missing:** the demand has not passed implementation, or the item is in no delivery of the plan;
  - **Not tested** (yellow): past implementation and the item is in a delivery (`Covers:` in the plan);
  - **Covered** (green): a script step that proves the item (its `Criterion` column) has ✅.
- Data: the plan numbers the items with the card's text and says in each delivery what it covers (`Covers: CA1, RN2`);
  the qa script says in each step the criterion it proves. Without a plan, the criteria come from the card summary, all
  "Missing".

### Card × code and Estimate (survey)

- **Card × code:** what the card asks; the points validated in the code, each with its situation (must change, is the
  pain, no change, nothing to reuse), "today in the code" and "for the demand"; and **Where the change touches**.
- **Estimate:** the numbers (story points as the card is, split story points, dev and QA days, complexity, confidence),
  effort per block as min–max bars, the recommended split into items, and **Risks**. Commenting on the card is asked in
  the chat.
- Data: `survey-<id>.md` in the fixed format of the reference *survey*.

## Metrics

- **Summary:** delegations, review rounds, agent and orchestrator tokens ("not recorded" without
  `orchestrator-metrics.md`), time agents worked and the delegations' cost when `metrics.md` has it.
- **DeepSeek failures** (only when there was one): by agent and delivery, how many in a row, how far it is from moving
  from High to Max, and the last error, from `worker-runs.jsonl`.
- **By agent:** token bars; the orchestrator is one more line, in orange, with its turns.
- **Orchestrator:** cache read, cache written, output, its share of the demand's total and one line per session and
  model, from `orchestrator-metrics.md`. The cost is the API-price equivalent: a gauge of the weight on the plan limit,
  not the bill.
- **Orchestrator by step:** the *By step* section of `orchestrator-metrics.md`, most expensive step first.
- **Tokens per day** (with two days or more) and **by model and effort**.
- **Call results and rework:** labels with counts and the returns.

## Tests and Review (Questions in a survey)

Read-only: the review findings, the manual test and the PR comments; in a survey, the questions. The number on the
strip button adds up what still waits for you in each tab: findings with no decision that the next round did not
report as fixed or closed, and the test steps (automatic and manual) not passed yet (no `Result` or `❌`), only
during the test steps (`TEST`, `TEST_ADJUST`, `MANUAL_TEST`): before them nothing runs, after them the test is closed.

### Review (development)

- **Round** buttons per kind: Plan r1, Code r1, Code r2… Opens on the round with a finding to decide; otherwise the last
  code round.
- **Situation** tabs: With you (to decide) · Kept · Discarded · All.
- **Filters** by severity, category (quality, bug, security) and status.
- **Each finding**, separated by a hairline: severity, ID, `file:line` and situation; what was pointed out; the code **before and
  after** when the finding proposes a change; **AiDW's recommendation**; for questions, the finding's own options; and,
  once decided, the decision recorded in the triage.
- Data: findings in `review-*-rN.md` (category in the title, `Before:` and `After:`, `**Recommendation:**`); the
  decision from `triage-*-rN.md`, which the orchestrator writes from what you said in the chat.

### Tests (development)

- Progress at the top (passed, failed, remaining), active steps only.
- A highlighted **Next** block with the current step: section, what to do and the expected result. The result and evidence go in the
  chat, with the orchestrator, which marks the script.
- The list by the script's sections, with the evidence of each step done; the setup is collapsed; removed steps hidden.

### Comments (PR review)

- **The triage comments** (`C1`, `C2`…; reference *pr-triage*): each one joins the findings that say the same thing,
  grouped **by PR**. Filters: To decide · Published · All.
- **Each comment:** severity, id, `file:line`, situation, title, the **text that goes to the PR** and the
  recommendation. Published and rejected ones are collapsed.
- What to publish, the text adjustments and whether AiDW approves each PR (manual, the default; yes; no) are decided in
  the chat, in the final review.

### Questions (survey)

- The open ones by topic, each with who it is for, what it changes in the estimate and why it matters; answered ones,
  one line each. The answer goes in the chat; the orchestrator updates the survey.

## What feeds the panel

| Who | Writes |
|---|---|
| `aidw.py demand set` | `--summary`, `--note`, `--pr <repo>=<n>`, `--extra-step` and the steps `CODE_REVIEW` and `QA_TEST` |
| Orchestrator | the summary when it understands the card; the outside steps when you tell it; your finding decisions in `triage-*-rN.md` |
| Planner | the card's criteria and rules numbered `CA1`, `RN1`, and each delivery's `Covers:` |
| Reviewer | the category in the title, `Before:` and `After:` and the `Recommendation:` of each finding |
| qa | the `Criterion` and `How` columns and each step's `Result` in the script |
| Explorer (survey) | the survey format |
| `aidw.py providers` | `.aidw/providers-claude.json` (active CLI providers); quotas are asked from the CLIs when drawn |
