import unittest
from aidw_core.routing.models import parse_model_family


class ModelFamilyTest(unittest.TestCase):
    def test_family_and_version_positions(self):
        for slug, expected in [("claude-opus-5-5", ("opus", (5, 5))),
                               ("gpt-6.2-sol", ("sol", (6, 2))),
                               ("opus", ("opus", ()) )]:
            with self.subTest(slug=slug):
                self.assertEqual(parse_model_family(slug), expected)
