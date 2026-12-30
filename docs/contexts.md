# Contexts

[Português](pt-BR/contexts.md)

AiDW knows **how** to work. A context tells it **where**: your systems, how each one builds, your team's rules, what needs
approval and what past demands taught. It is a private Git repository in `contexts/<name>/`, ignored by this one. Without
a context, AiDW runs on generic rules.

## Create and use

- `/aidw context create` reads your repositories, asks you questions and builds one.
- `/aidw context use <name>` makes it the default. `python aidw.py context check` validates it.
- `/aidw go -<name> 1234` uses another context for one demand; `-NC` uses none.

After editing any file of a context: `python aidw.py install` and a new chat.

```text
contexts/<name>/
├── context.toml     everything below
├── agents/          rules per role: orchestrator.md, coder.md, reviewer.md…
├── policies/        rules for everyone; frontmatter `roles: coder, orchestrator` narrows one
├── shared/          guides used by several roles
├── reference/       read only when the topic comes up
├── skills/ · tools/ the team's skills and scripts, such as a read-only SQL validator
├── conhecimento/    knowledge base
└── demandas/        state of the demands (ignored by Git)
```

## `context.toml`

Only the identity is required.

```toml
name = "my-team"
description = "Company X — Payments team"
language = "en"                              # language of plans, reviews and notes
state_dir = "contexts/my-team/demandas"
additional_dirs = ["C:/Repos"]
required_env = ["BOARD_TOKEN"]               # doctor checks that it exists, never its value
required_mcp = ["board"]

[mcp.board]
add = "claude mcp add --scope user board -- npx -y @company/board-mcp"

[worktree]
branch_prefix = "feature/"
link = ["packages", "node_modules"]          # folders outside Git, linked into each worktree

[environments]
order = ["DEV", "QA", "HML", "PROD"]         # from the furthest to the closest to production
test = "DEV"
explore = ["DEV", "QA"]                      # where the explorer may read

[permissions]                                # deny > ask > allow; Claude Code syntax
allow = ["Bash(dotnet build *)"]
git_ask = ["commit", "push", "merge", "rebase", "reset", "checkout"]
ask = ["Bash(sqlcmd *)"]
deny = []

[privacy]
terms = ["CompanyName"]                      # must never appear in the AiDW repository

[mods]
panel = true
```

### Systems

The part that pays off most: exact commands, with short output.

```toml
[systems.payments-api]
name = "Payments API"
repos = ["C:/Repos/Payments"]
stack = ".NET 8"
base = "develop"                             # branch the knowledge notes are checked against
depends_on = ["customers-api"]
build = "dotnet build '<repo>' -v q -clp:ErrorsOnly"
test = "dotnet test '<repo>' -v q --nologo"
verify = "dotnet test '<repo>/tests/EndToEnd' -v q --nologo"
run = "dotnet run --project '<repo>/src/Api'"
worktree_link = ["../Shared"]                # neighbor folders used by relative path
notes = ["What every agent must know when it touches this system."]
```

`<repo>` becomes the demand's worktree. `aidw.py verify` runs `build`, `test` and `verify`: each must finish on its own,
exit with 0 only when it passed, and never touch production. They hold commands only: a remark such as "no automated
tests" goes in `notes`. A command with another part to fill in, such as `<project>`, is not run: `verify` lists it to be
run by hand, and it does not block the commit.

### What each agent gets

```toml
[agents.coder]
include = ["shared/team-guide.md", "agents/coder.md"]      # always in the prompt: keep it short
skills = ["attach-file"]
disallowed_tools = ["mcp__board__comment"]
reference = [
    { path = "reference/database.md", when = "creating or changing a table or SQL script" },
]
```

The roles are `orchestrator`, `explorer`, `coder` and `reviewer`. `include` is paid on every run; `reference` only when
`when` happens, so write `when` as a concrete trigger. In the context's texts, `{{context}}` and `{{root}}` are the
folders and `{{agent:coder}}` is the agent's name.

A system may have `PRODUCT.md`, `DESIGN.md` and `SECURITY.md` in its `docs/` or in `shared/<system>/`, with confirmed
facts only (templates in `orchestrator/templates/`). The chat points to them when they matter.

### Steps outside AiDW

```toml
[[workflows.external_steps]]
step = "UX_VALIDATION"
name = "UX validation"
before = "PR"                                # PR, CODE_REVIEW or QA_TEST
who = "UX"
when = "the demand changes a screen"
```

### Upstream

When the context summarizes another repository, record the commit it reflects. AiDW warns when it falls behind.

```toml
[upstream.code-guide]
repo = "C:/Repos/CodeGuide"
synced = "<hash>"
covers = ["shared/team-guide.md"]
```

## Knowledge base

Markdown notes linked by `[[name]]`, readable in Obsidian. Turn it on with:

```toml
[knowledge]
dir = "conhecimento"
```

| Folder | One note per |
|---|---|
| `sistemas/` | system, named after its key in `context.toml` |
| `componentes/` | shared library |
| `integracoes/` | contract between two sides |
| `conceitos/` · `normas/` | domain term · law or standard |
| `ambiente/` | how to operate an environment |
| `decisoes/` | lasting decision, with author and date |
| `demandas/` | closed demand |

- **How it grows:** agents point out proven facts, and `/aidw:done` writes them. Each fact lives in one note; the others
  link to it. The base's `README.md` has the format.
- **How it is used:** the chat searches it at the start of every demand. `/aidw knowledge <topic>` asks it directly.
- **How it stays true:** `kb stamp` ties a note to the files that prove it, `kb stale` lists the notes whose code
  changed, and `/aidw knowledge review` checks them. When a note and the code disagree, the code wins.
- **It describes, it does not rule.** Team rules go in `shared/` or `policies/`. Never write a secret in a note.
