import unittest
from aidw_core.routing.policy import evaluate_route


class RouteErrorsTest(unittest.TestCase):
    def test_raise_validation_and_legacy_profile(self):
        args = dict(cfg={'execution': {'profile': 'legacy'}}, routing={}, role='planner', host='t3-code',
                    chat_provider='codex', ctx_signals={'files': 1})
        self.assertFalse(evaluate_route(**args, raise_to='unknown', reason='x')['ok'])
        self.assertFalse(evaluate_route(**args, raise_to='standard')['ok'])
        self.assertFalse(evaluate_route(**args, raise_to='complex', reason='x')['ok'])
        route = evaluate_route(**args, raise_to='standard', reason='risk')
        self.assertTrue(route['ok'])
        self.assertEqual((route['profile'], route['method'], route['level']), ('legacy', 'inline', 'standard'))

    def test_all_qa_modes_and_cross_provider_denial(self):
        args = dict(cfg={}, routing={}, role='qa', host='t3-code', chat_provider='codex', ctx_signals={})
        for mode in ('plan', 'manual'):
            with self.subTest(mode=mode):
                self.assertEqual(evaluate_route(**args, qa_task=mode)['method'], 'inline')
        for mode in ('automated', 'data'):
            with self.subTest(mode=mode):
                result = evaluate_route(**args, qa_task=mode, capabilities={'gemini': {'cross_provider': False}})
                self.assertFalse(result['ok'])
