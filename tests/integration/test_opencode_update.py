"""The OpenCode update never replaces a program in use and goes back when the new version does not answer."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from support.apply_support import REPO

sys.path.insert(0, str(REPO))

from aidw_core.execution import opencode_update as up

SERVICE, WORKER = "opencode.exe serve --service", "opencode.exe run --standalone"


class OpenCodeUpdateTest(unittest.TestCase):
    def update(self, new="2.7.0", running=(), broken=(), check=False):
        """(result, commands run); `broken` versions install but do not answer."""
        ran, state = [], {"version": "2.6.7", "service": SERVICE in running}

        def run(*command, timeout=60):
            ran.append(" ".join(command))
            out = ""
            if command[:2] == ("npm", "install"):
                state["version"] = command[-1].rsplit("@", 1)[1]
            elif command[:2] == ("npm", "view"):
                out = new
            elif command == ("opencode", "--version"):
                out = "opencode v" + state["version"]
            elif command[:2] == ("opencode", "models"):
                out = "" if state["version"] in broken else "opencode-go/deepseek-v4.1-flash"
            elif command[:2] == ("opencode", "service"):
                state["service"] = command[2] == "start"
            return subprocess.CompletedProcess(command, 0, stdout=out, stderr="")

        def processes():
            return [c for c in running if c != SERVICE or state["service"]]
        with tempfile.TemporaryDirectory() as tmp, patch.object(up, "_run", run), \
                patch.object(up, "_processes", processes), patch.object(up, "_from_npm", return_value=True), \
                patch.object(up, "RESULT_FILE", Path(tmp, "r.json")), patch.object(up, "LOCK_FILE", Path(tmp, "l")):
            out = up.update(check)
            self.assertEqual(json.loads(Path(tmp, "r.json").read_text(encoding="utf-8"))["state"], out["state"])
            self.assertFalse(up.updating(), "the lock is gone")
        return out["state"], [c for c in ran if "install" in c or "service" in c], state

    def test_when_it_updates(self):
        for name, args, expected in (
                ("latest", {"new": "2.6.7"}, "current"), ("older", {"new": "2.6.6"}, "current"),
                ("beta", {"new": "2.7.0-beta.1"}, "error"), ("new major", {"new": "3.0.0"}, "major"),
                ("check", {"check": True}, "available"), ("worker running", {"running": (SERVICE, WORKER)}, "waiting")):
            with self.subTest(name):
                state, changes, _ = self.update(**args)
                self.assertEqual((state, changes), (expected, []))

    def test_restarts_the_server(self):
        state, changes, end = self.update(running=(SERVICE,))
        self.assertEqual((state, end), ("updated", {"version": "2.7.0", "service": True}))
        self.assertEqual(changes, ["opencode service stop", "npm install --global @opencode/cli@2.7.0", "opencode service start"])

    def test_goes_back(self):
        state, _, end = self.update(running=(SERVICE,), broken=("2.7.0",))
        self.assertEqual((state, end), ("error", {"version": "2.6.7", "service": True}))
