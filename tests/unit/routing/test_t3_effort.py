from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch


REPO = Path(__file__).resolve().parents[3]


T3_EXPECTED = {
    "coder": {"light": "high", "standard": "high", "complex": "high"},
    "explorer": {"light": "high", "standard": "high", "complex": "high"},
    "researcher": {"light": "high", "standard": "high", "complex": "high"},
    "documenter": {"light": "high", "standard": "high", "complex": "high"},
    "qa_data": {"light": "high", "standard": "high", "complex": "high"},
    "qa_automated": {"light": "high", "standard": "high", "complex": "high"},
}


def t3_routing() -> dict:
    return {"routing": {"t3_effort": T3_EXPECTED}}


def provider_info() -> dict:
    return {"available": True, "reason": "", "tiers": {
        "fast": {"family": "deepseek-v4.1-flash", "model_id": "opencode-go/deepseek-v4.1-flash",
                  "label": "deepseek-v4.1-flash", "name": "DeepSeek V4.1 Flash",
                  "efforts": ["high"], "variant": "high"},
        "mid": {"family": "deepseek-v4.1-flash", "model_id": "opencode-go/deepseek-v4.1-flash",
                 "label": "deepseek-v4.1-flash", "name": "DeepSeek V4.1 Flash",
                 "efforts": ["high"], "variant": "high"},
    }, "t3_provider": "opencode", "effort_option": "variant"}


def codex_provider_info() -> dict:
    return {"available": True, "reason": "", "tiers": {
        "fast": {"family": "luna", "model_id": "gpt-6-luna", "label": "luna",
                  "name": "GPT Luna", "efforts": ["medium", "high"]},
        "mid": {"family": "terra", "model_id": "gpt-6.1-terra", "label": "terra",
                 "name": "GPT Terra", "efforts": ["medium", "high"]},
        "top": {"family": "sol", "model_id": "gpt-6.2-sol", "label": "sol",
                 "name": "GPT Sol", "efforts": ["medium", "high"]},
    }, "t3_provider": "codex", "effort_option": "reasoningEffort"}


class T3EffortRoutingTest(unittest.TestCase):
    def test_effort_matrix_applies_only_to_t3_and_always_uses_fast_model(self) -> None:
        with patch.object(sys, "path", [str(REPO), *sys.path]):
            from aidw_core.routing.policy import evaluate_route

        from aidw_core.routing.config import t3_effort_matrix
        self.assertEqual(t3_effort_matrix({}), T3_EXPECTED)
        for role, key in (("coder", "coder"), ("explorer", "explorer"),
                          ("researcher", "researcher"), ("documenter", "documenter"),
                          ("qa", "qa_data"), ("qa", "qa_automated")):
            for level, effort in T3_EXPECTED[key].items():
                qa_task = "data" if key == "qa_data" else "automated" if key == "qa_automated" else "plan"
                files = {"light": 1, "standard": 3, "complex": 8}[level]
                route = evaluate_route(
                    cfg={}, routing=t3_routing(), role=role, host="t3-code", chat_provider="claude",
                    ctx_signals={"files": files, "systems": 1, "signals": []}, capabilities={"opencode": {"cross_provider": True}},
                    provider_info=provider_info(), qa_task=qa_task,
                )
                self.assertTrue(route["ok"], (role, level, route))
                self.assertEqual((route["method"], route["provider"], route["model_id"], route["effort"]),
                                 ("t3", "opencode", "opencode-go/deepseek-v4.1-flash", effort), (role, level))
                self.assertEqual(route["variant"], "high")

    def test_inline_and_native_routes_ignore_t3_effort_matrix(self) -> None:
        with patch.object(sys, "path", [str(REPO), *sys.path]):
            from aidw_core.routing.policy import evaluate_route

        common = dict(cfg={}, routing=t3_routing(), ctx_signals={"files": 3, "systems": 1, "signals": []},
                      capabilities={"opencode": {"cross_provider": True}}, provider_info=provider_info())
        inline = evaluate_route(**common, role="planner", host="t3-code", chat_provider="claude")
        self.assertEqual((inline["method"], inline["provider"], inline["model_id"]),
                         ("inline", "claude", "current-chat"))
        manual = evaluate_route(**common, role="qa", host="t3-code", chat_provider="claude", qa_task="manual")
        self.assertEqual((manual["method"], manual["provider"], manual["model_id"]),
                         ("inline", "claude", "current-chat"))
        native = evaluate_route(**{**common, "provider_info": codex_provider_info()}, role="coder",
                                host="claude-code", chat_provider="claude")
        self.assertEqual((native["method"], native["provider"], native["model_id"], native["effort"]),
                         ("native", "claude", "gpt-6.1-terra", "high"))

    def test_partial_context_override_keeps_unmentioned_t3_values(self) -> None:
        with patch.object(sys, "path", [str(REPO), *sys.path]):
            from aidw_core.routing.config import deep_merge

        override = {"routing": {"t3_effort": {"coder": {"standard": "low"}}}}
        merged = deep_merge(t3_routing(), override)
        self.assertEqual(merged["routing"]["t3_effort"]["coder"]["standard"], "low")
        self.assertEqual(merged["routing"]["t3_effort"]["coder"]["light"], "high")
        self.assertEqual(merged["routing"]["t3_effort"]["explorer"], T3_EXPECTED["explorer"])

    def test_flash_high_rejects_unsupported_variant(self) -> None:
        with patch.object(sys, "path", [str(REPO), *sys.path]):
            from aidw_core.routing.policy import evaluate_route

        floored = {"routing": {"matrix": {"coder": {"floor": {"tier": "mid", "effort": "high"}}},
                                "t3_effort": {"coder": {"light": "low"}}}}
        route = evaluate_route(cfg={}, routing=floored, role="coder", host="t3-code", chat_provider="claude",
                               ctx_signals={"files": 1, "systems": 1, "signals": []},
                               capabilities={"opencode": {"cross_provider": True}}, provider_info=provider_info())
        self.assertEqual(route["effort"], "high", "explicit floor must survive a lower T3 effort")

        floored["routing"]["t3_effort"]["coder"]["complex"] = "low"
        route = evaluate_route(cfg={}, routing=floored, role="coder", host="t3-code", chat_provider="claude",
                               ctx_signals={"files": 8, "systems": 1, "signals": []},
                               capabilities={"opencode": {"cross_provider": True}}, provider_info=provider_info())
        self.assertEqual((route["level"], route["effort"], route["floor_applied"]), ("complex", "high", False))

        limited = provider_info()
        limited["tiers"]["fast"]["efforts"] = ["low", "medium"]
        route = evaluate_route(cfg={}, routing=t3_routing(), role="coder", host="t3-code", chat_provider="claude",
                               ctx_signals={"files": 8, "systems": 1, "signals": []},
                               capabilities={"opencode": {"cross_provider": True}}, provider_info=limited)
        self.assertFalse(route["ok"])

    def test_t3_effort_escalates_to_max_after_consecutive_failures(self) -> None:
        with patch.object(sys, "path", [str(REPO), *sys.path]):
            from aidw_core.routing.policy import evaluate_route

        info = provider_info()
        info["tiers"]["fast"]["efforts"] = ["high", "max"]
        common = dict(cfg={}, routing=t3_routing(), role="coder", host="t3-code", chat_provider="claude",
                      ctx_signals={"files": 3, "systems": 1, "signals": []},
                      capabilities={"opencode": {"cross_provider": True}}, provider_info=info)
        for failures, effort in ((0, "high"), (1, "high"), (2, "max"), (3, "max"), (4, "max")):
            route = evaluate_route(**common, worker_failures=failures)
            self.assertEqual((route["effort"], route["variant"], route["escalated"], route["worker_failures"]),
                             (effort, effort, failures >= 2, failures), failures)
        stop = evaluate_route(**common, worker_failures=4)
        self.assertTrue(any("take it to the user" in warning for warning in stop["warnings"]))
        self.assertTrue(any("Flash Max" in warning for warning in evaluate_route(**common, worker_failures=2)["warnings"]))

    def test_t3_without_max_stays_on_high_with_warning(self) -> None:
        with patch.object(sys, "path", [str(REPO), *sys.path]):
            from aidw_core.routing.policy import evaluate_route

        common = dict(cfg={}, routing=t3_routing(), role="coder", host="t3-code", chat_provider="claude",
                      ctx_signals={"files": 3, "systems": 1, "signals": []},
                      capabilities={"opencode": {"cross_provider": True}}, provider_info=provider_info())
        for failures in (2, 4):
            route = evaluate_route(**common, worker_failures=failures)
            self.assertEqual((route["effort"], route["variant"], route["escalated"], route["worker_failures"]),
                             ("high", "high", False, failures), failures)
            self.assertTrue(route["warnings"], "staying on High is warned")
            self.assertIn("High", " ".join(route["warnings"]))
            if failures == 4:
                self.assertIn("Flash High keeps failing", route["warnings"][-1])
        missing_high = provider_info()
        missing_high["tiers"]["fast"]["efforts"] = ["max"]
        route = evaluate_route(**{**common, "provider_info": missing_high}, worker_failures=0)
        self.assertFalse(route["ok"])
        self.assertIn("requires variant high", route["error"])

    def test_invalid_t3_effort_entries_are_rejected(self) -> None:
        with patch.object(sys, "path", [str(REPO), *sys.path]):
            from aidw_core.routing import config
            from aidw_core.infra.report import Report

        invalid = {"routing": {"t3_effort": {"unknown": {"light": "medium"},
                                             "coder": {"standard": "not-an-effort"}}}}
        rep = Report(quiet=True)
        with patch.object(config, "ROUTING_FILE"), patch.object(config, "load_toml", return_value=invalid):
            config.load_routing(rep)
        self.assertEqual(len(rep.errors), 2)
        self.assertIn("unknown", rep.errors[0])
        self.assertIn("not-an-effort", rep.errors[1])

