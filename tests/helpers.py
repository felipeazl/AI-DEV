"""A disposable copy of AiDW with the fixture context, and the calls the tests make on it."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
FIXTURE_CONTEXT = REPO / "tests" / "fixtures" / "contexts" / "exemplo"
SOURCES = ["aidw.py", "aidw_guard.py", "aidw_core", "config", "agents", "skills", "orchestrator", "mods"]
# what the host running the tests may set and would change the routing
HOST_VARS = ("T3_ACP_MCP_CALL", "T3_ACP_MCP_NODE", "T3_ACP_MCP_ENTRYPOINT", "T3_ACP_MCP_ENDPOINT",
             "T3_ACP_MCP_AUTHORIZATION", "T3CODE_THREAD_ID", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID",
             "CLAUDECODE", "CLAUDE_CODE_REMOTE", "CODEX_THREAD_ID", "GEMINI_CLI", "GEMINI_SESSION_ID", "AIDW_GEMINI_MODELS",
             "TERM_PROGRAM", "ANTIGRAVITY_AGENT", "ANTIGRAVITY_CONVERSATION_ID")


def make_sandbox(tmp: Path, context: str = "exemplo") -> Path:
    root = tmp / "aidw"
    root.mkdir()
    for name in SOURCES:
        src = REPO / name
        if src.is_dir():
            shutil.copytree(src, root / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(src, root / name)
    shutil.copytree(FIXTURE_CONTEXT, root / "contexts" / "exemplo")
    worktrees = json.dumps((tmp / "wt").as_posix())  # never the machine's real root
    (root / "aidw.config.toml").write_text(f"[worktree]\nroot = {worktrees}\n", encoding="utf-8")
    (root / "state").mkdir()
    (root / "state" / "config.json").write_text(json.dumps({"context": {"active": context}}), encoding="utf-8")
    return root


def environment(root: Path, extra: dict | None = None) -> dict:
    """An isolated environment: never the real ~/.claude, and no marks of the host running the tests."""
    env = {k: v for k, v in os.environ.items() if k not in HOST_VARS}
    env |= {"PYTHONIOENCODING": "utf-8", "CLAUDE_CONFIG_DIR": str(root.parent / "claude-home"),
            "CODEX_HOME": str(root.parent / "codex-home"), "GEMINI_HOME": str(root.parent / "gemini-home"),
            "AIDW_CODEX_SKILLS_DIR": str(root.parent / "agents-skills")}
    for key, value in (extra or {}).items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    return env


def run_aidw(root: Path, *args: str, env_extra: dict | None = None,
             stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(root / "aidw.py"), *args], cwd=root, input=stdin,
                          env=environment(root, env_extra), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=120)


def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                           *args], capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


class Sandbox(unittest.TestCase):
    def temp(self) -> Path:
        tmp = tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name).resolve()

    def make_repo(self, tmp: Path) -> Path:
        repo = tmp / "repos" / "Aplicação"  # accent in the path: the hook has to read stdin as UTF-8
        repo.mkdir(parents=True)
        git(repo, "init", "-q", "-b", "main")
        git(repo, "config", "user.name", "test")
        git(repo, "config", "user.email", "test@example.invalid")
        (repo / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
        (repo / "app.txt").write_text("v1\n", encoding="utf-8")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "initial")
        (repo / "node_modules" / "lib").mkdir(parents=True)
        (repo / "node_modules" / "lib" / "index.js").write_text("// dependency\n", encoding="utf-8")
        return repo

    def aidw_json(self, root: Path, *args: str, stdin: str | None = None,
                  env_extra: dict | None = None) -> tuple[int, dict | str]:
        proc = run_aidw(root, *args, stdin=stdin, env_extra=env_extra)
        try:
            return proc.returncode, json.loads(proc.stdout)
        except json.JSONDecodeError:
            return proc.returncode, proc.stdout + proc.stderr

    def guard(self, root: Path, payload: dict) -> str:
        # like Claude Code: UTF-8 JSON without escaping the accents
        proc = subprocess.run([sys.executable, str(root / "aidw_guard.py")], cwd=root, env=environment(root),
                              input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                              capture_output=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.decode("utf-8")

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

