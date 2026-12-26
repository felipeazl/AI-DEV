from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch


REPO = Path(__file__).resolve().parents[3]


class AntigravityModelsParserTest(unittest.TestCase):
    def test_parser_groups_effort_suffixed_ids_and_ignores_fetch_header(self) -> None:
        with patch.object(sys, "path", [str(REPO), *sys.path]):
            from aidw_core.config.catalog import parse_agy_models

        text = """Fetching available models...
gemini-4-hydrogen-high\tGemini Hydrogen (High)
gemini-4-hydrogen-medium\tGemini Hydrogen (Medium)
gemini-4-hydrogen-low\tGemini Hydrogen (Low)
gemini-4-hydrogen-xhigh\tGemini Hydrogen (XHigh)
gemini-helium-high\tGemini Helium (High)
claude-opus-5-5-low\tClaude Opus (Low)
"""
        self.assertEqual(parse_agy_models(text), [
            {"slug": "gemini-4-hydrogen", "efforts": ["low", "medium", "high", "xhigh"],
             "effort_ids": {"high": "gemini-4-hydrogen-high", "medium": "gemini-4-hydrogen-medium",
                            "low": "gemini-4-hydrogen-low", "xhigh": "gemini-4-hydrogen-xhigh"}},
            {"slug": "gemini-helium", "efforts": ["high"],
             "effort_ids": {"high": "gemini-helium-high"}},
        ])
