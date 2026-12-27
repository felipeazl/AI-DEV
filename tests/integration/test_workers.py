"""DeepSeek workers end to end, with a stub `opencode`: the switch, the runs and the move from High to Max."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from support.apply_support import git, make_sandbox, run_aidw

CODEX_DELEGATE_STUB = r'''import json, os, subprocess, sys, time
log = os.environ.get("STUB_LOG")
stdin = sys.stdin.read()
mode = os.environ.get("CODEX_STUB_MODE", "ok")
if log:
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(),
                            "stdin_has_note": "You cannot write files" in stdin}) + "\n")
if mode == "quota":
    print(json.dumps({"type": "error", "error": {"message": "usage limit reached"}}), flush=True)
    sys.exit(1)
if mode == "timeout":
    marker = os.environ["STUB_MARKER"]
    child = "import time; time.sleep(2); open(" + repr(marker) + ", 'w').close()"
    subprocess.Popen([sys.executable, "-c", child])
    print(json.dumps({"type": "item.started", "item": {"type": "command_execution", "command": "sleep"}}), flush=True)
    time.sleep(5)
    sys.exit(0)
if mode == "sleep":
    print(json.dumps({"type": "item.started", "item": {
        "type": "command_execution",
        "command": '"C:\\\\Windows\\\\System32\\\\WindowsPowerShell\\\\v1.0\\\\powershell.exe" -Command "Get-ChildItem"'}}), flush=True)
    time.sleep(float(os.environ.get("STUB_SLEEP", "3")))
print(json.dumps({"type": "thread.started", "thread_id": "t-1"}))
print(json.dumps({"type": "item.started", "item": {"type": "command_execution", "command": "echo ok"}}))
print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 100, "output_tokens": 20}}))
role = os.environ.get("STUB_ROLE")
if role == "reviewer":
    result = {"state": "review_approved"}
elif role in ("documenter", "explorer", "qa"):
    result = {"state": {"documenter": "task_complete", "explorer": "exploration_complete",
                        "qa": "test_plan_ready"}[role]}
else:
    result = {
        "state": "implementation_complete", "delivery": "E1", "files_changed": [], "diff_file": "", "tests": [],
        "validation": dict.fromkeys(("build", "lint", "typecheck", "tests"), "skipped"),
        "commands": [], "covers": [], "errors": [], "questions": [], "approvals": [], "mcp_used": [],
        "notes": ["Checks skipped in stub."]}
print(json.dumps({"item": {"type": "agent_message", "text": json.dumps(result)}}))
'''

AGY_DELEGATE_STUB = r'''import json, os, subprocess, sys, time
if sys.argv[1:] == ["models"]:
    print("gemini-4-neon-medium")
    sys.exit(0)
log = os.environ.get("STUB_LOG")
argv = sys.argv[1:]
prompt_path = ""
for item in argv:
    if item.startswith("-p=Read the file `"):
        prompt_path = item.split("`", 2)[1]
content = ""
if prompt_path and os.path.exists(prompt_path):
    content = open(prompt_path, encoding="utf-8").read()
if log:
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"argv": argv, "cwd": os.getcwd(), "prompt_path": prompt_path,
                            "prompt_exists": bool(content),
                            "has_note": "You cannot write files" in content,
                            "has_task": "do it" in content}) + "\n")
mode = os.environ.get("AGY_STUB_MODE", "ok")
if mode == "timeout":
    marker = os.environ["STUB_MARKER"]
    child = "import time; time.sleep(2); open(" + repr(marker) + ", 'w').close()"
    subprocess.Popen([sys.executable, "-c", child])
    print(json.dumps({"event": "step_update", "step_update": {
        "state": "ACTIVE", "step_type": "tool", "tool_name": "search_web",
        "tool_info": {"parameters": {"query": "x"}}}}), flush=True)
    time.sleep(5)
    sys.exit(0)
if mode == "sleep":
    print(json.dumps({"event": "step_update", "step_update": {
        "state": "ACTIVE", "step_type": "tool", "tool_name": "search_web",
        "tool_info": {"parameters": {"query": "python release notes"}}}}), flush=True)
    time.sleep(3)
print(json.dumps({"event": "step_update", "step_update": {
    "state": "ACTIVE", "step_type": "tool", "tool_name": "search_web",
    "tool_info": {"parameters": {"query": "python release notes"}}}}))
print(json.dumps({"event": "step_update", "step_update": {
    "state": "DONE", "step_type": "agent_response",
    "usage": {"input_tokens": 100, "cache_read_tokens": 50, "output_tokens": 20, "thinking_tokens": 5}}}))
print(json.dumps({"event": "result", "result": {
    "status": "SUCCESS", "response": 'Found it.\n{"state": "review_approved"}',
    "usage": {"input_tokens": 100, "cache_read_tokens": 50, "output_tokens": 20, "thinking_tokens": 5},
    "denied_actions": []}}))
'''

STUB = '''import json, os, sys
if sys.argv[1] == "models":
    print("opencode-go/deepseek-v4.1-flash")
    sys.exit()
if sys.argv[1:4] == ["api", "GET", "/api/model"]:
    print(json.dumps({"data": [
        {"id": "deepseek-v4.1-flash", "providerID": "opencode-go", "name": "DeepSeek V4.1 Flash",
         "status": "active", "enabled": True, "variants": [{"id": "low"}, {"id": "high"}, {"id": "max"}]},
        {"id": "kimi-k3.1-pro-fast", "providerID": "opencode-go", "name": "Kimi K3.1 Pro Fast",
         "status": "active", "enabled": True, "variants": [{"id": "low"}, {"id": "high"}, {"id": "max"}]},
        {"id": "step-5", "providerID": "opencode-go", "name": "Step 5",
         "status": "active", "enabled": True, "variants": []},
    ]}))
    sys.exit()
sys.stdin.buffer.read()
with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "config": os.environ["OPENCODE_CONFIG_CONTENT"]}) + "\\n")
state = os.environ["STUB_STATE"]
if state == "error":
    print(json.dumps({"type": "error", "error": {"message": "provider down"}}))
else:
    output = {"state": state}
    if state == "implementation_complete":
        output.update(delivery="E1", files_changed=[], diff_file="", tests=[],
                      validation={k: "skipped" for k in ("build", "typecheck", "tests", "lint")},
                      commands=[], covers=[], errors=[], questions=[], approvals=[], mcp_used=[],
                      notes=["Checks skipped in stub."])
    text = '{broken' if state == "malformed" else json.dumps(output)
    print(json.dumps({"type": "text", "part": {"text": text}}))
'''

CODEX_STUB = '''import os, sys
if os.environ.get("CODEX_STUB_FAIL") == "1":
    print("raw login failure")
    sys.exit(1)
sys.exit(0)
'''

CODEX_USAGE_STUB = '''import json, sys
if sys.argv[1:] == ["login", "status"]:
    sys.exit(0)
if sys.argv[1:] != ["app-server"]:
    sys.exit(1)
for line in sys.stdin:
    message = json.loads(line)
    if message.get("id") == 1 and message.get("method") == "initialize":
        print(json.dumps({"id": 1, "result": {"userAgent": "stub"}}), flush=True)
    elif message.get("id") == 2 and message.get("method") == "account/rateLimits/read":
        print(json.dumps({"id": 2, "result": {"accountId": "STUB-ACCOUNT-SECRET", "rateLimits": {
            "primary": {"usedPercent": 12, "windowDurationMins": 300, "resetsAt": 1798306237},
            "secondary": {"usedPercent": 34, "windowDurationMins": 10080, "resetsAt": 1798392637},
            "planType": "plus",
        }}}), flush=True)
'''

CODEX_HANG_STUB = '''import os, sys, time
from pathlib import Path
if sys.argv[1:] == ["login", "status"]:
    sys.exit(0)
if sys.argv[1:] != ["app-server"]:
    sys.exit(1)
print("STUB-SECRET-STDERR", file=sys.stderr, flush=True)
base = Path(os.environ["HANG_MARK"]).parent
child = ("import time; from pathlib import Path; time.sleep(2.5); "
         f"Path({str(base / 'child')!r}).write_text('x')")
import subprocess
subprocess.Popen([sys.executable, "-c", child])
time.sleep(2.5)
(base / "parent").write_text("x")
time.sleep(30)
'''

SECOND_OPINION_CODEX_STUB = r'''import json, os, sys
log = os.environ.get("STUB_LOG")
argv = sys.argv[1:]
if argv == ["login", "status"]:
    sys.exit(0)
stdin = sys.stdin.read()
if log:
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"argv": argv, "cwd": os.getcwd(),
                            "stdin_has_note": "You cannot write files" in stdin}) + "\n")
print(json.dumps({"type": "thread.started", "thread_id": "t-second"}))
print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 40, "output_tokens": 10}}))
print(json.dumps({"item": {"type": "agent_message", "text": 'Lead checked.\n{"state": "review_approved"}'}}))
'''

AGY_RESEARCH_STUB = r'''import json, os, sys
log = os.environ.get("STUB_LOG")
argv = sys.argv[1:]
if argv == ["models"]:
    print("gemini-4-neon-medium\tGemini Neon (Medium)")
    print("gemini-4-neon-high\tGemini Neon (High)")
    sys.exit(0)
prompt_path = ""
for item in argv:
    if item.startswith("-p=Read the file `"):
        prompt_path = item.split("`", 2)[1]
content = ""
if prompt_path and os.path.exists(prompt_path):
    content = open(prompt_path, encoding="utf-8").read()
if log:
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"argv": argv, "cwd": os.getcwd(), "prompt_exists": bool(content),
                            "has_note": "You cannot write files" in content,
                            "has_task": "do it" in content}) + "\n")
print(json.dumps({"event": "step_update", "step_update": {
    "state": "ACTIVE", "step_type": "tool", "tool_name": "search_web",
    "tool_info": {"parameters": {"query": "python release notes"}}}}))
print(json.dumps({"event": "step_update", "step_update": {
    "state": "DONE", "step_type": "agent_response",
    "usage": {"input_tokens": 60, "cache_read_tokens": 10, "output_tokens": 15}}}))
print(json.dumps({"event": "result", "result": {
    "status": "SUCCESS",
    "response": 'Source: https://example.test/release\n{"state": "research_complete"}',
    "usage": {"input_tokens": 60, "cache_read_tokens": 10, "output_tokens": 15},
    "denied_actions": []}}))
'''

AGY_USAGE_STUB = '''import json, sys
if sys.argv[1:] == ["models"]:
    print("gemini-4-neon")
    sys.exit(0)
if sys.argv[1:] == ["usage", "--output-format", "json"]:
    print(json.dumps({"command": {"data": {"groups": [{"buckets": [
        {"id": "gemini-5h", "remaining_fraction": 0.25, "reset_time": "2026-12-26T17:30:40Z"},
        {"id": "3p-other", "remaining_fraction": 0.5},
        {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.90,
         "reset_time": "2027-01-01T21:25:58Z"},
    ]}]}}}))
    sys.exit(0)
sys.exit(1)
'''


class WorkersTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="aidw-workers-", ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root = make_sandbox(self.tmp, "claude", "native", "exemplo")
        self.assertEqual(run_aidw(self.root, "apply").returncode, 0)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "stub.py").write_text(STUB, encoding="utf-8")
        if os.name == "nt":
            (bin_dir / "opencode.cmd").write_text(f'@"{sys.executable}" "%~dp0stub.py" %*\n', encoding="utf-8")
        else:
            exe = bin_dir / "opencode"
            exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{bin_dir}/stub.py" "$@"\n', encoding="utf-8")
            exe.chmod(0o755)
        self.log = self.tmp / "stub.log"
        self.env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "STUB_LOG": str(self.log),
                    "CLAUDECODE": "1"}
        self.wt = self.tmp / "repo"
        self.wt.mkdir()
        git(self.wt, "init", "-q")
        (self.wt / "a.txt").write_text("a\n", encoding="utf-8")
        git(self.wt, "add", "a.txt")
        git(self.wt, "commit", "-q", "-m", "a")
        self.demand = self.tmp / "us-1"
        self.demand.mkdir()
        (self.demand / "task.md").write_text("do it\n", encoding="utf-8")

    def stub_cli(self, name: str, body: str) -> None:
        bin_dir = self.tmp / "bin"
        script = bin_dir / f"{name}_stub.py"
        script.write_text(body, encoding="utf-8")
        if os.name == "nt":
            (bin_dir / f"{name}.cmd").write_text(f'@"{sys.executable}" "%~dp0{name}_stub.py" %*\n',
                                                 encoding="utf-8")
        else:
            exe = bin_dir / name
            exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
            exe.chmod(0o755)

    def write_codex_models(self) -> None:
        codex_home = self.tmp / "codex-home"
        codex_home.mkdir(exist_ok=True)
        (codex_home / "models_cache.json").write_text(json.dumps({"models": [
            {"slug": slug, "supported_reasoning_levels": [{"effort": e} for e in ("low", "medium", "high")]}
            for slug in ("gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna")
        ]}), encoding="utf-8")

    def write_gemini_models(self) -> None:
        gemini_home = self.tmp / "gemini-home"
        gemini_home.mkdir(exist_ok=True)
        (gemini_home / "models_cache.json").write_text(json.dumps({"models": [
            "gemini-4-carbon-high", "gemini-4-neon-medium", "gemini-4-neon-high",
            "gemini-4-hydrogen-medium", "gemini-helium-medium",
        ]}), encoding="utf-8")

    def route(self, role: str = "coder", *extra: str) -> dict:
        proc = run_aidw(self.root, "route", "--host", "claude-code", "--role", role, "--demand", str(self.demand),
                        "--json", *extra, env_extra=self.env)
        return json.loads(proc.stdout)

    def delegate(self, state: str, role: str = "coder", *extra: str) -> tuple[int, dict]:
        proc = run_aidw(self.root, "delegate", "--provider", "opencode", "--agent", role, "--task",
                        str(self.demand / "task.md"), "--demand", str(self.demand), "--worktree", str(self.wt), *extra,
                        env_extra={**self.env, "STUB_STATE": state})
        return proc.returncode, json.loads(proc.stdout.strip().splitlines()[-1])

    def aidw_env(self, extra: dict | None = None) -> dict:
        env = {**os.environ, "CODEX_HOME": str(self.tmp / "codex-home"),
               "CLAUDE_CONFIG_DIR": str(self.tmp / "claude-home"),
               "AIDW_CODEX_SKILLS_DIR": str(self.tmp / "agents-skills"),
               "GEMINI_HOME": str(self.tmp / "gemini-home"),
               "AIDW_ANTIGRAVITY_PLUGINS_DIR": str(self.tmp / "antigravity-plugins"),
               "PYTHONIOENCODING": "utf-8"}
        for key in ("T3_ACP_MCP_CALL", "T3_ACP_MCP_NODE", "T3_ACP_MCP_ENTRYPOINT", "T3_ACP_MCP_ENDPOINT",
                    "T3_ACP_MCP_AUTHORIZATION", "T3CODE_THREAD_ID", "CLAUDE_CODE_ENTRYPOINT", "CLAUDECODE",
                    "CODEX_THREAD_ID", "GEMINI_CLI", "GEMINI_SESSION_ID", "AIDW_GEMINI_MODELS", "TERM_PROGRAM",
              "ANTIGRAVITY_AGENT", "ANTIGRAVITY_CONVERSATION_ID"):
            env.pop(key, None)
        env.update(self.env)
        env.update(extra or {})
        return env

    def spawn_aidw(self, *args: str, env_extra: dict | None = None) -> subprocess.Popen:
        return subprocess.Popen([sys.executable, "-m", "aidw", *args], cwd=self.root, env=self.aidw_env(env_extra),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                errors="replace")

    def write_route(self, role: str, provider: str, model_id: str, effort: str, delivery: str = "") -> None:
        self.demand.mkdir(parents=True, exist_ok=True)
        (self.demand / "routes.json").write_text(json.dumps({
            "active": {role: {"provider": provider, "method": "cli", "model_id": model_id, "effort": effort,
                              "delivery": delivery, "kind": "default", "level": "standard", "signals": []}},
            "history": [],
        }), encoding="utf-8")

    def delegate_codex(self, label: str, *extra: str, role: str = "coder", env: dict | None = None) -> tuple[int, dict]:
        proc = run_aidw(self.root, "delegate", "--provider", "codex", "--agent", role, "--task",
                        str(self.demand / "task.md"), "--demand", str(self.demand), "--worktree", str(self.wt),
                        "--label", label, *extra, env_extra={**self.env, "STUB_ROLE": role, **(env or {})})
        return proc.returncode, json.loads(proc.stdout.strip().splitlines()[-1])

    def delegate_agy(self, label: str, role: str = "reviewer", *extra: str,
                     env: dict | None = None) -> tuple[int, dict]:
        proc = run_aidw(self.root, "delegate", "--provider", "antigravity", "--agent", role, "--task",
                        str(self.demand / "task.md"), "--demand", str(self.demand), "--worktree", str(self.wt),
                        "--label", label, *extra, env_extra={**self.env, **(env or {})})
        return proc.returncode, json.loads(proc.stdout.strip().splitlines()[-1])

    def test_switch_keeps_the_agents(self) -> None:
        self.assertEqual(self.route()["method"], "native")
        agents = sorted(p.name for p in (self.root / ".aidw" / "agents").iterdir())
        proc = run_aidw(self.root, "workers", "deepseek", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        for role, method in (("planner", "inline"), ("reviewer", "inline"), ("coder", "cli"), ("explorer", "cli"),
                             ("documenter", "cli")):
            self.assertEqual(self.route(role)["method"], method, role)
        self.assertEqual(sorted(p.name for p in (self.root / ".aidw" / "agents").iterdir()), agents)
        self.assertIn("deepseek", run_aidw(self.root, "workers").stdout)
        run_aidw(self.root, "workers", "native")
        self.assertEqual(self.route()["method"], "native")

    def test_flash_moves_to_max_after_two_failures(self) -> None:
        run_aidw(self.root, "workers", "deepseek")
        e1 = ("--delivery", "E1")
        self.assertIn("flash", self.route("coder", *e1)["model_id"])
        # another delivery routed in between does not steal E1's route
        self.route("coder", "--delivery", "E2")
        code, out = self.delegate("error", "coder", *e1)
        self.assertEqual((code, out["state"]), (1, "environment_blocked"))
        self.assertIn("provider down", out["error"])
        self.assertIn("flash", self.route("coder", *e1)["model_id"])
        self.assertEqual(self.delegate("implementation_failed", "coder", *e1)[1]["state"], "implementation_failed")
        third = self.route("coder", *e1, "--kind", "fix")
        self.assertEqual((third["model_id"], third["effort"], third["worker_failures"], third["escalated"]),
                         ("opencode-go/deepseek-v4.1-flash", "max", 2, True))
        self.assertEqual("high", self.route("coder", "--delivery", "E2")["effort"], "E2 did not fail")
        code, out = self.delegate("implementation_complete", "coder", *e1)
        self.assertEqual((code, out["model"], out["effort"]), (0, "opencode-go/deepseek-v4.1-flash", "max"))
        runs = [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["argv"][r["argv"].index("--model") + 1] for r in runs],
                         ["opencode-go/deepseek-v4.1-flash#high"] * 2 + ["opencode-go/deepseek-v4.1-flash#max"])
        self.assertTrue(all("--standalone" in r["argv"] for r in runs), "without it the permissions do not apply")
        self.assertIn("git push *", runs[0]["config"])
        saved = [json.loads(x) for x in (self.demand / "worker-runs.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(r["failures"], r["limit"]) for r in saved], [(1, 2), (2, 2), (2, 2)],
                         "a fix that ends well keeps the count until it is accepted")
        self.assertEqual(list(self.demand.glob("worker-live-*")), [], "the live file ends with the run")

    def test_parallel_routes_are_all_kept_and_a_missing_one_never_falls_back(self) -> None:
        deliveries = [f"T{n}" for n in range(1, 7)]
        procs = [self.spawn_aidw("route", "--host", "claude-code", "--role", "coder", "--delivery", d,
                                 "--demand", str(self.demand), "--json", env_extra=self.env) for d in deliveries]
        for proc in procs:
            out, err = proc.communicate(timeout=60)
            self.assertEqual(proc.returncode, 0, f"{out}{err}")
        history = json.loads((self.demand / "routes.json").read_text(encoding="utf-8"))["history"]
        self.assertEqual(sorted(h["delivery"] for h in history), deliveries)
        self.assertFalse((self.demand / "routes.json.lock").exists())

        proc = run_aidw(self.root, "delegate", "--agent", "coder", "--task", str(self.demand / "task.md"), "--demand",
                        str(self.demand), "--worktree", str(self.wt), "--delivery", "T9", env_extra=self.env)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("no route saved for coder on delivery T9", proc.stdout + proc.stderr)

    def test_invalid_result_is_failure_and_preserves_evidence(self) -> None:
        run_aidw(self.root, "workers", "deepseek")
        self.route("coder", "--delivery", "E1")
        for bad in ("malformed", "tests_passed"):
            code, out = self.delegate(bad, "coder", "--delivery", "E1", "--label", bad)
            self.assertEqual((code, out["state"], out["is_error"]), (1, "implementation_failed", True))
            self.assertIsNone(out["output"])
            self.assertIn("Invalid agent output", out["error"])
            self.assertTrue(Path(out["result_file"]).is_file())
            saved = json.loads((self.demand / f"resultado-coder-{bad}.json").read_text(encoding="utf-8"))
            self.assertIn("raw", saved)
        self.route("coder", "--delivery", "E2")
        code, out = self.delegate("implementation_complete", "coder", "--label", "wrong-delivery")
        self.assertEqual((code, out["state"]), (1, "implementation_failed"))
        self.assertIn("delivery does not match", out["error"])
        metrics = (self.demand / "metrics.md").read_text(encoding="utf-8")
        self.assertIn("implementation_failed", metrics)
        runs = [json.loads(x) for x in (self.demand / "worker-runs.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["ok"] for r in runs], [False, False, False])


    def test_providers_switch_and_keep_codex_across_workers_native(self) -> None:
        self.stub_cli("codex", CODEX_STUB)
        proc = run_aidw(self.root, "providers", "on", "codex", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout.strip())
        self.assertEqual(data["error"], "")
        self.assertEqual([row["name"] for row in data["providers"]],
                         ["claude", "opencode", "codex", "antigravity"])
        rows = {row["name"]: row for row in data["providers"]}
        self.assertEqual((rows["claude"]["state"], rows["claude"]["active"]), ("on", True))
        self.assertEqual((rows["codex"]["state"], rows["codex"]["active"], rows["codex"]["reason"]),
                         ("on", True, ""))
        state = self.root / ".aidw" / "providers-claude.json"
        self.assertEqual(json.loads(state.read_text(encoding="utf-8")), {"active": ["codex"]})

        proc = run_aidw(self.root, "providers", "on", "opencode", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.route("coder")["method"], "cli")
        proc = run_aidw(self.root, "providers", "off", "opencode", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout.strip())
        rows = {row["name"]: row for row in data["providers"]}
        self.assertEqual((rows["opencode"]["state"], rows["opencode"]["active"]), ("off", False))
        self.assertTrue(rows["codex"]["active"])
        self.assertEqual(self.route("coder")["method"], "native")
        self.assertEqual(json.loads(state.read_text(encoding="utf-8")), {"active": ["codex"]})

        self.assertEqual(run_aidw(self.root, "providers", "on", "opencode", "--json",
                                  env_extra=self.env).returncode, 0)
        self.assertEqual(run_aidw(self.root, "workers", "native", env_extra=self.env).returncode, 0)
        self.assertEqual(json.loads(state.read_text(encoding="utf-8")), {"active": ["codex"]})
        self.assertEqual(self.route("coder")["method"], "native")
        status = run_aidw(self.root, "status", env_extra=self.env)
        self.assertIn("Codex", status.stdout)
        self.assertNotIn("DeepSeek workers", status.stdout)

    def test_doctor_checks_only_active_worker_providers(self) -> None:
        self.stub_cli("codex", CODEX_STUB)
        self.stub_cli("agy", AGY_USAGE_STUB)
        proc = run_aidw(self.root, "doctor", env_extra=self.env)
        section = proc.stdout.split("== Providers ==", 1)[1].split("\n==", 1)[0]
        self.assertIn("no CLI provider turned on", section)
        self.assertNotIn("Codex", section)
        self.assertNotIn("Antigravity", section)

        proc = run_aidw(self.root, "providers", "on", "codex", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        proc = run_aidw(self.root, "doctor", env_extra=self.env)
        section = proc.stdout.split("== Providers ==", 1)[1].split("\n==", 1)[0]
        self.assertIn("[ok]    Codex: `codex` in PATH, logged in", section)
        self.assertNotIn("[error]", section)
        self.assertNotIn("Antigravity", section, "off providers are not checked")

        proc = run_aidw(self.root, "doctor", env_extra={**self.env, "CODEX_STUB_FAIL": "1"})
        section = proc.stdout.split("== Providers ==", 1)[1].split("\n==", 1)[0]
        self.assertIn("[warn]  Codex is on in Claude Code: not logged in: run `codex login`", section)
        self.assertNotIn("[error]", section)

    def test_providers_on_without_login_fails_without_writing(self) -> None:
        self.stub_cli("codex", CODEX_STUB)
        proc = run_aidw(self.root, "providers", "on", "codex", "--json",
                        env_extra={**self.env, "CODEX_STUB_FAIL": "1"})
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout.strip())
        self.assertIn("login", data["error"])
        self.assertNotIn("raw login failure", data["error"])
        rows = {row["name"]: row for row in data["providers"]}
        self.assertEqual((rows["codex"]["state"], rows["codex"]["active"]), ("off", False))
        self.assertFalse((self.root / ".aidw" / "providers-claude.json").exists())
        self.assertFalse((self.root / ".aidw" / "workers-claude.txt").exists())

    def test_providers_model_and_opencode_delegation_with_chosen_family(self) -> None:
        state = self.root / ".aidw" / "providers-claude.json"
        data = json.loads(run_aidw(self.root, "providers", "--json", env_extra=self.env).stdout)
        functions = {f["name"]: f for f in data["functions"]}
        self.assertEqual(functions["code"]["model"], "auto")
        self.assertEqual((data["providers"][0]["families"], data["providers"][0]["version"],
                          data["providers"][0]["new_models"]), ([], None, []))

        proc = run_aidw(self.root, "providers", "model", "code", "opus", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        functions = {f["name"]: f for f in data["functions"]}
        self.assertEqual((functions["code"]["provider"], functions["code"]["model"]), ("claude", "opus"))
        self.assertEqual(json.loads(state.read_text(encoding="utf-8")),
                         {"active": [], "models": {"code": {"claude": "opus"}}})
        routed = self.route("coder")
        self.assertEqual((routed["ok"], routed["model"], routed["model_id"], routed["effort"],
                          routed["chosen_model"]), (True, "opus", "opus", "high", True))
        text = run_aidw(self.root, "providers", env_extra=self.env)
        self.assertEqual(text.returncode, 0, text.stdout + text.stderr)
        self.assertTrue(any(line.split() == ["code", "claude", "opus"] for line in text.stdout.splitlines()),
                        text.stdout)

        before = state.read_bytes()
        bad = run_aidw(self.root, "providers", "model", "code", "nope", "--json", env_extra=self.env)
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        failed = json.loads(bad.stdout)
        self.assertIn("valid:", failed["error"])
        self.assertIn("opus", failed["error"])
        self.assertEqual(state.read_bytes(), before)

        cleared = run_aidw(self.root, "providers", "model", "code", "auto", "--json", env_extra=self.env)
        self.assertEqual(cleared.returncode, 0, cleared.stdout + cleared.stderr)
        self.assertEqual(json.loads(state.read_text(encoding="utf-8")), {"active": []})
        nobody = run_aidw(self.root, "providers", "model", "second_opinion", "opus", "--json",
                          env_extra=self.env)
        self.assertEqual(nobody.returncode, 1, nobody.stdout + nobody.stderr)
        self.assertIn("no provider", json.loads(nobody.stdout)["error"])
        self.assertEqual(json.loads(state.read_text(encoding="utf-8")), {"active": []})

        self.write_codex_models()
        explicit = run_aidw(self.root, "providers", "model", "code", "terra", "--provider", "codex", "--json",
                            env_extra=self.env)
        self.assertEqual(explicit.returncode, 0, explicit.stdout + explicit.stderr)
        self.assertEqual(json.loads(state.read_text(encoding="utf-8")),
                         {"active": [], "models": {"code": {"codex": "terra"}}})
        cleared = run_aidw(self.root, "providers", "model", "code", "auto", "--provider", "codex", "--json",
                           env_extra=self.env)
        self.assertEqual(cleared.returncode, 0, cleared.stdout + cleared.stderr)
        self.assertEqual(json.loads(state.read_text(encoding="utf-8")), {"active": []})

        self.assertEqual(run_aidw(self.root, "providers", "on", "opencode", "--json",
                                  env_extra=self.env).returncode, 0)
        proc = run_aidw(self.root, "providers", "model", "code", "kimi-pro-fast", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(json.loads(state.read_text(encoding="utf-8")),
                         {"active": ["opencode"], "models": {"code": {"opencode": "kimi-pro-fast"}}})
        first = self.route("coder", "--delivery", "E1")
        self.assertEqual((first["ok"], first["method"], first["provider"], first["model_id"], first["effort"],
                          first["chosen_model"]),
                         (True, "cli", "opencode", "opencode-go/kimi-k3.1-pro-fast", "high", True))
        code, out = self.delegate("implementation_complete", "coder", "--delivery", "E1")
        self.assertEqual((code, out["model"], out["effort"]),
                         (0, "opencode-go/kimi-k3.1-pro-fast", "high"))
        runs = [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(runs[-1]["argv"][runs[-1]["argv"].index("--model") + 1],
                         "opencode-go/kimi-k3.1-pro-fast#high")

        self.assertEqual(run_aidw(self.root, "providers", "model", "code", "step", "--json",
                                  env_extra=self.env).returncode, 0)
        second = self.route("coder", "--delivery", "E1")
        self.assertEqual((second["ok"], second["model_id"], second["effort"], second["chosen_model"]),
                         (True, "opencode-go/step-5", "", True))
        code, out = self.delegate("implementation_complete", "coder", "--delivery", "E1", "--label", "no-effort")
        self.assertEqual((code, out["model"], out["effort"]), (0, "opencode-go/step-5", ""))
        runs = [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(runs[-1]["argv"][runs[-1]["argv"].index("--model") + 1], "opencode-go/step-5")

        refused = run_aidw(self.root, "workers", "--profile", "codex", "deepseek", env_extra=self.env)
        self.assertEqual(refused.returncode, 1, refused.stdout + refused.stderr)
        self.assertIn("own models", refused.stdout)
        refused = run_aidw(self.root, "workers", "--profile", "antigravity", "deepseek", env_extra=self.env)
        self.assertEqual(refused.returncode, 1, refused.stdout + refused.stderr)
        legacy = self.root / ".aidw" / "workers-codex.txt"
        legacy.write_bytes(b"deepseek")
        listed = run_aidw(self.root, "workers", env_extra=self.env)
        self.assertEqual(listed.returncode, 0, listed.stdout + listed.stderr)
        self.assertTrue(any(line.split() == ["codex", "native"] for line in listed.stdout.splitlines()),
                        listed.stdout)
        self.assertEqual(run_aidw(self.root, "workers", "--profile", "codex", "native",
                                  env_extra=self.env).returncode, 0)
        self.assertFalse(legacy.exists())
        legacy.write_bytes(b"deepseek")
        install_refused = run_aidw(self.root, "install", "--profile", "codex", "--skip-cli", "--workers", "deepseek",
                                   env_extra=self.env)
        self.assertEqual(install_refused.returncode, 1, install_refused.stdout + install_refused.stderr)
        self.assertIn("own models", install_refused.stdout)
        self.assertFalse((self.tmp / "codex-home" / "agents").exists())

    def test_providers_assign_functions_route_and_survive_off_on(self) -> None:
        self.stub_cli("codex", CODEX_STUB)
        self.stub_cli("agy", AGY_USAGE_STUB)
        self.write_codex_models()
        self.write_gemini_models()
        state = self.root / ".aidw" / "providers-claude.json"
        proc = run_aidw(self.root, "providers", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout.strip())
        functions = {f["name"]: f for f in data["functions"]}
        self.assertEqual(list(functions),
                         ["explore", "code", "docs", "tests", "research", "second_opinion"])
        self.assertEqual((functions["code"]["provider"], functions["code"]["options"]),
                         ("claude", ["claude", "opencode", "codex"]))
        self.assertEqual((functions["second_opinion"]["provider"],
                          functions["second_opinion"]["options"]),
                         ("none", ["none", "codex", "antigravity"]))
        self.assertFalse(state.exists())

        proc = run_aidw(self.root, "providers", "assign", "code", "codex", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout.strip())
        functions = {f["name"]: f for f in data["functions"]}
        self.assertEqual(functions["code"]["provider"], "codex")
        self.assertEqual(json.loads(state.read_text(encoding="utf-8")),
                         {"active": ["codex"], "functions": {"code": "codex"}})
        routed = self.route("coder")
        self.assertEqual((routed["ok"], routed["method"], routed["provider"], routed["model_id"],
                          routed["effort"], routed["tier"]),
                         (True, "cli", "codex", "gpt-6.1-terra", "high", "mid"))
        planner = self.route("planner")
        self.assertEqual((planner["method"], planner["provider"]), ("inline", "claude"))
        proc = run_aidw(self.root, "providers", "assign", "tests", "codex", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        qa = self.route("qa", "--qa-task", "data")
        self.assertEqual((qa["ok"], qa["method"], qa["provider"], qa["model_id"], qa["effort"]),
                         (True, "cli", "codex", "gpt-6.1-terra", "medium"))
        text = run_aidw(self.root, "providers", env_extra=self.env)
        self.assertEqual(text.returncode, 0, text.stdout + text.stderr)
        self.assertIn("functions:", text.stdout)
        self.assertTrue(any(line.split() == ["code", "codex"] for line in text.stdout.splitlines()))

        proc = run_aidw(self.root, "providers", "off", "codex", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout.strip())
        functions = {f["name"]: f for f in data["functions"]}
        self.assertEqual(functions["code"]["provider"], "claude")
        self.assertEqual(json.loads(state.read_text(encoding="utf-8")),
                         {"active": [], "functions": {"code": "codex", "tests": "codex"}})
        self.assertEqual(self.route("coder")["method"], "native")
        self.assertEqual(self.route("planner")["method"], "native")

        proc = run_aidw(self.root, "providers", "on", "codex", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout.strip())
        functions = {f["name"]: f for f in data["functions"]}
        self.assertEqual(functions["code"]["provider"], "codex")
        self.assertEqual(json.loads(state.read_text(encoding="utf-8")),
                         {"active": ["codex"], "functions": {"code": "codex", "tests": "codex"}})
        self.assertEqual(self.route("coder")["provider"], "codex")

    def test_providers_assign_failures_invalid_options_and_context_block(self) -> None:
        state = self.root / ".aidw" / "providers-claude.json"
        proc = run_aidw(self.root, "providers", "assign", "code", "antigravity", "--json",
                        env_extra=self.env)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout.strip())
        self.assertIn("claude, opencode, codex", data["error"])
        self.assertFalse(state.exists())
        proc = run_aidw(self.root, "providers", "assign", "nope", "codex", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout.strip())
        self.assertIn("explore, code, docs, tests, research, second_opinion", data["error"])
        self.assertFalse(state.exists())

        proc = run_aidw(self.root, "providers", "assign", "docs", "claude", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(json.loads(state.read_text(encoding="utf-8")),
                         {"active": [], "functions": {"docs": "claude"}})
        self.stub_cli("codex", CODEX_STUB)
        before = state.read_bytes()
        proc = run_aidw(self.root, "providers", "assign", "code", "codex", "--json",
                        env_extra={**self.env, "CODEX_STUB_FAIL": "1"})
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout.strip())
        self.assertIn("login", data["error"])
        self.assertNotIn("raw login failure", data["error"])
        self.assertEqual(state.read_bytes(), before)

        self.stub_cli("agy", AGY_USAGE_STUB)
        ctx = self.root / "contexts" / "exemplo" / "context.toml"
        ctx.write_text(ctx.read_text(encoding="utf-8")
                       + '\n[execution]\nproviders = ["claude", "opencode", "codex"]\n', encoding="utf-8")
        proc = run_aidw(self.root, "providers", "assign", "explore", "antigravity", "--json",
                        env_extra=self.env)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout.strip())
        self.assertIn("blocked by the active context", data["error"])
        self.assertEqual(state.read_bytes(), before)
        functions = {f["name"]: f for f in data["functions"]}
        self.assertEqual(functions["explore"]["options"], ["claude", "opencode", "codex"])
        self.assertEqual(functions["research"]["options"], ["claude"])
        self.assertEqual(functions["second_opinion"]["options"], ["none", "codex"])

    def test_codex_commands_for_documenter_qa_explorer_and_coder(self) -> None:
        self.stub_cli("codex", CODEX_DELEGATE_STUB)
        self.write_route("documenter", "codex", "gpt-6.2-sol", "high")
        code, out = self.delegate_codex("doc-1", role="documenter")
        self.assertEqual(code, 0, out)
        entry = json.loads(self.log.read_text(encoding="utf-8").splitlines()[-1])
        argv = entry["argv"]
        self.assertEqual(argv[argv.index("-s") + 1], "workspace-write")
        self.assertEqual(argv[argv.index("-C") + 1], str(self.demand.resolve()))
        self.assertEqual(Path(entry["cwd"]).resolve(), self.demand.resolve())
        self.assertFalse(entry["stdin_has_note"])
        self.log.unlink(missing_ok=True)
        proc = run_aidw(self.root, "delegate", "--provider", "codex", "--agent", "documenter", "--task",
                        str(self.demand / "task.md"), "--demand", str(self.demand), "--label", "doc-2",
                        env_extra={**self.env, "STUB_ROLE": "documenter"})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        self.log.unlink(missing_ok=True)
        self.write_route("explorer", "codex", "gpt-6.2-sol", "high")
        code, out = self.delegate_codex("exp-1", role="explorer")
        self.assertEqual(code, 0, out)
        entry = json.loads(self.log.read_text(encoding="utf-8").splitlines()[-1])
        argv = entry["argv"]
        self.assertEqual(argv[argv.index("-s") + 1], "read-only")
        self.assertEqual(argv[argv.index("-C") + 1], str(self.wt.resolve()))
        self.assertTrue(entry["stdin_has_note"])

        self.log.unlink(missing_ok=True)
        self.write_route("qa", "codex", "gpt-6.2-sol", "medium")
        code, out = self.delegate_codex("qa-1", role="qa")
        self.assertEqual(code, 0, out)
        entry = json.loads(self.log.read_text(encoding="utf-8").splitlines()[-1])
        argv = entry["argv"]
        self.assertEqual(argv[argv.index("-s") + 1], "workspace-write")
        self.assertEqual(argv[argv.index("-C") + 1], str(self.wt.resolve()))
        self.assertIn("sandbox_workspace_write.network_access=true", argv)
        self.assertEqual(Path(entry["cwd"]).resolve(), self.wt.resolve())
        self.assertFalse(entry["stdin_has_note"])

        self.log.unlink(missing_ok=True)
        self.write_route("coder", "codex", "gpt-6.2-sol", "high")
        self.delegate_codex("dev-1", role="coder")
        argv = json.loads(self.log.read_text(encoding="utf-8").splitlines()[-1])["argv"]
        self.assertEqual([argv[i + 1] for i, x in enumerate(argv) if x == "--add-dir"], [str(self.demand.resolve())],
                         "the coder writes in the worktree and the demand, never in the other projects")
        self.assertTrue(any("url.aidw-push-blocked://.pushInsteadOf" in x for x in argv), argv)

        for role in ("coder", "qa"):
            with self.subTest(role=role):
                self.log.unlink(missing_ok=True)
                self.write_route(role, "codex", "gpt-6.2-sol", "high")
                proc = run_aidw(self.root, "delegate", "--provider", "codex", "--agent", role, "--task",
                                str(self.demand / "task.md"), "--demand", str(self.demand),
                                "--label", f"no-wt-{role}", env_extra=self.env)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                out = json.loads(proc.stdout.strip().splitlines()[-1])
                self.assertEqual(out["state"], "environment_blocked")
                self.assertIn("--worktree", out["error"])
                self.assertFalse(self.log.exists(), "codex must not start without the worktree")

    def test_second_opinion_antigravity_label_and_antigravity_refusals(self) -> None:
        self.stub_cli("agy", AGY_DELEGATE_STUB)
        self.write_gemini_models()
        state = self.root / ".aidw" / "providers-claude.json"
        proc = run_aidw(self.root, "providers", "assign", "second_opinion", "antigravity", "--json",
                        env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(json.loads(state.read_text(encoding="utf-8")),
                         {"active": ["antigravity"], "functions": {"second_opinion": "antigravity"}})
        routed = run_aidw(self.root, "route", "--host", "claude-code", "--role", "reviewer",
                          "--second-opinion", "--demand", str(self.demand), "--delivery", "E1", "--json",
                          env_extra=self.env)
        self.assertEqual(routed.returncode, 0, routed.stdout + routed.stderr)
        decision = json.loads(routed.stdout)
        self.assertEqual((decision["method"], decision["provider"], decision["model_id"],
                          decision["effort"], decision["tier"]),
                         ("cli", "antigravity", "gemini-4-neon-high", "high", "mid"))
        proc = run_aidw(self.root, "delegate", "--second-opinion", "--agent", "reviewer", "--task",
                        str(self.demand / "task.md"), "--demand", str(self.demand), "--worktree",
                        str(self.wt), "--delivery", "E1", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual((out["provider"], out["label"], out["state"], out["model"]),
                         ("antigravity", "task-antigravity", "review_approved", "gemini-4-neon-high"))
        self.assertTrue((self.demand / "resultado-reviewer-task-antigravity.md").is_file())

        proc = run_aidw(self.root, "providers", "assign", "second_opinion", "none", "--json",
                        env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        refused = run_aidw(self.root, "route", "--host", "claude-code", "--role", "reviewer",
                           "--second-opinion", "--demand", str(self.demand), "--no-save", "--json",
                           env_extra=self.env)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("providers assign second_opinion", json.loads(refused.stdout)["error"])

        self.log.unlink(missing_ok=True)
        for role in ("coder", "documenter", "qa"):
            with self.subTest(role=role):
                proc = run_aidw(self.root, "delegate", "--provider", "antigravity", "--agent", role,
                                "--task", str(self.demand / "task.md"), "--demand", str(self.demand),
                                "--worktree", str(self.wt), "--label", f"bad-{role}", env_extra=self.env)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                out = json.loads(proc.stdout.strip().splitlines()[-1])
                self.assertEqual(out["state"], "environment_blocked")
                self.assertIn("read-only roles", out["error"])
                self.assertFalse(self.log.exists())

    def wait_for(self, predicate, timeout: float = 15.0):
        end = time.time() + timeout
        while time.time() < end:
            value = predicate()
            if value:
                return value
            time.sleep(0.1)
        return None

    def test_codex_delegate_runs_in_worktree_and_records_provider(self) -> None:
        self.stub_cli("codex", CODEX_DELEGATE_STUB)
        self.write_route("coder", "codex", "gpt-6.2-sol", "high")
        code, out = self.delegate_codex("e1-r1")
        self.assertEqual(code, 0, out)
        self.assertEqual((out["provider"], out["state"], out["tokens_in"], out["tokens_out"]),
                         ("codex", "implementation_complete", 100, 20))
        entry = json.loads(self.log.read_text(encoding="utf-8").splitlines()[-1])
        argv = entry["argv"]
        self.assertEqual(argv[argv.index("-C") + 1], str(self.wt.resolve()))
        self.assertEqual(Path(entry["cwd"]).resolve(), self.wt.resolve())
        self.assertIn('approval_policy="never"', argv)
        self.assertIn("--json", argv)
        self.assertFalse(entry["stdin_has_note"])
        run = json.loads((self.demand / "worker-runs.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual((run["provider"], run["ok"], run["state"]),
                         ("codex", True, "implementation_complete"))
        self.assertEqual(list(self.demand.glob(".lock-*")), [])
        self.assertEqual(list(self.demand.glob("worker-live-*")), [])
        self.write_route("reviewer", "codex", "gpt-6.2-sol", "high")
        routes = self.demand / "routes.json"
        routes.write_text(routes.read_text(encoding="utf-8").replace('"cli"', '"native"'), encoding="utf-8")
        code, out = self.delegate_codex("headless", role="reviewer")
        self.assertEqual((code, out["provider"]), (0, "codex"), "the headless mode delegates without a cli route")
        self.assertEqual(list(self.demand.glob("guard-snapshot-*")), [], "the snapshot goes away with the run")

    def test_codex_failure_reason_and_does_not_count_for_opencode(self) -> None:
        self.stub_cli("codex", CODEX_DELEGATE_STUB)
        self.write_route("coder", "codex", "gpt-6.2-sol", "high")
        code, out = self.delegate_codex("e1-fail", env={"CODEX_STUB_MODE": "quota"})
        self.assertEqual((code, out["state"], out["provider"], out["reason"]),
                         (1, "environment_blocked", "codex", "quota"))
        run = json.loads((self.demand / "worker-runs.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual((run["provider"], run["ok"]), ("codex", False))
        self.assertEqual(run_aidw(self.root, "workers", "deepseek", env_extra=self.env).returncode, 0)
        routed = run_aidw(self.root, "route", "--host", "claude-code", "--role", "coder", "--delivery", "E1",
                          "--json", env_extra=self.env)
        self.assertEqual(routed.returncode, 0, routed.stdout + routed.stderr)
        decision = json.loads(routed.stdout)
        self.assertEqual((decision["provider"], decision["method"], decision["effort"],
                          decision["worker_failures"]),
                         ("opencode", "cli", "high", 0))

    def test_antigravity_delegate_command_prompt_file_and_refusal(self) -> None:
        self.stub_cli("agy", AGY_DELEGATE_STUB)
        self.write_route("reviewer", "antigravity", "gemini-4-neon-medium", "medium")
        code, out = self.delegate_agy("e1-r1")
        self.assertEqual(code, 0, out)
        self.assertEqual((out["provider"], out["state"], out["tokens_in"], out["tokens_out"]),
                         ("antigravity", "review_approved", 150, 20))
        entry = json.loads(self.log.read_text(encoding="utf-8").splitlines()[-1])
        argv = entry["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "gemini-4-neon-medium")
        self.assertEqual(argv[argv.index("--output-format") + 1], "stream-json")
        self.assertEqual(argv[argv.index("--print-timeout") + 1], "3600s")
        self.assertEqual(argv[argv.index("--settings") + 1],
                         '{"permissions":{"deny":["write_file(*)","command(*)"]}}')
        self.assertEqual(argv[argv.index("--add-dir") + 1], str(self.wt.resolve()))
        self.assertNotIn("--mode", argv)
        self.assertTrue(any(a.startswith("-p=") for a in argv))
        self.assertEqual(Path(entry["cwd"]).resolve(), self.demand.resolve())
        self.assertTrue(entry["prompt_exists"])
        self.assertTrue(entry["has_note"])
        self.assertTrue(entry["has_task"])
        self.assertEqual(list(self.demand.glob(".prompt-*")), [])
        self.assertEqual(list(self.demand.glob(".lock-*")), [])
        run = json.loads((self.demand / "worker-runs.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual((run["provider"], run["ok"], run["state"]), ("antigravity", True, "review_approved"))

        self.log.unlink(missing_ok=True)
        code_bad, out_bad = self.delegate_agy("e1-bad", "coder")
        self.assertEqual((code_bad, out_bad["state"]), (2, "environment_blocked"))
        self.assertIn("read-only roles", out_bad["error"])
        self.assertFalse(self.log.exists(), "agy must not start for a writing role")

    def test_duplicate_delegate_refused_and_dead_lock_taken(self) -> None:
        self.stub_cli("codex", CODEX_DELEGATE_STUB)
        self.write_route("coder", "codex", "gpt-6.2-sol", "high")
        args = ("delegate", "--provider", "codex", "--agent", "coder", "--task", str(self.demand / "task.md"),
                "--demand", str(self.demand), "--worktree", str(self.wt), "--label", "dup")
        proc = self.spawn_aidw(*args, env_extra={"CODEX_STUB_MODE": "sleep", "STUB_SLEEP": "30"})
        try:
            # The file exists an instant before its PID is written: wait for the content, not just the name.
            lock = self.wait_for(lambda: next((p for p in self.demand.glob(".lock-coder-dup*")
                                               if p.read_text(encoding="utf-8").strip()), None))
            self.assertIsNotNone(lock, "lock file with the running PID")
            self.assertEqual(lock.read_text(encoding="utf-8").strip(), str(proc.pid))
            live = self.wait_for(lambda: next((p for p in self.demand.glob("worker-live-*.json")
                                               if json.loads(p.read_text(encoding="utf-8")).get("action")), None))
            self.assertIsNotNone(live, "the running delegate keeps its live file")
            live_data = json.loads(live.read_text(encoding="utf-8"))
            self.assertEqual((live_data["provider"], live_data["action"]),
                             ("codex", {"kind": "shell", "target": "Get-ChildItem"}))
            code2, out2 = self.delegate_codex("dup")
            self.assertEqual((code2, out2["state"]), (2, "environment_blocked"))
            self.assertIn("already running", out2["error"])
            self.assertTrue(live.exists(), "the refused duplicate did not touch the live run")
            self.assertTrue(lock.exists())
        finally:
            if proc.poll() is None:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
                else:
                    proc.kill()
            try:
                proc.communicate(timeout=15)
            except (subprocess.TimeoutExpired, ValueError):
                pass
        # The killed process left its lock behind: a dead PID is taken over, not refused.
        self.assertTrue(lock.exists(), "killed process left its lock")
        code3, out3 = self.delegate_codex("dup")
        self.assertEqual((code3, out3["state"]), (0, "implementation_complete"))
        self.assertFalse(lock.exists())

    def test_antigravity_live_file_has_provider_and_action(self) -> None:
        self.stub_cli("agy", AGY_DELEGATE_STUB)
        self.write_route("reviewer", "antigravity", "gemini-4-neon-medium", "medium")
        args = ("delegate", "--provider", "antigravity", "--agent", "reviewer", "--task", str(self.demand / "task.md"),
                "--demand", str(self.demand), "--worktree", str(self.wt), "--label", "live")
        proc = self.spawn_aidw(*args, env_extra={"AGY_STUB_MODE": "sleep"})
        try:
            live = self.wait_for(lambda: next((p for p in self.demand.glob("worker-live-*.json")
                                               if json.loads(p.read_text(encoding="utf-8")).get("action")), None))
            self.assertIsNotNone(live, "live file with the search action")
            data = json.loads(live.read_text(encoding="utf-8"))
            self.assertEqual((data["provider"], data["action"]),
                             ("antigravity", {"kind": "web", "target": "python release notes"}))
            stdout, stderr = proc.communicate(timeout=30)
            self.assertEqual(proc.returncode, 0, stderr)
            self.assertEqual(json.loads(stdout.strip().splitlines()[-1])["tokens_in"], 150)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        self.assertEqual(list(self.demand.glob("worker-live-*")), [])

    def test_worker_timeouts_end_the_process_tree(self) -> None:
        self.stub_cli("codex", CODEX_DELEGATE_STUB)
        self.stub_cli("agy", AGY_DELEGATE_STUB)
        for provider in ("codex", "antigravity"):
            with self.subTest(provider=provider):
                marker = self.tmp / f"marker-{provider}"
                if provider == "codex":
                    self.write_route("coder", "codex", "gpt-6.2-sol", "high", "E1")
                    code, out = self.delegate_codex(f"to-{provider}", "--timeout", "1",
                                                    env={"CODEX_STUB_MODE": "timeout", "STUB_MARKER": str(marker)})
                else:
                    self.write_route("reviewer", "antigravity", "gemini-4-neon-medium", "medium", "E1")
                    code, out = self.delegate_agy(f"to-{provider}", "reviewer", "--timeout", "1",
                                                  env={"AGY_STUB_MODE": "timeout", "STUB_MARKER": str(marker)})
                self.assertEqual((code, out["state"]), (1, "environment_blocked"))
                self.assertIn("timeout of 1s", out["error"])
                time.sleep(2.5)
                self.assertFalse(marker.exists(), "the grandchild outlived the timeout")
                self.assertEqual(list(self.demand.glob(".lock-*")), [])
                self.assertEqual(list(self.demand.glob(".prompt-*")), [])
                self.assertEqual(list(self.demand.glob("worker-live-*")), [])
        usage = [json.loads(x) for x in (self.demand / "delivery-usage.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(u["delivery"], u["state"], u["cost_usd"]) for u in usage], [("E1", "failed", None)] * 2)

    def test_providers_usage_asks_codex_and_antigravity(self) -> None:
        self.stub_cli("codex", CODEX_USAGE_STUB)
        self.stub_cli("agy", AGY_USAGE_STUB)
        for name in ("codex", "antigravity"):
            proc = run_aidw(self.root, "providers", "on", name, "--json", env_extra=self.env)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        proc = run_aidw(self.root, "providers", "--usage", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("STUB-ACCOUNT-SECRET", proc.stdout)
        data = json.loads(proc.stdout.strip())
        self.assertEqual(data["error"], "")
        self.assertEqual([row["name"] for row in data["providers"]],
                         ["claude", "opencode", "codex", "antigravity"])
        rows = {row["name"]: row for row in data["providers"]}
        self.assertNotIn("usage", rows["claude"])
        self.assertNotIn("usage", rows["opencode"], "off providers are not asked")
        codex = rows["codex"]["usage"]
        self.assertEqual((codex["plan"], codex["error"]), ("plus", ""))
        self.assertEqual(codex["windows"]["5h"], {"percent": 12.0, "resetsAt": "2026-12-26T17:30:37Z"})
        self.assertEqual(codex["windows"]["7d"]["percent"], 34.0)
        self.assertNotIn("accountId", json.dumps(codex))
        antigravity = rows["antigravity"]["usage"]
        self.assertEqual((antigravity["plan"], antigravity["error"]), ("", ""))
        self.assertEqual(antigravity["windows"], {
            "5h": {"percent": 75.0, "resetsAt": "2026-12-26T17:30:40Z"},
            "7d": {"percent": 10.0, "resetsAt": "2027-01-01T21:25:58Z"},
        })
        text = run_aidw(self.root, "providers", "--usage", env_extra=self.env)
        self.assertEqual(text.returncode, 0, text.stdout + text.stderr)
        self.assertIn("5h", text.stdout)
        self.assertIn("12.0% used, resets 2026-12-26T17:30:37Z", text.stdout)
        self.assertIn("10.0% used, resets 2027-01-01T21:25:58Z", text.stdout)

    def test_second_opinion_route_and_delegate(self) -> None:
        self.stub_cli("codex", SECOND_OPINION_CODEX_STUB)
        codex_home = self.tmp / "codex-home"
        codex_home.mkdir(parents=True)
        (codex_home / "models_cache.json").write_text(json.dumps({"models": [
            {"slug": "gpt-6.2-sol", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}]},
            {"slug": "gpt-6.1-terra", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"},
                                                                    {"effort": "high"}]},
            {"slug": "gpt-6-luna", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}]},
        ]}), encoding="utf-8")
        proc = run_aidw(self.root, "providers", "on", "codex", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        normal = self.route("reviewer", "--delivery", "E1")
        self.assertEqual((normal["method"], normal["provider"]), ("native", "claude"))
        deepseek = self.route("coder", "--workers", "deepseek", "--no-save")
        self.assertEqual((deepseek["method"], deepseek["provider"]), ("cli", "opencode"))
        native = self.route("coder", "--workers", "native", "--no-save")
        self.assertEqual((native["method"], native["provider"]), ("native", "claude"))
        proc = run_aidw(self.root, "route", "--host", "claude-code", "--role", "reviewer", "--second-opinion",
                        "--demand", str(self.demand), "--delivery", "E1", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        second = json.loads(proc.stdout)
        self.assertEqual((second["ok"], second["role"], second["method"], second["provider"], second["model_id"],
                          second["effort"]),
                         (True, "reviewer:second-opinion", "cli", "codex", "gpt-6.2-sol", "high"))
        saved = json.loads((self.demand / "routes.json").read_text(encoding="utf-8"))
        self.assertEqual((saved["active"]["reviewer"]["method"], saved["active"]["reviewer"]["provider"]),
                         ("native", "claude"))
        self.assertEqual(saved["active"]["reviewer:second-opinion"]["provider"], "codex")
        self.assertEqual([h["role"] for h in saved["history"]][-2:], ["reviewer", "reviewer:second-opinion"])
        proc = run_aidw(self.root, "delegate", "--second-opinion", "--agent", "reviewer", "--task",
                        str(self.demand / "task.md"), "--demand", str(self.demand), "--worktree", str(self.wt),
                        "--delivery", "E1", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual((out["provider"], out["state"], out["model"], out["effort"], out["label"]),
                         ("codex", "review_approved", "gpt-6.2-sol", "high", "task-codex"))
        self.assertTrue((self.demand / "resultado-reviewer-task-codex.md").is_file())
        entry = json.loads(self.log.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(entry["argv"][entry["argv"].index("-s") + 1], "read-only")
        self.assertEqual(entry["argv"][entry["argv"].index("-C") + 1], str(self.wt.resolve()))
        self.assertTrue(entry["stdin_has_note"])
        self.assertEqual(list(self.demand.glob(".lock-*")), [])
        saved_after = json.loads((self.demand / "routes.json").read_text(encoding="utf-8"))
        self.assertEqual(saved_after["active"]["reviewer"], saved["active"]["reviewer"])
        off = run_aidw(self.root, "providers", "off", "codex", "--json", env_extra=self.env)
        self.assertEqual(off.returncode, 0, off.stdout + off.stderr)
        proc = run_aidw(self.root, "route", "--host", "claude-code", "--role", "reviewer", "--second-opinion",
                        "--demand", str(self.demand), "--delivery", "E1", "--no-save", "--json",
                        env_extra=self.env)
        self.assertNotEqual(proc.returncode, 0)
        refused = json.loads(proc.stdout)
        self.assertFalse(refused["ok"])
        self.assertIn("Codex is off", refused["error"])

    def test_researcher_routes_to_antigravity_and_delegates(self) -> None:
        self.stub_cli("agy", AGY_RESEARCH_STUB)
        gemini_home = self.tmp / "gemini-home"
        gemini_home.mkdir(parents=True)
        (gemini_home / "models_cache.json").write_text(json.dumps({"models": [
            "gemini-4-carbon-high", "gemini-4-neon-medium", "gemini-4-neon-high",
            "gemini-4-hydrogen-medium", "gemini-helium-medium",
        ]}), encoding="utf-8")
        proc = run_aidw(self.root, "providers", "on", "antigravity", "--json", env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        routed = self.route("researcher")
        self.assertEqual((routed["ok"], routed["method"], routed["provider"], routed["model_id"],
                          routed["effort"], routed["tier"]),
                         (True, "cli", "antigravity", "gemini-4-neon-medium", "medium", "mid"))
        saved = json.loads((self.demand / "routes.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["active"]["researcher"]["provider"], "antigravity")
        proc = run_aidw(self.root, "delegate", "--provider", "antigravity", "--agent", "researcher", "--task",
                        str(self.demand / "task.md"), "--demand", str(self.demand), "--worktree", str(self.wt),
                        env_extra=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual((out["provider"], out["state"], out["model"], out["effort"]),
                         ("antigravity", "research_complete", "gemini-4-neon-medium", "medium"))
        entry = json.loads(self.log.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(entry["argv"][entry["argv"].index("--model") + 1], "gemini-4-neon-medium")
        self.assertEqual(entry["argv"][entry["argv"].index("--settings") + 1],
                         '{"permissions":{"deny":["write_file(*)","command(*)"]}}')
        self.assertTrue(entry["prompt_exists"])
        self.assertTrue(entry["has_note"])
        self.assertTrue(entry["has_task"])
        self.assertTrue((self.demand / "resultado-researcher-task.md").is_file())
        fallback = self.route("researcher", "--without", "antigravity", "--no-save")
        self.assertEqual((fallback["ok"], fallback["method"], fallback["provider"]),
                         (True, "native", "claude"))

    def test_providers_usage_timeout_ends_processes_without_hiding_others(self) -> None:
        self.stub_cli("codex", CODEX_HANG_STUB)
        self.stub_cli("agy", AGY_USAGE_STUB)
        for name in ("codex", "antigravity"):
            proc = run_aidw(self.root, "providers", "on", name, "--json", env_extra=self.env)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        mark = self.tmp / "hang"
        started = time.monotonic()
        proc = run_aidw(self.root, "providers", "--usage", "--json",
                        env_extra={**self.env, "AIDW_USAGE_TIMEOUT_S": "1.5", "HANG_MARK": str(mark)})
        elapsed = time.monotonic() - started
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertLess(elapsed, 10, "the injected limit is short, not the 15 s default")
        self.assertNotIn("STUB-SECRET-STDERR", proc.stdout)
        data = json.loads(proc.stdout.strip())
        rows = {row["name"]: row for row in data["providers"]}
        self.assertEqual(rows["codex"]["usage"], {"plan": "", "windows": {}, "error": "timed out"})
        self.assertEqual(rows["antigravity"]["usage"]["windows"]["5h"]["percent"], 75.0)
        time.sleep(3)
        self.assertFalse((self.tmp / "child").exists(), "the child process ended with the tree")
        self.assertFalse((self.tmp / "parent").exists(), "the parent process ended with the tree")


if __name__ == "__main__":
    unittest.main()
