import unittest

from aidw_core.execution.metrics import api_cost


class ApiCostTest(unittest.TestCase):
    def test_unknown_price(self):
        self.assertIsNone(api_cost('unknown-model', 0, 0, 0, 0))
