from __future__ import annotations

import unittest
from unittest.mock import patch

from aidw_core.cli.dispatch import _apply_update_cache, _functions_rows


class ProvidersJsonTest(unittest.TestCase):
    def test_update_cache_fields_and_empty_defaults(self):
        rows = [{"name": name} for name in ("claude", "opencode", "codex", "antigravity")]
        cache = {"providers": {
            "codex": {
                "installed": "0.179.0", "latest": "0.180.0", "state": "available",
                "message": "Codex 0.179.0 -> 0.180.0 available", "at": "2026-12-26T22:40:00",
                "families": [{"family": "terra", "label": "Terra", "model_id": "gpt-6.1-terra",
                              "efforts": ["low", "high"]}],
                "new_models": [{"model_id": "gpt-6.2-terra", "at": "2026-12-26"}],
            },
        }}
        with patch("aidw_core.execution.provider_updates.read_updates", return_value=cache):
            _apply_update_cache(rows)
        by_name = {row["name"]: row for row in rows}
        self.assertEqual(by_name["codex"]["families"],
                         [{"family": "terra", "label": "Terra", "model_id": "gpt-6.1-terra"}])
        self.assertEqual(by_name["codex"]["version"]["installed"], "0.179.0")
        self.assertEqual(by_name["codex"]["version"]["state"], "available")
        self.assertEqual(by_name["codex"]["new_models"], ["gpt-6.2-terra"])
        for empty in ("claude", "opencode", "antigravity"):
            self.assertEqual((by_name[empty]["families"], by_name[empty]["version"],
                              by_name[empty]["new_models"]), ([], None, []))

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
        self.assertEqual(by_name["second_opinion"]["model"], "auto")


if __name__ == "__main__":
    unittest.main()
