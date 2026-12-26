from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from support.apply_support import WorktreeSupport, make_sandbox


class ExecutionTraceIntegrationTest(WorktreeSupport, unittest.TestCase):
    def test_record_emits_and_persists_execution_trace_for_t3_match(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-execution-trace-") as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            demand = root / "contexts" / "exemplo" / "demandas" / "trace-match"
            code, out = self.aidw_json(
                root, "record", "--agent", "coder", "--label", "t3-match", "--demand", str(demand),
                "--provider", "gemini", "--host", "t3", "--t3-task", "task-1",
                "--model", "gemini-4-hydrogen", "--effort", "low",
                "--executed-model", "gemini-4-hydrogen-low", "--state", "implementation_complete",
            )
            self.assertEqual(code, 0, out)
            self.assertEqual(out["execution"], {
                "requested_model": "gemini-4-hydrogen", "requested_effort": "low",
                "executed_model": "gemini-4-hydrogen-low", "executed_effort": "low",
                "source": "explicit", "model_status": "match", "effort_status": "match",
            })
            self.assertEqual((out["agent"], out["provider"], out["host"], out["t3_task"]),
                             ("coder", "gemini", "t3", "task-1"))
            lines = (demand / "executions.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            persisted = json.loads(lines[0])
            for key in ("agent", "provider", "host", "t3_task", "label", "execution"):
                self.assertIn(key, persisted)
            self.assertEqual(persisted["execution"], out["execution"])

    def test_record_marks_model_mismatch_and_unknown_without_evidence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-execution-trace-") as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            demand = root / "contexts" / "exemplo" / "demandas" / "trace-status"
            base = ("record", "--agent", "coder", "--demand", str(demand), "--provider", "gemini",
                    "--host", "t3", "--model", "gemini-4-hydrogen", "--effort", "low", "--state", "x")
            code, mismatch = self.aidw_json(root, *base, "--label", "mismatch",
                                            "--executed-model", "gemini-4-neon-medium")
            self.assertEqual(code, 0, mismatch)
            self.assertEqual((mismatch["execution"]["model_status"], mismatch["execution"]["effort_status"]),
                             ("mismatch", "mismatch"))
            code, unknown = self.aidw_json(root, *base, "--label", "unknown", "--usage-model", "claude-opus-5-5")
            self.assertEqual(code, 0, unknown)
            self.assertEqual((unknown["execution"]["executed_model"], unknown["execution"]["executed_effort"],
                              unknown["execution"]["source"], unknown["execution"]["model_status"],
                              unknown["execution"]["effort_status"]),
                             (None, None, "unknown", "unknown", "unknown"))
            lines = (demand / "executions.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 2)
            self.assertEqual([json.loads(line)["label"] for line in lines], ["mismatch", "unknown"])

    def test_claude_alias_and_codex_session_evidence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-trace-") as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            demand = root / "state" / "trace"
            base = ("record", "--agent", "explorer", "--demand", str(demand), "--effort", "medium")
            code, out = self.aidw_json(root, *base, "--label", "claude", "--model", "haiku",
                                       "--usage-model", "claude-haiku-5-5")
            self.assertEqual(code, 0, out)
            trace = out["execution"]
            self.assertEqual((trace["source"], trace["model_status"], trace["effort_status"]),
                             ("claude_usage_model", "match", "unknown"))
            sessions = root.parent / "codex-home" / "sessions"
            sessions.mkdir(parents=True)
            events = [{"type": "session_meta", "payload": {"agent_path": "/root/probe"}},
                      {"type": "turn_context", "payload": {"model": "gpt-5.6-luna", "effort": "medium"}}]
            (sessions / "probe.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
            code, out = self.aidw_json(root, *base, "--label", "codex", "--model", "gpt-6-luna",
                                       "--codex-task", "probe")
            self.assertEqual(code, 0, out)
            trace = out["execution"]
            self.assertEqual((trace["source"], trace["model_status"], trace["effort_status"]),
                             ("codex_turn_context", "mismatch", "match"))
            self.assertTrue(any("model mismatch" in w for w in out["warnings"]))
