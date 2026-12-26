import unittest
from aidw_core.routing.complexity import classify_complexity, clamp_effort, enforce_floor


class ComplexityTest(unittest.TestCase):
    def test_file_boundaries(self):
        for count, expected in [(1, 'light'), (2, 'light'), (3, 'standard'), (7, 'standard'), (8, 'complex')]:
            with self.subTest(count=count):
                self.assertEqual(classify_complexity('developer', {'files': count})[0], expected)

    def test_floor_and_effort_limits(self):
        self.assertEqual(enforce_floor({}, 'standard', 'medium'), ('standard', 'medium', False))
        self.assertEqual(enforce_floor({'floor': {'tier': 'mid', 'effort': 'medium'}}, 'fast', 'low'),
                         ('mid', 'medium', True))
        self.assertEqual(clamp_effort('high', []), '')
        self.assertEqual(clamp_effort('high', ['low', 'medium']), 'medium')

