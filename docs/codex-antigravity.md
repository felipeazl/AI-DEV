# Codex and Antigravity on v6 (draft)

This branch brings back the v5 code of the two hosts, **unchanged and not connected**. Nothing imports it, so v6 works
exactly as without it. How it worked in v5: [codex-antigravity-v5.md](codex-antigravity-v5.md).

## Decide first

1. **Host or worker?** As a *host*, you open Codex or Antigravity and call AiDW there. As a *worker*, another chat sends
   work to it. T3 Code already covers the worker case, so the host is the part that adds something.
2. **Which modes?** `ask`, `plan` and `review` need little from the host. `go` needs worktrees, delegation and approvals.
3. **Without the locks?** The commit gate, the guard, the panels and the automatic metrics are Claude Code hooks and mods.
   On another host the rules are only text, unless that host has an equivalent.

A small first step: only the skills, with `ask`, `plan` and `review`, and no agents.

## What is here

| File | v5 role |
|---|---|
| `aidw_core/installation/install_codex.py` | Agents and skills in `~/.codex` and `~/.agents/skills` |
| `aidw_core/installation/install_gemini.py` | The Antigravity plugin |
| `aidw_core/execution/providers.py`, `live.py`, `task_headers.py` | Running an agent through each CLI |
| `aidw_core/execution/quotas.py` | Reading each plan's usage |

If only the host matters, delete the three `execution` rows.

## What to adapt

- `render_agents.render_codex_role`, `routing.policy.evaluate_route`, `config.agents.attach_variants` and some constants
  of `config/defaults.py` and `config/paths.py` no longer exist. The v5 versions: `git show 5355be5^:<file>`.
- Agents are now three, and `compute_route` has a matrix without levels. It refuses hosts other than Claude Code and T3.
- `install --provider` and `open --provider` left `aidw_core/cli/dispatch.py`.
- The mode files are written for Claude Code commands (`/aidw`, `/aidw:done`); Codex called them `$aidw` and `$aidw-done`.
- The old tests are in `git show 5355be5^:tests/`. Bring back one per promise, not all of them.
