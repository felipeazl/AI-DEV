from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from helpers import REPO, Sandbox, environment, git, make_sandbox, run_aidw


class MetricsTest(Sandbox):
    """What a delegation and the chat used is recorded once."""

    def test_orchestrator_metrics_sum_per_session_and_model(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve())
            wt = self
            demand = Path(tmp) / "us-9"
            turn = ["record", "--orchestrator", "--demand", str(demand), "--session", "79aafeb8-0000",
                    "--input", "10", "--cache-write", "300000", "--cache-read", "0", "--output", "800",
                    "--duration-ms", "30000"]
            code, r = wt.aidw_json(root, *turn, "--model", "claude-opus-5-5")
            self.assertEqual((code, r["turns"]), (0, 1), r)
            self.assertAlmostEqual(r["cost_usd"], (10 * 4 + 300000 * 8 + 800 * 20) / 1e6,
                                   msg="cache written at 2× the input")
            code, r = wt.aidw_json(root, *turn, "--model", "claude-opus-5-5")
            self.assertEqual(r["turns"], 2, "the same session and model add up in the same row")
            code, r = wt.aidw_json(root, *turn, "--model", "claude-sonnet-5-5")
            self.assertEqual(r["turns"], 1, "another model is another row")
            text = (demand / "orchestrator-metrics.md").read_text(encoding="utf-8")
            rows = [line for line in text.splitlines() if line.startswith("| 79aafeb8 |")]
            self.assertEqual(len(rows), 2, text)
            self.assertIn("| claude-opus-5-5 | 2 | 60s | 20 | 600,000 | 0 | 1,600 |", rows[0])
            code, r = wt.aidw_json(root, "record", "--orchestrator", "--demand", str(demand))
            self.assertEqual((code, r["ok"]), (1, False), "--orchestrator needs --session")

    def test_record_does_not_repeat_what_the_mod_recorded(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve())
            wt = self
            demand = Path(tmp) / "us-9"
            base = ["record", "--agent", "explorer", "--demand", str(demand), "--state", "exploration_complete"]
            code, r = wt.aidw_json(root, *base, "--label", "lev", "--tokens", "1000", "--tool-uses", "5",
                                   "--duration-ms", "60000")
            self.assertEqual((code, r["tokens_in"]), (0, 1000), r)
            f = demand / "metrics.md"
            f.write_text(f.read_text(encoding="utf-8").rstrip("\n"), encoding="utf-8")  # edited by hand, no line break
            code, r = wt.aidw_json(root, *base, "--label", "lev")
            self.assertEqual((code, r["tokens_in"], r["turns"], r["duration_s"]), (0, 1000, 5, 60), r)
            self.assertIn("1,000 tokens", r["resumo"])
            self.assertTrue(any("already recorded" in w for w in r["warnings"]), r)
            wt.aidw_json(root, *base, "--label", "other", "--tokens", "50")
            rows = [x for x in f.read_text(encoding="utf-8").splitlines() if x.startswith("| 2")]
            self.assertEqual([x.split(" | ")[4] for x in rows], ["lev", "other"], "no repeated or glued row")
            code, r = wt.aidw_json(root, "record", "--demand", str(demand), "--label", "x")
            self.assertEqual((code, r["ok"]), (1, False), "without --orchestrator, --agent is required")


if __name__ == "__main__":
    unittest.main()
