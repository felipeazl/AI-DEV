# Guide

[Português](pt-BR/guide.md)

## The flow

| Step | What happens | Who |
|---|---|---|
| `UNDERSTAND` | Reads the card and the knowledge base; writes the summary | chat |
| `PLAN` | Checks the code and writes the plan, with small deliveries | chat |
| `PLAN_APPROVAL` | You approve or adjust the plan | **you** |
| `IMPLEMENT` | Changes the code in a worktree, then runs `verify` | coder, or the chat when small |
| `REVIEW` | Looks for unmet criteria, bugs and security problems; real findings are fixed | reviewer |
| `USER_REVIEW` | You see the result, the findings and what to check by hand | **you** |
| `PR` | Writes the PR; with one OK, commits, pushes and opens it | chat |
| `DONE` | `/aidw:done` saves what was learned | **you** |

After the PR, `CODE_REVIEW` and `QA_TEST` say that the demand is with other people. A bug or a requested change returns
to `IMPLEMENT`, without a new plan. Questions have one step, `ANSWER`.

## Agents and models

| Agent | Model | When it goes up |
|---|---|---|
| explorer | Haiku, `medium` | never: ask smaller questions |
| coder | Sonnet, `medium` | one failure → Sonnet `high`; two → Opus `medium` |
| reviewer | Sonnet, `high`; from the second round on, `medium` | risky delivery → Opus `medium`, first round only |

A delivery is risky when its plan names `contract`, `migration`, `sql_write`, `concurrency` or `auth`. From the second
round on, the reviewer runs on Sonnet `medium`, unless the fixes touch authentication, data writes, a migration, any database
script or very complex code. You can always ask for another model: "use Opus for this one". The chat uses the model you
picked in Claude Code.

`aidw.py route` applies this table, which lives in `orchestrator/config/routing.toml`. A context can override it.

## `verify`

`python aidw.py verify <demand>` runs the `build`, `test` and `verify` commands of each system in the demand's worktrees.
The result goes to `verification.json`, tied to the exact content of the files: any later edit asks for a new run.

In a demand's worktree, Claude Code refuses `git commit` without a passing result. A system with no commands is reported
as not verified and does not block. To turn the lock off: `[verify] commit_gate = false`.

The lock is a hook, so it is a reminder and not a guarantee: if the check itself fails, the commit goes through. Keep the
same commands in your CI.

## Where things live

- **Worktrees:** `<worktree root>/<demand>/<repo>` (`C:/wt` on Windows, `~/wt` elsewhere). Your checkout is never touched.
  `/aidw diff` moves the diff panel between repositories.
- **Demand folder:** `<state dir>/<demand>/`, with `demand.json` (status and step), the summary, the plan, the reviews,
  `verification.json` and `metrics.md`.
- **Knowledge base:** in your context's repository ([contexts](contexts.md#knowledge-base)).

To resume, open a chat in the worktree and call `/aidw go`, or `/aidw go <demand>` from anywhere.

## In Claude Code

The `aidw-mods` plugin shows the demand in a strip above the prompt, with buttons for the **General**, **Metrics** and
**Tests and Review** panels. It also records what each agent cost, refuses a delegation with the wrong model and masks
secrets in tool results. `/strip` hides the strip; `[mods] panel = false` in a context turns the panels off.

## In T3 Code

T3 is where other providers work. Each function has its own provider and model:

```text
python aidw.py providers                          # what is on and who does what
python aidw.py providers assign code codex        # explore | code | review
python aidw.py providers model code auto
```

By default the T3 chat does the review itself. A code demand runs in its own T3 thread, because T3's diff panel shows
only the worktrees it creates; AiDW gives you the link. If a provider or model is unavailable, AiDW stops and tells you
instead of switching.

## Coming from v5

- **Open demands continue.** A step that no longer exists is read as its v6 equivalent.
- **Old mode names still work:** `fix` → `go`; `explain` and `investigate` → `ask`; `survey`, `refine` and `card` → `plan`;
  `pr-review` → `review`; `kb-review` → `knowledge review`.
- **Removed agents** (`planner`, `qa`, `documenter`, `researcher`): their rules in a context are ignored with a warning.
  Move what still matters to `orchestrator.md`, `coder.md` or `reviewer.md`.
- **Codex CLI and Antigravity** as hosts, and CLI providers inside Claude Code, left the main line. Before updating, run
  `python aidw.py uninstall` with the old version to clean them.
