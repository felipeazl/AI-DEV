import unittest
from aidw_core.routing.config import deep_merge


class MergeTest(unittest.TestCase):
    def test_partial_override_and_replacement(self):
        base = {"section": {"one": 1, "two": 2}, "list": [1]}
        self.assertEqual(deep_merge(base, {"section": {"one": 0}, "list": []}),
                         {"section": {"one": 0, "two": 2}, "list": []})
        self.assertEqual(base["section"]["one"], 1)
