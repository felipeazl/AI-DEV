# Claude Code Projects

In a Project, the main chat only hands out work: AiDW's skills, plugin and mods are not available to it. The work runs
in **threads**, each on its own cloud machine. So AiDW splits the same way: the main chat follows a short text, and
each thread runs one demand with the real flow.

## Set up once

1. Add to the project: this repository, the **private** repository of your context, and the product repositories. Each
   product repository must have the folder name used in `context.toml` (`C:/Repos/App` matches a repository `App`).
2. The project's environment must have what your build and tests need. Windows-only commands do not work there.
3. Paste this in the project's instructions:

```text
This project uses AiDW.

IF YOU ARE THE PROJECT'S MAIN CHAT: you hand out work, you do not do it.
- One thread per demand. Before opening one, check whether the demand already has a thread, and send the message there.
- Open a thread with: "AiDW <go|ask|plan|review> <demand id>: <the user's request, in their words>".
  go = build, fix or resume; ask = a question; plan = an estimate or a card; review = someone else's PR.
- Never plan, write code, approve or answer for the user. When a thread waits for an approval, tell the user which
  thread and what it asks; the answer is given inside the thread.
- Asked for the status, answer with what the threads reported. For the full list, open a thread with
  "AiDW status".

IF YOU ARE A THREAD:
1. Find the AI-DEV folder among the cloned repositories and run: python3 <AI-DEV>/aidw.py cloud start
2. It answers with JSON. "ok": false: tell the user the error and stop. Otherwise read the file in "read", whole, and
   follow it. Tell the user about "missing_repos" and "warnings" if there are any.
3. For "AiDW status": run python3 <AI-DEV>/aidw.py demand list --active, show it and stop.
You may push the demand's branch, and the branch aidw-state of the context's repository, without asking. Opening a PR
still needs the user's OK in the thread.
```

Add `--language pt-BR` to `cloud start` for another language, and `--context <name>` when the project has more than one.

## What happens in a thread

- `cloud start` links the context, brings back the saved demands and writes the instructions as files in `.aidw/cloud`.
- Each `demand set` also saves the demand's folder (plan, reviews, status) in the branch **`aidw-state`** of the
  context's repository. No other branch changes. A file with what looks like a secret, or over 10 MB, is left out and named.
- After `verify` passes, the code goes to the demand's branch, before your approval, because the thread's disk may go away.
- A new thread continues from the saved step and from that branch. Keep one thread per demand: an older one is refused
  when it tries to save over a newer state.
- `/aidw:done` writes the knowledge on the context's current branch. If that is not the default branch, merge it.

## What is different from your machine

- **No locks:** the commit gate, the guard and the panels are hooks and mods, and Projects do not load them from
  repositories. There, the rules are only instructions. Protect your main branches on GitHub.
- Your machine does not read `aidw-state`, so a demand started in a Project continues in a Project.
