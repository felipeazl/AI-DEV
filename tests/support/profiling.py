"""Opt-in, per-worker timing for test helpers (no arguments are recorded)."""
from __future__ import annotations

import atexit
import functools
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

_records = {}

@contextmanager
def phase(name):
    enabled = bool(os.environ.get('AIDW_TEST_PROFILE_FILE'))
    start = time.perf_counter()
    try:
        yield
    except Exception as exc:
        if hasattr(exc, 'add_note'):
            exc.add_note(f"Test phase {name} failed after {time.perf_counter() - start:.3f}s")
        raise
    finally:
        if enabled:
            item = _records.setdefault(name, {'count': 0, 'seconds': 0.0})
            item['count'] += 1
            item['seconds'] += time.perf_counter() - start

def measured(name):
    def decorate(fn):
        @functools.wraps(fn)
        def wrapped(*args, **kwargs):
            with phase(name):
                return fn(*args, **kwargs)
        return wrapped
    return decorate

def _save():
    path = os.environ.get('AIDW_TEST_PROFILE_FILE')
    if path:
        Path(path).write_text(json.dumps(_records), encoding='utf-8')

atexit.register(_save)


def cli_profile_env(env):
    """Install the subprocess probe only for explicitly profiled CLI children."""
    if env.get('AIDW_TEST_PROFILE_FILE'):
        probe = str(Path(__file__).resolve().parent)
        env['PYTHONPATH'] = os.pathsep.join(filter(None, (probe, env.get('PYTHONPATH', ''))))


def report(paths, timings):
    """Print per-test and aggregate measurements; child times overlap their CLI."""
    totals = {}
    for test_id, filename in paths.items():
        path = Path(filename)
        files = [path, *sorted(path.parent.glob(path.name + '.child.*'))]
        per_test = {}
        for file in files:
            if not file.exists():
                continue
            try:
                data = json.loads(file.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            for name, item in data.items():
                entry = per_test.setdefault(name, {'count': 0, 'seconds': 0.0})
                entry['count'] += item['count']
                entry['seconds'] += item['seconds']
        for name, item in sorted(per_test.items()):
            entry = totals.setdefault(name, {'count': 0, 'seconds': 0.0})
            entry['count'] += item['count']
            entry['seconds'] += item['seconds']
            print(f"  profile {test_id} {name}: {item['count']} calls, {item['seconds']:.3f}s")
    print('Profile totals (nested timings overlap):')
    for name, item in sorted(totals.items()):
        print(f"  {name}: {item['count']} calls, {item['seconds']:.3f}s")
    print('Slowest cases:')
    for seconds, test_id in sorted(timings, reverse=True)[:10]:
        print(f'  {seconds:.3f}s {test_id}')
    print(f'Accumulated worker time: {sum(t[0] for t in timings):.3f}s')


if os.environ.get('AIDW_TEST_PROFILE_FILE'):
    import tempfile
    tempfile.TemporaryDirectory.cleanup = measured('cleanup')(tempfile.TemporaryDirectory.cleanup)
