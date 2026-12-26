"""Run all tests, or select --suite unit, integration or architecture.

Unit tests run in process under I/O controls; other tests run in isolated
processes. Use names to filter by qualified ID components and -j for concurrency.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import re
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from support import profiling, scheduling

TESTS = Path(__file__).resolve().parent
CLONE_TESTS = {
    "integration.test_knowledge.KnowledgeTest.test_vault_in_the_context_upstream_and_harvest",
    *(f"integration.test_worktree.WorktreeTest.{name}" for name in (
        "test_pr_worktree", "test_t3_launch_adopt_and_remove", "test_t3_pr_review",
        "test_t3_migrate_multi_repo_distinct_branches", "test_t3_migrate_resume_after_partial_adoption")),
}
sys.path.insert(0, str(TESTS.parent))


def test_ids(filters: list[str], suite: str | None = None) -> list[str]:
    def walk(suite):
        for item in suite:
            if isinstance(item, unittest.TestSuite):
                yield from walk(item)
            else:
                yield item.id()

    loader = unittest.TestLoader()
    start_dir = TESTS / suite if suite else TESTS
    ids = list(walk(loader.discover(str(start_dir), top_level_dir=str(TESTS))))
    if loader.errors:
        raise RuntimeError("Test discovery failed:\n" + "\n".join(loader.errors))
    if len(ids) != len(set(ids)):
        raise RuntimeError("Duplicate test IDs detected")
    if filters:
        ids = [i for i in ids if any(f"{f}." in f"{i}." for f in filters)]
    return ids


def unit_io_controls():
    """Reject process, network and filesystem access during unit execution."""
    stack = ExitStack()
    def blocked(*args, **kwargs):
        raise AssertionError("External I/O is forbidden in unit tests")
    for target in ("subprocess.Popen", "os.system", "socket.socket", "socket.create_connection",
                   "builtins.open", "io.open", "os.open", "os.listdir", "os.scandir"):
        stack.enter_context(patch(target, side_effect=blocked))
    return stack


def run_one(test_id: str, profile_file: str | None = None) -> tuple[str, int, float, str]:
    start = time.perf_counter()
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    env.pop("AIDW_TEST_PROFILE_FILE", None)
    if profile_file:
        env["AIDW_TEST_PROFILE_FILE"] = profile_file
    proc = subprocess.run([sys.executable, "-m", "unittest", test_id], cwd=TESTS, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env)
    return test_id, proc.returncode, time.perf_counter() - start, proc.stdout + proc.stderr


def main() -> int:
    parser = argparse.ArgumentParser(description="Runs the AiDW tests in parallel.")
    parser.add_argument("names", nargs="*", help="class or Class.test_name to run (default: all)")
    parser.add_argument("-j", "--jobs", type=int, default=min(os.cpu_count() or 4, 8), help="tests at a time")
    parser.add_argument("--suite", choices=("unit", "integration", "architecture"))
    parser.add_argument("--profile", action="store_true", help="report helper timings")
    parser.add_argument("--serialize-clones", action="store_true", help="serialize local clone tests on Windows")
    args = parser.parse_args()

    discovery_start = time.perf_counter()
    try:
        ids = test_ids(args.names, args.suite)
    except (ImportError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"Discovery: {time.perf_counter() - discovery_start:.2f}s")
    if not ids:
        print("No test matches.")
        return 1
    start = time.perf_counter()
    failed: list[tuple[str, str]] = []
    unit_ids = [i for i in ids if i.startswith("unit.")]
    if unit_ids:
        unit_suite = unittest.defaultTestLoader.loadTestsFromNames(unit_ids)
        with unit_io_controls():
            result = unittest.TextTestRunner(verbosity=1).run(unit_suite)
        if not result.wasSuccessful():
            failed.append(("unit", "Unit suite failed"))
    workers = [i for i in ids if not i.startswith("unit.")]
    jobs = max(1, args.jobs)
    timings = []
    skipped = len(result.skipped) if unit_ids else 0
    with ExitStack() as stack:
        paths = {}
        if args.profile:
            directory = stack.enter_context(tempfile.TemporaryDirectory(prefix="aidw-profile-"))
            paths = {i: str(Path(directory) / f"{n}.json") for n, i in enumerate(workers)}

        def execute(test_id):
            return run_one(test_id, paths.get(test_id))

        tail = []
        exclusive = CLONE_TESTS if args.serialize_clones and os.name == "nt" else ()
        for test_id, code, seconds, output in scheduling.run_workers(workers, jobs, execute, exclusive):
            timings.append((seconds, test_id))
            if len(workers) - len(timings) < jobs:
                tail.append(time.perf_counter())
            skip = code == 0 and bool(re.search(r"^OK \(skipped=1\)$", output, re.M))
            skipped += int(skip)
            status = "FAIL" if code else "skip" if skip else "ok  "
            label = test_id if args.profile else test_id.split(".", 1)[-1]
            print(f"  {status} {seconds:5.1f}s  {label}", flush=True)
            if code:
                failed.append((test_id, f"Worker exit {code} after {seconds:.2f}s\n{output}"))
        if args.profile:
            profiling.report(paths, timings)
            print(f"Tail idle (worker-seconds): {sum(tail[-1]-t for t in tail):.3f}s")
    if skipped:
        print(f"Skipped: {skipped}")
    for short, output in failed:
        print(f"\n===== {short} =====\n{output.strip()}")
    total = time.perf_counter() - start
    print(f"\n{len(ids)} tests; execution {total:.2f}s: " + (f"{len(failed)} FAILED" if failed else "OK"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
