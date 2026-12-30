---
name: prepare-worktree
description: Create, inspect or remove the worktree of an AiDW demand, including a read-only one for a PR review. Skip for questions, which need no checkout.
---

# prepare-worktree

The AiDW command does the git work; never edit the main checkout. On T3 Code follow *Workspace* in the mode instead of
`create`.

1. **Create:** `python "<aidw root>/aidw.py" worktree create --repo <repo> --demand <id> --slug <slug> --base <base> --json`.
   The base is the development branch, or the branch of the demand this one depends on. One call per repository; running
   it again returns the same worktree. For someone else's PR, use `--pr <n>` instead of `--slug` and `--base`. If
   `main_dirty` is true, tell the user once that the main checkout's local changes are not in the worktree.
2. **Move the session:** in the desktop app, `mcp__ccd_directory__change_directory` to the worktree (or to the demand
   folder, with several repositories); in the terminal, `EnterWorktree` with the demand's id.
3. **Baseline:** run `python "<aidw root>/aidw.py" verify <id>` before editing, and write down what already fails.
4. **Finish:** `worktree inspect <id>`, then `worktree remove <id>` once the work is published or the user discards it. It
   refuses local changes and unpublished commits, and keeps the branch.
