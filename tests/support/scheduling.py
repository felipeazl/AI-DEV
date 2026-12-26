"""Bounded scheduling for isolated test workers."""

import time
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait


def run_workers(ids, jobs, run_one, exclusive=()):
    """Run at most jobs cases concurrently, yielding each completed result."""
    exclusive = set(exclusive) if jobs > 1 else set()
    remaining = list(ids)
    ordinary = deque(i for i in remaining if i not in exclusive)
    special = deque(i for i in remaining if i in exclusive)
    executor = ThreadPoolExecutor(max_workers=jobs)
    pending = {}

    def submit_next():
        busy = any(test_id in exclusive for test_id, _ in pending.values())
        if special and not busy:
            test_id = special.popleft()
        elif ordinary:
            test_id = ordinary.popleft()
        else:
            return False
        pending[executor.submit(run_one, test_id)] = (test_id, time.monotonic())
        return True

    try:
        for _ in range(jobs):
            if not submit_next():
                break
        while pending:
            completed, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in completed:
                test_id, started = pending.pop(future)
                try:
                    result = future.result()
                except Exception as exc:
                    result = (test_id, 1, time.monotonic() - started,
                              f"Worker failed ({type(exc).__name__})")
                yield result
                submit_next()
    finally:
        for future in pending:
            future.cancel()
        executor.shutdown(wait=True, cancel_futures=True)
