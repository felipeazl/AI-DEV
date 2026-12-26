import unittest
import threading

from support.scheduling import run_workers


class SchedulingTest(unittest.TestCase):
    def test_exclusive_worker_does_not_block_other_workers(self):
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()
        seen = []

        def run_one(test_id):
            seen.append(test_id)
            if test_id == "clone1":
                started.set()
                self.assertTrue(release.wait(5))
                finished.set()
            elif test_id == "clone2":
                self.assertTrue(finished.is_set())
            elif test_id == "normal":
                self.assertTrue(started.wait(5))
                release.set()
            return (test_id, 0, 0, "")

        results = list(run_workers(["normal", "clone1", "clone2"], 2, run_one, {"clone1", "clone2"}))
        self.assertCountEqual([(r[0], r[1]) for r in results], [("normal", 0), ("clone1", 0), ("clone2", 0)])
        self.assertLess(seen.index("clone1"), seen.index("clone2"))

    def test_single_worker_preserves_selection_order(self):
        ids = ["normal", "clone", "last"]
        self.assertEqual(list(run_workers(ids, 1, lambda name: name, {"clone"})), ids)

    def test_exclusive_failure_releases_slot(self):
        def run_one(test_id):
            if test_id == "bad":
                raise ValueError()
            return (test_id, 0, 0, "")

        results = list(run_workers(["bad", "next"], 2, run_one, {"bad", "next"}))
        self.assertEqual([r[1] for r in results], [1, 0])

    def test_worker_failure_does_not_stop_other_cases(self):
        def run_one(test_id):
            if test_id == "bad":
                raise RuntimeError("private path and arguments")
            return (test_id, 0, 0, "ok")

        results = {result[0]: result for result in run_workers(["bad", "good"], 1, run_one)}
        self.assertEqual(results["good"][1], 0)
        self.assertEqual(results["bad"][1], 1)
        self.assertNotIn("private", results["bad"][3])

    def test_interrupt_propagates_and_stops_scheduling(self):
        started = []

        def run_one(test_id):
            started.append(test_id)
            raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            list(run_workers(["first", "second"], 2, run_one, {"first", "second"}))
        self.assertEqual(started, ["first"])
