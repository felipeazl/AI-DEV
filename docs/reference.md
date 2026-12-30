# Reference

[Português](pt-BR/reference.md)

Every command has `--help`; most accept `--json`.

## Commands

| Command | What it does |
|---|---|
| `setup` · `configure` | Prerequisites and wizard · only the wizard |
| `install` · `uninstall` | Puts AiDW in Claude Code · removes only what `install` added. `--dry-run` shows it first |
| `doctor` · `status` | Checks everything and changes nothing · quick view of demands, worktrees and pending items |
| `demand list --active` · `demand show <id>` | Open demands, by whose turn it is · the state of one |
| `demand set <id> --step <STEP> --note "…"` | Records the step, status (`active`, `paused`, `done`, `dropped`), summary, PR, open questions |
| `verify <demand>` | Runs build and tests, and proves the current code |
| `worktree create` · `list` · `inspect` · `remove` | The demand's worktrees. `remove` refuses changes that are not published |
| `worktree cleanup --closed --older-than 14 --dry-run` | Shows the closed demands it would clean; run it without `--dry-run` to clean |
| `kb search <words>` · `kb show <note>` | Finds and reads knowledge notes |
| `kb check` · `kb stale` | Broken or incomplete notes · notes whose code changed |
| `context list` · `check` · `use <name>` · `create <name>` | The contexts. In the chat: `/aidw context …` |
| `providers` | T3 Code only: who does each function |
| `route --role <role>` · `models` | The model a delegation would use · the newest model of each family |

`--context <name>` runs a command in another context, and `--context nc` in none. In the chat, `/aidw go -acme 1234` and
`/aidw go -NC 1234` do the same for one demand.

In Claude Code: `/strip`, `/panel`, `/metrics` and `/review-tests` open or hide the AiDW screens.

## Configuration

| Layer | Where | For |
|---|---|---|
| Machine | `aidw.config.toml` (not versioned) | what is only yours |
| Context | `contexts/<name>/` | what the whole team follows |
| Core | this repository | what is valid for any team |

After changing any of them: `python aidw.py install` and a new chat.

```toml
[ui]
language = "en"                  # language of the chat and the panels: "en", "pt-BR"…

[workspace]
project_dirs = ["C:/Repos"]      # your repositories

[worktree]
root = "C:/wt"                   # short, and outside any repository

[verify]
commit_gate = true               # a commit needs a passing `verify`

[mcp]
enabled = ["playwright", "chrome-devtools", "figma", "context7"]   # keys of config/mcp.toml

[policies]
ask = ["Bash(npm publish *)"]    # always asks; `deny` replaces the default list of blocked commands

[agents.coder]
name = "Dev"                     # optional name; also `enabled = false`
```

Core files: `orchestrator/config/routing.toml` (which model each agent uses), `config/models.toml` (models) and
`config/mcp.toml` (MCP servers).

## Security

**The model is never the last barrier.** What is risky is stopped by mechanisms it does not control:

- **Permissions** in `~/.claude/settings.json`: force push, `reset --hard`, `clean -f` and reading `.env` are blocked;
  whatever your team marks, usually commit, push and SQL writes, asks you.
- **Worktrees:** a hook stops agents from editing your checkout while the demand has a worktree.
- **Commit lock:** no commit without a passing `verify` ([guide](guide.md#verify)).
- **Read-only agents:** on T3, AiDW compares the worktree before and after them and stops if something changed.
- **Secrets:** masked in tool results before they reach the chat. Never write one in a note, plan or card.
- **Private terms:** `[privacy] terms` of a context makes `doctor` fail if a company name leaks into this repository.

`install` allows without asking only the routine `aidw.py` commands and what the context lists in `allow`.

## Common problems

Start with `doctor`: it says what to fix. `setup` can run again at any time.

| Symptom | Fix |
|---|---|
| `/aidw` does not show up, or a change had no effect | `python aidw.py install` and a **new chat** |
| Commit refused: no passing verification | `python aidw.py verify <demand>`; fix what fails and commit again |
| `verify` says `unverified` | The system has no `build`, `test` or `verify` in `context.toml` |
| The build fails only in the worktree | A dependency outside Git is missing: `[worktree] link` or the system's `worktree_link` |
| Delegation denied with `AiDW (delegation lock)` | The message says what is wrong; usually `route` was not run |
| `worktree remove` refuses | There are changes or commits not published: publish or discard them |
| The diff panel is empty with several repositories | `/aidw diff` |
| The strip does not appear | `/strip`, or the chat is not running a demand |
| `install` says a file was changed outside AiDW | Move the edit to its source, or use `--force` |
| `privacy: … contains sensitive context term` | Use a generic name in that file |
