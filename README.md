# AiDW

[Português (Brasil)](README.pt-BR.md)

**AI Development Workflow** for **Claude Code** and **T3 Code**. One idea: **the chat thinks, three agents work, a
script proves it.**

```text
/aidw go 1234

 understand ─► plan ─► YOU APPROVE ─► implement ─► verify ─► review ─► YOU APPROVE ─► PR
               chat                   coder        script    reviewer                chat
```

- **You decide twice:** the plan and the delivery. Risky actions, such as commit and push, also ask.
- **Cheap by default:** Haiku explores, Sonnet codes and reviews, and a stronger model comes in only after a failure or
  on a risky change.
- **Proven, not promised:** in an AiDW worktree, a commit needs the build and the tests to pass on that exact code.
- **It remembers:** each demand resumes where it stopped, and what was learned goes to a knowledge base your team owns.

## Install

You need Python 3.11+, Git and Claude Code (logged in). Node.js is needed only for local MCP servers.

```powershell
git clone https://github.com/felipeazl/AI-DEV.git C:\AiDW
cd C:\AiDW
git clone <your context url> contexts\<name>   # optional: your team's rules
.\setup.ps1                                    # Linux/macOS: ./setup.sh
python aidw.py install
.\doctor.ps1                                   # ends with READY or NOT READY
```

Open a **new chat** and try something that changes nothing: `/aidw ask how is X implemented?`

- **Update:** `git pull`, `python aidw.py install`, new chat.
- **Uninstall:** `python aidw.py uninstall` removes only what `install` added.

## Use

| Command | What it does |
|---|---|
| `/aidw go 1234` | Runs a card or a task up to the PR. Without an argument, resumes the demand of this folder. Also for fixes |
| `/aidw ask <question or error>` | Answers with evidence, explains a flow or finds a root cause. Read-only |
| `/aidw plan 1234` | Checks a card against the code, raises the questions, estimates, or drafts a new card. No code |
| `/aidw review 5678` | Reviews someone else's PR; you choose what is published |
| `/aidw:list` | Open demands, by whose turn it is |
| `/aidw:done` | Closes the demand and saves what was learned |

With plain text, `/aidw <what you want>` suggests the mode.

## Documentation

| Document | Content |
|---|---|
| [Guide](docs/guide.md) | The flow, the agents and models, `verify`, worktrees, T3 Code, and coming from v5 |
| [Contexts](docs/contexts.md) | Your team's rules, systems, permissions and knowledge base |
| [Projects](docs/projects.md) | AiDW in the threads of Claude Code Projects |
| [Reference](docs/reference.md) | Commands, configuration, security and common problems |

## Development

`aidw.py` is the entry, `aidw_core/` the implementation and `aidw_guard.py` the standalone hook; standard library only.
Run `python -m unittest discover -s tests` and `claude plugin test mods/aidw-mods` before a PR.
