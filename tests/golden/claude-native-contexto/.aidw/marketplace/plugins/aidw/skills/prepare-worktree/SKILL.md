---
name: prepare-worktree
description: "[AiDW] Only inside a demand run by the AiDW orchestrator. Prepare, adopt, inspect or clean up an AiDW demand worktree, including read-only PR review. Check the host before creating anything. Skip for questions requiring no checkout."
user-invocable: false
---

# prepare-worktree

The AiDW command does the git work, the junctions and the registry; the agents never edit the main
working copy (a hook blocks it). Run it by the absolute path of `aidw.py` shown in your Runtime section.

1. **Decide the base** — the plan's *Branch and PR*: the development branch, the unmerged branch of
   another demand this one depends on, or (simulation/rework) the commit before the change being redone.
2. **Choose the host before creating a worktree.** Reuse an assigned worktree. On T3 Code follow the
   orchestrator's demand thread instructions. Use `worktree t3-launch` to resolve the demand. For `already_here`,
   adopt in this thread. For `t3_migrate`, ask before migration. For a new thread, follow the returned action
   and stop after handing over its link. Never run a separate `worktree create` on T3. Continue at step 4
   after adoption.

   **Native hosts** use:
   ```
   python "<aidw root>/aidw.py" worktree create --repo <repo> --demand <type-id> --slug <slug> --base <base> --json
   ```
   It fetches, creates `<worktree root>/<type-id>/<repo>` (one folder per demand, a worktree per repository
   inside) on branch `<prefix><id>-<slug>` (prefix from the context), reuses the branch if it already exists,
   links `packages/`/`node_modules/` and writes `demand.json`. Running it again returns the same worktree. If
   `main_dirty` is true, tell the user once that the main working copy's local changes are not in the worktree.
   **Someone else's pull request** (workflow `pr-review`): `worktree create --repo <repo> --demand <type-id>
   --pr <n>` instead of `--slug`/`--base`. It fetches `refs/pull/<n>/merge` (the PR merged into its target; Azure
   Repos and GitHub), creates a detached, read-only worktree with no branch, and writes `diff-pr<n>-<repo>.patch`
   in the demand folder; `base` is the target commit and `source` the PR's head. Running it again after the author
   updates the PR moves it to the new version and writes `diff-pr<n>-<repo>-r<N>.patch` (only what changed). If
   the ref does not exist, the PR is in another repository, already completed, or has a conflict with its target.
3. **Move the session (Claude):** a demand with more than one repository gets one `create` per repository.
   - Desktop app: `mcp__ccd_directory__change_directory` to the worktree (one repository) or to the demand folder
     (more than one); the diff pane follows it, and `/aidw diff` switches it between the repositories. Then add
     the Runtime *Session folders* (the active context's folder) with `mcp__ccd_directory__request_directory`, once
     per session, so the plans and reports open in the app.
   - Terminal: `EnterWorktree` with name `<type-id>` (the AiDW hook returns this worktree).
4. **Validate** with the build command of *Systems*, pointing at the worktree. Record any baseline failure
   before editing. Report the command and evidence without assuming the cause.
5. **Hand over** the worktree path and branch in every task (`file:line` and build commands use it).
6. **Inspect / clean up:** `worktree list`, `worktree inspect <type-id>`. At the end, only after the work is
   pushed or explicitly discarded: `worktree remove <type-id>` — it refuses local changes and unpublished
   commits, removes the junctions first and keeps the branch (deleting a branch is a locked git action: propose it,
   do not run it). A T3 worktree also takes its now-empty task folders; a T3 review worktree takes its
   `review/pr-<n>` branch when it has no commits of its own. `worktree cleanup` drops entries whose folder is gone.
