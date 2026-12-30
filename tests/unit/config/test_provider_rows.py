from __future__ import annotations

import unittest

from aidw_core.cli.dispatch import _functions_rows


class ProvidersJsonTest(unittest.TestCase):
    def test_functions_rows_carry_chosen_model_or_auto(self):
        rows = [
            {"name": "claude", "active": True, "state": "on"},
            {"name": "opencode", "active": True, "state": "on"},
            {"name": "codex", "active": False, "state": "off"},
            {"name": "antigravity", "active": False, "state": "off"},
        ]
        functions = _functions_rows(rows, {"code": "opencode"},
                                    {"code": {"opencode": "kimi-pro-fast"},
                                     "explore": {"codex": "terra"}})
        by_name = {f["name"]: f for f in functions}
        self.assertEqual((by_name["code"]["provider"], by_name["code"]["model"]),
                         ("opencode", "kimi-pro-fast"))
        self.assertEqual(by_name["explore"]["model"], "auto", "the chosen model is for another provider")
        self.assertEqual(by_name["explore"]["provider"], "opencode")


if __name__ == "__main__":
    unittest.main()
