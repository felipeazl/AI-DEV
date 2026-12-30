"""AiDW in a Claude Code cloud thread (Claude Code Projects): `cloud start` and `cloud save`.

A thread starts from fresh clones, side by side, without the user's plugins and hooks, and its disk may go away. So
`start` links the context's clone, renders the instructions as plain files and brings back the state of the demands;
`save` puts a demand's folder in the branch `aidw-state` of the context's repository, which no other branch sees."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

from aidw_core.config.base import default_config, load_toml
from aidw_core.config.context_data import in_cloud, list_contexts, load_context, state_dir
from aidw_core.config.defaults import DEMAND_RE, SLUG_RE
from aidw_core.config.paths import CONFIG_FILE, CONTEXTS_DIR, GEN_DIR, ROOT
from aidw_core.config.store import load_config, save_config, set_active_context
from aidw_core.infra.filesystem import make_link
from aidw_core.infra.redact import redact
from aidw_core.infra.report import Report
from aidw_core.workspace.git import git_out, git_proc

STATE_BRANCH = "aidw-state"
CLOUD_PROFILE_DIR = GEN_DIR / "cloud"
MAX_FILE_BYTES = 10 * 1024 * 1024


def find_contexts() -> dict[str, Path]:
    """{name: clone} of the context repositories cloned next to AiDW. The name comes from `state_dir`
    (contexts/<name>/…), because the repository may have another one."""
    found = {}
    for toml in sorted(ROOT.parent.glob("*/context.toml")):
        parts = Path(str(load_toml(toml).get("state_dir", ""))).parts
        name = parts[1] if len(parts) > 1 and parts[0] == "contexts" else toml.parent.name.lower()
        if SLUG_RE.match(name):
            found[name] = toml.parent
    return found


def start(catalog: dict, wanted: str, language: str) -> dict:
    found = find_contexts()
    names = sorted({*found, *list_contexts()})
    if wanted:
        names = [n for n in names if n == wanted]
    if not names:
        return {"ok": False, "error": f"no context{f' {wanted!r}' if wanted else ''} next to {ROOT.as_posix()}: add "
                                      "the context's private repository to the project (or to this thread)"}
    if len(names) > 1:
        return {"ok": False, "error": f"more than one context ({', '.join(names)}): say which with --context"}
    name = names[0]
    folder = CONTEXTS_DIR / name
    if not folder.exists():
        make_link(folder, found[name])
    if not CONFIG_FILE.exists():
        cfg = default_config()
        cfg["workspace"]["project_dirs"] = [ROOT.parent.as_posix()]
        if language:
            cfg["ui"]["language"] = language
        with contextlib.redirect_stdout(io.StringIO()):  # the answer is one JSON
            save_config(cfg)
    set_active_context(name)
    cfg = load_config()
    rep = Report()
    ctx = load_context(cfg, Report(quiet=True))
    if ctx is None:
        return {"ok": False, "error": f"context {name!r} could not be read"}
    restored, warning = restore(ctx)
    from aidw_core.installation.install_t3 import cloud_files  # it loads the whole renderer
    files = cloud_files(cfg, catalog, rep, CLOUD_PROFILE_DIR)
    if files is None:
        return {"ok": False, "error": "; ".join(rep.errors) or "the instructions could not be generated"}
    if CLOUD_PROFILE_DIR.exists():
        shutil.rmtree(CLOUD_PROFILE_DIR)  # all of it is generated
    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    missing = sorted({repo for s in ctx.get("systems", {}).values() for repo in s.get("repos", [])
                      if not Path(repo).is_dir()})
    return {"ok": True, "context": name, "read": (CLOUD_PROFILE_DIR / "AGENTS.md").as_posix(), "restored": restored,
            "missing_repos": missing, "warnings": [warning] if warning else []}


def _updated(text: str | None) -> str:
    try:
        return str(json.loads(text or "").get("updated") or "")
    except (json.JSONDecodeError, AttributeError):
        return ""


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _fetch_state(repo: Path) -> tuple[str, str]:
    """(commit of the state branch on the server, error). Both empty: the branch does not exist yet."""
    listed = git_proc(repo, "ls-remote", "origin", f"refs/heads/{STATE_BRANCH}")
    if listed.returncode != 0:
        return "", f"the context's repository did not answer: {listed.stderr.strip()[-200:]}"
    if not listed.stdout.strip():
        return "", ""
    fetched = git_proc(repo, "fetch", "-q", "origin", f"refs/heads/{STATE_BRANCH}")
    if fetched.returncode != 0:
        return "", f"could not fetch {STATE_BRANCH}: {fetched.stderr.strip()[-200:]}"
    return git_out(repo, "rev-parse", "FETCH_HEAD") or "", ""


def restore(ctx: dict) -> tuple[list[str], str]:
    """Brings the saved demands that are newer than the ones here. (demands, warning)"""
    head, error = _fetch_state(ctx["dir"])
    if not head:
        return [], f"{error}; the saved demands were not restored" if error else ""
    target = state_dir(ctx)
    target.mkdir(parents=True, exist_ok=True)
    restored = []
    for demand in (git_out(ctx["dir"], "ls-tree", "-d", "--name-only", head) or "").splitlines():
        if not DEMAND_RE.match(demand):
            continue
        saved = _updated(git_out(ctx["dir"], "show", f"{head}:{demand}/demand.json"))
        here = _updated(_read(target / demand / "demand.json"))
        if (target / demand).exists() and saved <= here:
            continue
        archive = subprocess.run(["git", "-C", str(ctx["dir"]), "archive", "--format=tar", head, demand],
                                 capture_output=True, timeout=600)
        if archive.returncode != 0:
            return restored, f"{demand} could not be restored"
        with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
            tar.extractall(target, filter="data")
        restored.append(demand)
    return restored, ""


def _to_save(folder: Path) -> tuple[list[str], list[str]]:
    """(files to save, files left out: a secret in them, or too large), relative to the state folder."""
    keep, left = [], []
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and not p.is_symlink()):
        name = path.relative_to(folder.parent).as_posix()
        if path.name.startswith("worker-live-") or path.suffix in (".tmp", ".lock"):
            continue
        content = path.read_bytes() if path.stat().st_size <= MAX_FILE_BYTES else None
        safe = content is not None and (b"\0" in content or not redact(content.decode("utf-8", "replace"))[1])
        (keep if safe else left).append(name)
    return keep, left


def save(ctx: dict | None, demand: str) -> dict:
    """Commits the demand's folder to the state branch and pushes it, without touching any checkout or index."""
    if ctx is None:
        return {"ok": False, "error": "no context: there is no repository to keep the demand in"}
    repo, target = ctx["dir"], state_dir(ctx)
    folder = target / demand
    if not DEMAND_RE.match(demand) or not (folder / "demand.json").is_file():
        return {"ok": False, "error": f"demand {demand!r} has no demand.json in {target.as_posix()}"}
    keep, left = _to_save(folder)
    if f"{demand}/demand.json" in left:
        return {"ok": False, "error": "demand.json has what looks like a secret: remove it and save again"}
    result = {"ok": True, "demand": demand, "branch": STATE_BRANCH, "files": len(keep), "left_out": left}
    identity = [] if git_out(repo, "config", "user.email") else ["-c", "user.name=AiDW", "-c", "user.email=aidw@localhost"]
    git_dir = git_out(repo, "rev-parse", "--absolute-git-dir")
    if not git_dir:
        return {"ok": False, "error": f"{repo.as_posix()} is not a Git repository"}
    error = ""
    for _ in range(4):  # another thread may push its own demand in between
        head, error = _fetch_state(repo)
        if error:
            break
        if head and _updated(git_out(repo, "show", f"{head}:{demand}/demand.json")) > _updated(_read(folder / "demand.json")):
            return {"ok": False, "error": f"another thread saved a newer {demand}: continue there, or run `cloud start` "
                                          "to bring it here"}
        with tempfile.TemporaryDirectory(prefix="aidw-") as tmp:
            env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}

            def git(*args: str, stdin: str | None = None) -> str:
                proc = subprocess.run(["git", *identity, f"--git-dir={git_dir}", f"--work-tree={target}", *args],
                                      cwd=target, env=env, input=stdin, capture_output=True, text=True,
                                      encoding="utf-8", errors="replace", timeout=600)
                if proc.returncode != 0:
                    raise RuntimeError(proc.stderr.strip()[-300:])
                return proc.stdout.strip()

            try:
                git("read-tree", head or "--empty")
                git("rm", "-r", "-q", "-f", "--cached", "--ignore-unmatch", "--", demand)
                git("add", "-f", "--pathspec-from-file=-", "--pathspec-file-nul", stdin="\0".join(keep))
                tree = git("write-tree")
                if head and tree == git_out(repo, "rev-parse", f"{head}^{{tree}}"):
                    return {**result, "changed": False}
                commit = git("commit-tree", tree, *(["-p", head] if head else []), "-m", f"{demand}: state")
            except RuntimeError as exc:
                return {"ok": False, "error": f"could not prepare the state: {exc}"}
        pushed = git_proc(repo, "push", "-q", "origin", f"{commit}:refs/heads/{STATE_BRANCH}")
        if pushed.returncode == 0:
            return {**result, "changed": True}
        error = pushed.stderr.strip()[-300:]
        if not re.search(r"rejected|fetch first|non-fast-forward|cannot lock ref", error):
            break
    return {"ok": False, "error": f"the state was NOT saved to {STATE_BRANCH}: {error}"}


def save_after_set(ctx: dict | None, demand: str) -> str:
    """In a prepared cloud thread, every recorded step is also saved. The line to show, empty outside one."""
    if not in_cloud() or not CLOUD_PROFILE_DIR.is_dir():
        return ""
    result = save(ctx, demand)
    if not result["ok"]:
        return f"warning: {result['error']}"
    return f"saved to {STATE_BRANCH}" + (f"; left out (secret or too large): {', '.join(result['left_out'])}"
                                         if result["left_out"] else "")


def cloud_command(catalog: dict, args: argparse.Namespace) -> int:
    if not in_cloud():
        result = {"ok": False, "error": "this is not a Claude Code cloud session (CLAUDE_CODE_REMOTE is not true); on "
                                        "your machine use `setup` and `install`"}
    elif args.cl_action == "start":
        result = start(catalog, args.context or "", args.language or "")
    else:
        cfg = load_config()
        result = (save(load_context(cfg, Report(quiet=True)), args.id.strip().lower()) if cfg else
                  {"ok": False, "error": "run `cloud start` first"})
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1
