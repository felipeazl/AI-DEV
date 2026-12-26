"""AiDW git."""

from __future__ import annotations

import subprocess
import re
from pathlib import Path

from aidw_core.config.context_data import state_dir
from aidw_core.infra.filesystem import norm_path


def git_proc(repo: Path | str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=600)


def git_out(repo: Path | str, *args: str) -> str | None:
    proc = git_proc(repo, *args)
    return proc.stdout.strip() if proc.returncode == 0 else None


def repo_info(path: Path | str) -> dict | None:
    """Working tree root, main repository (even from inside a worktree) and branch."""
    combined = git_out(path, "rev-parse", "--show-toplevel", "--path-format=absolute",
                       "--git-common-dir", "--abbrev-ref", "HEAD")
    lines = combined.splitlines() if combined else []
    if (len(lines) == 3 and all(lines) and Path(lines[0]).is_absolute()
            and Path(lines[1]).is_absolute() and not lines[2].startswith("--")):
        top, common, branch = lines
    else:
        top = git_out(path, "rev-parse", "--show-toplevel")
        if not top:
            return None
        common = git_out(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if not common:
            return None
        branch = git_out(path, "rev-parse", "--abbrev-ref", "HEAD") or ""
    common_path = Path(common)
    main = common_path.parent if common_path.name == ".git" else Path(top)
    return {"root": Path(top).as_posix(), "main": main.as_posix(), "name": main.name,
            "is_worktree": norm_path(top) != norm_path(main),
            "branch": branch}


def default_base(main: Path) -> str:
    """The remote's default branch (origin/HEAD); with no remote, the working copy's current branch."""
    head = git_out(main, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    return head or git_out(main, "rev-parse", "--abbrev-ref", "HEAD") or "HEAD"


def pr_ref(pr: str) -> str:
    return f"refs/aidw/pr/{pr}/merge"


def fetch_pr(main: Path, pr: str) -> tuple[dict | None, str]:
    """Fetches the PR already merged into the target (`refs/pull/<n>/merge`, on Azure Repos and GitHub):
    {head, base, source}. `head` is that merge, `base` the target (1st parent) and `source` the PR tip (2nd parent)."""
    proc = git_proc(main, "fetch", "-q", "origin", f"+refs/pull/{pr}/merge:{pr_ref(pr)}")
    if proc.returncode != 0:
        return None, (f"refs/pull/{pr}/merge not found on origin of {main.as_posix()}: the PR is not from this "
                      "repository, was already completed or conflicts with the target (with a conflict the server "
                      "does not generate the merge) "
                      f"(git: {(proc.stderr or proc.stdout).strip()[-200:]})")
    commit = (git_out(main, "rev-list", "--parents", "-n", "1", pr_ref(pr)) or "").split()
    if commit:
        head, parents = commit[0], commit[1:]
    else:
        head = git_out(main, "rev-parse", pr_ref(pr)) or ""
        parents = (git_out(main, "rev-list", "--parents", "-n", "1", head) or "").split()[1:]
    return {"head": head, "base": parents[0] if parents else head,
            "source": parents[1] if len(parents) > 1 else head}, ""


def write_pr_diff(ctx: dict | None, demand: str, main: Path, name: str, args: list[str]) -> str:
    """Writes `git diff <args>` (raw bytes) to the demand folder; returns the path."""
    folder = state_dir(ctx) / demand
    folder.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(["git", "-C", str(main), "diff", *args], capture_output=True, timeout=600)
    (folder / name).write_bytes(proc.stdout)
    return (folder / name).as_posix()


def fresh_base(main: Path, base: str) -> tuple[str, str]:
    """Replaces a stale local base with `origin/<base>` (the local `desenvolvimento` branch got stale; 2026-11-04)."""
    if base.startswith("origin/"):
        return base, ""
    remote = f"origin/{base}"
    values = []
    if ".." not in base and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./-]*", base):
        # Resolve qualified refs first, then preserve Git's short-name precedence for tags.
        combined = git_out(main, "rev-parse", "--revs-only", "--end-of-options", f"refs/heads/{base}",
                           f"refs/remotes/{remote}", base, remote)
        values = (combined or "").splitlines()
        # --revs-only stops at the first unknown revision.
        if combined is not None and len(values) < 2:
            return base, ""
    if len(values) == 4 and all(re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", v) for v in values):
        local, upstream = values[2:]
    else:
        if git_proc(main, "rev-parse", "--verify", "-q", f"refs/heads/{base}").returncode:
            return base, ""
        if git_proc(main, "rev-parse", "--verify", "-q", f"refs/remotes/{remote}").returncode:
            return base, ""
        local, upstream = git_out(main, "rev-parse", base), git_out(main, "rev-parse", remote)
    if local == upstream:
        return base, ""
    if git_proc(main, "merge-base", "--is-ancestor", base, remote).returncode == 0:
        return remote, f"local branch {base} is behind {remote}: the base used is {remote}"
    return base, f"local branch {base} has commits that are not in {remote}: the base used is the local one"


def common_git_ref(mains: list[Path], candidates: list[str]) -> str:
    """First ref in `candidates` that resolves to a commit in every repository in `mains` (falls back to `HEAD`)."""
    seen: set[str] = set()
    for ref in [*candidates, "HEAD"]:
        if not ref or ref in seen:
            continue
        seen.add(ref)
        if all(git_proc(m, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}").returncode == 0 for m in mains):
            return ref
    return "HEAD"
