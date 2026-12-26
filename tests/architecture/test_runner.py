import importlib.util
import socket
import subprocess
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("aidw_test_runner", Path(__file__).resolve().parents[1] / "run.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class RunnerControlsTest(unittest.TestCase):
    def test_external_io_is_blocked_and_restored(self):
        original = socket.socket
        with runner.unit_io_controls():
            for operation in (lambda: open("unused"), lambda: socket.socket(),
                              lambda: subprocess.Popen(["unused"])):
                with self.subTest(operation=operation), self.assertRaises(AssertionError):
                    operation()
        self.assertIs(socket.socket, original)

    def test_suite_discovery_and_filter(self):
        ids = runner.test_ids(["RunnerControlsTest"], "architecture")
        self.assertTrue(ids)
        self.assertTrue(all("RunnerControlsTest" in name for name in ids))
        self.assertEqual(runner.test_ids(["no_such_test_123"], "unit"), [])
