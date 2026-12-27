"""Create and verify migration backups, restore changes and guard source removal."""

from __future__ import annotations

from pathlib import Path
import hashlib
import shutil

from aidw_core.infra.filesystem import is_link, path_inside, write_json_atomic
from aidw_core.workspace.git import git_out, git_proc
from aidw_core.workspace.migration_integrity import patch_bytes, staged_patch_bytes, snapshot
from aidw_core.workspace.worktree_layout import wt_folder


def changed_files(path: Path | str, links: list[str] | tuple = ()) -> list[str]:
    return snapshot(Path(path), links)["files"]


def _verify_backup(m: dict) -> None:
    proof = m.get("integrity")
    if not isinstance(proof, dict) or not {"contents", "files", "untracked", "untracked_hashes",
                                            "patch_sha256", "staged_patch_sha256", "index_sha256"} <= proof.keys():
        raise OSError("Backup has no integrity evidence; preserve both worktrees and review the migration manually")
    folder = Path(m["backup"])
    patch = folder / "changes.patch"
    if is_link(patch) or hashlib.sha256(patch.read_bytes()).hexdigest() != proof["patch_sha256"]:
        raise OSError("Migration patch differs from the backup manifest")
    staged = folder / "staged.patch"
    if is_link(staged) or hashlib.sha256(staged.read_bytes()).hexdigest() != proof["staged_patch_sha256"]:
        raise OSError("Staged migration patch differs from the backup manifest")
    if m["untracked"] != proof["untracked"] or m["files"] != proof["files"]:
        raise OSError("Migration manifest paths changed")
    for name in proof["untracked"]:
        src = folder / "untracked" / name
        if not path_inside(src.resolve(), folder.resolve()) or is_link(src):
            raise OSError(f"Unsafe untracked backup: {name}")
        with src.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != proof["untracked_hashes"].get(name):
            raise OSError(f"Untracked backup differs from manifest: {name}")


def migration_backup(e: dict, folder: Path) -> tuple[dict | None, str]:
    path = Path(e["path"])
    head = git_out(path, "rev-parse", "HEAD")
    branch = git_out(path, "rev-parse", "--abbrev-ref", "HEAD") or ""
    if not head or branch in ("", "HEAD"):
        return None, f"{path.as_posix()} is not on a branch (HEAD {head or '?'}); not migrated"
    links = list(e.get("links", []))
    try:
        proof = snapshot(path, links)
        patch = patch_bytes(path)
        staged_patch = staged_patch_bytes(path)
        folder.mkdir(parents=True, exist_ok=False)
        (folder / "changes.patch").write_bytes(patch)
        (folder / "staged.patch").write_bytes(staged_patch)
        for name in proof["untracked"]:
            dst = folder / "untracked" / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path / name, dst)
        manifest = {"repo": e["repo"], "old_path": e["path"], "folder": wt_folder(e),
                    "branch": branch, "head": head, "links": links, "base": e.get("base"),
                    "backup": folder.as_posix(), "untracked": proof["untracked"], "files": proof["files"],
                    "patch_bytes": len(patch), "status": "pending", "integrity": proof}
        _verify_backup(manifest)
        if proof["files"] and not (patch or staged_patch or proof["untracked"]):
            raise OSError("Empty backup for a dirty worktree")
        write_json_atomic(folder / "manifest.json", manifest)
        return manifest, ""
    except OSError as exc:
        return None, f"Backup failed for {path}: {exc}"


def migration_restore(wt: Path, m: dict) -> str:
    """Applies a migration backup to the new T3 worktree; returns an error, or "" when its changes match the backup."""
    branch = git_out(wt, "rev-parse", "--abbrev-ref", "HEAD")
    head = git_out(wt, "rev-parse", "HEAD")
    if branch != m["branch"] or head != m["head"]:
        return (f"the T3 worktree is on {branch} {str(head)[:8]}, not on {m['branch']} {m['head'][:8]} as the old "
                "worktree was")
    try:
        _verify_backup(m)
        expected = m["integrity"]
        current = snapshot(wt, m["links"])
        if current == expected:
            return ""
        if current["files"]:
            return "The T3 worktree already has different changes; nothing was applied"
        folder = Path(m["backup"])
        if (folder / "staged.patch").stat().st_size:
            proc = git_proc(wt, "apply", "--index", "--binary", str(folder / "staged.patch"))
            if proc.returncode:
                return f"git apply --index failed: {(proc.stderr or proc.stdout).strip()[-300:]}"
        if m["patch_bytes"]:
            proc = git_proc(wt, "apply", "--binary", str(folder / "changes.patch"))
            if proc.returncode:
                return f"git apply failed: {(proc.stderr or proc.stdout).strip()[-300:]}"
        for name in m["untracked"]:
            dst = wt / name
            if not path_inside(dst.resolve(), wt.resolve()) or is_link(dst):
                return f"Unsafe untracked destination: {name}"
            dst.parent.mkdir(parents=True, exist_ok=True)
            src = folder / "untracked" / name
            with src.open("rb") as source, dst.open("xb") as target:
                shutil.copyfileobj(source, target)
            shutil.copystat(src, dst)
        if snapshot(wt, m["links"]) != expected:
            return "Restored content differs from the backup; keep both worktrees"
    except OSError as exc:
        return f"Migration verification failed: {exc}"
    return ""


def _check_migration_removal(m: dict, wt: Path, links: list[str]) -> str:
    try:
        _verify_backup(m)
        if (git_out(wt, "rev-parse", "--abbrev-ref", "HEAD") != m["branch"]
                or git_out(wt, "rev-parse", "HEAD") != m["head"]
                or snapshot(wt, links) != m["integrity"]):
            return "Destination differs from the migration backup"
        old = Path(m["old_path"])
        if (git_out(old, "rev-parse", "HEAD") != m["head"]
                or snapshot(old, m["links"]) != m["integrity"]):
            return "Original worktree changed after backup"
    except OSError as exc:
        return f"Migration verification failed: {exc}"
    return ""
