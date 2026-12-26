"""Test-only subprocess probe, enabled solely in profiled CLI children."""
import atexit
import json
import os
import subprocess
import time
from pathlib import Path

_target = os.environ.get('AIDW_TEST_PROFILE_FILE')
_original = subprocess.run
_records = {}
_allowed = {'add', 'branch', 'checkout', 'clone', 'commit', 'config', 'diff', 'fetch', 'init', 'log', 'merge', 'pull', 'push', 'remote', 'reset', 'rev-parse', 'rev-list', 'show', 'status', 'switch', 'worktree'}

def classify(command):
    """Return a fixed category; no command argument is retained."""
    if not isinstance(command, (list, tuple)) or not command or Path(str(command[0])).stem.lower() != 'git':
        return None
    args = [str(x) for x in command[1:]]
    i = 0
    while i < len(args):
        if args[i] in ('-C', '-c', '--git-dir', '--work-tree', '--namespace', '--exec-path'):
            i += 2
        elif args[i].startswith('-'):
            i += 1
        else:
            break
    if i >= len(args):
        return 'other'
    subcommand = args[i] if args[i] in _allowed else 'other'
    if subcommand != 'rev-parse':
        return subcommand
    options = set(args[i + 1:])
    if '--revs-only' in options and '--end-of-options' in options:
        return 'rev-parse.combined'
    purposes = []
    if '--show-toplevel' in options:
        purposes.append('root')
    if '--git-common-dir' in options:
        purposes.append('common_dir')
    if '--abbrev-ref' in options or any(x.startswith('--abbrev-ref=') for x in options):
        purposes.append('branch')
    if '--verify' in options:
        purposes.append('verify')
    elif 'HEAD' in options and 'branch' not in purposes:
        purposes.append('head')
    return 'rev-parse.' + (purposes[0] if len(purposes) == 1 else 'combined' if purposes else 'other')

def _run(*args, **kwargs):
    command = args[0] if args else kwargs.get('args')
    subcommand = classify(command)
    if subcommand is None:
        return _original(*args, **kwargs)
    start = time.perf_counter()
    try:
        return _original(*args, **kwargs)
    finally:
        item = _records.setdefault('cli_git.' + subcommand, {'count': 0, 'seconds': 0.0})
        item['count'] += 1
        item['seconds'] += time.perf_counter() - start

def _save():
    if _target and _records:
        path = Path(_target + '.child.' + str(os.getpid()))
        path.write_text(json.dumps(_records), encoding='utf-8')

if _target:
    subprocess.run = _run
    atexit.register(_save)
