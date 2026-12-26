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

from aidw_core.execution.live import LiveRun, action_of, run_streaming


class WorkerLiveTest(unittest.TestCase):
    def test_file_follows_the_events_and_ends(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / "worker-live-1.json"
            old.write_text("{}", encoding="utf-8")
            os.utime(old, (1, 1))
            live = LiveRun(tmp, {"agent": "dev"})
            self.assertFalse(old.exists(), "left by a killed run")
            live.event({"type": "tool_use", "part": {"tool": "write", "state": {"input": {"path": "C:\\x\\a.py"}}}})
            for _ in range(2):
                live.event({"type": "step_finish", "part": {"tokens": {"input": 4, "output": 2, "cache": {"read": 4}}}})
            data = json.loads(live.path.read_text(encoding="utf-8"))
            self.assertEqual((data["tokens"], data["action"]), (20, {"kind": "edit", "target": "a.py"}))
            live.close()
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_action_without_input(self):
        self.assertEqual(action_of({"tool": "todo"}), {"kind": "other", "target": "todo"})

    def test_lines_arrive_during_the_run(self):
        code = "import sys,time; print(sys.stdin.read(), flush=True); time.sleep(1); print('b'); sys.exit(3)"
        seen = []
        out, _, exit_code = run_streaming([sys.executable, "-c", code], cwd=".", text="a", env=dict(os.environ), timeout=30,
                                          on_line=lambda line: seen.append((line.strip(), time.monotonic())), on_beat=lambda: None)
        self.assertEqual((out.split(), exit_code), (["a", "b"], 3))
        self.assertGreater(seen[1][1] - seen[0][1], 0.5)

    def test_timeout_ends_the_children_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            mark = Path(tmp) / "mark"
            child = f"import time; time.sleep(3); open({str(mark)!r}, 'w').close()"
            parent = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"
            with self.assertRaises(subprocess.TimeoutExpired):
                run_streaming([sys.executable, "-c", parent], cwd=".", text="", env=dict(os.environ), timeout=1.5,
                              on_line=lambda line: None, on_beat=lambda: None)
            time.sleep(3)
            self.assertFalse(mark.exists())


if __name__ == "__main__":
    unittest.main()
