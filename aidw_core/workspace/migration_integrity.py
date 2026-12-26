"""Evidence used to verify a worktree migration before removing its source."""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
from pathlib import Path

from aidw_core.infra.filesystem import is_link


def _git(path: Path, *args: str) -> bytes:
    try:
        result = subprocess.run(["git", "-C", str(path), *args], capture_output=True, timeout=600)
    except (subprocess.SubprocessError, OSError) as exc:
        raise OSError(f"git {args[0]} failed") from exc
    if result.returncode:
        raise OSError(f"git {args[0]} failed: {result.stderr.decode('utf-8', errors='replace')[-200:]}")
    return result.stdout


def patch_bytes(path: Path) -> bytes:
    return _git(path, "diff", "--binary", "--no-renames", "--no-ext-diff", "--no-color", "--no-textconv")


def staged_patch_bytes(path: Path) -> bytes:
    return _git(path, "diff", "--cached", "HEAD", "--binary", "--no-renames", "--no-ext-diff", "--no-color", "--no-textconv")


def snapshot(path: Path, links=()) -> dict:
    path = Path(path)
    if _git(path, "ls-files", "--unmerged", "-z"):
        raise OSError("Unmerged index cannot be migrated")
    excluded = []
    for name in links:
        link = path / name
        if is_link(link):
            excluded.append(Path(name))

    def included(name):
        rel = Path(name)
        return not any(rel == link or link in rel.parents for link in excluded)

    def decode(raw):
        try:
            return raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise OSError("Git returned a non-UTF-8 path") from exc

    status = _git(path, "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames")
    files = []
    for item in status.split(b"\0"):
        if item:
            if len(item) < 4 or item[2:3] != b" ":
                raise OSError("Invalid git status output")
            if item[:2] == b" A":
                raise OSError("Cannot migrate intent-to-add entries; stage or unstage them first")
            name = decode(item[3:])
            if included(name):
                files.append(name)
    raw = _git(path, "ls-files", "--others", "--exclude-standard", "-z")
    untracked = sorted(decode(item) for item in raw.split(b"\0") if item and included(decode(item)))
    hashes = {}
    for name in untracked:
        src = path / name
        for component in (src, *src.parents):
            if component == path:
                break
            if is_link(component):
                raise OSError(f"Untracked link cannot be backed up: {name}")
        if not src.is_file():
            raise OSError(f"Untracked file cannot be read: {name}")
    contents = {}
    for name in sorted(set(files) | set(untracked)):
        src = path / name
        try:
            info = src.lstat()
        except FileNotFoundError:
            contents[name] = {"type": "deleted"}
            continue
        if stat.S_ISLNK(info.st_mode):
            contents[name] = {"type": "symlink", "target": os.readlink(src)}
        elif stat.S_ISREG(info.st_mode):
            with src.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            contents[name] = {"type": "file", "sha256": digest,
                              "executable": bool(info.st_mode & 0o111)}
            if name in untracked:
                hashes[name] = digest
        else:
            raise OSError(f"Unsupported changed file type: {name}")
    if hashes.keys() != set(untracked):
        raise OSError("Untracked files changed during verification")
    staged = _git(path, "diff", "--cached", "--raw", "--no-abbrev", "--no-renames", "-z", "HEAD")
    return {"files": sorted(files), "untracked": untracked,
            "index_sha256": hashlib.sha256(staged).hexdigest(),
            "patch_sha256": hashlib.sha256(patch_bytes(path)).hexdigest(),
            "staged_patch_sha256": hashlib.sha256(staged_patch_bytes(path)).hexdigest(), "untracked_hashes": hashes,
            "contents": contents}
