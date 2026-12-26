"""DeepSeek workers end to end, with a stub `opencode`: the switch, the runs and the move from High to Max."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from support.apply_support import git, make_sandbox, run_aidw

STUB = '''import json, os, sys
if sys.argv[1] == "models":
    print("opencode-go/deepseek-v4.1-flash")
    sys.exit()
sys.stdin.buffer.read()
with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "config": os.environ["OPENCODE_CONFIG_CONTENT"]}) + "\\n")
state = os.environ["STUB_STATE"]
if state == "error":
    print(json.dumps({"type": "error", "error": {"message": "provider down"}}))
else:
    print(json.dumps({"type": "text", "part": {"text": json.dumps({"state": state})}}))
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

    def route(self, role: str = "coder", *extra: str) -> dict:
        proc = run_aidw(self.root, "route", "--host", "claude-code", "--role", role, "--demand", str(self.demand),
                        "--json", *extra, env_extra=self.env)
        return json.loads(proc.stdout)

    def delegate(self, state: str, role: str = "coder", *extra: str) -> tuple[int, dict]:
        proc = run_aidw(self.root, "delegate", "--provider", "opencode", "--agent", role, "--task",
                        str(self.demand / "task.md"), "--demand", str(self.demand), "--worktree", str(self.wt), *extra,
                        env_extra={**self.env, "STUB_STATE": state})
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
