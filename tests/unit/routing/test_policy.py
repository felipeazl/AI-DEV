import sys
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]

class PureRoutingPolicyTest(unittest.TestCase):
    def test_t3_chat_roles_are_inline_and_native_coder_uses_host_ruler(self) -> None:
        with patch.object(sys, "path", [str(REPO), *sys.path]):
            from aidw_core.routing.policy import evaluate_route

        common = dict(cfg={}, routing={}, ctx_signals={"files": 1, "systems": 1, "signals": []},
                      capabilities={"opencode": {"cross_provider": True}})
        for role, qa_task in (("planner", "plan"), ("reviewer", "plan"), ("qa", "plan"), ("qa", "manual")):
            route = evaluate_route(**common, role=role, host="t3-code", chat_provider="claude", qa_task=qa_task)
            self.assertEqual((route["method"], route["provider"], route["model_id"]),
                             ("inline", "claude", "current-chat"))

        # The extension gives Gemini CLI and Antigravity the planner and the reviewer as chat instructions, not agents.
        for host, chat in (("codex", "codex"), ("antigravity", "gemini"), ("gemini", "gemini")):
            for role in ("planner", "reviewer"):
                self.assertEqual(evaluate_route(**common, role=role, host=host, chat_provider=chat)["method"], "inline")

        codex = {"available": True, "reason": "", "tiers": {
            "fast": {"family": "luna", "model_id": "gpt-6-luna", "label": "luna", "name": "Luna",
                      "efforts": ["medium", "high"]},
            "mid": {"family": "terra", "model_id": "gpt-6.1-terra", "label": "terra", "name": "Terra",
                    "efforts": ["medium", "high"]},
            "top": {"family": "sol", "model_id": "gpt-6.2-sol", "label": "sol", "name": "Sol",
                    "efforts": ["medium", "high"]}},
                 "t3_provider": "codex", "effort_option": "reasoningEffort"}
        for files, expected in ((1, ("luna", "medium")), (3, ("terra", "high")), (8, ("terra", "high"))):
            route = evaluate_route(cfg={}, routing={}, role="coder", host="codex", chat_provider="codex",
                                   ctx_signals={"files": files, "systems": 1, "signals": []}, provider_info=codex)
            self.assertEqual((route["model_id"].split("-")[-1], route["effort"]), expected)
            self.assertNotEqual(route["tier"], "top")

        helium = {"available": True, "reason": "", "tiers": {
            "fast": {"family": "helium", "model_id": "gemini-helium", "label": "helium", "name": "Helium",
                      "efforts": ["medium", "high"]},
            "mid": {"family": "helium", "model_id": "gemini-helium", "label": "helium", "name": "Helium",
                    "efforts": ["medium", "high"]},
            "top": {"family": "helium", "model_id": "gemini-helium", "label": "helium", "name": "Helium",
                    "efforts": ["medium", "high"]}},
                  "t3_provider": "antigravity", "effort_option": "thought_level"}
        for files, effort in ((1, "medium"), (3, "high"), (8, "high")):
            route = evaluate_route(cfg={}, routing={}, role="coder", host="antigravity", chat_provider="gemini",
                                   ctx_signals={"files": files, "systems": 1, "signals": []}, provider_info=helium)
            self.assertEqual((route["model_id"], route["effort"]), ("gemini-helium", effort))
            self.assertNotEqual(route["tier"], "top")

    def test_qa_routing_uses_resolved_inputs_without_io(self) -> None:
        with patch.object(sys, "path", [str(REPO), *sys.path]):
            from aidw_core.routing.policy import evaluate_route

        model = {"family": "hydrogen", "model_id": "opencode-go/deepseek-v4.1-flash", "label": "Hydrogen",
                 "name": "Gemini Hydrogen", "efforts": ["low", "medium", "high"]}
        provider = {"available": True, "reason": "", "tiers": {"fast": model},
                    "t3_provider": "opencode", "effort_option": "variant"}
        inputs = dict(cfg={}, routing={}, role="qa", host="t3-code", chat_provider="claude",
                      ctx_signals={"files": 1, "systems": 1, "signals": []},
                      capabilities={"opencode": {"cross_provider": True}}, provider_info=provider)
        with patch("builtins.open", side_effect=AssertionError("unexpected file access")), \
             patch("io.open", side_effect=AssertionError("unexpected file access")), \
             patch("subprocess.Popen", side_effect=AssertionError("unexpected subprocess")):
            manual = evaluate_route(**inputs, qa_task="manual")
            automated = evaluate_route(**inputs, qa_task="automated")
            missing = evaluate_route(**{**inputs, "capabilities": None}, qa_task="automated")

        self.assertTrue(manual["ok"])
        self.assertEqual((manual["qa_task"], manual["method"], manual["provider"], manual["model_id"]),
                         ("manual", "inline", "claude", "current-chat"))
        self.assertTrue(automated["ok"])
        self.assertEqual((automated["qa_task"], automated["method"], automated["provider"],
                          automated["model_id"], automated["t3_provider"]),
                         ("automated", "t3", "opencode", "opencode-go/deepseek-v4.1-flash", "opencode"))
        self.assertFalse(missing["ok"])
        self.assertIn("capabilities", missing["error"])

