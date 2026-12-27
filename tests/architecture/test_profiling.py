"""Focused tests for the opt-in timing report."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from support.profiling import report


class ProfilingTest(unittest.TestCase):
    def test_report_aggregates_worker_and_children(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'worker.json'
            path.write_text(json.dumps({'cli': {'count': 1, 'seconds': 2}}), encoding='utf-8')
            Path(str(path) + '.child.1').write_text(json.dumps({'cli_git.status': {'count': 2, 'seconds': 1}}), encoding='utf-8')
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                report({'case.id': str(path)}, [(3.0, 'case.id')])
            text = output.getvalue()
            self.assertIn('case.id cli_git.status: 2 calls', text)
            self.assertIn('nested timings overlap', text)
            self.assertIn('Accumulated worker time: 3.000s', text)

    def test_report_handles_missing_worker(self):
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(output):
            report({'case.id': str(Path(tmp) / 'missing')}, [])
        self.assertIn('Slowest cases:', output.getvalue())


class GitClassificationTest(unittest.TestCase):
    def test_fixed_categories_do_not_expose_arguments(self):
        from support.sitecustomize import classify
        cases = [
            (['git', '-C', 'secret/status', 'rev-parse', '--show-toplevel'], 'rev-parse.root'),
            (['git', 'rev-parse', '--git-common-dir'], 'rev-parse.common_dir'),
            (['git', 'rev-parse', '--abbrev-ref', 'HEAD'], 'rev-parse.branch'),
            (['git', 'rev-parse', 'HEAD'], 'rev-parse.head'),
            (['git', 'rev-parse', '--verify', 'secret/ref'], 'rev-parse.verify'),
            (['git', 'rev-parse', '--show-toplevel', '--git-common-dir'], 'rev-parse.combined'),
            (['git', 'rev-parse', 'secret/ref'], 'rev-parse.other'),
            (['git', 'rev-list', 'secret/ref'], 'rev-list'),
        ]
        for command, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(classify(command), expected)
