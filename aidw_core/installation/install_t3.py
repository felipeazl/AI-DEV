"""Generate the self-contained AiDW profile read by T3 Code demand threads.

T3 does not consume a native Claude/Codex installation.  Its launch message points
at ``.aidw/t3/AGENTS.md`` and all generated material stays below that one directory.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from aidw_core.config.context_data import plugin_name
from aidw_core.config.paths import ROOT
from aidw_core.infra.filesystem import is_link, write_json_atomic
from aidw_core.infra.report import Report, heading
from aidw_core.installation.render import build
from aidw_core.installation.render_skills import mode_file, shipped_skills
from aidw_core.installation.t3_state import (
    T3_PROFILE_DIR, T3_PROFILE_MANIFEST, profile_path, safe_profile_dir, t3_manifest,
)


def _sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _relative(path: Path) -> str:
    return path.relative_to(T3_PROFILE_DIR).as_posix()


def _safe_file(path: Path) -> bool:
    return safe_profile_dir(path.parent) and not is_link(path) and (not path.exists() or path.is_file())


def _profile_entry() -> str:
    root = T3_PROFILE_DIR.as_posix()
    return f"""# AiDW profile for T3 Code

This is the entry point for an AiDW demand thread.  Work only from the demand's T3
worktrees; this profile is instructions, not a repository checkout.

1. Read `{root}/common.md`. Before resuming, run `python "{ROOT.as_posix()}/aidw.py" demand show <id>`.
   Follow workspace.action for the current session. Reuse an existing thread, adopt assigned T3 worktrees,
   and obtain approval before migrating native worktrees. Never create a parallel checkout.
2. The launch message selects one code mode: read exactly one of
   `{root}/modes/go.md` or `{root}/modes/review.md`.  The selected mode and common rules
   are the orchestrator instructions for this thread.
3. Before delegating, read `{root}/agents/<agent-name>.md`.  The file is the full
   task contract for that role; pass its absolute path and the approved delivery
   details to the T3 task.
4. A skill named by an instruction is at `{root}/skills/<skill-name>/SKILL.md`.
   Read it completely, then resolve any files it names under that same skill folder.
5. In this chat the user may write `/aidw:done`, or just ask to finish: then follow
   `{root}/skills/done/SKILL.md`. `/aidw exit` means stop following this profile.
6. References named by the mode or common instructions are at
   `{root}/reference/<name>.md`.  Read them only when their stated moment arrives.

Do not look for native Claude, Codex, or Gemini profiles.  This portable profile is
the complete AiDW instruction bundle supplied to T3.
"""


def _profile_skill() -> str:
    """Compatibility read target used by the generated mode prompts after compaction."""
    return f"""# AiDW T3 profile

This portable profile is entered through `{(T3_PROFILE_DIR / 'AGENTS.md').as_posix()}`.
Read that file, then `{(T3_PROFILE_DIR / 'common.md').as_posix()}` and the selected code
mode in `{(T3_PROFILE_DIR / 'modes').as_posix()}`.  This file exists so a compacted
thread can follow the generated mode's instruction to reread its profile entry.
"""


def build_t3_install(cfg: dict, catalog: dict, rep: Report) -> dict | None:
    """Render every portable T3 artifact in memory; this never installs a host integration."""
    # T3 starts only the demand threads that have worktrees.
    return _portable(cfg, catalog, rep, T3_PROFILE_DIR, _profile_entry(), _profile_skill(), ("go", "review"))


def _portable(cfg: dict, catalog: dict, rep: Report, root: Path, entry: str, skill: str,
              modes: tuple[str, ...]) -> dict | None:
    """The instructions as plain files below `root`, for a host without the plugin."""
    b = build(cfg, catalog, rep, ref_dir=root / "reference")
    if b is None:
        return None
    files: dict[Path, bytes] = {
        root / "AGENTS.md": entry.encode("utf-8"),
        root / "SKILL.md": skill.encode("utf-8"),
        root / "common.md": b["common_md"].encode("utf-8"),
    }
    for name in modes:
        files[root / "modes" / f"{name}.md"] = mode_file(
            name, plugin_name(b["ctx"]), b, root, provider="t3").encode("utf-8")
    for role, rendered in b["agents"].items():
        agent = b["resolved"][role]
        files[root / "agents" / f"{agent['name']}.md"] = rendered["prompt"].encode("utf-8")
    for name, source in shipped_skills(b).items():
        for item in sorted(source.rglob("*")):
            if item.is_file():
                content = item.read_bytes()
                if item.suffix == ".md":
                    content = content.replace(b"{{root}}", ROOT.as_posix().encode("utf-8"))
                files[root / "skills" / name / item.relative_to(source)] = content
    for name, reference in b["orchestrator_refs"].items():
        files[root / "reference" / f"{name}.md"] = reference["content"].encode("utf-8")
    return {"files": files, "build": b}


def _cloud_entry(root: Path) -> str:
    aidw = f'python3 "{(ROOT / "aidw.py").as_posix()}"'
    here = root.as_posix()
    return f"""# AiDW in a thread of Claude Code Projects

You run one demand in this thread, from the request to the PR. AiDW's plugin, hooks and panels are not here: nothing
blocks a mistake, so follow the files below to the letter. Where they differ from this one, this one wins.

1. Read `{here}/common.md` and one mode, from the request: `{here}/modes/go.md` (build, fix or resume),
   `ask.md` (a question), `plan.md` (an estimate or a card) or `review.md` (someone else's PR), in the same folder.
2. **Agents.** Run `{aidw} route` as the instructions say, then start a `general-purpose` subagent with the `model` and
   `effort` it gives. Its prompt starts with "Read `{here}/agents/<name>.md` and follow it" and goes on with the task
   and absolute paths. Never use an agent type with AiDW's name: it does not exist here. After each one, run
   `{aidw} record` as the instructions say: no mod records it here. The explorer and the reviewer could write files, so
   put `guard snapshot` before and `guard check` after them, as described for T3 Code.
3. **Skills** are files: `{here}/skills/<name>/SKILL.md`. References: `{here}/reference/<name>.md`.
4. **The disk may go away.** Each `demand set` also saves the demand's folder: check that its line says `saved`. Before
   you stop to wait for the user, run `{aidw} cloud save <id>`.
5. **Code is saved by a push.** When `verify` passes, commit and push the demand's branch in the product repository,
   before the review and before `USER_REVIEW`, and again after each fix. The project's instructions authorize this push,
   and only it: the PR still waits for the user's OK. Never commit without a passing `verify` of that exact code.
6. **Resuming in a new thread:** run `worktree create` again with the same demand: it takes the pushed branch.
7. **Approvals** (`PLAN_APPROVAL`, `USER_REVIEW`) happen in this thread. End that message by saying clearly that you are
   waiting for the user, because the project's main chat shows only a summary.
8. The user finishes with `/aidw:done` or by asking: follow `{here}/skills/done/SKILL.md`. The knowledge goes to the
   current branch of the context's repository; when it is not the default one, say that it needs a merge.
"""


def cloud_files(cfg: dict, catalog: dict, rep: Report, root: Path) -> dict[Path, bytes] | None:
    skill = f"# AiDW\n\nReread `{(root / 'AGENTS.md').as_posix()}` and `{(root / 'common.md').as_posix()}`.\n"
    built = _portable(cfg, catalog, rep, root, _cloud_entry(root), skill, ("go", "ask", "plan", "review"))
    return built and built["files"]


def _load_old(rep: Report) -> dict | None:
    old = t3_manifest()
    if T3_PROFILE_MANIFEST.exists() and old is None:
        rep.error(f"Invalid or unsafe T3 profile manifest {T3_PROFILE_MANIFEST}")
        return None
    return old or {"files": {}}


def _preflight(files: dict[Path, bytes], old: dict, force: bool, rep: Report) -> bool:
    if not safe_profile_dir(T3_PROFILE_DIR) or not _safe_file(T3_PROFILE_MANIFEST):
        rep.error(f"Unsafe T3 profile directory: {T3_PROFILE_DIR}")
        return False
    previous = old.get("files", {})
    expected = {_relative(path): content for path, content in files.items()}
    for name in set(previous) | set(expected):
        path = profile_path(name)
        if path is None or not _safe_file(path):
            rep.error(f"Unsafe T3 profile path: {name}")
            continue
        if not path.is_file() or force:
            continue
        known = previous.get(name)
        if known is None:
            rep.error(f"{path} already exists and is not managed by AiDW; back it up or use --force")
        elif _sha(path.read_bytes()) != known:
            rep.error(f"{path} was changed outside AiDW; change the sources or run with --force")
    return not rep.errors


def _prune_empty(paths: list[Path]) -> None:
    for directory in sorted({p.parent for p in paths}, key=lambda p: len(p.parts), reverse=True):
        while directory != T3_PROFILE_DIR and directory.is_dir() and not is_link(directory) and not any(directory.iterdir()):
            directory.rmdir()
            directory = directory.parent


def install_t3(cfg: dict, catalog: dict, dry: bool, force: bool) -> bool:
    """Install/update only the local portable T3 profile under ``.aidw/t3``."""
    heading("T3 Code profile" + (" (dry-run)" if dry else ""))
    rep = Report()
    built = build_t3_install(cfg, catalog, rep)
    if built is None:
        print("\nFix the errors above and run again.")
        return False
    old = _load_old(rep)
    if old is None or not _preflight(built["files"], old, force, rep):
        return False
    previous = old["files"]
    changed = 0
    for path, content in built["files"].items():
        if path.is_file() and path.read_bytes() == content:
            continue
        changed += 1
        if not dry:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    current = {_relative(p) for p in built["files"]}
    retired = [profile_path(name) for name in previous.keys() - current]
    for path in retired:
        if path is not None and path.is_file():
            changed += 1
            if not dry:
                path.unlink()
    if not dry:
        _prune_empty([p for p in retired if p is not None])
        manifest = {"files": {_relative(path): _sha(content) for path, content in built["files"].items()}}
        if manifest != old or not T3_PROFILE_MANIFEST.exists():
            write_json_atomic(T3_PROFILE_MANIFEST, manifest)
    rep.ok(f"T3 profile in {T3_PROFILE_DIR}: {len(built['files'])} file(s), "
           f"{changed} {'to change' if dry else 'changed'}")
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}. T3 launch messages can read AGENTS.md.")
    return True


def uninstall_t3(dry: bool) -> bool:
    """Remove only untouched files recorded by the T3 profile's own manifest."""
    heading("T3 Code profile uninstall" + (" (dry-run)" if dry else ""))
    rep = Report()
    old = _load_old(rep)
    if old is None:
        return False
    if not old["files"]:
        rep.info("no T3 profile installed by AiDW")
        return True
    # A modified managed file is deliberately retained below; preflight still
    # checks its path but must not reject the uninstall before it can protect it.
    if not _preflight({}, old, True, rep):
        return False
    removed: list[Path] = []
    for name, digest in old["files"].items():
        path = profile_path(name)
        if path is None or not path.is_file():
            continue
        if _sha(path.read_bytes()) != digest:
            rep.warn(f"{path} was changed outside AiDW; kept")
            continue
        removed.append(path)
        if not dry:
            path.unlink()
    if not dry:
        _prune_empty(removed)
        # The remaining edited files become ordinary user files: keeping a
        # partial manifest would advertise a profile that cannot be launched.
        T3_PROFILE_MANIFEST.unlink()
        if T3_PROFILE_DIR.is_dir() and not any(T3_PROFILE_DIR.iterdir()):
            T3_PROFILE_DIR.rmdir()
    rep.ok(f"{len(removed)} T3 profile file(s) {'to remove' if dry else 'removed'}")
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}.")
    return not rep.errors


__all__ = ["build_t3_install", "install_t3", "uninstall_t3", "t3_installed", "t3_present"]
