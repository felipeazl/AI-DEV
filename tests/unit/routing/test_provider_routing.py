from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from aidw_core.config import catalog as catalog_module
from aidw_core.config.catalog import discover_provider_models
from aidw_core.infra.report import Report
from aidw_core.routing import config as routing_config
from aidw_core.routing.policy import compute_route


class ProviderRoutingTest(unittest.TestCase):
    def test_claude_code_always_answers_with_claude_and_other_hosts_are_refused(self) -> None:
        cfg = {"execution": {"active": ("opencode", "codex", "antigravity"), "functions": {"code": "codex"}}}
        info = {"available": True, "tiers": {t: {"family": t, "model_id": t, "label": t, "name": t,
                                                 "efforts": ["medium", "high"]} for t in ("fast", "mid", "top")}}
        with patch("aidw_core.routing.policy.resolve_provider_models", return_value=info):
            for role in ("planner", "coder", "explorer", "researcher", "reviewer", "qa", "documenter"):
                out = compute_route(cfg, {}, {}, role, host_override="claude-code", chat_override="claude",
                                    save=False)
                self.assertEqual((out["method"], out["provider"]), ("native", "claude"), out)
            for host in ("codex", "antigravity"):
                out = compute_route(cfg, {}, {}, "coder", host_override=host, save=False)
                self.assertFalse(out["ok"])
                self.assertIn("not supported", out["error"])

    def test_t3_antigravity_researcher_uses_the_provider_route(self) -> None:
        routing = {"routing": {"providers": {"antigravity": {"tier": "top", "effort": "high"}}}}
        info = {"available": True, "t3_provider": "antigravity", "effort_option": "thought_level",
                "tiers": {"top": {"family": "carbon", "model_id": "gemini-4-carbon", "label": "Carbon",
                                  "name": "Carbon", "efforts": ["high"]}}}
        cfg = {"execution": {"active": ("antigravity",), "functions": {"research": "antigravity"}}}
        with patch("aidw_core.routing.policy.resolve_provider_models", return_value=info):
            out = compute_route(cfg, {}, routing, "researcher", host_override="t3-code", chat_override="claude",
                                capabilities={"gemini": {"available": True}}, save=False)
        self.assertEqual((out["method"], out["provider"], out["tier"], out["model_id"], out["effort"]),
                         ("t3", "antigravity", "top", "gemini-4-carbon", "high"), out)

    def test_provider_routing_config_defaults_and_validation(self) -> None:
        self.assertEqual(routing_config.provider_routing({}, "antigravity"), {"tier": "mid", "effort": "medium"})
        override = {"routing": {"providers": {"antigravity": {"effort": "high"}}}}
        self.assertEqual(routing_config.provider_routing(override, "antigravity"),
                         {"tier": "mid", "effort": "high"})

        invalid = {"routing": {"providers": {
            "unknown": {"tier": "top", "effort": "high"},
            "codex": {"tier": "top", "effort": "high"},
            "antigravity": {"tier": "huge", "effort": "extreme", "bogus": 1},
        }}}
        rep = Report(quiet=True)
        with patch.object(routing_config, "ROUTING_FILE"), \
                patch.object(routing_config, "load_toml", return_value=invalid):
            routing_config.load_routing(rep)
        joined = "\n".join(rep.errors)
        for expected in ("unknown provider", "invalid tier", "bogus", "antigravity", "invalid effort"):
            self.assertIn(expected, joined)
        self.assertIn("codex", "\n".join(rep.warnings))
        self.assertNotIn("codex", joined)

    def test_agy_models_is_consulted_for_antigravity_routes(self) -> None:
        class FakeHome:
            def __truediv__(self, _part):
                return self

            def is_file(self):
                return False

            def __eq__(self, _other):
                return True

        models = [{"slug": "gemini-4-neon", "efforts": ["medium"], "effort_ids": {"medium": "gemini-4-neon-medium"}}]
        with patch.object(catalog_module, "GEMINI_HOME", FakeHome()), \
                patch.object(catalog_module, "_gemini_agy_models", return_value=models) as agy, \
                patch.dict(os.environ, {"AIDW_GEMINI_MODELS": ""}):
            plain = discover_provider_models("gemini", {}, chat_provider="claude")
            self.assertFalse(plain["available"])
            agy.assert_not_called()
            routed = discover_provider_models("gemini", {}, chat_provider="claude", route_provider="antigravity")
            self.assertEqual((routed["available"], routed["source"], routed["models"]),
                             (True, "agy-models", models))
            agy.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
