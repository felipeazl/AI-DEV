"""Isolated integration fixtures, CLI helpers and golden-file comparisons."""
from __future__ import annotations

import difflib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from support.profiling import cli_profile_env, measured, phase

# ignore_cleanup_errors: doctor runs `claude mcp list`, which may leave MCP servers holding the temporary folder on
# Windows; the folder is disposable.
REPO = Path(__file__).resolve().parents[2]
TESTS = REPO / "tests"
GOLDEN = TESTS / "golden"
FIXTURE_CONTEXT = TESTS / "fixtures" / "contexts" / "exemplo"
CORE_SOURCES = ["aidw.py", "aidw_guard.py", "aidw_core", "config"]
SOURCES = CORE_SOURCES + ["agents", "skills", "orchestrator", "workflows", "mods"]
# Everything apply/install may generate under the root. The old project mode's files stay listed so the reference
# proves they are no longer written.
GENERATED = ["CLAUDE.md", "AGENTS.md", ".mcp.json", ".aidw", ".claude", ".codex", ".agents"]
# What install writes outside the root (the sandbox's homes, next to it), per scenario command.
OUTSIDE = {"claude": ["claude-home/settings.json"], "codex": ["codex-home/agents", "agents-skills"]}
# The mods plugin is copied as is from mods/ (its own tests cover it): only its place in the marketplace counts.
SKIPPED = (".aidw/marketplace/plugins/aidw-mods/",)
UPDATE = os.environ.get("AIDW_UPDATE_GOLDEN") == "1"

# name: (provider, delegation, context). Native → `install`; headless → `apply` (the executor's inputs).
SCENARIOS = {
    "claude-native-contexto": ("claude", "native", "exemplo"),
    "claude-headless-sem-contexto": ("claude", "headless", ""),
    "codex-native-contexto": ("codex", "native", "exemplo"),
}


@measured("import")
def load_aidw(root: Path):
    spec = importlib.util.spec_from_file_location("aidw_sandbox_entry", root / "aidw.py")
    module = importlib.util.module_from_spec(spec)
    local_names = {"aidw_guard"}
    previous = {name: sys.modules.pop(name) for name in list(sys.modules)
                if name in local_names or name == "aidw_core" or name.startswith("aidw_core.")}
    previous_path = sys.path[:]
    sys.path.insert(0, str(root))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = previous_path
        for name in list(sys.modules):
            if name in local_names or name == "aidw_core" or name.startswith("aidw_core."):
                sys.modules.pop(name, None)
        sys.modules.update(previous)
    return module


@measured("sandbox")
def make_sandbox(tmp: Path, provider: str, mode: str, context: str, copy_context: bool = True, *,
                 minimal: bool = False) -> Path:
    root = tmp / "aidw"
    root.mkdir()
    with phase("copy"):
        for name in CORE_SOURCES if minimal else SOURCES:
            src = REPO / name
            if src.is_dir():
                shutil.copytree(src, root / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))
            else:
                shutil.copy2(src, root / name)
        if context and copy_context:
            shutil.copytree(FIXTURE_CONTEXT, root / "contexts" / context)
    aidw = load_aidw(root)
    cfg = aidw.default_config(provider)
    cfg["delegation"]["mode"] = mode
    cfg["context"]["active"] = context
    cfg["worktree"]["root"] = (tmp / "wt").as_posix()  # never the machine's real root
    (root / "aidw.config.toml").write_text(aidw.render_config(cfg), encoding="utf-8", newline="\n")
    aidw.save_config_state(cfg)  # the active context lives in state/config.json
    return root


@measured("cli")
def run_aidw(root: Path, *args: str, env_extra: dict | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "CODEX_HOME": str(root.parent / "codex-home"), "PYTHONIOENCODING": "utf-8",
           "CLAUDE_CONFIG_DIR": str(root.parent / "claude-home"),  # never the real ~/.claude
           "AIDW_CODEX_SKILLS_DIR": str(root.parent / "agents-skills"),
           "GEMINI_HOME": str(root.parent / "gemini-home"),
           "AIDW_ANTIGRAVITY_PLUGINS_DIR": str(root.parent / "antigravity-plugins")}
    for k in ("T3_ACP_MCP_CALL", "T3_ACP_MCP_NODE", "T3_ACP_MCP_ENTRYPOINT", "T3_ACP_MCP_ENDPOINT",
              "T3_ACP_MCP_AUTHORIZATION", "T3CODE_THREAD_ID", "CLAUDE_CODE_ENTRYPOINT", "CLAUDECODE",
              "CODEX_THREAD_ID", "GEMINI_CLI", "GEMINI_SESSION_ID", "AIDW_GEMINI_MODELS", "TERM_PROGRAM",
              "ANTIGRAVITY_AGENT", "ANTIGRAVITY_CONVERSATION_ID"):
        env.pop(k, None)
    for k, v in (env_extra or {}).items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    cli_profile_env(env)
    return subprocess.run([sys.executable, "-m", "aidw", *args], cwd=root, env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


def normalize(text: str, root: Path) -> str:
    """Replaces the temporary folder's path with <ROOT> (and the folder above it, where the test's worktree root
    lives, with <TMP>) in every spelling apply uses."""
    for path, mark in ((root.resolve(), "<ROOT>"), (root.resolve().parent, "<TMP>")):
        win = str(path)
        gitbash = "/" + win[0].lower() + win[2:].replace("\\", "/")  # C:\x → /c/x (install's Git Bash forms)
        for form in (json.dumps(win)[1:-1], win, win.replace("\\", "/"), json.dumps(win.lower())[1:-1],
                     win.lower(), win.lower().replace("\\", "/"), gitbash):
            text = text.replace(form, mark)
    return text


def is_link(p: Path) -> bool:
    return p.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(p))


@measured("verification")
def snapshot(root: Path, outside: tuple[str, ...] = ()) -> dict[str, str]:
    """{relative path: normalized content}. Links become `-> <relative target>`. `outside`: paths relative to the
    folder above the root (the sandbox's homes), keyed `outside/<path>`. The manifest's hashes and the plugin versions
    (content hashes over paths of this machine) become placeholders."""
    files: dict[str, str] = {}

    def add(p: Path, key: str) -> None:
        if is_link(p):
            target = Path(os.path.realpath(p)).resolve()
            files[key + ".link"] = "-> " + target.relative_to(root.resolve()).as_posix() + "\n"
        elif p.is_dir():
            for child in sorted(p.iterdir()):
                add(child, f"{key}/{child.name}")
        elif not key.startswith(SKIPPED):
            files[key] = normalize(p.read_text(encoding="utf-8"), root)

    for name in GENERATED:
        if (root / name).exists() or is_link(root / name):
            add(root / name, name)
    for name in outside:
        if (root.parent / name).exists():
            add(root.parent / name, f"outside/{name}")
    manifest = ".aidw/install-manifest.json"
    if manifest in files:
        data = json.loads(files[manifest])
        data["files"] = {k: "<sha>" for k in data.get("files", {}) if not k.startswith("plugins/aidw-mods/")}
        if "mods_version" in data:
            data["mods_version"] = "<version>"
        if "codex" in data:
            data["codex"]["files"] = {k: "<sha>" for k in data["codex"].get("files", {})}
        files[manifest] = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    version = re.compile(r"\b(\d+\.\d+\.\d+)-[0-9a-f]{10}\b")
    return {k: version.sub(r"\1-<hash>", v) for k, v in files.items()}


def read_golden(name: str) -> dict[str, str]:
    base = GOLDEN / name
    if not base.is_dir():
        return {}
    return {p.relative_to(base).as_posix(): p.read_text(encoding="utf-8")
            for p in sorted(base.rglob("*")) if p.is_file()}


def write_golden(name: str, files: dict[str, str]) -> None:
    base = GOLDEN / name
    if base.exists():
        shutil.rmtree(base)
    for key, content in files.items():
        path = base / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")


def diff_report(expected: dict[str, str], actual: dict[str, str], limit: int = 60) -> str:
    out = []
    for key in sorted(set(expected) - set(actual)):
        out.append(f"- missing: {key}")
    for key in sorted(set(actual) - set(expected)):
        out.append(f"+ new:     {key}")
    for key in sorted(set(expected) & set(actual)):
        if expected[key] != actual[key]:
            out.append(f"~ changed: {key}")
            out += list(difflib.unified_diff(expected[key].splitlines(), actual[key].splitlines(),
                                             "reference", "generated", lineterm="", n=1))[:limit]
    return "\n".join(out)


@measured("git")
def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                           *args], capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


class WorktreeSupport:
    @measured("repo")
    def make_repo(self, tmp: Path) -> Path:
        repo = tmp / "repos" / "Aplicação"  # accent in the path: the hook has to read stdin as UTF-8
        repo.mkdir(parents=True)
        git(repo, "init", "-q", "-b", "main")
        (repo / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
        (repo / "app.txt").write_text("v1\n", encoding="utf-8")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "initial")
        (repo / "node_modules" / "lib").mkdir(parents=True)
        (repo / "node_modules" / "lib" / "index.js").write_text("// dependency\n", encoding="utf-8")
        return repo

    @measured("cli")
    def aidw_json(self, root: Path, *args: str, stdin: str | None = None,
                  env_extra: dict | None = None) -> tuple[int, dict | str]:
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "CLAUDE_CONFIG_DIR": str(root.parent / "claude-home"),
               "CODEX_HOME": str(root.parent / "codex-home"), "AIDW_CODEX_SKILLS_DIR": str(root.parent / "agents-skills")}
        for k in ("T3_ACP_MCP_CALL", "T3_ACP_MCP_NODE", "T3_ACP_MCP_ENTRYPOINT", "T3_ACP_MCP_ENDPOINT",
                  "T3_ACP_MCP_AUTHORIZATION"):
            env.pop(k, None)
        for k, v in (env_extra or {}).items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
        cli_profile_env(env)
        proc = subprocess.run([sys.executable, str(root / "aidw.py"), *args], cwd=root, env=env, input=stdin,
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        try:
            return proc.returncode, json.loads(proc.stdout)
        except json.JSONDecodeError:
            return proc.returncode, proc.stdout + proc.stderr

    @measured("hook")
    def guard(self, root: Path, payload: dict) -> str:
        # like Claude Code: UTF-8 JSON without escaping the accents
        proc = subprocess.run([sys.executable, str(root / "aidw_guard.py")],
                              input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                              capture_output=True, timeout=30)
        proc.stdout = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def t3_mock(self, tmp: Path, projects: list) -> tuple[Path, Path]:
        """A T3 MCP bridge (`T3_ACP_MCP_CALL`) over a JSON file: project list/create/update."""
        state = tmp / "t3-projects.json"
        state.write_text(json.dumps({"projects": projects}), encoding="utf-8")
        mock_py = tmp / "mock_t3_mcp.py"
        mock_py.write_text(
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "from pathlib import Path\n"
            f"state_path = Path({repr(str(state))})\n"
            "req = json.loads(sys.stdin.read())\n"
            "name, args = req['name'], req.get('arguments') or {}\n"
            "data = json.loads(state_path.read_text(encoding='utf-8'))\n"
            "if name == 't3_project_list':\n"
            "    out = data\n"
            "elif name == 't3_project_create':\n"
            "    pid = 'proj-' + str(len(data['projects']) + 1)\n"
            "    data['projects'].append({'id': pid, 'title': args['title'], 'workspaceRoot': args['workspaceRoot'],\n"
            "                             'trackedFolders': args.get('trackedFolders', [])})\n"
            "    state_path.write_text(json.dumps(data), encoding='utf-8')\n"
            "    out = {'projectId': pid}\n"
            "elif name == 't3_project_update':\n"
            "    for p in data['projects']:\n"
            "        if p['id'] == args['projectId']:\n"
            "            p['trackedFolders'] = args['trackedFolders']\n"
            "    state_path.write_text(json.dumps(data), encoding='utf-8')\n"
            "    out = {'ok': True}\n"
            "else:\n"
            "    raise SystemExit(1)\n"
            "print(json.dumps({'content': [], 'structuredContent': out, 'isError': False}))\n",
            encoding="utf-8")
        if os.name == "nt":
            mock_cmd = tmp / "mock_t3_mcp.cmd"
            mock_cmd.write_text(f'@echo off\r\n"{sys.executable}" "{mock_py}" %*\r\n', encoding="utf-8")
        else:
            mock_cmd = mock_py
            os.chmod(mock_cmd, 0o755)
        return mock_cmd, state

    def t3_env(self, tmp: Path, mock: Path | None, thread: str = "th-1") -> dict:
        userdata = tmp / "t3-userdata"
        userdata.mkdir(exist_ok=True)
        (userdata / "environment-id").write_text("env-1\n", encoding="utf-8")
        return {"T3CODE_THREAD_ID": thread, "AIDW_T3_USERDATA": str(userdata),
                "AIDW_T3_WORKTREES": str(tmp / "t3wt"), "T3_ACP_MCP_CALL": str(mock) if mock else None}

    def add_system(self, root: Path, *repos: Path) -> None:
        with open(root / "contexts" / "exemplo" / "context.toml", "a", encoding="utf-8") as f:
            f.write(f'\n[systems.app]\nname = "App"\nrepos = [{", ".join(json.dumps(r.as_posix()) for r in repos)}]\n')

    def make_old_demand(self, root: Path, repo: Path, demand: str) -> Path:
        code, wt = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", demand, "--json")
        self.assertEqual(code, 0, wt)
        path = Path(wt["path"])
        (path / "app.txt").write_text("changed\n", encoding="utf-8")
        (path / "staged.txt").write_text("staged\n", encoding="utf-8")
        git(path, "add", "staged.txt")
        (path / "notes").mkdir()
        (path / "notes" / "u.txt").write_text("untracked\n", encoding="utf-8")
        return path


