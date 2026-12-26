"""AiDW kb commands."""

from __future__ import annotations

import re
import json
import argparse
from pathlib import Path
from datetime import date

from aidw_core.config.context_data import load_context, state_dir
from aidw_core.knowledge import provenance
from aidw_core.knowledge.notes import (
    KB_COLORS, KB_CPF_RE, KB_MAX_LINES, KB_NEEDS_KEYWORDS, KB_NEEDS_SOURCE, KB_SECRET_RE, KB_SPECIAL,
    KB_STALE_DAYS, KB_TYPES, kb_brief, kb_dir, kb_find, kb_index, kb_index_text, kb_list, kb_load,
    kb_search,
)
from aidw_core.knowledge.markdown import cell, md_section, md_table, seconds
from aidw_core.execution.metrics import ORCH_METRICS
from aidw_core.config.defaults import (
    artifact_kind,
)
from aidw_core.infra.redact import redact
from aidw_core.infra.report import Report, rel
from aidw_core.workspace.demands import load_demand
from aidw_core.workspace.git import git_proc


# type → folder where the note lives (the order is the index's)
def obsidian_config(kb_rel: str, ignore: list[str]) -> dict[str, dict]:
    """graph.json (one color per note type, plus policies and guides; index and READMEs left out) and app.json
    (short `[[name]]` links, excluded folders) of the vault in the context folder."""
    groups = [{"query": f"path:{kb_rel}/{folder}", "color": {"a": 1, "rgb": KB_COLORS[tipo]}}
              for tipo, folder in KB_TYPES.items()]
    groups += [{"query": "path:policies", "color": {"a": 1, "rgb": 12597547}},
               {"query": "path:agents OR path:skills", "color": {"a": 1, "rgb": 7701657}},
               {"query": "path:shared OR path:reference", "color": {"a": 1, "rgb": 11184810}}]
    return {"graph.json": {"search": "-file:index -file:README", "showOrphans": True, "colorGroups": groups,
                           "collapse-color-groups": False, "nodeSizeMultiplier": 1.2, "repelStrength": 12,
                           "linkDistance": 220},
            "app.json": {"newLinkFormat": "shortest", "useMarkdownLinks": False, "alwaysUpdateLinks": True,
                         "userIgnoreFilters": ignore}}


def _codigo_error(raw: object) -> str:
    """Why a `codigo` entry is malformed ("" when valid): `<repository>:<path>#<blob>` inside the repository."""
    if not isinstance(raw, str):
        return "use <repository>:<path>#<blob>"
    ref = provenance.parse_ref(raw)
    if ref is None:
        return "use <repository>:<path>#<blob>"
    if ref["path"].startswith("/") or ".." in ref["path"].split("/"):
        return "path must be relative to the repository, without '..'"
    return ""


def kb_check(ctx: dict | None) -> dict:
    base = kb_dir(ctx)
    if base is None:
        return {"ok": True, "errors": [], "warnings": [], "notes": 0}
    if not base.is_dir():
        return {"ok": False, "errors": [f"[knowledge] dir points to {rel(base)}, which does not exist"], "warnings": [],
                "notes": 0}
    notes, dups = kb_load(base)
    errors = [f"repeated name {k!r}: {', '.join(paths)} (the [[link]] becomes ambiguous)" for k, paths in dups.items()]
    warnings: list[str] = []
    systems = set(ctx.get("systems", {}))
    outside = kb_outside(ctx)
    for key in sorted(set(notes) & set(outside) - KB_SPECIAL):
        warnings.append(f"{notes[key]['rel']}: the name {key!r} also exists in {', '.join(outside[key])} — with the "
                        "vault in the context folder the [[link]] becomes ambiguous in Obsidian; rename the note")
    index = base / "index.md"
    if index.is_file() and index.read_text(encoding="utf-8").replace("\r\n", "\n") != kb_index_text(ctx, notes):
        warnings.append("index.md out of date: run `aidw.py kb index`")
    for n in notes.values():
        if n["key"] in KB_SPECIAL:
            continue
        where, meta = n["rel"], n["meta"]
        tipo = meta.get("tipo")
        if tipo not in KB_TYPES:
            errors.append(f"{where}: invalid `tipo` {tipo!r} (use: {', '.join(KB_TYPES)})")
        elif n["rel"].split("/")[0] != KB_TYPES[tipo]:
            warnings.append(f"{where}: tipo {tipo!r} lives in {KB_TYPES[tipo]}/")
        if not meta.get("resumo"):
            errors.append(f"{where}: `resumo` is missing (one line)")
        if tipo in KB_NEEDS_SOURCE and not kb_list(meta, "fontes"):
            errors.append(f"{where}: `fontes` is missing (where the fact came from)")
        if tipo in KB_NEEDS_KEYWORDS and not kb_list(meta, "palavras-chave"):
            warnings.append(f"{where}: `palavras-chave` is missing (identifiers, config keys, routes, tables and "
                            "synonyms someone would type to find this note)")
        codigo = kb_list(meta, "codigo")
        codigo_ok = bool(codigo)
        for raw in codigo:
            problem = _codigo_error(raw)
            if problem:
                codigo_ok = False
                errors.append(f"{where}: malformed `codigo` reference {raw!r}: {problem}")
        stamp = str(meta.get("atualizado", ""))
        try:
            checked = date.fromisoformat(stamp) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", stamp) else None
        except ValueError:
            checked = None
        if checked is None:
            warnings.append(f"{where}: `atualizado: YYYY-MM-DD` is missing")
        elif (tipo not in ("demanda", "decisao") and not codigo_ok
              and (date.today() - checked).days > KB_STALE_DAYS):
            warnings.append(f"{where}: last checked on {stamp} (more than {KB_STALE_DAYS} days ago) — "
                            "recheck in the code and update the date")
        size = len(n["path"].read_text(encoding="utf-8").splitlines())
        if size > KB_MAX_LINES:
            warnings.append(f"{where}: {size} lines (suggested maximum {KB_MAX_LINES}) — split into linked notes "
                            "(e.g. one part becomes an integration or a component) so readers pay less")
        unknown = [s for s in kb_list(meta, "sistemas") if s not in systems]
        if unknown:
            errors.append(f"{where}: `sistemas` cites {', '.join(unknown)}, which is not in [systems] of context.toml")
        for target in n["links"]:
            if target not in notes and target not in outside:
                errors.append(f"{where}: broken link [[{target}]]")
        if not [k for k in n["links"] if k not in KB_SPECIAL] and not [k for k in n["backlinks"] if k not in KB_SPECIAL]:
            warnings.append(f"{where}: orphan note (no link to or from another note)")
        text = n["path"].read_text(encoding="utf-8")
        for i, line in enumerate(text.splitlines(), 1):
            if KB_SECRET_RE.search(line):
                errors.append(f"{where}:{i}: looks like a secret (password, token or connection string) — remove it "
                              "from the note")
            elif KB_CPF_RE.search(line):
                warnings.append(f"{where}:{i}: looks like a CPF — personal data does not go into the base")
    for key in sorted(systems):
        if key not in notes or notes[key]["meta"].get("tipo") != "sistema":
            warnings.append(f"system {key!r} has no note (create {KB_TYPES['sistema']}/{key}.md)")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "notes": len(notes)}


def kb_outside(ctx: dict) -> dict[str, list[str]]:
    """The context's other .md files ({name: [paths]}): with the Obsidian vault in the context folder, a note may
    cite a policy or a guide by [[name]]. The base, hidden folders and the demands' state are left out."""
    base, state = kb_dir(ctx), state_dir(ctx)
    found: dict[str, list[str]] = {}
    for p in sorted(ctx["dir"].rglob("*.md")):
        relp = p.relative_to(ctx["dir"])
        if (any(part.startswith(".") for part in relp.parts) or base in p.parents
                or state == p.parent or state in p.parents):
            continue
        found.setdefault(p.stem.lower(), []).append(relp.as_posix())
    return found


# Headings read from the demand artifacts: the English one and the old Portuguese ones.
KB_SECTION_RE = re.compile(r"^##\s+(?:Knowledge base|Knowledge|Base de conhecimento|Conhecimento)\s*$", re.M | re.I)


DECISIONS_RE = re.compile(r"^##\s+(?:Decisions made|Decisions taken|Decis(?:ões|oes) tomadas)\s*$", re.M | re.I)


CHECKLIST_CANDIDATE_RE = re.compile(r"^##\s+(?:Checklist candidate|Candidat[ao] ao checklist|Regra candidata)\s*$",
                                    re.M | re.I)


# The answered questions of a survey, a refinement or an explanation: the `**Answered on <dd/mm>**` group of its
# open questions (survey-, refine-, explain-), one line each with the answer and who decided.
ANSWERED_FILE_RE = re.compile(r"^(?:survey|refine|explain)-.*\.md$", re.I)


ANSWERED_GROUP_RE = re.compile(r"^\s*\*\*(?:Answered|Respondidas?)\b[^*]*\*\*\s*$", re.I)


def answered_questions(text: str) -> str:
    """Every `**Answered on …**` / `**Respondidas em …**` group: its title and its lines, up to the next bold group
    line or heading."""
    out: list[str] = []
    inside = False
    for line in text.split("\n"):
        if ANSWERED_GROUP_RE.match(line):
            inside = True
            out.append(line.strip())
            continue
        if inside and (line.startswith("#") or re.match(r"^\s*\*\*[^*]+\*\*\s*$", line)):
            inside = False
        if inside and line.strip():
            out.append(line.rstrip())
    return "\n".join(out)


# Effort of a demand, for the calibration of the survey's rubric (`kb collect` → `/aidw:done`)
EFFORT_DEV_START = {"EXPLORE", "PLAN", "IMPLEMENT"}       # the development starts at one of these


EFFORT_PR = {"PR", "CODE_REVIEW"}                                  # the PR is open


EFFORT_OUTSIDE = {"CODE_REVIEW", "QA_TEST", "UX_VALIDATION"}       # with the team, the QA or the UX


EFFORT_NOT_DEV = {"UNDERSTAND", "ESTIMATE", "FINAL_REVIEW", "DONE", *EFFORT_OUTSIDE}


SURVEY_LABEL_RE = re.compile(r"survey|levantamento", re.I)


def demand_effort(folder: Path) -> dict | None:
    """What a surveyed demand took to reach the PR, from what the flow already records — the steps with their time
    (`demand.json`), the agents' durations (metrics.md) and the orchestrator's turns by step
    (orchestrator-metrics.md) — next to the survey's estimate. None when the demand had no survey or never got to
    development."""
    survey = next(iter(sorted(folder.glob("survey-*.md"))), None)
    try:
        history = json.loads((folder / "demand.json").read_text(encoding="utf-8")).get("history") or []
    except (OSError, ValueError):
        return None
    if not survey or not history:
        return None
    steps = [h.get("step", "") for h in history]
    # the development starts after the survey closed (DONE, or FINAL_REVIEW, before the first plan or implementation):
    # an exploration of the survey's open questions does not count
    after = max((i for i, s in enumerate(steps) if s == "ESTIMATE"), default=-1)
    build = next((i for i in range(after + 1, len(steps)) if steps[i] in EFFORT_DEV_START - {"EXPLORE"}), None)
    if build is None:
        return None
    closed = max((i for i in range(after, build) if steps[i] in ("DONE", "FINAL_REVIEW")), default=after)
    start = next(i for i in range(closed + 1, build + 1) if steps[i] in EFFORT_DEV_START)
    pr = next((i for i in range(start, len(steps)) if steps[i] in EFFORT_PR), None)
    when = [str(h.get("at", "")) for h in history]
    end = pr if pr is not None else len(steps) - 1
    days = sorted({w[:10] for w in when[start:end + 1] if w})
    after_pr = steps[pr + 1:] if pr is not None else []
    returns = sum(1 for a, b in zip(steps[pr:] if pr is not None else [], after_pr)
                  if a in EFFORT_OUTSIDE and b not in EFFORT_OUTSIDE | {"DONE"})
    # the agents: rows from the development's first day, without the survey's own exploration
    dev_day, pr_day = when[start][:10], when[end][:10]
    agents_to_pr = agents_after = 0
    metrics = folder / "metrics.md"
    rows = md_table(metrics.read_text(encoding="utf-8")) if metrics.exists() else []
    for r in rows:
        day = cell(r, "date", "data")[:10]
        if day < dev_day or SURVEY_LABEL_RE.search(cell(r, "label")):
            continue
        secs = seconds(cell(r, "duration", "duração"))
        if pr is not None and day > pr_day:
            agents_after += secs
        else:
            agents_to_pr += secs
    # the orchestrator: its turns by step, only the development's steps (the survey's and the outside ones apart)
    orch, measured = 0, False
    om = folder / ORCH_METRICS
    if om.exists():
        text = om.read_text(encoding="utf-8")
        m = re.search(r"^##\s+(?:By step|Por etapa)\s*$", text, re.M)
        measured = bool(m)
        for r in md_table(text[m.end():]) if m else []:
            if cell(r, "step", "etapa") not in EFFORT_NOT_DEV:
                orch += seconds(cell(r, "duration", "duração"))
    est = survey.read_text(encoding="utf-8")
    sp = (re.search(r"\*\*Story points:?\*\*:?\s*\**\s*(\d+)", est) or re.search(r"(\d+)\s*SP\b", est))
    hours = re.search(r"\|\s*\**Total dev\**\s*\|\s*\**([^|*\n]+)", est, re.I)
    return {
        "survey": survey.name,
        "estimate_sp": int(sp.group(1)) if sp else None,
        "estimate_total": hours.group(1).strip() if hours else "",
        "pr_reached": pr is not None,
        "dev_start": when[start], "pr_at": when[pr] if pr is not None else "",
        "days_to_pr": len(days),
        "agents_hours_to_pr": round(agents_to_pr / 3600, 1),
        "agents_hours_after_pr": round(agents_after / 3600, 1),
        "orchestrator_hours_dev": round(orch / 3600, 1),
        "orchestrator_measured": measured,
        "review_rounds": steps[start:end + 1].count("REVIEW"),
        "fix_rounds": steps[start:end + 1].count("CODER_FIX"),
        "returns_after_pr": returns,
    }


def effort_lines(e: dict) -> list[str]:
    to_pr = (f"PR on {e['pr_at'][:10]}, {e['days_to_pr']} working day(s) with activity from {e['dev_start'][:10]}"
             if e["pr_reached"] else f"no PR yet; {e['days_to_pr']} day(s) with activity from {e['dev_start'][:10]}")
    orch = (f"{e['orchestrator_hours_dev']} h" if e["orchestrator_measured"]
            else "not measured (no turns by step in orchestrator-metrics.md)")
    return [
        "## Effort (calibration of the survey)", "",
        f"- **Survey ({e['survey']}):** {e['estimate_sp'] or '?'} SP · {e['estimate_total'] or '?'}",
        f"- **To the PR:** {to_pr}",
        f"- **Agents:** {e['agents_hours_to_pr']} h to the PR, {e['agents_hours_after_pr']} h after it",
        f"- **Orchestrator (development steps):** {orch}",
        f"- **Rounds:** {e['review_rounds']} review(s), {e['fix_rounds']} fix(es) to the PR; "
        f"{e['returns_after_pr']} return(s) from code review, QA or UX",
        "",
        "`/aidw:done` turns this into a row of the *Calibration* table of the context's estimation rubric.", "",
    ]


def kb_collect(ctx: dict | None, demand: str, out) -> int:
    """Gathers in a single file what the demand learned, so /aidw:done starts from it instead of rereading every
    artifact: the *Knowledge base* sections of the agents' reports, the `learnings-<id>.md` (what was born in the
    chat), the notes the summary cited, the plan's decisions and the answered questions of a survey, a refinement or
    an explanation. Writes `collect-<id>.md` in the demand folder."""
    folder = state_dir(ctx) / demand
    if not folder.is_dir():
        return out({"ok": False, "errors": [f"demand folder does not exist: {folder.as_posix()}"]},
                   [f"[error] demand folder does not exist: {folder.as_posix()}"])
    skip = ("collect-", "metrics.md", ORCH_METRICS)
    files = sorted(f for f in folder.glob("*.md") if not f.name.startswith(skip))
    parts: list[str] = []
    sources: list[str] = []
    redacted: dict[str, int] = {}
    for f in files:
        text = f.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        kind = artifact_kind(f.name)
        if kind == "learnings-":
            body = text.strip()
        elif kind == "summary-":
            body = md_section(text, KB_SECTION_RE)
            body = f"(notes cited by the summary)\n{body}" if body else ""
        elif kind == "plan-" and not re.search(r"-v\d+\.md$", f.name):
            found = [x for x in (md_section(text, DECISIONS_RE), md_section(text, KB_SECTION_RE)) if x]
            body = "\n\n".join(found)
        else:
            found = [md_section(text, KB_SECTION_RE)]
            candidate = md_section(text, CHECKLIST_CANDIDATE_RE)
            if candidate:
                found.append(f"(checklist candidate — an escape the review could have caught)\n{candidate}")
            if ANSWERED_FILE_RE.match(f.name):
                answered = answered_questions(text)
                if answered:
                    found.append(f"(questions answered by product, the Tech Lead or another team — decisions)\n{answered}")
            body = "\n\n".join(x for x in found if x)
        if body:
            body, masked = redact(body)
            if masked:
                redacted[f.name] = masked
            parts += [f"## {f.name}", "", body, ""]
            sources.append(f.name)
    effort = demand_effort(folder)
    if effort:
        parts += effort_lines(effort)
        sources.append("effort")
    target = folder / f"collect-{demand}.md"
    header = [f"# What demand {demand} learned", "",
              "Generated by `aidw.py kb collect` for `/aidw:done`: only the *Knowledge base* and *Checklist candidate* "
              "sections of the reports, "
              "the `learnings`, the summary's notes, the plan's decisions and the answered questions. Open the whole artifact only when a fact "
              "needs more context.", ""]
    target.write_text("\n".join(header + (parts or ["Nothing recorded in the demand's artifacts.", ""])),
                      encoding="utf-8", newline="\n")
    lines = [f"[ok]    {target.as_posix()} — {len(sources)} source(s): {', '.join(sources) or 'none'}"]
    result = {"ok": True, "path": target.as_posix(), "sources": sources, "effort": effort}
    if redacted:
        total = sum(redacted.values())
        detail = ", ".join(f"{name} ({n})" for name, n in redacted.items())
        lines.append(f"[warn]  masked {total} secret(s) in the collected text: {detail}")
        result["redacted"] = redacted
    return out(result, lines)


def _stale_reason(row: dict) -> str:
    if row["status"] == "changed":
        return f"code changed on the repository's main branch (current blob {row['current']})"
    if row["status"] == "missing":
        return "file does not exist on the repository's main branch"
    if row["status"] == "unmerged":
        return (f"code changed less than {provenance.STALE_AFTER_DAYS} days after the note was updated "
                "(may not be merged yet)")
    return ""


def _unknown_reason(raw: str) -> str:
    ref = provenance.parse_ref(raw)
    if ref is None:
        return "malformed reference (use <repository>:<path>#<blob>)"
    if not ref["blob"]:
        return "reference not stamped yet (run `kb stamp`)"
    return "repository not found on this machine or not in the context"


def kb_stale(ctx: dict, notes: dict[str, dict]) -> dict:
    """Notes with `codigo` whose references are out of date on the repository's main branch; unknown references are
    kept apart because a missing repository or an unstamped reference is not a problem with the note."""
    today = date.today()
    with_code = [note for note in notes.values() if kb_list(note["meta"], "codigo")]
    stale: list[dict] = []
    unknown: list[dict] = []
    for note, rows in zip(with_code, provenance.check_notes(ctx, with_code, today)):
        for row in rows:
            if row["status"] == "current":
                continue
            item = {**kb_brief(note), "ref": row["ref"], "status": row["status"]}
            if row["status"] == "unknown":
                item["reason"] = _unknown_reason(row["ref"])
                unknown.append(item)
            else:
                item.update(current=row["current"], reason=_stale_reason(row))
                stale.append(item)
    return {"ok": True, "with_code": len(with_code), "without_code": len(notes) - len(with_code),
            "stale": stale, "unknown": unknown}


def _git_lines(path: Path, *args: str) -> tuple[list[str] | None, str]:
    proc = git_proc(path, "-c", "core.quotepath=false", *args)
    if proc.returncode != 0:
        return None, (proc.stderr or proc.stdout).strip() or f"git exited with {proc.returncode}"
    return [line for line in proc.stdout.splitlines() if line], ""


def kb_affected(ctx: dict, demand: str, notes: dict[str, dict]) -> dict:
    """Notes that cite files changed in `demand`: from the existing worktree (`git diff --name-only <base>` plus
    untracked files) or, without it, from `<base>...<branch>` in the repository. A missing worktree and repository
    only warn."""
    data, warning, _ = load_demand(ctx, demand)
    if data is None:
        return {"ok": False, "errors": [warning or f"demand {demand!r} has no demand.json in "
                                                    f"{state_dir(ctx).as_posix()}"]}
    repos: list[dict] = []
    warnings: list[str] = []
    for raw in data.get("repos", []):
        if not isinstance(raw, dict) or not raw.get("repo"):
            continue
        repo = Path(str(raw["repo"]))
        name, base, branch = repo.name, str(raw.get("base") or ""), str(raw.get("branch") or "")
        worktree = Path(str(raw["path"])) if raw.get("path") else None
        files: list[str] | None = None
        source, where = "", ""
        if worktree is not None and worktree.is_dir():
            source, where = "worktree", worktree.as_posix()
            if not base:
                warnings.append(f"{name}: the demand has no base ref for worktree {where}")
            else:
                changed, error = _git_lines(worktree, "diff", "--name-only", base)
                untracked, error2 = _git_lines(worktree, "ls-files", "--others", "--exclude-standard")
                if changed is None or untracked is None:
                    warnings.append(f"{name}: could not list the changes of worktree {where}: {error or error2}")
                else:
                    files = sorted({*changed, *untracked})
        elif repo.is_dir():
            source, where = "branch", repo.as_posix()
            if not base or not branch:
                warnings.append(f"{name}: the demand has no base and branch to diff in {where}")
            else:
                changed, error = _git_lines(repo, "diff", "--name-only", f"{base}...{branch}")
                if changed is None:
                    warnings.append(f"{name}: could not diff {base}...{branch} in {where}: {error}")
                else:
                    files = sorted(set(changed))
        else:
            wt = worktree.as_posix() if worktree is not None else "none"
            warnings.append(f"{name}: worktree ({wt}) and repository ({repo.as_posix()}) are not on this machine")
        if files is not None:
            repos.append({"repo": name, "source": source, "path": where, "files": files})
    if not data.get("repos"):
        warnings.append(f"demand {demand} has no repositories in demand.json")
    linked: dict[str, set[str]] = {}
    for entry in repos:
        changed = set(entry["files"])
        for key in provenance.affected(notes, entry["repo"], changed):
            note = notes.get(key)
            if note is None:
                continue
            for raw in kb_list(note["meta"], "codigo"):
                ref = provenance.parse_ref(raw)
                if ref and ref["repo"].casefold() == entry["repo"].casefold() and ref["path"] in changed:
                    linked.setdefault(key, set()).add(f"{entry['repo']}:{ref['path']}")
    found = [{**kb_brief(notes[key]), "files": sorted(paths)} for key, paths in sorted(linked.items())]
    return {"ok": True, "demand": demand, "repos": repos, "notes": found, "warnings": warnings}


def kb_command(cfg: dict, args: argparse.Namespace) -> int:
    ctx = load_context(cfg, Report(quiet=True))
    base = kb_dir(ctx)
    action = args.kb_action

    def out(result: dict, text: list[str]) -> int:
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print("\n".join(text))
        return 0 if result.get("ok", True) else 1

    if action == "collect":
        return kb_collect(ctx, args.demand, out)
    if base is None or not base.is_dir():
        why = ("no active context" if not ctx else
               f"context {ctx['name']} has no [knowledge] dir" if base is None else f"{rel(base)} does not exist")
        return out({"ok": False, "errors": [f"knowledge base unavailable: {why}"]},
                   [f"[error] knowledge base unavailable: {why}"])
    if action == "check":
        r = kb_check(ctx)
        return out(r, [*(f"[error] {e}" for e in r["errors"]), *(f"[warn]  {w}" for w in r["warnings"]),
                       f"[{'ok' if r['ok'] else 'error'}]    {r['notes']} notes in {rel(base)}"])
    if action == "index":
        path = kb_index(ctx)
        return out({"ok": True, "path": path.as_posix()}, [f"[ok]    {rel(path)} regenerated"])
    notes, _ = kb_load(base)
    if action == "search":
        term = " ".join(args.term)
        hits = kb_search(notes, term, args.limit)
        text = [f"{len(hits)} note(s) for {term!r} in {rel(base)}"]
        if any(h.get("partial") for h in hits):
            text.append("no note has all the words; showing the closest partial matches")
        for h in hits:
            text.append(f"\n[[{h['key']}]] ({h['tipo']}) — {h['resumo']}\n  {h['path']}")
            if h.get("partial"):
                text.append(f"  missing: {', '.join(h.get('missing', []))}")
            text += [f"  {ln['line']:>4}: {ln['text']}" for ln in h["lines"]]
        return out({"ok": True, "term": term, "hits": hits}, text)
    if action == "stale":
        try:
            result = kb_stale(ctx, notes)
        except ValueError as exc:
            return out({"ok": False, "errors": [str(exc)]}, [f"[error] {exc}"])
        text = [f"[stale] {notes[item['key']]['rel']}: {item['ref']} — {item['reason']}" for item in result["stale"]]
        if result["unknown"]:
            text.append(f"unknown ({len(result['unknown'])}) — not a problem:")
            text += [f"  {notes[item['key']]['rel']}: {item['ref']} — {item['reason']}" for item in result["unknown"]]
        if not result["stale"]:
            text.append("[ok]    no note with codigo is out of date")
        text.append(f"{result['with_code']} note(s) with codigo, {result['without_code']} without")
        return out(result, text)
    if action == "affected":
        result = kb_affected(ctx, args.demand, notes)
        if not result["ok"]:
            return out(result, [f"[error] {e}" for e in result["errors"]])
        count = sum(len(item["files"]) for item in result["repos"])
        text = [f"[ok]    demand {result['demand']}: {count} changed file(s) in {len(result['repos'])} repository(ies)"]
        text += [f"  {item['repo']} ({item['source']}): {', '.join(item['files']) or 'none'}"
                 for item in result["repos"]]
        text += [f"[warn]  {w}" for w in result["warnings"]]
        if result["notes"]:
            text.append(f"notes that cite a changed file ({len(result['notes'])}):")
            text += [f"  [[{n['key']}]] {notes[n['key']]['rel']} — {', '.join(n['files'])}" for n in result["notes"]]
        else:
            text.append("no note cites a changed file")
        return out(result, text)
    if action == "stamp":
        note = kb_find(notes, args.name)
        if note is None:
            hits = kb_search(notes, args.name, 5)
            sug = ", ".join(f"[[{h['key']}]]" for h in hits) or "none"
            return out({"ok": False, "errors": [f"note {args.name!r} not found"], "suggestions": hits},
                       [f"[error] note {args.name!r} not found. Similar: {sug}"])
        try:
            stamped = provenance.stamp(note["rel"], args.refs, ctx)
        except ValueError as exc:
            return out({"ok": False, "errors": [str(exc)], "note": note["key"]}, [f"[error] {exc}"])
        return out({"ok": True, "note": note["key"], "path": note["path"].as_posix(), "codigo": stamped},
                   [f"[ok]    {note['rel']}: codigo: {', '.join(stamped)}"])
    note = kb_find(notes, args.name)
    if note is None:
        hits = kb_search(notes, args.name, 5)
        sug = ", ".join(f"[[{h['key']}]]" for h in hits) or "none"
        return out({"ok": False, "errors": [f"note {args.name!r} not found"], "suggestions": hits},
                   [f"[error] note {args.name!r} not found. Similar: {sug}"])
    outside = kb_outside(ctx)

    def target(k: str) -> dict:
        if k in notes:
            return kb_brief(notes[k])
        if k in outside:  # policy, guide, agent: a context file outside the base
            return {"key": k, "outside": [(ctx["dir"] / p).as_posix() for p in outside[k]]}
        return {"key": k, "missing": True}

    links = [target(k) for k in note["links"]]
    back = [kb_brief(notes[k]) for k in note["backlinks"] if k not in KB_SPECIAL]
    result = {"ok": True, **kb_brief(note), "meta": note["meta"], "links": links, "backlinks": back}
    if not args.json:
        def item(b: dict) -> str:
            if b.get("missing"):
                return f"- [[{b['key']}]] — BROKEN"
            if b.get("outside"):
                return f"- [[{b['key']}]] (context, outside the base) — `{b['outside'][0]}`"
            resumo = b["resumo"] if len(b["resumo"]) <= 110 else b["resumo"][:107].rstrip() + "…"
            return f"- [[{b['key']}]] ({b['tipo'] or '—'}) {resumo} — `{notes[b['key']]['rel']}`"
        body = note["path"].read_text(encoding="utf-8").replace("\r\n", "\n").rstrip()
        if args.brief:  # only the note: its links are already in its text; of who cites it, only the count
            print("\n".join([f"<!-- {note['path'].as_posix()} -->", body, "",
                              f"(cited by {len(back)} note(s): `kb show {note['key']}` lists them)"]))
            return 0
        text = [f"<!-- {note['path'].as_posix()} (paths below relative to {base.as_posix()}) -->", body, "",
                f"## Links of this note ({len(links)})"]
        text += [item(l) for l in links] or ["- none"]
        text += ["", f"## Cited by ({len(back)})"]
        text += [item(b) for b in back] or ["- nobody"]
        print("\n".join(text))
        return 0
    return out(result, [])
