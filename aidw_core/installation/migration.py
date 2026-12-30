"""AiDW migration."""

from __future__ import annotations

import tomllib
import sys
import re
import os
import json
import io
import contextlib
from pathlib import Path

from aidw_core.config.base import load_toml
from aidw_core.config.context_data import expand_vars, list_contexts, path_vars
from aidw_core.config.serialization import toml_value
from aidw_core.infra.filesystem import write_json_atomic
from aidw_core.execution.metrics import NO_STEP, ORCH_METRICS
from aidw_core.config.paths import (
    CODEX_HOOKS_FILE,
    CODEX_PROFILE,
    CONFIG_FILE,
    CONTEXTS_DIR,
    GUARD_SCRIPT,
    ROOT,
)
from aidw_core.config.defaults import (
    DEFAULT_AGENTS,
    METRICS_LEVEL_RE,
    MIGRATE_ARTIFACTS,
    MIGRATE_DIRS,
    MIGRATE_FILES,
    MIGRATE_LATE_ROLES,
    MIGRATE_REMOVED_ROLES,
    MIGRATE_SKILLS,
    MIGRATE_STEPS,
    MIGRATE_WORKFLOWS,
    is_generated,
)
from aidw_core.infra.report import heading, rel


def is_aidw_hook_group(g: dict) -> bool:
    return any(GUARD_SCRIPT.name in str(h.get("command", "")) for h in g.get("hooks", []))


def remove_codex_hooks(data: dict) -> dict:
    """Removes from hooks.json the groups that old AiDW installs added (the user's own stay; `migrate`)."""
    hooks = data.setdefault("hooks", {})
    for event in list(hooks):
        hooks[event] = [g for g in hooks[event] if not is_aidw_hook_group(g)]
        if not hooks[event]:
            hooks.pop(event)
    if not hooks:
        data.pop("hooks")
    return data


class Migration:
    """Collects (and, with `apply`, makes) the changes; each one is printed as `[kind] path: what`."""

    def __init__(self, apply: bool) -> None:
        self.apply = apply
        self.changes: list[tuple[str, str, str]] = []

    def note(self, kind: str, path: Path, what: str) -> None:
        self.changes.append((kind, rel(path), what))
        print(f"  [{kind}] {rel(path)}: {what}")

    def read(self, path: Path) -> str | None:
        """The text of a file to rewrite; a file that is not UTF-8 is left alone (rewriting it would lose bytes)."""
        try:
            return path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            self.note("skipped", path, "not UTF-8: left as it is")
            return None

    def write(self, path: Path, old: str, new: str, kind: str, what: str) -> None:
        if old == new:
            return
        self.note(kind, path, what)
        if self.apply:
            path.write_text(new, encoding="utf-8", newline="\n")

    def rename(self, src: Path, dst: Path, kind: str) -> bool:
        if dst.exists():
            self.note("conflict", src, f"{dst.name} already exists: kept both, merge them by hand")
            return False
        self.note(kind, src, f"{src.name} → {dst.name}")
        if self.apply:
            os.replace(src, dst)
        return True


def replace_quoted(text: str, names: dict[str, str], line_re: re.Pattern) -> tuple[str, list[str]]:
    """`"old"` → `"new"` on the lines that match `line_re`; returns the pairs changed."""
    pairs: list[str] = []

    def fix(line: str) -> str:
        if not line_re.match(line):
            return line
        for old, new in names.items():
            if f'"{old}"' in line:
                line = line.replace(f'"{old}"', f'"{new}"')
                pairs.append(f"{old} → {new}")
        return line
    return "".join(fix(x) for x in text.splitlines(keepends=True)), pairs


SKILL_LIST_RE = re.compile(r"(?ms)^[ \t]*(?:skills|preload)[ \t]*=[ \t]*\[.*?\]")


def replace_skill_names(text: str) -> tuple[str, list[str]]:
    """Old core skill names in the `skills`/`preload` arrays (one line or several) → the new ones."""
    pairs: list[str] = []

    def fix(match: re.Match) -> str:
        block = match.group(0)
        for old, new in MIGRATE_SKILLS.items():
            if f'"{old}"' in block:
                block = block.replace(f'"{old}"', f'"{new}"')
                pairs.append(f"{old} → {new}")
        return block
    return SKILL_LIST_RE.sub(fix, text), pairs


def migrate_config(m: Migration) -> None:
    """aidw.config.toml: the roles removed in flow v3 go, the planner and the explorer come with the default when the
    config lists its agents without them, and the old core skill names become the new ones. The comments stay."""
    if not CONFIG_FILE.exists():
        return
    text = CONFIG_FILE.read_text(encoding="utf-8")
    new = text
    for role in MIGRATE_REMOVED_ROLES:
        new, n = re.subn(rf"(?ms)^\[agents\.{re.escape(role)}\][^\n]*\n.*?(?=^\[|\Z)", "", new)
        if n:
            m.note("config", CONFIG_FILE, f"[agents.{role}] removed (role removed in flow v3)")
    new, pairs = replace_skill_names(new)
    for pair in dict.fromkeys(pairs):
        m.note("config", CONFIG_FILE, f"skill {pair}")
    if re.search(r"(?m)^\[agents\.", new):
        for role in MIGRATE_LATE_ROLES:
            if not re.search(rf"(?m)^\[agents\.{role}\]", new):
                block = [f"[agents.{role}]", *[f"{k} = {toml_value(v)}" for k, v in DEFAULT_AGENTS[role].items()
                                                if k != "tier"]]
                new = new.rstrip("\n") + "\n\n" + "\n".join(block) + "\n"
                m.note("config", CONFIG_FILE, f"[agents.{role}] added with the default (role added after this config)")
    if new != text and m.apply:
        backup = CONFIG_FILE.with_name(f"{CONFIG_FILE.name}.before-migrate.bak")
        number = 2
        while backup.exists():
            backup = CONFIG_FILE.with_name(f"{CONFIG_FILE.name}.before-migrate-{number}.bak")
            number += 1
        backup.write_text(text, encoding="utf-8", newline="\n")
        m.note("backup", backup, f"copy of {CONFIG_FILE.name} before removed roles")
        CONFIG_FILE.write_text(new, encoding="utf-8", newline="\n")


def migrate_context(m: Migration, d: Path) -> None:
    """contexts/<name>: old workflow names in [workflows.by_type] and in workflows/*.yaml, old core skill names."""
    toml = d / "context.toml"
    text = toml.read_text(encoding="utf-8")
    lines, section, pairs = text.splitlines(keepends=True), "", []
    for i, line in enumerate(lines):
        if line.lstrip().startswith("["):
            section = line.split("#")[0].strip()
            continue
        if (section == "[workflows]" and line.lstrip().startswith("by_type")) or section == "[workflows.by_type]":
            fixed, found = replace_quoted(line, MIGRATE_WORKFLOWS, re.compile(r"\s*[^#\s]"))
            lines[i] = fixed
            pairs += found
    new = "".join(lines)
    new, skill_pairs = replace_skill_names(new)
    for pair in dict.fromkeys(pairs):
        m.note("context", toml, f"workflow {pair}")
    for pair in dict.fromkeys(skill_pairs):
        m.note("context", toml, f"skill {pair}")
    if new != text and m.apply:
        toml.write_text(new, encoding="utf-8", newline="\n")
    for old, name in MIGRATE_WORKFLOWS.items():
        f = d / "workflows" / f"{old}.yaml"
        if not f.is_file():
            continue
        body = f.read_text(encoding="utf-8")
        fixed = re.sub(rf"(?m)^name:\s*{re.escape(old)}\s*$", f"name: {name}", body)
        m.write(f, body, fixed, "context", f"workflow name: {old} → {name}")
        m.rename(f, f.with_name(f"{name}.yaml"), "context")


def migrate_metrics(m: Migration, f: Path) -> None:
    """metrics.md from before flow v3: the Level column goes (header, separator and every row)."""
    text = m.read(f)
    if text is None or not METRICS_LEVEL_RE.search(text):
        return
    out, width = [], 0
    for line in text.splitlines(keepends=True):
        cells = line.rstrip("\r\n").strip().strip("|").split("|") if line.lstrip().startswith("|") else []
        if cells and not width and re.match(r"\s*(?:Date|Data)\s*$", cells[0], re.I):
            width = len(cells)
        if cells and width and len(cells) == width:
            line = "|" + "|".join(cells[:2] + cells[3:]) + "|" + line[len(line.rstrip("\r\n")):]
        out.append(line)
    m.write(f, text, "".join(out), "metrics", "Level column removed")


def migrate_references(m: Migration, folder: Path, renamed: dict[str, str]) -> None:
    """The demand's own artifacts name each other (a task file names `plano-<id>.md`): the exact old names of what
    was just renamed become the new ones, in every .md of the folder. Nothing else in the text changes."""
    if not renamed:
        return
    names = sorted(renamed, key=len, reverse=True)
    pattern = re.compile(r"(?<![\w-])(%s)(?![\w-])" % "|".join(re.escape(n) for n in names))
    for f in sorted(folder.glob("*.md")):  # in a dry run they still have the old names
        text = m.read(f)
        if text is None:
            continue
        new, count = pattern.subn(lambda x: renamed[x.group(1)], text)
        if count:
            m.write(f, text, new, "reference", f"{count} reference(s) to renamed files updated")


def migrate_demand(m: Migration, folder: Path) -> None:
    """A demand folder: old artifact, file and folder names; old steps in demand.json; the old Level column of
    metrics.md and SEM_ETAPA of the orchestrator metrics."""
    renamed: dict[str, str] = {}
    for old, new in MIGRATE_DIRS.items():
        if (folder / old).is_dir() and m.rename(folder / old, folder / new, "folder"):
            renamed[old] = new
    for old, new in MIGRATE_FILES.items():
        if (folder / old).is_file() and m.rename(folder / old, folder / new, "file"):
            renamed[old] = new
    for f in sorted(folder.glob("*.md")):
        for old, new in MIGRATE_ARTIFACTS:
            if f.name.startswith(old):
                if m.rename(f, folder / (new + f.name[len(old):]), "artifact"):
                    renamed[f.name] = new + f.name[len(old):]
                break
    migrate_references(m, folder, renamed)
    # read under the old name when only a dry run left it there
    metrics = next((x for x in (folder / "metrics.md", folder / "metricas.md") if x.is_file()), None)
    if metrics:
        migrate_metrics(m, metrics)
    orch = next((x for x in (folder / ORCH_METRICS, folder / "metricas-orquestrador.md") if x.is_file()), None)
    if orch and (text := m.read(orch)) is not None:
        m.write(orch, text, re.sub(r"(?m)^\|\s*SEM_ETAPA\s*\|", f"| {NO_STEP} |", text), "metrics",
                f"SEM_ETAPA → {NO_STEP}")
    f = folder / "demand.json"
    if not f.is_file():
        return
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        m.note("skipped", f, "unreadable JSON")
        return
    what = []
    if data.get("step") in MIGRATE_STEPS:
        what.append(f"step {data['step']} → {MIGRATE_STEPS[data['step']]}")
        data["step"] = MIGRATE_STEPS[data["step"]]
    for h in data.get("history") or []:
        if isinstance(h, dict) and h.get("step") in MIGRATE_STEPS:
            what.append(f"history step {h['step']} → {MIGRATE_STEPS[h['step']]}")
            h["step"] = MIGRATE_STEPS[h["step"]]
    if "mode" in data:
        what.append("session mode removed (dropped in flow v3)")
        data.pop("mode")
    for item in dict.fromkeys(what):
        m.note("demand", f, item)
    if what and m.apply:
        write_json_atomic(f, data)


def migrate_codex(m: Migration) -> None:
    """Old Codex installs put the `aidw` profile and the AiDW hooks into Codex; today's install is only agents and
    skills. The profile (an AiDW file) goes, and so do the AiDW groups in hooks.json (the user's own stay)."""
    if CODEX_PROFILE.is_file() and is_generated(CODEX_PROFILE.read_text(encoding="utf-8", errors="replace")):
        m.note("codex", CODEX_PROFILE, "old AiDW profile removed")
        if m.apply:
            CODEX_PROFILE.unlink()
    if not CODEX_HOOKS_FILE.is_file():
        return
    try:
        data = json.loads(CODEX_HOOKS_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        m.note("skipped", CODEX_HOOKS_FILE, "not valid JSON; remove the AiDW hooks by hand, if any")
        return
    if not any(is_aidw_hook_group(g) for gs in data.get("hooks", {}).values() for g in gs):
        return
    m.note("codex", CODEX_HOOKS_FILE, "old AiDW hooks removed")
    if not m.apply:
        return
    data = remove_codex_hooks(data)
    if data:
        CODEX_HOOKS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    else:
        CODEX_HOOKS_FILE.unlink()


def migrate_all(m: Migration) -> None:
    """Collects all migration changes, optionally writing them through `m`."""
    migrate_config(m)
    states = [ROOT / "state"]
    for name in list_contexts():
        d = CONTEXTS_DIR / name
        migrate_context(m, d)
        try:
            raw = expand_vars(load_toml(d / "context.toml"), path_vars(d))
        except (OSError, tomllib.TOMLDecodeError) as e:
            m.note("skipped", d / "context.toml", f"unreadable TOML ({e})")
            continue
        states.append(ROOT / raw.get("state_dir", "state"))
    for sd in dict.fromkeys(p.resolve() for p in states):
        if sd.is_dir():
            for folder in sorted(x for x in sd.iterdir() if x.is_dir() and not x.name.startswith(".")):
                migrate_demand(m, folder)
    migrate_codex(m)


def migrate_command(apply: bool, as_json: bool = False) -> int:
    """Rewrites the old names in aidw.config.toml, in every context (context.toml, workflows/) and in every demand
    folder of their state dirs, and removes the Codex leftovers of old installs. Idempotent."""
    out = io.StringIO()
    preflight_output = ""
    blocked = False
    if apply:
        preflight = Migration(False)
        with contextlib.redirect_stdout(io.StringIO()) as scan:
            migrate_all(preflight)
        preflight_output = scan.getvalue()
        if any(kind == "conflict" for kind, _, _ in preflight.changes):
            m = preflight
            blocked = True
        else:
            m = Migration(True)
    else:
        m = Migration(False)
    with contextlib.redirect_stdout(out if as_json else sys.stdout):
        heading("Migration of old names" + ("" if apply else " (dry run: nothing is written; --apply writes)"))
        if blocked:
            print(preflight_output, end="")
        else:
            migrate_all(m)
        conflicts = sum(1 for c in m.changes if c[0] in ("conflict", "skipped"))
        done = len(m.changes) - conflicts
        if not m.changes:
            print("  nothing to migrate: every name is current")
        else:
            print(f"\n{done} change(s) {'made' if apply else 'to make'}"
                  + (f", {conflicts} to settle by hand" if conflicts else "")
                  + ("" if apply else " — run `python aidw.py migrate --apply` to write them"))
        if blocked:
            print("  migration blocked: settle the naming conflict(s) above before --apply; no files were changed")
    if as_json:
        print(json.dumps({"ok": not blocked, "apply": apply,
                          **({"error": "conflicts: settle them before --apply; no files were changed"} if blocked else {}),
                          "changes": [{"kind": k, "path": p, "what": w} for k, p, w in m.changes]},
                         ensure_ascii=False, indent=2))
    return 1 if blocked else 0
