"""Manage Codex agents, skills and legacy hooks."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from aidw_core.config.base import load_toml, ui_language
from aidw_core.config.catalog import codex_cached_models, resolve_provider_models
from aidw_core.config.context_data import plugin_name, read_frontmatter
from aidw_core.config.defaults import CODEX_MULTI_AGENT_HINT, CODEX_NO_IMPLICIT, CODEX_NS, PLUGIN_GUARD
from aidw_core.config.paths import (
    CODEX_AGENTS_HOME, CODEX_GLOBAL_RULES, CODEX_HOME, CODEX_PROFILE, CODEX_SKILLS_HOME, GUARD_SCRIPT,
    INSTALL_MANIFEST, MODE_SOURCES, ROOT,
)
from aidw_core.infra.report import Report, heading
from aidw_core.installation.install_manifest import checked_manifest, load_manifest, preflight_files
from aidw_core.installation.render import build
from aidw_core.installation.render_agents import render_codex_role
from aidw_core.installation.render_runtime import write_if_changed
from aidw_core.installation.render_skills import (
    aidw_skill, guard_skill, list_skill, mode_file, sha, shipped_skills,
)
from aidw_core.routing.complexity import EFFORT_ORDER, clamp_effort, enforce_floor
from aidw_core.routing.config import routing_matrix


def codex_skill_copy(text: str, name: str) -> str:
    """SKILL.md for Codex: name `aidw-<name>`, the AiDW notice and {{root}} resolved. `disable-model-invocation`
    becomes agents/openai.yaml; `user-invocable` is dropped (Codex does not hide skills from the user: every
    `$aidw-*` shows up)."""
    text = re.sub(r"(?m)^disable-model-invocation:.*\n", "", guard_skill(text), count=1)  # in Codex: agents/openai.yaml
    text = re.sub(r"(?m)^user-invocable:.*\n", "", text, count=1)
    return re.sub(r"(?m)^name:\s*.*$", f"name: {CODEX_NS}{name}", text, count=1)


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


def codex_multi_agent_enabled() -> bool:
    """`[features] multi_agent_v2 = true` in ~/.codex/config.toml: without it, the orchestrator does not call
    `spawn_agent`."""
    try:
        return load_toml(CODEX_HOME / "config.toml").get("features", {}).get("multi_agent_v2") is True
    except (OSError, tomllib.TOMLDecodeError):
        return False


def codex_role_model(role: str, agent: dict, cfg: dict, catalog: dict, model_info: dict,
                     matrix: dict, cached_models: dict[str, dict]) -> tuple[dict | None, str, str]:
    """Concrete model/effort for one Codex role, or an unavailable standard tier."""
    row = matrix.get(role, {})
    if role == "coder":
        tier, requested_effort = "mid", "high"
    else:
        standard = row.get("standard", {})
        tier, requested_effort, _ = enforce_floor(row, standard.get("tier"), standard.get("effort"))
        if tier == "top":
            tier = "mid"
            if EFFORT_ORDER.get(requested_effort, 0) < EFFORT_ORDER["high"]:
                requested_effort = "high"
    pinned_key = (cfg.get("agents", {}).get(role, {}) or {}).get("model")
    pinned = catalog.get(pinned_key) if pinned_key else None
    pinned_family = str((pinned or {}).get("model_id") or "").split("-")[-1]
    pinned_top = bool(pinned and pinned.get("provider") == "codex" and (
        "top" in (pinned.get("tiers") or []) or pinned_family in ("sol", "astra")))

    if pinned and pinned.get("provider") == "codex" and not pinned_top:
        model = {**agent["model"], **cached_models.get(pinned["model_id"], {})}
    else:
        if pinned_top:
            tier = "mid"
            if EFFORT_ORDER.get(requested_effort, 0) < EFFORT_ORDER["high"]:
                requested_effort = "high"
        resolved = model_info.get("tiers", {}).get(tier)
        if not resolved:
            return None, "", tier
        model = {**agent["model"], **resolved}

    supported = model.get("efforts") or []
    effort = clamp_effort(requested_effort, supported) if supported else ""
    return model, effort, tier


def build_codex_install(cfg: dict, catalog: dict, rep: Report) -> dict | None:
    """{file: bytes} of the AiDW agents and skills, with `aidw-*` names: the Codex install is only that
    (no rules, hooks or profile; see docs/claude-and-codex.md)."""
    ccfg = json.loads(json.dumps(cfg))
    ccfg["provider"]["name"], ccfg["delegation"]["mode"] = "codex", "native"
    ref_dir = CODEX_SKILLS_HOME / "aidw" / "reference"
    sub = Report(quiet=True)  # warnings about another provider's models are expected here (the Codex tier applies)
    b = build(ccfg, catalog, sub, ns=CODEX_NS, ref_dir=ref_dir)
    for e in sub.errors:
        rep.error(e)
    if b is None:
        return None
    resolved, ctx = b["resolved"], b["ctx"]
    # Resolve with Codex as the chat provider so no local cache still uses the catalog's compatible Codex fallback.
    # `b["routing"]` was loaded with the active context, so its matrix already includes that context's override.
    model_info = resolve_provider_models("codex", ccfg, catalog, chat_provider="codex")
    matrix = routing_matrix(b["routing"])
    cached_models = {m["slug"]: m for m in codex_cached_models()}
    files: dict[Path, bytes] = {}
    for role, g in b["agents"].items():
        a = resolved[role]
        meta = {**g["meta"], "description": f"{PLUGIN_GUARD} {g['meta']['description']}"}
        model, effort, tier = codex_role_model(role, a, cfg, catalog, model_info, matrix, cached_models)
        if model is None:
            family = model_info.get("ruler", {}).get(tier, tier)
            suffix = f"; family {family!r} is chat-only" if family in model_info.get("chat_only", {}).get("families", []) else ""
            rep.error(f"Codex agent {role}: no available model for family {family!r} at standard tier {tier!r} "
                      f"({model_info.get('source', 'unknown')}{suffix})")
            continue
        # `build_codex_install` returns this map to callers; keep it equal to the TOML that follows.
        a["model"], a["effort"] = model, effort
        files[CODEX_AGENTS_HOME / f"{CODEX_NS}{a['name']}.toml"] = render_codex_role(
            a, meta, g["prompt"], a["name"], model, effort, ns=CODEX_NS).encode("utf-8")
    if rep.errors:
        return None
    for name, src in shipped_skills(b).items():
        for f in sorted(src.rglob("*")):
            if f.is_file():
                data = f.read_bytes()
                if f.name == "SKILL.md":
                    data = codex_skill_copy(data.decode("utf-8"), name).encode("utf-8")
                elif f.suffix == ".md":
                    data = data.replace(b"{{root}}", ROOT.as_posix().encode("utf-8"))
                files[CODEX_SKILLS_HOME / f"{CODEX_NS}{name}" / f.relative_to(src)] = data
        if read_frontmatter(src / "SKILL.md")[0].get("disable-model-invocation") == "true":  # only when invoked
            files[CODEX_SKILLS_HOME / f"{CODEX_NS}{name}" / "agents" / "openai.yaml"] = CODEX_NO_IMPLICIT.encode("utf-8")
    entry = CODEX_SKILLS_HOME / "aidw"
    files[entry / "SKILL.md"] = aidw_skill(plugin_name(), b, entry, provider="codex").encode("utf-8")
    files[entry / "agents" / "openai.yaml"] = CODEX_NO_IMPLICIT.encode("utf-8")
    for mode in MODE_SOURCES:
        if mode not in ("pr-review", "diff"):  # diff: Claude only
            files[entry / "modes" / f"{mode}.md"] = mode_file(mode, plugin_name(), b, entry, provider="codex",
                                                              language=ui_language(cfg)).encode("utf-8")
    for name, r in b["orchestrator_refs"].items():
        files[ref_dir / f"{name}.md"] = r["content"].encode("utf-8")
    listing = CODEX_SKILLS_HOME / f"{CODEX_NS}list"
    files[listing / "SKILL.md"] = list_skill(plugin_name(), provider="codex", language=ui_language(cfg)).encode("utf-8")
    files[listing / "agents" / "openai.yaml"] = CODEX_NO_IMPLICIT.encode("utf-8")
    return {"files": files, "ctx": ctx, "resolved": resolved, "servers": b["servers"]}


def remove_empty_codex_dirs(paths) -> None:
    """Deletes the empty folders the AiDW files left in Codex (walks up to the root folders, which stay)."""
    for d in sorted({Path(k).parent for k in paths}, key=lambda x: -len(x.parts)):
        while d not in (CODEX_SKILLS_HOME, CODEX_AGENTS_HOME, CODEX_HOME, CODEX_GLOBAL_RULES.parent) and d.is_dir() \
                and not any(d.iterdir()):
            d.rmdir()
            d = d.parent


def install_codex(cfg: dict, catalog: dict, dry: bool, force: bool) -> bool:
    """Global install in Codex: only the agents (`~/.codex/agents/aidw-*.toml`) and the skills
    (`~/.agents/skills/aidw-*`). Rules, hooks, profile and MCPs stay with the user's Codex; the rest of AiDW belongs
    to Claude Code."""
    heading("Global install in Codex — agents and skills" + (" (dry-run)" if dry else ""))
    rep = Report()
    built = build_codex_install(cfg, catalog, rep)
    if built is None:
        print("\nFix the errors above and run again.")
        return False
    manifest = checked_manifest(rep)
    if manifest is None:
        return False
    old = manifest.get("codex", {})
    files = built["files"]
    if not preflight_files(files, old.get("files", {}), force, rep, roots=(CODEX_AGENTS_HOME, CODEX_SKILLS_HOME)):
        return False
    changed = 0
    for path, content in files.items():
        if path.is_file() and path.read_bytes() == content:
            continue
        changed += 1
        if not dry:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    for k in old.get("files", {}):
        if Path(k) not in files and Path(k).is_file():
            changed += 1
            if not dry:
                Path(k).unlink()
    if not dry:  # folders of skills no longer generated (e.g. aidw-lev â†’ aidw-survey) are not left empty
        remove_empty_codex_dirs(old.get("files", {}))
    agents = sum(1 for k in files if k.parent == CODEX_AGENTS_HOME)
    skills = len({k.relative_to(CODEX_SKILLS_HOME).parts[0] for k in files if CODEX_SKILLS_HOME in k.parents})
    rep.ok(f"{agents} agents in {CODEX_AGENTS_HOME}, {skills} skills in {CODEX_SKILLS_HOME} "
           f"({changed} file(s) {'to change' if dry else 'changed'})")
    if not dry:
        manifest["codex"] = {"files": {str(k): sha(v) for k, v in files.items()}}
        write_if_changed(INSTALL_MANIFEST, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", dry, Report(quiet=True))
    if not codex_multi_agent_enabled():
        rep.warn(CODEX_MULTI_AGENT_HINT)
    rep.info("in Codex, AiDW is only agents and skills: no rules, hooks, guard, profile or per-agent MCP "
             "(docs/claude-and-codex.md)")
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}. In Codex: `python aidw.py open --provider codex` "
          "and call $aidw <demand or text>.")
    return not rep.errors


def uninstall_codex(dry: bool) -> bool:
    heading("Global uninstall from Codex" + (" (dry-run)" if dry else ""))
    rep = Report()
    manifest = checked_manifest(rep)
    if manifest is None:
        return False
    old = manifest.get("codex")
    if not preflight_files({}, (old or {}).get("files", {}), True, rep, roots=(CODEX_AGENTS_HOME, CODEX_SKILLS_HOME)):
        return False
    if not old:
        rep.info("nothing installed by AiDW in Codex")
        return True
    for k, h in old.get("files", {}).items():
        path = Path(k)
        if not path.is_file():
            continue
        if sha(path.read_bytes()) != h:
            rep.warn(f"{k} was changed outside AiDW; kept")
        elif not dry:
            path.unlink()
    if not dry:
        remove_empty_codex_dirs(old.get("files", {}))
        manifest.pop("codex")
        if manifest.get("plugins") or manifest.get("files") or manifest.get("gemini"):
            write_if_changed(INSTALL_MANIFEST, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", dry, rep)
        elif INSTALL_MANIFEST.exists():
            INSTALL_MANIFEST.unlink()
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}.")
    return not rep.errors


def check_codex_install(rep: Report, cfg: dict, catalog: dict) -> None:
    heading("Global install (Codex — agents and skills)")
    old = load_manifest().get("codex")
    if not old:
        rep.info("not installed (optional): `python aidw.py install --provider codex`")
        return
    missing = [k for k in old.get("files", {}) if not Path(k).is_file()]
    built = build_codex_install(cfg, catalog, Report(quiet=True))
    stale = [] if built is None else [p for p, c in built["files"].items() if not p.is_file() or p.read_bytes() != c]
    if missing:
        rep.warn(f"{len(missing)} AiDW file(s) disappeared from Codex (e.g. {missing[0]}) — run install")
    elif stale:
        rep.warn(f"Codex is out of date ({len(stale)} file(s), e.g. {stale[0].name}): run "
                 "`python aidw.py install` (updates Claude and Codex)")
    else:
        rep.ok(f"{len(old.get('files', {}))} AiDW files in Codex (agents and skills), up to date")
    if CODEX_PROFILE.is_file() or CODEX_GLOBAL_RULES.is_file():
        rep.warn("leftovers of an old install in Codex (AiDW profile or rules): run `python aidw.py migrate "
                 "--apply` and install to remove them")
    if codex_multi_agent_enabled():
        rep.ok("multi_agent_v2 on in ~/.codex/config.toml")
    else:
        rep.info(CODEX_MULTI_AGENT_HINT)
