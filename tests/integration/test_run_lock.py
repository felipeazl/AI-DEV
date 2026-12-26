"""The demand/agent/label lock of `aidw delegate`: who holds it, and when it is taken over."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from support.apply_support import REPO

sys.path.insert(0, str(REPO))

from aidw_core.execution import providers


class RunLockTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.demand = Path(tmp.name)
        self.path = providers.run_lock_path(self.demand, "coder", "dup")

    def test_lock_still_without_pid_is_not_stolen(self) -> None:
        """The owner created the file and has not written its PID yet: the second run waits and is refused."""
        fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)

        def write_pid() -> None:
            time.sleep(0.2)
            os.write(fd, str(os.getpid()).encode("ascii"))
            os.close(fd)

        owner = threading.Thread(target=write_pid)
        owner.start()
        try:
            result = providers.acquire_run_lock(self.demand, "coder", "dup")
        finally:
            owner.join()
        self.assertEqual(result, (None, os.getpid()))
        self.assertEqual(self.path.read_text(encoding="utf-8"), str(os.getpid()))

    def test_lock_left_empty_is_taken_over(self) -> None:
        """The owner died between creating the file and writing its PID: the lock does not block forever."""
        self.path.touch()
        with mock.patch.object(providers, "LOCK_PID_WAIT", 0.1):
            result = providers.acquire_run_lock(self.demand, "coder", "dup")
        self.assertEqual(result, (self.path, None))
        self.assertEqual(self.path.read_text(encoding="utf-8"), str(os.getpid()))

    def test_codex_runs_take_turns_to_start(self) -> None:
        """The second Codex waits for the first to pass its sandbox setup, and never waits forever."""
        first = providers.codex_start_turn(folder=self.demand)
        self.assertTrue(first.is_file())
        waits: list[int] = []

        def on_wait() -> None:
            waits.append(1)
            providers.release_run_lock(first)

        second = providers.codex_start_turn(on_wait, folder=self.demand)
        self.assertEqual((second, waits), (first, [1]))
        with mock.patch.object(providers, "CODEX_START_WAIT", 0):
            self.assertIsNone(providers.codex_start_turn(folder=self.demand))
        self.assertTrue(second.is_file(), "giving up the wait does not take the owner's turn")


if __name__ == "__main__":
    unittest.main()
