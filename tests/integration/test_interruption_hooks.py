from __future__ import annotations

import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support.apply_support import WorktreeSupport, load_aidw, make_sandbox


class InterruptionHooksTest(WorktreeSupport, unittest.TestCase):
    """StopFailure records an interruption in an orchestrator-mode demand; PreCompact prints a bounded
    plain-text instruction for the compaction summary."""

    def hook(self, root: Path, payload: dict, env_extra: dict | None = None) -> tuple[int, str, str]:
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", **(env_extra or {})}
        proc = subprocess.run([sys.executable, str(root / "aidw_guard.py")],
                              input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                              capture_output=True, cwd=root, env=env, timeout=30)
        return (proc.returncode, proc.stdout.decode("utf-8", errors="replace"),
                proc.stderr.decode("utf-8", errors="replace"))

    def hook_raw(self, root: Path, raw: bytes) -> tuple[int, str, str]:
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        proc = subprocess.run([sys.executable, str(root / "aidw_guard.py")], input=raw,
                              capture_output=True, cwd=root, env=env, timeout=30)
        return (proc.returncode, proc.stdout.decode("utf-8", errors="replace"),
                proc.stderr.decode("utf-8", errors="replace"))

    def make_hook_root(self, tmp: Path, session: str = "abcdefgh123456") -> tuple[Path, Path]:
        root = make_sandbox(tmp, "claude", "native", "exemplo", minimal=True)
        folder = root / "contexts" / "exemplo" / "demandas" / "us-42"
        folder.mkdir(parents=True)
        (folder / "demand.json").write_text(json.dumps({"id": "us-42", "step": "IMPLEMENT"}), encoding="utf-8")
        state = root / "state"
        state.mkdir(parents=True, exist_ok=True)
        sessions = {
            session: {"plugin": "aidw", "provider": "claude", "demand": "us-42",
                      "folder": folder.as_posix(), "since": "2026-12-26T10:00:00"},
            "nodemand123456": {"plugin": "aidw", "provider": "claude", "since": "2026-12-26T10:00:00"},
        }
        (state / "sessions.json").write_text(json.dumps(sessions), encoding="utf-8")
        return root, folder

    def test_stop_failure_writes_for_the_three_errors_only(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root, folder = self.make_hook_root(Path(tmp).resolve())
            interruption = folder / "interruption.json"
            for error in ("rate_limit", "billing_error", "server_error"):
                interruption.unlink(missing_ok=True)
                code, out, err = self.hook(root, {
                    "hook_event_name": "StopFailure", "session_id": "abcdefgh123456", "error": error,
                    "error_details": "private details", "last_assistant_message": "private assistant text",
                    "cwd": str(root),
                })
                self.assertEqual((code, out, err), (0, "", ""))
                self.assertTrue(interruption.is_file(), error)
                record = json.loads(interruption.read_text(encoding="utf-8"))
                self.assertEqual(set(record), {"at", "session", "provider", "error", "step"})
                self.assertEqual((record["session"], record["provider"], record["error"], record["step"]),
                                 ("abcdefgh", "claude", error, "IMPLEMENT"))
                datetime.datetime.fromisoformat(record["at"])
                text = interruption.read_text(encoding="utf-8")
                self.assertNotIn("private details", text)
                self.assertNotIn("private assistant text", text)
                self.assertEqual(list(folder.glob("interruption.json.*.tmp")), [], "atomic write leaves no temp file")

            interruption.unlink(missing_ok=True)
            code, out, err = self.hook(root, {
                "hook_event_name": "StopFailure", "session_id": "abcdefgh123456", "error": "invalid_request",
            })
            self.assertEqual((code, out, err), (0, "", ""))
            self.assertFalse(interruption.exists(), "other errors are not recorded")

            code, out, err = self.hook(root, {
                "hook_event_name": "StopFailure", "session_id": "not-in-mode", "error": "rate_limit",
                "cwd": str(root),
            })
            self.assertEqual((code, out, err), (0, "", ""))
            self.assertFalse(interruption.exists(), "outside orchestrator mode nothing is written")

            code, out, err = self.hook(root, {
                "hook_event_name": "StopFailure", "session_id": "nodemand123456", "error": "rate_limit",
                "cwd": str(root),
            })
            self.assertEqual((code, out, err), (0, "", ""))
            self.assertFalse(interruption.exists(), "a session without a demand writes nothing")

            missing = Path(tmp) / "missing-demand"
            state = root / "state" / "sessions.json"
            sessions = json.loads(state.read_text(encoding="utf-8"))
            sessions["gone12345678"] = {"plugin": "aidw", "provider": "claude", "folder": missing.as_posix()}
            state.write_text(json.dumps(sessions), encoding="utf-8")
            code, out, err = self.hook(root, {
                "hook_event_name": "StopFailure", "session_id": "gone12345678", "error": "server_error",
                "cwd": str(root),
            })
            self.assertEqual((code, out, err), (0, "", ""))
            self.assertFalse(missing.exists(), "a missing demand folder is not created")

    def test_pre_compact_preserves_context_and_respects_the_limit(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root, folder = self.make_hook_root(Path(tmp).resolve())
            demand_file = folder / "demand.json"
            demand = {
                "id": "us-42", "step": "REVIEW",
                "dead_ends": [{"text": "Tried café path — still broken", "at": "2026-12-26T10:00:00"}],
                "open_questions": [{"text": "Ação do usuário?", "at": "2026-12-26T10:01:00"}],
            }
            demand_file.write_text(json.dumps(demand, ensure_ascii=False), encoding="utf-8")
            code, out, err = self.hook(root, {
                "hook_event_name": "PreCompact", "session_id": "abcdefgh123456", "trigger": "auto",
            }, env_extra={"PYTHONIOENCODING": "cp1252"})
            self.assertEqual((code, err), (0, ""))
            text = out.rstrip("\n")
            self.assertLessEqual(len(text), 1500)
            for part in ("us-42", folder.as_posix(), "REVIEW", "user's decisions", "delegations in progress",
                         "café", "Ação do usuário?"):
                self.assertIn(part, text)
            with self.assertRaises(json.JSONDecodeError):
                json.loads(out)

            demand["dead_ends"] = [
                {"text": f"dead-{i} " + "a" * 300, "at": "2026-12-26T10:00:00"} for i in range(20)
            ]
            demand["open_questions"] = [
                {"text": f"open-{i} " + "b" * 300, "at": "2026-12-26T10:01:00"} for i in range(20)
            ]
            demand_file.write_text(json.dumps(demand, ensure_ascii=False), encoding="utf-8")
            code, out, err = self.hook(root, {"hook_event_name": "PreCompact", "session_id": "abcdefgh123456"})
            self.assertEqual((code, err), (0, ""))
            text = out.rstrip("\n")
            self.assertLessEqual(len(text), 1500)
            for part in ("Dead ends:", "Open questions:", "dead-19 ", "open-19 ", "…"):
                self.assertIn(part, text)
            self.assertNotIn("dead-0 ", text, "the oldest are the ones cut")

            code, out, err = self.hook(root, {
                "hook_event_name": "PreCompact", "session_id": "not-in-mode", "cwd": str(root),
            })
            self.assertEqual((code, out, err), (0, "", ""))
            code, out, err = self.hook(root, {"hook_event_name": "PreCompact", "session_id": "nodemand123456"})
            self.assertEqual((code, out, err), (0, "", ""), "a session without a demand prints nothing")

            for raw in (b"{not json", b"[]"):
                code, out, err = self.hook_raw(root, raw)
                self.assertEqual((code, out, err), (0, "", ""), "invalid input never blocks the session")

    def test_plugin_registers_stop_failure_and_pre_compact(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            aidw = load_aidw(root)
            plug = aidw.build_plugin(aidw.load_config(), aidw.load_catalog(), aidw.Report(quiet=True))
            hooks = json.loads(plug["files"]["plugins/aidw/hooks/hooks.json"])["hooks"]
            expected = f'python "{(root / "aidw_guard.py").as_posix()}"'
            self.assertEqual(hooks["StopFailure"][0]["matcher"], "rate_limit|billing_error|server_error")
            self.assertEqual(hooks["StopFailure"][0]["hooks"][0]["command"], expected)
            self.assertEqual(hooks["PreCompact"][0]["hooks"][0]["command"], expected)
            self.assertEqual(hooks["SessionStart"][0]["hooks"][0]["command"], expected)
