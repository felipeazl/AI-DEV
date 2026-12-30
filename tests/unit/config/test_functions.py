import unittest

from aidw_core.config.functions import FUNCTION_NAMES, effective_functions, function_for_role


class FunctionsTest(unittest.TestCase):
    def test_defaults_follow_activity_and_keep_the_saved_choice(self):
        self.assertEqual(FUNCTION_NAMES, ("explore", "code", "docs", "tests", "research"))
        off = effective_functions((), {})
        self.assertEqual(off, {"explore": "claude", "code": "claude", "docs": "claude", "tests": "claude",
                               "research": "claude"})
        defaults = effective_functions(("opencode", "codex", "antigravity"), None)
        self.assertEqual(defaults, {"explore": "opencode", "code": "opencode", "docs": "opencode",
                                    "tests": "opencode", "research": "antigravity"})
        chosen = {"code": "codex", "research": "claude"}
        while_off = effective_functions(("opencode",), chosen)
        self.assertEqual((while_off["code"], while_off["research"]), ("claude", "claude"))
        back_on = effective_functions(("opencode", "codex", "antigravity"), chosen)
        self.assertEqual((back_on["code"], back_on["research"]), ("codex", "claude"))

    def test_invalid_choices(self):
        self.assertEqual(effective_functions(("opencode",), {"code": "bogus"})["code"], "opencode")
        self.assertEqual(effective_functions(("gemini",), {"explore": "antigravity"})["explore"], "antigravity")

    def test_function_for_role(self):
        self.assertEqual(function_for_role("explorer"), "explore")
        self.assertEqual(function_for_role("coder"), "code")
        self.assertEqual(function_for_role("documenter"), "docs")
        self.assertEqual(function_for_role("qa", "data"), "tests")
        self.assertEqual(function_for_role("qa", "automated"), "tests")
        self.assertIsNone(function_for_role("qa", "plan"))
        self.assertIsNone(function_for_role("qa", "manual"))
        self.assertEqual(function_for_role("researcher"), "research")
        self.assertIsNone(function_for_role("reviewer"))
        self.assertIsNone(function_for_role("planner"))


if __name__ == "__main__":
    unittest.main()
