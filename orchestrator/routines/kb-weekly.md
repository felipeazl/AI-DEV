> **Runs only on a machine with the context and its repositories** (a scheduled task of the desktop app).
> Install does not schedule it: copy this text into the task, replacing `<aidw>` with the AiDW folder.

# Weekly knowledge review

**Read-only.** Check how the active context's knowledge base and its upstreams stand and give the user a short list of
notes to recheck. No worktree, no plan, no agent delegation, no edits.

## Objective

Run `python "<aidw>/aidw.py" kb check`, `python "<aidw>/aidw.py" kb stale --json` and
`python "<aidw>/aidw.py" context check --upstream`, and report the notes that need attention: notes whose supporting
code changed, notes with a `kb check` problem, notes without `codigo` checked more than 6 months ago, and context
upstreams behind their source.

## Limits

- Never change a note, code, the board or Git; never commit, push, create a worktree or write to an environment.
- Run only the three commands above; report an environment block (missing repo, network, permission) instead of working
  around it.
- A note the code changed is not wrong: it is one to recheck against the code with `/aidw kb-review` or `/aidw:done`.
- A secret or personal data found by `kb check` goes in the report by note and file only, never its value.

## Report

A single message to the user, in the AiDW UI language, with at most **15 items to recheck**, in priority order:

1. `kb check` problems (secret, broken link, repeated name, frontmatter).
2. Notes listed by `kb stale` (the file that changed or is gone; `unmerged` only says the change may not be merged yet).
3. Notes without `codigo` whose `atualizado` is older than 6 months.
4. `context check --upstream` warnings (upstream behind its `synced` commit).

Each item: one line with the note path, its `atualizado` date and the reason it needs a recheck. Put the totals before
the list. When there is nothing to recheck, say so in one line.
