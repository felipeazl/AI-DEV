"""Provenance of knowledge notes: the code blob each note was checked against."""

from __future__ import annotations

import json
import re
import subprocess
from datetime import date, datetime
from pathlib import Path

from aidw_core.infra.filesystem import norm_path, path_inside
from aidw_core.knowledge.notes import kb_dir, kb_list

STALE_AFTER_DAYS = 14
_BLOB_RE = re.compile(r"^[0-9a-fA-F]{4,64}$")
_HEX_RE = re.compile(r"^[0-9a-fA-F]{40,64}$")


def _git(repo: Path | str, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], input=stdin, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)


def _git_out(repo: Path | str, *args: str) -> str | None:
    proc = _git(repo, *args)
    return proc.stdout.strip() if proc.returncode == 0 else None


def parse_ref(text: str) -> dict | None:
    """`Payments:src/File.cs#3f2a1c9d0b7e` → {repo, path, blob}; blob is empty when not stamped yet."""
    if not isinstance(text, str):
        return None
    text = text.strip()
    repo, sep, rest = text.partition(":")
    if not sep or not repo or not rest:
        return None
    path, blob = rest, ""
    if "#" in rest:
        head, tail = rest.rsplit("#", 1)
        if _BLOB_RE.fullmatch(tail):
            if not head:
                return None
            path, blob = head, tail.lower()
        elif tail == "" and head:
            path = head
    if not path:
        return None
    return {"repo": repo, "path": path.replace("\\", "/"), "blob": blob}


def find_repo(ctx: dict, name: str) -> Path | None:
    """The repository of `ctx["systems"]` whose folder is `name`, case-insensitive. Two repositories may share the
    folder name: `Parent/Name` tells them apart, and the bare name raises."""
    wanted = [part.casefold() for part in name.split("/")]
    found = {norm_path(Path(raw)): Path(raw) for system in (ctx.get("systems") or {}).values()
             if isinstance(system, dict) for raw in system.get("repos", [])
             if [part.casefold() for part in Path(raw).parts[-len(wanted):]] == wanted}
    if len(found) > 1:
        options = " or ".join("/".join(repo.parts[-len(wanted) - 1:]) for repo in found.values())
        raise ValueError(f"{len(found)} repositories are named {name!r}: use {options}")
    return next(iter(found.values()), None)


def base_ref(repo: Path | str) -> str:
    """The repository's main remote branch (origin/HEAD), else its current branch, else HEAD. No fetch."""
    head = _git_out(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    return head or _git_out(repo, "rev-parse", "--abbrev-ref", "HEAD") or "HEAD"


def blob_of(repo: Path | str, ref: str, path: str) -> str:
    """`git rev-parse <ref>:<path>`; empty when the ref or the path does not exist."""
    return _git_out(repo, "rev-parse", "--verify", "-q", f"{ref}:{path}") or ""


def _batch_blobs(repo: Path, ref: str, paths: list[str]) -> dict[str, str] | None:
    """Resolves all `paths` of one repository in a single `git cat-file --batch-check` process."""
    unique = list(dict.fromkeys(paths))
    if not unique:
        return {}
    stdin = "".join(f"{ref}:{path}\n" for path in unique)
    proc = _git(repo, "cat-file", "--batch-check", stdin=stdin)
    if proc.returncode != 0:
        return None
    lines = proc.stdout.splitlines()
    if len(lines) != len(unique):
        return None
    blobs: dict[str, str] = {}
    for path, line in zip(unique, lines):
        parts = line.split()
        if len(parts) >= 2 and parts[1] != "missing" and _HEX_RE.fullmatch(parts[0]):
            blobs[path] = parts[0]
    return blobs


def _as_date(value: date | datetime | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _updated(meta: dict) -> date | None:
    stamp = str(meta.get("atualizado", ""))
    try:
        return date.fromisoformat(stamp) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", stamp) else None
    except ValueError:
        return None


def _resolve(ctx: dict, refs: list[dict], strict: bool = False) -> dict[str, dict[str, str] | None]:
    """Blobs on the main branch for every reference, by repository (one process each); None: no repository here, or
    an ambiguous name (an error when `strict`)."""
    paths: dict[str, list[str]] = {}
    for ref in refs:
        paths.setdefault(ref["repo"].casefold(), []).append(ref["path"])
    found: dict[str, dict[str, str] | None] = {}
    for key, wanted in paths.items():
        try:
            repo = find_repo(ctx, key)
        except ValueError:
            if strict:
                raise
            repo = None
        found[key] = _batch_blobs(repo, base_ref(repo), wanted) if repo is not None and repo.is_dir() else None
    return found


def _status(ref: dict | None, blobs: dict[str, str] | None, recent: bool) -> tuple[str, str]:
    if not ref or blobs is None:
        return "unknown", ""
    full = blobs.get(ref["path"], "")
    if not ref["blob"]:
        return "unknown", full[:12]
    if not full:
        return "missing", ""
    if full.startswith(ref["blob"]):
        return "current", full[:12]
    return ("unmerged" if recent else "changed"), full[:12]


def check_notes(ctx: dict, notes: list[dict], today: date | datetime | str) -> list[list[dict]]:
    """For each note, its `codigo` references with their status against the main branch of the repository."""
    when = _as_date(today)
    parsed = [[(raw, parse_ref(raw)) for raw in kb_list(note.get("meta", {}), "codigo")] for note in notes]
    blobs = _resolve(ctx, [ref for refs in parsed for _, ref in refs if ref])
    result = []
    for note, refs in zip(notes, parsed):
        updated = _updated(note.get("meta", {}))
        recent = updated is not None and 0 <= (when - updated).days < STALE_AFTER_DAYS
        rows = []
        for raw, ref in refs:
            status, current = _status(ref, blobs.get(ref["repo"].casefold()) if ref else None, recent)
            rows.append({"ref": raw, "status": status, "current": current})
        result.append(rows)
    return result


def check_note(ctx: dict, note: dict, today: date | datetime | str) -> list[dict]:
    return check_notes(ctx, [note], today)[0]


def _note_file(ctx: dict, path: str | Path) -> Path:
    base = kb_dir(ctx)
    if base is None:
        raise ValueError("knowledge base directory is not configured")
    base = Path(base)
    text = str(path)
    candidate = Path(text)
    if (candidate.is_absolute() or text.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", text)
            or ".." in Path(text.replace("\\", "/")).parts):
        raise ValueError(f"refused note path {text!r}: must be relative to the knowledge base, without '..'")
    full = (base / candidate).resolve()
    if not path_inside(full, base.resolve()) or not full.is_file():
        raise ValueError(f"refused note path {text!r}: does not exist in the knowledge base")
    return full


def _stamp_line(refs: list[str], newline: str) -> str:
    return "codigo: " + json.dumps(refs, ensure_ascii=False) + newline


def _write_codigo(raw: bytes, refs: list[str]) -> bytes:
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw[3:].decode("utf-8") if bom else raw.decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    line_text = _stamp_line(refs, newline)

    if lines and lines[0].rstrip("\r\n") == "---":
        close = next((i for i in range(1, len(lines)) if lines[i].rstrip("\r\n") == "---"), None)
        if close is not None:
            key = next((i for i in range(1, close) if re.match(r"^codigo\s*:", lines[i].rstrip("\r\n"))), None)
            if key is not None:
                ending = lines[key][len(lines[key].rstrip("\r\n")):] or newline
                end = key + 1
                while end < close and re.match(r"^[ \t]+-\s", lines[end]):
                    end += 1
                lines[key:end] = [_stamp_line(refs, ending)]
            else:
                if lines[close - 1] and not lines[close - 1].endswith(("\n", "\r")):
                    lines[close - 1] += newline
                lines.insert(close, line_text)
            text = "".join(lines)
        else:
            text = f"---{newline}{line_text}---{newline}" + text
    else:
        text = f"---{newline}{line_text}---{newline}" + text

    data = text.encode("utf-8")
    return b"\xef\xbb\xbf" + data if bom else data


def stamp(note_path: str | Path, refs: list[str], ctx: dict) -> list[str]:
    """Writes or updates only the `codigo` frontmatter line of a note, preserving every other byte. A reference
    that does not exist on the main branch is refused and nothing is written."""
    note = _note_file(ctx, note_path)
    parsed = []
    for item in refs:
        ref = parse_ref(item)
        if not ref or ref["path"].startswith("/") or ".." in ref["path"].split("/"):
            raise ValueError(f"invalid code reference {item!r}: use <repository>:<path inside it>")
        parsed.append(ref)
    if not parsed:
        raise ValueError("no code reference to stamp")
    blobs = _resolve(ctx, parsed, strict=True)
    stamped: list[str] = []
    for ref in parsed:
        known = blobs[ref["repo"].casefold()]
        if known is None:
            raise ValueError(f"repository {ref['repo']!r} is not in the context or not on this machine")
        full = known.get(ref["path"])
        if not full:
            raise ValueError(f"{ref['repo']}:{ref['path']} does not exist on the repository's main branch "
                             "(not merged yet, or not fetched)")
        stamped.append(f"{ref['repo']}:{ref['path']}#{full[:12]}")
    note.write_bytes(_write_codigo(note.read_bytes(), stamped))
    return stamped


def affected(notes, repo: Path | str, paths) -> dict[str, list[str]]:
    """{note key: [<repo>:<path>]} of the notes that cite any of `paths` of the repository (its folder, or name)."""
    changed = {str(p).replace("\\", "/") for p in paths}
    folder = [part.casefold() for part in Path(repo).parts]
    found: dict[str, list[str]] = {}
    for note in notes.values() if isinstance(notes, dict) else notes:
        for raw in kb_list(note.get("meta", {}), "codigo"):
            ref = parse_ref(raw)
            if not ref or ref["path"] not in changed:
                continue
            wanted = [part.casefold() for part in ref["repo"].split("/")]
            if folder[-len(wanted):] == wanted:
                found.setdefault(note["key"], []).append(f"{ref['repo']}:{ref['path']}")
    return dict(sorted(found.items()))
