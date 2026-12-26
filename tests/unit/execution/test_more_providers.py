import json
import unittest
from unittest.mock import patch
from aidw_core.execution.providers import parse_codex_output, parse_gemini_output


class MoreProviderParsingTest(unittest.TestCase):
    def test_codex_error_and_usage(self):
        self.assertFalse(parse_codex_output('', 'failed', 1, 0)['ok'])
        stdout = 'log\n{"type":"turn.completed","usage":{"input_tokens":0,"output_tokens":2}}\n{"item":{"type":"agent_message","text":"ok"}}'
        with patch('aidw_core.execution.providers.codex_limits', return_value=''):
            result = parse_codex_output(stdout, '', 0, 1)
        self.assertTrue(result['ok'])
        self.assertEqual((result['tokens_in'], result['tokens_out']), (0, 2))

    def test_antigravity_stream_and_failure(self):
        self.assertFalse(parse_gemini_output('{truncated', '', 1, 0)['ok'])
        self.assertIn("no result event", parse_gemini_output('{truncated', '', 1, 0)['error'])
        failed = parse_gemini_output(json.dumps({"event": "result", "result": {
            "status": "QUOTA_EXCEEDED", "response": "", "usage": {}, "denied_actions": []}}), "", 0, 0)
        self.assertEqual((failed['ok'], failed['reason']), (False, "quota"))
        self.assertNotIn("QUOTA_EXCEEDED", failed["error"])
        steps = [
            {"event": "step_update", "step_update": {
                "state": "DONE", "step_type": "agent_response", "usage": {
                    "input_tokens": 100, "cache_read_tokens": 50, "output_tokens": 40, "thinking_tokens": 10}}},
            {"event": "result", "result": {
                "status": "SUCCESS", "response": 'ok\n{"state": "review_approved"}',
                "usage": {"input_tokens": 120, "cache_read_tokens": 30, "output_tokens": 20, "thinking_tokens": 5},
                "denied_actions": ["write_file(a.py)"]}},
        ]
        result = parse_gemini_output("\n".join(map(json.dumps, steps)), "", 0, 4)
        self.assertEqual((result["ok"], result["tokens_in"], result["tokens_out"], result["turns"],
                          result["denials"], result["text"]),
                         (True, 150, 20, 1, ["write_file(a.py)"], 'ok\n{"state": "review_approved"}'))

    def test_antigravity_without_usage_in_result_sums_the_steps(self):
        events = [
            {"event": "step_update", "step_update": {
                "state": "DONE", "step_type": "agent_response", "usage": {
                    "input_tokens": 10, "cache_read_tokens": 5, "output_tokens": 7}}},
            {"event": "step_update", "step_update": {
                "state": "DONE", "step_type": "agent_response", "usage": {
                    "input_tokens": 20, "cache_read_tokens": 0, "output_tokens": 3}}},
            {"event": "result", "result": {"status": "SUCCESS", "response": "done", "denied_actions": []}},
        ]
        result = parse_gemini_output("\n".join(map(json.dumps, events)), "", 0, 2)
        self.assertEqual((result["tokens_in"], result["tokens_out"], result["turns"]), (35, 10, 2))
