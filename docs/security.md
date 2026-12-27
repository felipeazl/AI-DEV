# Security

The principle: **the model is never the last barrier.** A prompt instruction can be forgotten, misread or bypassed by a
text in the code or on a card. So what is risky is blocked by mechanisms the model does not control.

## Layers

Every layer below belongs to **Claude Code**. On Codex, AiDW installs only agents and skills: no rules, no guard, and
only Codex's own approvals and sandbox apply ([claude-and-codex.md](claude-and-codex.md)).

| Layer | How it works |
|---|---|
| **Global CLI rules** | `install` writes into `~/.claude/settings.json`: `deny` for force push, `reset --hard`, `clean -f` and reading `.env` (the default `[policies] deny`); `ask` for what your `[policies] ask` and the context's `ask`/`git_ask` list (typically commit, push, merge, rebase, checkout, write SQL); `allow` only for routine (the `aidw.py` commands, the context's `allow`, the MCP servers `config/mcp.toml` marks `allow`). They apply in **every** session, with or without the orchestrator |
| **Guard (hook)** | An AiDW agent cannot edit the main working copy of a repository that has an active demand worktree; the main conversation stays free. Shell commands are not checked (tasks point only to the worktree), with one exception: `git commit` in a demand worktree that still has a test adjustment (`AIDW-TEST`) is refused, for any session |
| **Cross-provider read-only guard** | `aidw.py guard snapshot\|check` fingerprints the worktree before a read-only cross-provider agent runs (`explorer`, `researcher`, `planner`, `reviewer`, `qa`, `documenter`) and checks afterward; any edit triggers `state: "agent_wrote"` → `HUMAN_APPROVAL`. Outside T3, CLI adapters also enforce `--disallowedTools` (Claude), `-s read-only` (Codex), `--settings` denying `write_file(*)` and `command(*)` (Antigravity) and per-run permission rules (OpenCode) |
| **Worktree** | The demand's code stays out of your working copy; `worktree remove` refuses a worktree with local changes or unpushed commits |
| **Per-agent scope** | Each role has only the tools and MCP servers it needs (`tools`/`disallowedTools` of the subagent). The context can block tools per role (e.g. only the orchestrator comments on a card, after your OK); a block that only some contexts have is enforced by the guard hook, by the session's context |
| **Context validators** | Risky operations go through scripts that refuse what is not allowed (e.g. read-only SQL, run inside a `ROLLBACK`) |
| **Locked action → proposal** | An agent that needs a locked action returns the exact command or text with `policy_requires_approval`; the orchestrator batches the proposals and asks your OK once. A denial is never worked around with another tool, script or command |
| **Delegation locks (mod)** | `aidw-mods` validates `Agent` calls against `<demand>/routes.json` and the 7 base agents, refusing an unrequested `model`, missing demand folder or pasted input ([mods.md](mods.md#delegation-locks)) |
| **Secret filter (mod)** | Tool results are masked before they enter the conversation: only the secret's name and length remain ([mods.md](mods.md#secret-filter)) |
| **Private contexts & privacy guard** | The context repository is its own and ignored by AiDW's Git; `doctor`, `context check`, and `tests/run.py` fail if that stops being true or if any `[privacy] terms` word leaks into tracked AiDW files |
| **Secrets** | Never in a file, log, plan, review or comment. `doctor` only checks that variables exist; `context list` shows the remote only by host; provider quotas carry no account data |

### Permissions `install` adds without asking

`install` writes `allow` rules, in Bash and PowerShell (quoted or not, forward or backslash, Git Bash path), for the
routine `aidw.py` commands: `record *`, `status`, `status *`, `doctor`, `project *`, `demand *`, `session *`,
`worktree *`, `context *`, `kb *`, `route *`, `guard *`, `host`, `host *`, `models`, `models *`, `delegate *`,
`providers`, `providers *`, `workers`, `workers *` and `opencode` (no action). `delegate` is included: the orchestrator
can start a cross-provider agent without prompting; what that run may do is still its provider contract (below). The
installers and maintenance commands (`install`, `apply`, `setup`, `configure`, `uninstall`, `migrate`) and
`opencode update`/`opencode schedule` are not in that list.

What remains `ask` is yours and the context's: your `[policies] ask`, the context's `ask` and `git_ask` (commit, push,
merge, rebase, checkout, branch deletion and write SQL in the usual contexts), and the default `deny` still blocks
force push, `reset --hard`, `clean -f` and reading `.env`
([configuration.md](configuration.md#policies-advanced)). The context's own `allow` and the MCP servers
`config/mcp.toml` marks `allow` go on top.

## CLI providers in Claude Code

The providers turned on in Claude Code ([commands.md](commands.md#providers-in-claude-code)) run under a narrow
contract each:

- **OpenCode** runs the writing roles. Its edit tools are refused outside the demand folder and, for the coder, the
  working directory; read-only roles edit only the demand folder; commit, push and whatever the policies ask or deny
  are blocked by its permission rules. A shell command can still write files, so the read-only guard keeps checking
  the worktree.
- **Codex** runs the reviewer's second opinion in its read-only sandbox (`codex exec -s read-only`). AiDW does not read
  any credential from Codex; it uses the login saved by the CLI.
- **Antigravity** (`agy`) accepts only read-only roles. It runs with permissions denying `write_file(*)` and
  `command(*)`: no writing and no terminal. AiDW does not read any credential from Antigravity; it uses the login saved
  by the CLI.
- **Quotas** are asked from the CLIs themselves (`agy usage`, `codex app-server` → `account/rateLimits/read`, and the
  OpenCode login saved by OpenCode, kept in memory and sent only to `opencode.ai`). Their answers become plan windows and
  reset times only: no account id, e-mail or token enters the output, the panel or the mods. The Providers panel shows
  the percentages and the reset times.

## Core policies

In `orchestrator/policies/`, for the orchestrator and every agent:

| Policy | Summary |
|---|---|
| `git.md` | Never force push; never delete protected branches; never merge without review and human approval; never rewrite published history; a feature branch per spec |
| `database.md` | Production is read-only; destructive operations need approval; migrations validated outside production; generated SQL goes through `database-safe` |
| `production.md` | No deploys, restarts, config or data changes in production without approval; an unknown environment is treated as production |
| `secrets.md` | Never print secrets; never read `.env`; reference secrets only by variable name |
| `permissions.md` | The CLI enforces the rules generated by `install`; what needs approval comes back as a denial and is proposed |

The context adds the team's own (approvals, allowed environments, board writes, scope).

## When you approve

The flow runs on its own for routine work (reading code, planning, delegating, builds, tests, local git). You approve:

- the git operations your context marks as `ask` (usually `commit`, `push`, `pull`, `merge`, `rebase`, `reset`,
  `checkout`/`switch`, `cherry-pick`, `revert`, `tag`, deleting a branch);
- write SQL and anything else the context marks;
- state-changing API calls;
- comments on a card or PR (the pending items for QA go in the PR OK; on someone else's PR, in the final review);
- anything in your or the context's `ask` list.

The CLI's permission prompt is the approval point.
