"""Resolve worktree paths, repository identities and dependency links."""

from __future__ import annotations

from pathlib import Path
import os
import subprocess

from aidw_core.config.defaults import DEFAULT_WORKTREE_LINKS
from aidw_core.config.context_data import worktree_root
from aidw_core.config.paths import IS_WINDOWS
from aidw_core.infra.filesystem import is_link, make_link, norm_path, path_inside
from aidw_core.workspace.git import git_out, repo_info
from aidw_core.workspace.registry import load_registry


def system_for(ctx: dict | None, main: str) -> str | None:
    for key, sysdef in (ctx.get("systems", {}) if ctx else {}).items():
        if any(norm_path(r) == norm_path(main) for r in sysdef.get("repos", [])):
            return key
    return None


def find_worktree(reg: dict, target: str, repo: str | None = None) -> list[dict]:
    """Entries by worktree path or by demand id (optionally only for one repository)."""
    hits = [e for e in reg["worktrees"] if norm_path(e["path"]) == norm_path(target)]
    if not hits:
        hits = [e for e in reg["worktrees"] if e["demand"] == target]
    if repo:
        main = (repo_info(repo) or {}).get("main", repo)
        hits = [e for e in hits if norm_path(e["repo"]) == norm_path(main)]
    return hits


def _exclude_links(path: Path, names: list[str]) -> None:
    """Adds every `/<name>` to the repository's `info/exclude`, which applies to the main working copy and all
    worktrees; the file's previous content is kept and a line already there is not repeated."""
    exclude = git_out(path, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude")
    if not exclude:
        return
    file = Path(exclude)
    content = file.read_bytes().decode("utf-8") if file.is_file() else ""
    present = {line.strip() for line in content.splitlines()}
    missing = [f"/{name}" for name in names if f"/{name}" not in present]
    if not missing:
        return
    if content and not content.endswith(("\n", "\r")):
        content += "\n"
    content += "".join(f"{line}\n" for line in missing)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(content.encode("utf-8"))


def make_dep_links(ctx: dict | None, main: Path, path: Path, made: list) -> None:
    """Junctions for the untracked build dependencies (`[worktree] link`, default packages/ and node_modules/) that
    exist in the main working copy; appends each one to `made` as it is created (raises on failure). Outside Windows
    the links are symlinks and are listed in the worktree's `info/exclude` (shared by the main working copy and every
    worktree), including links that already existed."""
    names = (ctx.get("worktree", {}) if ctx else {}).get("link", DEFAULT_WORKTREE_LINKS)
    for name in names:
        src, dst = main / name, path / name
        if src.is_dir() and not dst.exists():
            make_link(dst, src)
            made.append(name)
    if not IS_WINDOWS:
        links = [name for name in names if is_link(path / name)]
        if links:
            _exclude_links(path, links)


def link_outside(cfg: dict, ctx: dict | None, system: str | None, main: Path, path: Path, warnings: list) -> list[str]:
    """The system's `worktree_link`: neighboring folders the code reaches by relative path (e.g. HintPath
    `..\\..\\eCommerce\\...\\bin\\x.dll`). The same relative path, from the worktree, becomes a junction to what it
    resolves to from the main working copy. They live in the demand folder (or above, at the worktree root,
    shared); `remove` of the demand's last worktree removes those in its folder."""
    made = []
    rels = (ctx or {}).get("systems", {}).get(system or "", {}).get("worktree_link", [])
    registered = load_registry()["worktrees"] if rels else []
    for rel in rels:
        src, dst = Path(os.path.normpath(main / rel)), Path(os.path.normpath(path / rel))
        if norm_path(src) == norm_path(main):
            continue  # the list applies to all of the system's repositories; a repository does not link to itself
        if not path_inside(dst, worktree_root(cfg)) or path_inside(dst, path) or path_inside(src, main):
            warnings.append(f"worktree_link {rel!r} ignored: it must leave the repository and stay inside the "
                            "worktree root")
        elif not src.is_dir():
            warnings.append(f"worktree_link {rel!r}: {src.as_posix()} does not exist; the build may not find this "
                            "dependency")
        elif any(norm_path(x["path"]) == norm_path(dst) and norm_path(x["repo"]) == norm_path(src)
                 and x["status"] == "active" and Path(x["path"]).is_dir() for x in registered):
            continue  # the demand has a worktree of that repository there: the build uses the demand's version
        elif is_link(dst) and norm_path(os.path.realpath(dst)) == norm_path(os.path.realpath(src)):
            made.append(rel)  # already created by another worktree of the demand
        elif is_link(dst):  # points elsewhere (old config, another repository) or nowhere
            warnings.append(f"worktree_link {rel!r}: {dst.as_posix()} is a junction to somewhere else; check it and "
                            f"remove it by hand so it points to {src.as_posix()}")
        elif dst.exists():
            warnings.append(f"worktree_link {rel!r}: {dst.as_posix()} already exists and is not a junction; nothing "
                            "was done")
        else:
            try:
                make_link(dst, src)
                made.append(rel)
            except (OSError, subprocess.CalledProcessError) as exc:
                warnings.append(f"worktree_link {rel!r}: failed to create the junction ({exc})")
    return made


def in_demand_folder(e: dict) -> bool:
    """Worktree in the `<root>/<demand>/<folder>` layout (recorded in the registry); old ones are
    `<root>/<folder>/<demand>`."""
    return e.get("layout") == "demanda"


def wt_folder(e: dict) -> str:
    """The repository's folder in the worktree (e.g. `App.Front`), in every layout."""
    p = Path(e["path"])
    return p.name if e.get("layout") in ("demanda", "t3") else p.parent.name
