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


class DemandTest(Sandbox):
    """Demand memory and status survive versions and concurrent writes."""

    def test_dead_ends_and_open_questions_are_saved_deduplicated_and_trimmed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve())
            code, d = self.aidw_json(root, "demand", "set", "us-1",
                                     "--dead-end", "tried the old client", "--dead-end", "tried the cache",
                                     "--open-question", "which branch?", "--open-question", "which branch?",
                                     "--json")
            self.assertEqual(code, 0, d)
            self.assertEqual([x["text"] for x in d["dead_ends"]], ["tried the old client", "tried the cache"])
            self.assertEqual([x["text"] for x in d["open_questions"]], ["which branch?"])
            for item in d["dead_ends"] + d["open_questions"]:
                self.assertEqual(set(item), {"text", "at"})
                self.assertTrue(item["at"])
            over = [f"attempt {n}" for n in range(25)]
            args = [part for text in over for part in ("--dead-end", text)]
            code, d = self.aidw_json(root, "demand", "set", "us-1", *args, "--json")
            self.assertEqual(code, 0, d)
            texts = [x["text"] for x in d["dead_ends"]]
            self.assertEqual(len(texts), 20, "keeps only the 20 most recent")
            self.assertEqual(texts, over[-20:])
            code, d = self.aidw_json(root, "demand", "set", "us-1",
                                     "--dead-end", "attempt 24", "--dead-end", "fresh dead end", "--json")
            self.assertEqual([x["text"] for x in d["dead_ends"]][-2:], ["attempt 24", "fresh dead end"])
            self.assertEqual([x["text"] for x in d["dead_ends"]].count("attempt 24"), 1)
            self.assertEqual(len(d["dead_ends"]), 20)
            demand_file = Path(d["folder"]) / "demand.json"
            before = demand_file.read_bytes()
            code, bad = self.aidw_json(root, "demand", "set", "us-1",
                                       "--step", "PLAN", "--dead-end", "x" * 301, "--json")
            self.assertEqual(code, 1)
            self.assertIn("300", bad["error"])
            self.assertEqual(demand_file.read_bytes(), before, "a too-long text writes nothing")
            code, bad = self.aidw_json(root, "demand", "set", "us-1", "--open-question", "y" * 301, "--json")
            self.assertEqual(code, 1)
            self.assertIn("300", bad["error"])
            self.assertEqual(demand_file.read_bytes(), before)
            code, shown = self.aidw_json(root, "demand", "show", "us-1", "--json")
            self.assertEqual(code, 0, shown)
            self.assertEqual([x["text"] for x in shown["open_questions"]], ["which branch?"])
            self.assertEqual(shown["dead_ends"], d["dead_ends"])

    def test_answered_closes_exact_or_unique_prefix(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve())
            code, d = self.aidw_json(root, "demand", "set", "us-2",
                                     "--open-question", "Deploy?", "--open-question", "Deploy? production",
                                     "--open-question", "Other doubt", "--json")
            self.assertEqual(code, 0, d)
            code, bad = self.aidw_json(root, "demand", "set", "us-2", "--answered", "Deploy", "--json")
            self.assertEqual(code, 1, "a prefix matching more than one question is an error")
            for text in ("Deploy?", "Deploy? production", "Other doubt"):
                self.assertIn(text, bad["error"])
            code, bad = self.aidw_json(root, "demand", "set", "us-2", "--answered", "missing", "--json")
            self.assertEqual(code, 1)
            for text in ("Deploy?", "Deploy? production", "Other doubt"):
                self.assertIn(text, bad["error"])
            code, d = self.aidw_json(root, "demand", "show", "us-2", "--json")
            self.assertEqual(len(d["open_questions"]), 3, "failed commands keep the questions")
            code, d = self.aidw_json(root, "demand", "set", "us-2", "--answered", "Deploy?", "--json")
            self.assertEqual(code, 0, d)
            self.assertEqual([x["text"] for x in d["open_questions"]], ["Deploy? production", "Other doubt"],
                             "the exact text wins over a prefix that matches several")
            code, d = self.aidw_json(root, "demand", "set", "us-2", "--answered", "Other", "--json")
            self.assertEqual(code, 0, d)
            self.assertEqual([x["text"] for x in d["open_questions"]], ["Deploy? production"],
                             "a unique prefix closes the question")
            code, d = self.aidw_json(root, "demand", "set", "us-2", "--open-question", "Alpha one",
                                     "--open-question", "Alpha two", "--json")
            code, bad = self.aidw_json(root, "demand", "set", "us-2", "--answered", "Alpha", "--json")
            self.assertEqual(code, 1)
            self.assertIn("Alpha one", bad["error"])
            self.assertIn("Alpha two", bad["error"])
            code, d = self.aidw_json(root, "demand", "set", "us-2",
                                     "--answered", "Alpha one", "--answered", "Alpha two", "--json")
            self.assertEqual(code, 0, d)
            self.assertEqual([x["text"] for x in d["open_questions"]], ["Deploy? production"])

    def test_show_reports_interruption_and_set_clears_it(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve())
            code, d = self.aidw_json(root, "demand", "set", "us-3", "--json")
            self.assertEqual(code, 0, d)
            folder = Path(d["folder"])
            code, shown = self.aidw_json(root, "demand", "show", "us-3", "--json")
            self.assertEqual((code, shown["dead_ends"], shown["open_questions"]), (0, [], []))
            self.assertNotIn("interruption", shown)
            interruption = {"at": "2026-12-26T10:00:00", "session": "abcd1234", "provider": "claude",
                            "error": "rate_limit", "step": "PLAN"}
            path = folder / "interruption.json"
            path.write_text(json.dumps(interruption), encoding="utf-8")
            code, shown = self.aidw_json(root, "demand", "show", "us-3", "--json")
            self.assertEqual(code, 0, shown)
            self.assertEqual(shown["interruption"], interruption)
            path.write_text("{broken", encoding="utf-8")
            code, shown = self.aidw_json(root, "demand", "show", "us-3", "--json")
            self.assertEqual(code, 0, shown)
            self.assertNotIn("interruption", shown, "an unreadable file is ignored")
            path.write_text(json.dumps({"at": "2026-12-26T10:00:00"}), encoding="utf-8")
            code, shown = self.aidw_json(root, "demand", "show", "us-3", "--json")
            self.assertNotIn("interruption", shown, "an incomplete record is ignored")
            path.write_text(json.dumps(interruption), encoding="utf-8")
            code, d = self.aidw_json(root, "demand", "set", "us-3", "--dead-end", "tried the old client", "--json")
            self.assertEqual(code, 0, d)
            self.assertFalse(path.exists(), "a successful demand set clears the interruption")
            path.write_text(json.dumps(interruption), encoding="utf-8")
            code, bad = self.aidw_json(root, "demand", "set", "us-3", "--dead-end", "x" * 301, "--json")
            self.assertEqual(code, 1)
            self.assertTrue(path.exists(), "a failed demand set leaves the interruption in place")
            code, listed = self.aidw_json(root, "demand", "list", "--json")
            self.assertEqual(code, 0, listed)
            self.assertNotIn("dead_ends", listed["demands"][0])
            self.assertNotIn("open_questions", listed["demands"][0])
            self.assertNotIn("interruption", listed["demands"][0])


    def test_v5_steps_show_list_and_resume_without_rewriting_history(self) -> None:
        root = make_sandbox(self.temp())
        folder = root / "contexts" / "exemplo" / "demandas" / "us-5"
        folder.mkdir(parents=True)
        history = [{"step": "USER_REVIEW", "at": "a"}, {"step": "HUMAN_APPROVAL", "at": "b"}]
        old = {"id": "us-5", "context": "exemplo", "status": "active", "step": "HUMAN_APPROVAL", "history": history,
               "repos": [], "updated": "2026-01-01T00:00:00"}
        (folder / "demand.json").write_text(json.dumps(old), encoding="utf-8")
        code, shown = self.aidw_json(root, "demand", "show", "us-5", "--json")
        self.assertEqual((code, shown["step"], shown["history"]), (0, "USER_REVIEW", history), shown)
        code, listed = self.aidw_json(root, "demand", "list", "--json")
        self.assertEqual(listed["demands"][0]["step"], "USER_REVIEW")
        for given, step in (("CODER_FIX", "IMPLEMENT"), ("EXPLORE", "UNDERSTAND"), ("TRIAGE", "REVIEW"),
                            ("ESTIMATE", "ANSWER"), ("MANUAL_TEST", "USER_REVIEW")):
            code, d = self.aidw_json(root, "demand", "set", "us-5", "--step", given, "--json")
            self.assertEqual((code, d["step"]), (0, step), d)
        self.assertEqual(d["history"][:2], history)
        code, _ = self.aidw_json(root, "demand", "set", "us-5", "--step", "NOPE", "--json")
        self.assertEqual(code, 1)

    def test_parallel_writes_keep_every_entry(self) -> None:
        root = make_sandbox(self.temp())
        self.aidw_json(root, "demand", "set", "us-6", "--json")
        procs = [subprocess.Popen([sys.executable, str(root / "aidw.py"), "demand", "set", "us-6", "--dead-end",
                                   f"attempt {n}"], cwd=root, env=environment(root), stdout=subprocess.DEVNULL)
                 for n in range(8)]
        self.assertEqual([p.wait(timeout=120) for p in procs], [0] * 8)
        code, shown = self.aidw_json(root, "demand", "show", "us-6", "--json")
        self.assertEqual(sorted(x["text"] for x in shown["dead_ends"]), [f"attempt {n}" for n in range(8)])


if __name__ == "__main__":
    unittest.main()
