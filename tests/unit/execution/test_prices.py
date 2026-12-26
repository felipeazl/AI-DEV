import unittest

from aidw_core.execution.metrics import api_cost


class ApiPricesTest(unittest.TestCase):
    CASES = (
        ("claude-opus-5-6", 4, 20, 0.2),
        ("claude-opus-5-5", 4, 20, 0.2),
        ("claude-opus-5", 5, 25, 0.5),
        ("claude-opus-5-20260701", 5, 25, 0.5),
        ("claude-opus-4", 5, 25, 0.5),
        ("claude-opus-4-5-20251101", 5, 25, 0.5),
        ("claude-opus-5-7", 4, 20, 0.2),  # a new version takes the current price of the family
        ("claude-sonnet-4-6", 3, 15, 0.3),
        ("claude-sonnet-5-6", 2, 10, 0.1),
        ("claude-sonnet-5-5", 2, 10, 0.1),
        ("claude-sonnet-5", 2, 10, 0.2),
        ("claude-sonnet-4", 3, 15, 0.3),
        ("claude-haiku-5-5", 0.1, 0.5, 0.01),
        ("claude-haiku-4-5", 1, 5, 0.1),
        ("claude-fable-5-2", 8, 40, 0.2),
        ("claude-fable-5-1", 10, 50, 0.25),
        ("claude-fable-5", 10, 50, 1.0),
        ("gemini-4-carbon-high", 4, 20, 0.2),
        ("gemini-4-neon-high", 3, 15, 0.15),
        ("gemini-4-hydrogen-high", 1.5, 7.5, 0.075),
        ("gemini-helium-high", 1.5, 7.5, 0.075),
    )

    def test_api_cost_matches_price_table(self):
        for model, inp, out, read in self.CASES:
            with self.subTest(model=model):
                self.assertAlmostEqual(api_cost(model, 1_000_000, 0, 0, 0), inp)
                self.assertAlmostEqual(api_cost(model, 0, 0, 0, 1_000_000), out)
                self.assertAlmostEqual(api_cost(model, 0, 0, 1_000_000, 0), read)
                self.assertAlmostEqual(api_cost(model, 0, 1_000_000, 0, 0), inp * 2)

    def test_unknown_model_has_no_cost(self):
        self.assertIsNone(api_cost("unknown-model", 1_000_000, 0, 0, 0))
