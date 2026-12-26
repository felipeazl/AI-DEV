import unittest

from aidw_core.execution.providers import final_json, parse_claude_output
from aidw_core.execution.metrics import api_cost


class ProviderParsingTest(unittest.TestCase):
    def test_final_json_ignores_nested_objects_and_truncated_tail(self):
        self.assertEqual(final_json('log {"state":"done","nested":{"state":"inner"}} trailing {'),
                         {"state": "done", "nested": {"state": "inner"}})
        self.assertIsNone(final_json('log {broken'))

    def test_claude_result_and_missing_result(self):
        self.assertFalse(parse_claude_output('', 'failure', 1, 0)['ok'])
        result = parse_claude_output('log\n{"type":"result","result":"ok","usage":{"input_tokens":0}}', '', 0, 1)
        self.assertTrue(result['ok'])
        self.assertEqual(result['tokens_in'], 0)
        self.assertEqual(result['tokens_out'], 0)

    def test_unknown_price(self):
        self.assertIsNone(api_cost('unknown-model', 0, 0, 0, 0))
