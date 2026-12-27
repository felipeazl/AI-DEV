"""Helpers for reading Markdown tables and durations."""

import re
import unicodedata


def md_table(text: str) -> list[dict[str, str]]:
    """The rows of the first Markdown table of `text`, as {lowercased header: cell}."""
    rows, header = [], None
    for line in text.replace("\r\n", "\n").split("\n"):
        if not line.startswith("|"):
            if header:
                break
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if header is None:
            header = [c.lower() for c in cells]
        elif not set("".join(cells)) <= set("-: "):
            rows.append(dict(zip(header, cells)))
    return rows


def cell(row: dict[str, str], *names: str) -> str:
    return next((row[n] for n in names if n in row), "")


def seconds(text: str) -> int:
    m = re.search(r"(\d+)\s*s\b", text)
    return int(m.group(1)) if m else 0


def kb_frontmatter(text: str) -> tuple[dict, str]:
    """Simple YAML frontmatter: `key: value`, lists `[a, b]` or as a block (`  - a`, as Obsidian writes them)."""
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    meta: dict = {}
    current = None
    for line in text[4:end].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.lstrip().startswith("- ") and current is not None:
            if not isinstance(meta.get(current), list):
                meta[current] = []
            meta[current].append(line.lstrip()[2:].strip().strip("'\""))
            continue
        key, sep, value = line.partition(":")
        if not sep:
            continue
        current, value = key.strip(), value.strip()
        if value.startswith("[") and value.endswith("]"):
            meta[current] = [v.strip().strip("'\"") for v in value[1:-1].split(",") if v.strip()]
        else:
            meta[current] = value.strip("'\"") if value else []
    return meta, text[end + 4:].lstrip("-").lstrip("\n")


def kb_key(target: str) -> str:
    """`[[sistemas/payments-api.md]]` → `payments-api`: Obsidian finds the note by its name, in any folder."""
    name = target.strip().replace("\\", "/").split("/")[-1]
    return (name[:-3] if name.lower().endswith(".md") else name).strip().lower()


def kb_norm(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


def md_section(text: str, heading: re.Pattern) -> str:
    """The body of the `## …` section that matches `heading`, up to the next `## ` (or the end)."""
    m = heading.search(text)
    if not m:
        return ""
    rest = text[m.end():]
    nxt = re.search(r"^##\s", rest, re.M)
    return (rest[:nxt.start()] if nxt else rest).strip()


