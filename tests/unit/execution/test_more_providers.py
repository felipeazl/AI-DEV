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

    def test_gemini_json_and_error(self):
        self.assertFalse(parse_gemini_output('{truncated', '', 1, 0)['ok'])
        self.assertFalse(parse_gemini_output('{"error":{"message":"bad"}}', '', 1, 0)['ok'])
        result = parse_gemini_output('log\n{"response":"ok","usage":{"input_tokens":0}}', '', 0, 0)
        self.assertTrue(result['ok'])
        self.assertEqual((result['tokens_in'], result['tokens_out']), (0, 0))
