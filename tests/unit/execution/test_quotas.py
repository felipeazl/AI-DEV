import io
import json
import subprocess
import threading
import unittest
from unittest.mock import patch

from aidw_core.execution import quotas


class KeepOpen(io.StringIO):
    def close(self):
        pass


class FakeProc:
    def __init__(self, *, lines=(), stdout="", returncode=0, alive=False, timeout=False):
        self.stdin = KeepOpen()
        self.stdout = self
        self._lines = [line + "\n" for line in lines]
        self._stdout = stdout
        self.returncode = returncode
        self.alive = alive
        self.timeout = timeout
        self.killed = threading.Event()

    def readline(self):
        if self._lines:
            return self._lines.pop(0)
        return ""

    def poll(self):
        return None if self.alive else self.returncode

    def wait(self):
        self.alive = False

    def communicate(self, timeout=None):
        if self.timeout:
            raise subprocess.TimeoutExpired("cli", timeout)
        self.alive = False
        return self._stdout, "MARKER-STDERR"

    def close(self):
        pass


class BlockingProc(FakeProc):
    def readline(self):
        self.killed.wait(2)
        return ""

    def poll(self):
        return None if self.alive else self.returncode


class QuotasTest(unittest.TestCase):
    def test_codex_windows_null_unknown_and_missing_reset(self):
        message = {"id": 2, "result": {"accountId": "MARKER-ACCOUNT", "rateLimits": {
            "primary": {"usedPercent": 12, "windowDurationMins": 300, "resetsAt": 1798306237},
            "secondary": None,
            "unknown": {"usedPercent": 50, "windowDurationMins": 60, "resetsAt": 1798306237},
            "planType": "plus",
        }}}
        result = quotas._parse_codex(message)
        self.assertEqual(result, {"plan": "plus", "error": "", "windows": {
            "5h": {"percent": 12.0, "resetsAt": "2026-12-26T17:30:37Z"}}})
        self.assertNotIn("MARKER-ACCOUNT", json.dumps(result))

        monthly = quotas._parse_codex({"id": 2, "result": {"rateLimits": {
            "primary": {"usedPercent": 100, "windowDurationMins": 43200},
            "secondary": {"usedPercent": 0, "windowDurationMins": 10080, "resetsAt": "bad"},
        }}})
        self.assertEqual(monthly["windows"], {
            "7d": {"percent": 0.0, "resetsAt": ""},
            "30d": {"percent": 100.0, "resetsAt": ""},
        })
        self.assertEqual(quotas._parse_codex({"id": 2, "result": {"rateLimits": {
            "primary": {"usedPercent": 5, "windowDurationMins": 300}, "secondary": None,
        }}})["windows"]["5h"]["percent"], 5.0)

    def test_codex_error_invalid_and_marker_free(self):
        error = quotas._parse_codex({"id": 2, "error": {"message": "MARKER-ERROR"}})
        self.assertEqual(error, {"plan": "", "windows": {}, "error": "not signed in"})
        self.assertNotIn("MARKER-ERROR", json.dumps(error))
        for message in ({"id": 2}, {"id": 2, "result": "nope"},
                        {"id": 2, "result": {"rateLimits": "nope"}},
                        {"id": 2, "result": {"rateLimits": {
                            "primary": {"usedPercent": "12", "windowDurationMins": 300}}}}):
            with self.subTest(message=message):
                self.assertEqual(quotas._parse_codex(message)["error"], "unexpected answer")
        proc = FakeProc(alive=True, lines=[
            "not json",
            json.dumps({"method": "event", "params": {"ignored": True}}),
            json.dumps({"id": 1, "result": {}}),
            json.dumps({"id": 2, "result": {"accountId": "MARKER-ACCOUNT", "rateLimits": {
                "primary": {"usedPercent": 3, "windowDurationMins": 300, "resetsAt": 1798306237},
                "planType": "plus"}}}),
        ])
        with patch.object(quotas.shutil, "which", return_value="/bin/codex"), \
                patch.object(quotas.subprocess, "Popen", return_value=proc) as popen, \
                patch.object(quotas, "kill_tree") as kill:
            result = quotas.codex_usage()
        self.assertEqual(result["windows"]["5h"]["percent"], 3.0)
        self.assertNotIn("MARKER-ACCOUNT", json.dumps(result))
        self.assertEqual(kill.call_count, 1)
        self.assertEqual(popen.call_args.args[0], ["/bin/codex", "app-server"])
        self.assertIs(popen.call_args.kwargs["stderr"], subprocess.DEVNULL)
        written = [json.loads(line) for line in proc.stdin.getvalue().splitlines()]
        self.assertEqual(written, [
            {"id": 1, "method": "initialize",
             "params": {"clientInfo": {"name": "aidw", "title": "AiDW", "version": "0"}}},
            {"method": "initialized"},
            {"id": 2, "method": "account/rateLimits/read"},
        ])
        with patch.object(quotas.shutil, "which", return_value=None):
            self.assertEqual(quotas.codex_usage()["error"], "not installed")

    def test_codex_timeout_ends_the_process_tree(self):
        proc = BlockingProc(alive=True)
        before = set(threading.enumerate())

        def kill(proc_):
            proc_.alive = False
            proc_.killed.set()

        with patch.object(quotas.shutil, "which", return_value="/bin/codex"), \
                patch.object(quotas.subprocess, "Popen", return_value=proc), \
                patch.object(quotas, "kill_tree", side_effect=kill) as kill_mock:
            result = quotas.codex_usage(timeout=0.05)
        self.assertEqual((result["error"], result["windows"]), ("timed out", {}))
        self.assertTrue(kill_mock.called)
        self.assertTrue(all(thread in before for thread in threading.enumerate()),
                        "the timeout timer thread ended")

    def test_antigravity_formats_and_ignores_3p(self):
        payload = {"command": {"data": {"groups": [
            {"buckets": [
                {"id": "gemini-5h", "remaining_fraction": 0.25, "reset_time": "2026-12-26T17:30:40Z"},
                {"id": "3p-model", "remaining_fraction": 0.1},
            ]},
            {"buckets": [{"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.90}]},
        ]}}}
        result = quotas._parse_antigravity(payload)
        self.assertEqual(result, {"plan": "", "error": "", "windows": {
            "5h": {"percent": 75.0, "resetsAt": "2026-12-26T17:30:40Z"},
            "7d": {"percent": 10.0, "resetsAt": ""},
        }})
        self.assertNotIn("3p-model", json.dumps(result))
        for bad in ({}, {"command": {"data": {"groups": "nope"}}},
                    {"command": {"data": {"groups": [{"buckets": [
                        {"id": "gemini-5h", "remaining_fraction": "half"}]}]}}}):
            with self.subTest(bad=bad):
                self.assertEqual(quotas._parse_antigravity(bad)["error"], "unexpected answer")

    def test_antigravity_cli_errors_and_timeout(self):
        with patch.object(quotas.shutil, "which", return_value=None):
            self.assertEqual(quotas.antigravity_usage()["error"], "not installed")
        with patch.object(quotas.shutil, "which", return_value="/bin/agy"), \
                patch.object(quotas.subprocess, "Popen",
                             return_value=FakeProc(stdout='{"command":"MARKER-STDERR"', returncode=1)):
            result = quotas.antigravity_usage()
        self.assertEqual(result, {"plan": "", "windows": {}, "error": "not signed in"})
        self.assertNotIn("MARKER-STDERR", json.dumps(result))
        with patch.object(quotas.shutil, "which", return_value="/bin/agy"), \
                patch.object(quotas.subprocess, "Popen",
                             return_value=FakeProc(stdout="not json", returncode=0)):
            self.assertEqual(quotas.antigravity_usage()["error"], "unexpected answer")
        proc = FakeProc(timeout=True, alive=True)
        with patch.object(quotas.shutil, "which", return_value="/bin/agy"), \
                patch.object(quotas.subprocess, "Popen", return_value=proc), \
                patch.object(quotas, "kill_tree") as kill:
            result = quotas.antigravity_usage(timeout=0.05)
        self.assertEqual(result["error"], "timed out")
        self.assertTrue(kill.called)

    def test_opencode_windows_tokens_and_missing_quota(self):
        usage = {
            "today": {"tokens": 10, "calls": 1},
            "week": {"tokens": 70, "calls": 3},
            "quota": {
                "5h": {"percent": 80, "resetsAt": "2026-12-26T17:30:40Z"},
                "7d": {"percent": 1, "resetsAt": ""},
                "30d": {"percent": 0, "resetsAt": ""},
            },
        }
        with patch.object(quotas.opencode, "go_usage", return_value=usage):
            result = quotas.opencode_usage()
        self.assertEqual(result, {"plan": "", "error": "", "tokens": {
            "today": usage["today"], "week": usage["week"]}, "windows": {
            "5h": {"percent": 80.0, "resetsAt": "2026-12-26T17:30:40Z"},
            "7d": {"percent": 1.0, "resetsAt": ""},
            "30d": {"percent": 0.0, "resetsAt": ""},
        }})
        without = {key: value for key, value in usage.items() if key != "quota"}
        with patch.object(quotas.opencode, "go_usage", return_value=without):
            result = quotas.opencode_usage()
        self.assertEqual(result["error"], "quota unavailable")
        self.assertEqual(result["windows"], {})
        self.assertEqual(result["tokens"], {"today": usage["today"], "week": usage["week"]})
        with patch.object(quotas.opencode, "go_usage", return_value={}):
            result = quotas.opencode_usage()
        self.assertEqual((result["error"], result["windows"]), ("quota unavailable", {}))

    def test_usage_queries_in_parallel_and_isolates_failures(self):
        barrier = threading.Barrier(2, timeout=2)

        def parallel(name):
            def query():
                barrier.wait()
                return {"plan": name, "windows": {}, "error": ""}
            return query

        def broken():
            raise RuntimeError("MARKER-SECRET")

        with patch.object(quotas, "codex_usage", side_effect=parallel("slow")), \
                patch.object(quotas, "antigravity_usage", side_effect=parallel("slow2")), \
                patch.object(quotas, "opencode_usage", side_effect=broken):
            result = quotas.usage(["codex", "antigravity", "opencode", "claude", "nope"])
        self.assertEqual(result["codex"]["plan"], "slow")
        self.assertEqual(result["antigravity"]["plan"], "slow2")
        self.assertEqual(result["opencode"], {"plan": "", "windows": {}, "error": "unexpected answer"})
        self.assertEqual(set(result), {"codex", "antigravity", "opencode"})
        self.assertNotIn("MARKER-SECRET", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
