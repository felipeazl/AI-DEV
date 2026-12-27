"""Expand templates, validate workflows and compose shared prompt sections."""

from __future__ import annotations

import re
from pathlib import Path

from aidw_core.config.defaults import (
    ACTIONS, EXTERNAL_BEFORE, EXTERNAL_STEP_RE, PLACEHOLDER_RE, PROVIDER_LABEL,
)
from aidw_core.config.paths import ROOT, SKILLS_DIR, WORKFLOWS_DIR
from aidw_core.config.base import context_language, language_label, prompt_host, ui_language
from aidw_core.config.context_data import (
    context_external_steps, environment_lines, expand_vars, path_vars, project_dirs, read_frontmatter,
    session_dirs, state_dir,
)
from aidw_core.infra.report import Report, rel
from aidw_core.knowledge.notes import KB_TYPES, kb_dir


GEN_REF_DIR = ROOT / ".aidw" / "reference"


class Templater:
    """Resolve agent and path placeholders while reporting unknown roles."""

    def __init__(self, resolved: dict, ctx: dict | None, rep: Report, ns: str = "") -> None:
        self.names = {role: ns + a["name"] for role, a in resolved.items()}
        self.ns = ns
        self.vars = path_vars(ctx["dir"] if ctx else None)
        self.rep = rep

    def render(self, text: str, source: Path) -> str:
        def repl(m: re.Match) -> str:
            role = m.group(1)
            if role not in self.names:
                self.rep.error(f"{rel(source)}: placeholder {m.group(0)} uses an unknown role "
                               f"(valid: {', '.join(self.names)})")
                return m.group(0)
            return self.names[role]
        return expand_vars(PLACEHOLDER_RE.sub(repl, text), self.vars)

    def include(self, path: Path) -> str:
        return (f"<!-- source: {rel(path)} -->\n\n"
                f"{self.render(read_frontmatter(path)[1].strip(), path)}")


# Codex writes its reports through the shell, and Windows PowerShell's default encoding breaks the accents.
CODEX_ENCODING_LINE = (
    "- Files are UTF-8. In PowerShell, write with `[IO.File]::WriteAllText('<absolute path>', $text)` and read with "
    "`Get-Content -Encoding utf8`; never write with `>`, `Out-File` or a `Set-Content` without `-Encoding utf8`.")


def runtime_lines(cfg: dict, ctx: dict | None, orchestrator: bool = False) -> list[str]:
    return [f"- Provider: **{PROVIDER_LABEL[prompt_host(cfg)]}** — every agent runs on it",
            *context_runtime_lines(cfg, ctx, orchestrator),
            f"- AiDW root: `{ROOT.as_posix()}`",
            *([CODEX_ENCODING_LINE] if prompt_host(cfg) == "codex" else []),
            *language_lines(cfg, ctx, orchestrator)]


def context_runtime_lines(cfg: dict, ctx: dict | None, orchestrator: bool = False) -> list[str]:
    """The run-time lines that depend on the context: folders, demand state, knowledge base and environments."""
    ctx_label = f"`{ctx['name']}` — {ctx['description']}" if ctx else (
        "none — the demand belongs to no context: no team rules, no knowledge base; never read or write `contexts/`")
    dirs = ", ".join(f"`{d}`" for d in project_dirs(cfg, ctx)) or "none configured"
    return [
        f"- Project dirs (search here for repositories): {dirs}",
        f"- State dir: `{state_dir(ctx).as_posix()}`",
        f"- Context: {ctx_label}",
        *([f"- Knowledge base: `{kb_dir(ctx).as_posix()}` (index: `index.md`) — "
           f"`{aidw_command(True)} kb show <system|note>` prints a note with its links and backlinks; "
           f"`{aidw_command(True)} kb search <words>` finds notes"] if kb_dir(ctx) else []),
        *environment_lines(ctx),
        *([] if not orchestrator or prompt_host(cfg) != "claude" else
          ["- Session folders (add them to the session in the desktop app, *Workspace*): "
           + ", ".join(f"`{d.as_posix()}`" for d in session_dirs(ctx))]),
    ]


def language_lines(cfg: dict, ctx: dict | None, orchestrator: bool = False) -> list[str]:
    """The language rule of the generated prompts: the orchestrator talks in the UI language and writes the demand
    artifacts in the context's; an agent writes its reports in the context's. File names are always English."""
    ui, content = language_label(ui_language(cfg)), language_label(context_language(cfg, ctx))
    if orchestrator:
        return [f"- Language: talk to the user in {ui}. Write demand artifacts' content (plans, reports, reviews, "
                f"task files) in {content}; file names stay in English."]
    return [f"- Language: write your reports in {content}; file names stay in English."]


def check_votes(ctx: dict | None, rep: Report) -> None:
    # the vote scale was removed: the PR review only asks "Approve the PR?" (manual, yes, no)
    if ctx and ctx.get("mods", {}).get("votes"):
        rep.warn(f"context {ctx['name']}: [[mods.votes]] is no longer used (the PR review only asks "
                 "\"Approve the PR?\": manual, yes or no); delete it from context.toml")


def check_external_steps(ctx: dict | None, rep: Report) -> None:
    seen: set[str] = set()
    for s in (ctx.get("workflows", {}).get("external_steps", []) if ctx else []) or []:
        where = f"context {ctx['name']}: [[workflows.external_steps]]"
        if not isinstance(s, dict) or not EXTERNAL_STEP_RE.match(str(s.get("step", ""))):
            rep.error(f"{where} needs `step` in UPPERCASE_WITH_UNDERSCORES (current: {s!r})")
            continue
        step = s["step"]
        if step in ACTIONS or step == "UNDERSTAND" or step in seen:
            rep.error(f"{where} {step!r} repeats a step that already exists")
        if s.get("before") not in EXTERNAL_BEFORE:
            rep.error(f"{where} {step!r}: `before` must be {', '.join(EXTERNAL_BEFORE)} (current: {s.get('before')!r})")
        for key in ("name", "when"):
            if not str(s.get(key, "")).strip():
                rep.error(f"{where} {step!r} without `{key}`")
        seen.add(step)


def workflows_section(ctx: dict | None) -> str:
    rows = ["## Workflows", "",
            "Each file lists the steps of one kind of demand (`agent:` is the role; map it with the Team table).", "",
            "| Workflow | File | Use for |", "|---|---|---|"]
    for name, f in workflow_files(ctx).items():
        desc = re.search(r"^description:\s*(.+)$", f.read_text(encoding="utf-8"), re.M)
        rows.append(f"| `{name}` | `{f.as_posix()}` | {desc.group(1).strip() if desc else ''} |")
    wf = ctx.get("workflows", {}) if ctx else {}
    if wf.get("by_type"):
        rows += ["", "Card type → workflow (active context):", "",
                 *[f"- {kind} → `{name}`" for kind, name in wf["by_type"].items()]]
    if wf.get("notes"):
        rows += ["", *[f"- {n}" for n in wf["notes"]]]
    if extra := context_external_steps(ctx):
        rows += ["", "Outside steps of the active context (handled like `CODE_REVIEW`/`QA_TEST`: only the user moves a "
                 "demand into or out of them). When the plan says a demand goes through one, record it with "
                 "`demand set <id> --extra-step <STEP>` so the panel shows it:", ""]
        rows += [f"- `{s['step']}` — {s['name']}, before `{s['before']}`: {s['when']}" for s in extra]
    return "\n".join(rows)


def systems_section(ctx: dict | None, detailed: bool | str) -> str:
    systems = ctx.get("systems", {}) if ctx else {}
    if not systems:
        return ""
    base = kb_dir(ctx)
    intro = ("Where each system lives and how to validate it. Use these commands as given; do not "
             "search for other build tools. `<repo>` is the demand's worktree (the repo itself only when there is "
             "none). *Depends on*: when a change consumes one of these, inspect its contract (endpoints, enums, "
             "events) in that repo before planning.")
    if base:
        intro += (" *Knowledge*: the system's note in the knowledge base — what earlier demands learned "
                  "(architecture, contracts, traps, decisions). Read it before exploring or changing that system "
                  "and follow its `[[links]]` only as far as the task needs; when the code disagrees, trust the code "
                  "and report the difference. A note describes how the code **is**, legacy deviations included — a "
                  "fact, not a rule: which pattern new code follows is decided by the team's guidelines and the "
                  "policies, never by a note alone.")
    if not detailed:
        # The orchestrator only locates the system and its note: build, test and stack go in the plan's deliveries
        # (the planner and the coder get the detailed section). One line per system, to keep its prompt short.
        rows = ["## Systems", "",
                "Where each system lives (`id` is the key the agents and the knowledge base use). The build and test "
                "commands are in the agents' definitions and in each delivery of the plan; *Depends on* is the system "
                "whose contract a change must inspect.", "",
                "| System | Repos | Depends on | Knowledge |", "|---|---|---|---|"]
        for key, s in systems.items():
            note = base / KB_TYPES["sistema"] / f"{key}.md" if base else None
            rows.append(f"| {s.get('name', key)} (`{key}`) | {', '.join(f'`{r}`' for r in s.get('repos', []))} | "
                        f"{', '.join(f'`{d}`' for d in s.get('depends_on', [])) or '—'} | "
                        f"{f'`{note.as_posix()}`' if note and note.is_file() else '—'} |")
        return "\n".join(rows)
    if detailed == "intro":  # the agents' package: the hook adds the demand's systems after it
        return "\n".join(["## Systems", "", intro])
    return "\n\n".join(["\n".join(["## Systems", "", intro]), *[system_text(ctx, key) for key in systems]])


def system_text(ctx: dict, key: str) -> str:
    """One system, with everything the agent needs to build and test it."""
    s, base = ctx["systems"][key], kb_dir(ctx)
    lines = [f"### {s.get('name', key)} (`{key}`)"]
    if s.get("repos"):
        lines.append(f"- Repos: {', '.join(f'`{r}`' for r in s['repos'])}")
    note = base / KB_TYPES["sistema"] / f"{key}.md" if base else None
    if note and note.is_file():
        lines.append(f"- Knowledge: `{note.as_posix()}`")
    if s.get("stack"):
        lines.append(f"- Stack: {s['stack']}")
    if s.get("depends_on"):
        deps = ", ".join(f"`{d}`" for d in s["depends_on"])
        lines.append(f"- Depends on: {deps}")
    if s.get("build"):
        lines.append(f"- Build: `{s['build']}`")
    if s.get("test"):
        lines.append(f"- Test: `{s['test']}`")
    if s.get("run"):
        lines.append(f"- Run: `{s['run']}`")
    if s.get("verify"):
        lines.append(f"- Verify: `{s['verify']}`")
    if s.get("notes"):
        lines += ["- Notes:", *[f"  - {n}" for n in s["notes"]]]
    return "\n".join(lines)


def reference_section(ctx: dict | None, role: str) -> str:
    refs = ctx.get("agents", {}).get(role, {}).get("reference", []) if ctx else []
    if not refs:
        return ""
    rows = ["## Reference (read on demand)", "",
            "Not loaded up front, to keep your context small. Read a file only when its topic "
            "applies to the task.", ""]
    rows += [f"- `{(ctx['dir'] / r['path']).as_posix()}` — {r.get('when', '')}" for r in refs]
    return "\n".join(rows)


def skills_section(names: list[str], skills: dict[str, Path], provider: str,
                   preload: list[str] | None = None, ns: str = "", rules_dir: Path | None = None) -> str:
    """`rules_dir`: the context's package (neutral plugin), where its own skills are; they are read by path there."""
    if not names:
        return ""
    preload = preload or []
    how = ("Invoke one with the `Skill` tool when the step needs it; those marked *loaded* are already "
           "in your context — do not invoke them again." if provider == "claude" else
           ("Codex" if provider == "codex" else "Antigravity") +
           " may list them as skills; if not, read the `SKILL.md` below and follow it.")
    rows = ["## Skills", "", f"Procedures you use in your process. {how}", ""]
    for n in names:
        if n in skills and rules_dir and SKILLS_DIR not in skills[n].parents:
            rows.append(f"- `{n}` — read `{(rules_dir / 'skills' / n / 'SKILL.md').as_posix()}` and follow it when the "
                        "step needs it (it is not in the `Skill` tool)")
        elif n in skills:
            rows.append(f"- `{ns}{n}` — `{(skills[n] / 'SKILL.md').as_posix()}`"
                        + (" (*loaded*)" if n in preload else ""))
    return "\n".join(rows)


def aidw_command(global_mode: bool) -> str:
    """How to call aidw.py: relative in project mode (the chat is at the root), absolute in the plugin."""
    return f'python "{ROOT.as_posix()}/aidw.py"' if global_mode else "python aidw.py"


def workflow_files(ctx: dict | None) -> dict[str, Path]:
    """Available workflows: the core ones and those in contexts/<name>/workflows/, which replace same-named ones."""
    files = {f.stem: f for f in sorted(WORKFLOWS_DIR.glob("*.yaml"))}
    if ctx and (ctx["dir"] / "workflows").is_dir():
        files.update({f.stem: f for f in sorted((ctx["dir"] / "workflows").glob("*.yaml"))})
    return dict(sorted(files.items()))


def check_workflows(resolved: dict, skills: dict, ctx: dict | None, rep: Report) -> None:
    files = workflow_files(ctx)
    check_external_steps(ctx, rep)
    check_votes(ctx, rep)
    for kind, name in (ctx.get("workflows", {}).get("by_type", {}) if ctx else {}).items():
        if name not in files:
            rep.error(f"context {ctx['name']}: [workflows.by_type] {kind!r} points to the missing workflow {name!r}")
    for wf in files.values():
        text = wf.read_text(encoding="utf-8")
        for agent in sorted(set(re.findall(r"^\s*agent:\s*([\w-]+)", text, re.M))):
            if agent not in resolved:
                rep.warn(f"{rel(wf)}: unknown agent {agent!r}")
        for skill in sorted(set(re.findall(r"^\s*skill:\s*([\w-]+)", text, re.M))):
            if skill not in skills:
                rep.warn(f"{rel(wf)}: unknown skill {skill!r}")
