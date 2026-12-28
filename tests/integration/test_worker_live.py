"""Live progress of a CLI worker: the file while it runs, the end of it and the timeout."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from support.apply_support import REPO

sys.path.insert(0, str(REPO))

from aidw_core.execution.live import (
    LiveRun, action_of, antigravity_live_event, codex_live_event, run_streaming, step_tokens,
)


class WorkerLiveTest(unittest.TestCase):
    def test_file_follows_the_events_and_ends(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / "worker-live-1.json"
            old.write_text("{}", encoding="utf-8")
            os.utime(old, (1, 1))
            live = LiveRun(tmp, {"agent": "dev", "provider": "opencode"})
            self.assertFalse(old.exists(), "left by a killed run")
            live.event(action_of({"tool": "write", "state": {"input": {"path": "C:\\x\\a.py"}}}), None)
            for _ in range(2):
                live.event(None, sum(step_tokens({"tokens": {"input": 4, "output": 2, "cache": {"read": 4}}})))
            data = json.loads(live.path.read_text(encoding="utf-8"))
            self.assertEqual((data["tokens"], data["action"], data["provider"]),
                             (20, {"kind": "edit", "target": "a.py"}, "opencode"))
            live.close()
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_action_without_input(self):
        self.assertEqual(action_of({"tool": "todo"}), {"kind": "other", "target": "todo"})

    def test_codex_events_translate_to_action_and_tokens(self):
        action, tokens = codex_live_event({"type": "item.started", "item": {
            "type": "command_execution",
            "command": '"C:\\Program Files\\PowerShell\\7\\pwsh.exe" -Command "Get-ChildItem -Recurse"'}})
        self.assertEqual((action, tokens), ({"kind": "shell", "target": "Get-ChildItem -Recurse"}, None))
        action, _ = codex_live_event({"type": "item.started", "item": {"type": "file_change", "changes": [
            {"path": "C:\\repo\\src\\Main.cs"}]}})
        self.assertEqual(action, {"kind": "edit", "target": "Main.cs"})
        action, _ = codex_live_event({"type": "item.started", "item": {
            "type": "mcp_tool_call", "server": "docs", "tool": "search"}})
        self.assertEqual(action, {"kind": "other", "target": "docs.search"})
        action, _ = codex_live_event({"type": "item.started", "item": {"type": "web_search", "query": "a b"}})
        self.assertEqual(action, {"kind": "web", "target": "a b"})
        self.assertEqual(codex_live_event({"type": "item.started", "item": {"type": "tool_call"}}), (None, None))
        self.assertEqual(codex_live_event({"type": "turn.completed", "usage": {
            "input_tokens": 10, "output_tokens": 4, "reasoning_output_tokens": 9}}), (None, 14))

    def test_antigravity_events_translate_to_action_and_tokens(self):
        step = lambda state, kind, **extra: {"event": "step_update", "step_update": {
            "state": state, "step_type": kind, **extra}}
        action, tokens = antigravity_live_event(step("ACTIVE", "tool", tool_name="search_web", tool_info={
            "parameters": {"query": "python release notes"}}))
        self.assertEqual((action, tokens), ({"kind": "web", "target": "python release notes"}, None))
        action, tokens = antigravity_live_event(step("ACTIVE", "tool", tool_name="read_file", tool_info={
            "parameters": {"path": "C:\\repo\\a.py"}}))
        self.assertEqual((action, tokens), ({"kind": "read", "target": "a.py"}, None))
        self.assertEqual(antigravity_live_event(step("DONE", "tool", tool_name="search_web")), (None, None))
        action, tokens = antigravity_live_event(step("DONE", "agent_response", usage={
            "input_tokens": 10, "cache_read_tokens": 5, "output_tokens": 7, "thinking_tokens": 3}))
        self.assertEqual((action, tokens), (None, 22))
        self.assertEqual(antigravity_live_event(step("ACTIVE", "agent_response", usage={
            "input_tokens": 10, "output_tokens": 7})), (None, None))

    def test_lines_arrive_during_the_run(self):
        code = "import sys,time; print(sys.stdin.read(), flush=True); time.sleep(1); print('b'); sys.exit(3)"
        seen = []
        out, _, exit_code = run_streaming([sys.executable, "-c", code], cwd=".", text="a", env=dict(os.environ), timeout=30,
                                          on_line=lambda line: seen.append((line.strip(), time.monotonic())), on_beat=lambda: None)
        self.assertEqual((out.split(), exit_code), (["a", "b"], 3))
        self.assertGreater(seen[1][1] - seen[0][1], 0.5)

    def test_timeout_ends_the_children_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            # The child signals all the time instead of once at a fixed hour: how long the kill takes does not matter.
            beat = Path(tmp) / "beat"
            child = ("import time\nfor _ in range(300):\n"
                     f"    with open({str(beat)!r}, 'a') as f: f.write('.')\n    time.sleep(0.1)")
            parent = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"
            with self.assertRaises(subprocess.TimeoutExpired):
                run_streaming([sys.executable, "-c", parent], cwd=".", text="", env=dict(os.environ), timeout=3,
                              on_line=lambda line: None, on_beat=lambda: None)
            self.assertTrue(beat.exists(), "the child started before the timeout")
            time.sleep(0.3)  # a write already under way when the kill returned
            size = beat.stat().st_size
            time.sleep(1.5)
            self.assertEqual(beat.stat().st_size, size, "the child kept running after the kill")


if __name__ == "__main__":
    unittest.main()
