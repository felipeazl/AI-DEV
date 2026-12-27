import unittest

from aidw_core.config.functions import FUNCTION_NAMES, effective_functions, function_for_role


class FunctionsTest(unittest.TestCase):
    def test_defaults_follow_activity_and_keep_the_saved_choice(self):
        self.assertEqual(FUNCTION_NAMES,
                         ("explore", "code", "docs", "tests", "research", "second_opinion"))
        off = effective_functions((), {})
        self.assertEqual(off, {"explore": "claude", "code": "claude", "docs": "claude", "tests": "claude",
                               "research": "claude", "second_opinion": "none"})
        defaults = effective_functions(("opencode", "codex", "antigravity"), None)
        self.assertEqual(defaults, {"explore": "opencode", "code": "opencode", "docs": "opencode",
                                    "tests": "opencode", "research": "antigravity",
                                    "second_opinion": "codex"})
        chosen = {"code": "codex", "research": "claude", "second_opinion": "antigravity"}
        while_off = effective_functions(("opencode",), chosen)
        self.assertEqual((while_off["code"], while_off["research"], while_off["second_opinion"]),
                         ("claude", "claude", "none"))
        back_on = effective_functions(("opencode", "codex", "antigravity"), chosen)
        self.assertEqual((back_on["code"], back_on["research"], back_on["second_opinion"]),
                         ("codex", "claude", "antigravity"))

    def test_explicit_none_and_invalid_choices(self):
        self.assertEqual(effective_functions(("codex",), {"second_opinion": "none"})["second_opinion"], "none")
        self.assertEqual(effective_functions(("codex",), {"second_opinion": "claude", "code": "bogus"})["second_opinion"],
                         "codex")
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
        self.assertEqual(function_for_role("reviewer", second_opinion=True), "second_opinion")
        self.assertIsNone(function_for_role("reviewer"))
        self.assertIsNone(function_for_role("planner"))


if __name__ == "__main__":
    unittest.main()
