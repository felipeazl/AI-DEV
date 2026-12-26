from __future__ import annotations

import copy
from contextlib import nullcontext
import os
import sys
import unittest
from itertools import product
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from aidw_core.config import catalog as catalog_module
from aidw_core.config.catalog import discover_provider_models
from aidw_core.infra.report import Report
from aidw_core.routing import config as routing_config
from aidw_core.routing import state as routing_state
from aidw_core.routing.policy import compute_route


def _model(family: str, model_id: str, efforts=("low", "medium", "high")) -> dict:
    return {"family": family, "model_id": model_id, "label": family, "name": family.title(),
            "efforts": list(efforts)}


CLAUDE_INFO = {
    "available": True, "reason": "", "provider": "claude", "t3_provider": "claudeAgent", "effort_option": "effort",
    "tiers": {"fast": _model("haiku", "haiku"), "mid": _model("sonnet", "sonnet"), "top": _model("opus", "opus")},
}
CODEX_INFO = {
    "available": True, "reason": "", "provider": "codex", "t3_provider": "codex", "effort_option": "reasoningEffort",
    "tiers": {"fast": _model("luna", "gpt-6-luna"), "mid": _model("terra", "gpt-6.1-terra"),
              "top": _model("sol", "gpt-6.2-sol")},
}
GEMINI_INFO = {
    "available": True, "reason": "", "provider": "gemini", "t3_provider": "antigravity",
    "effort_option": "thought_level",
    "tiers": {
        "fast": {**_model("hydrogen", "gemini-4-hydrogen"), "effort_ids": {"medium": "gemini-4-hydrogen-medium"}},
        "mid": {**_model("neon", "gemini-4-neon", ("medium", "high")),
                "effort_ids": {"medium": "gemini-4-neon-medium", "high": "gemini-4-neon-high"}},
        "top": {**_model("carbon", "gemini-4-carbon", ("medium", "high")),
                "effort_ids": {"high": "gemini-4-carbon-high"}},
    },
}
OPENCODE_INFO = {
    "available": True, "reason": "", "t3_provider": "opencode", "effort_option": "variant",
    "tiers": {"fast": {**_model("deepseek-flash", "opencode-go/deepseek-v4.1-flash", ("high", "max")),
                       "variant": "high"}},
}
PROVIDERS = ("opencode", "codex", "antigravity")


class ProviderRoutingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.seen = []
        self.resolver = patch("aidw_core.routing.policy.resolve_provider_models",
                              side_effect=self._resolve)
        self.cli = patch("aidw_core.execution.opencode.cli_flash", return_value=OPENCODE_INFO)
        self.resolver.start()
        self.cli.start()
        self.addCleanup(self.resolver.stop)
        self.addCleanup(self.cli.stop)

    def _resolve(self, provider, cfg, catalog, capabilities=None, chat_provider="claude", route_provider=""):
        self.seen.append((provider, route_provider))
        return {"claude": CLAUDE_INFO, "codex": CODEX_INFO, "gemini": GEMINI_INFO}[provider]

    def route(self, active, role: str, *, host: str = "claude-code", chat: str = "claude", **extra) -> dict:
        cfg = {"execution": {"active": tuple(active)}}
        return compute_route(cfg, {}, {}, role, host_override=host, chat_override=chat, save=False, **extra)

    def test_every_provider_combination_and_role(self) -> None:
        plan_roles = (("planner", "plan"), ("reviewer", "plan"), ("qa", "plan"), ("qa", "manual"))
        work_roles = (("coder", "plan"), ("explorer", "plan"), ("documenter", "plan"),
                      ("qa", "data"), ("qa", "automated"))
        for bits in product((False, True), repeat=len(PROVIDERS)):
            active = tuple(name for name, on in zip(PROVIDERS, bits) if on)
            opencode, codex, antigravity = bits
            for role, qa_task in plan_roles:
                with self.subTest(active=active, role=role, qa_task=qa_task):
                    out = self.route(active, role, qa_task=qa_task)
                    self.assertEqual((out["method"], out["provider"]),
                                     ("inline", "claude") if opencode else ("native", "claude"))
            for role, qa_task in work_roles:
                with self.subTest(active=active, role=role, qa_task=qa_task):
                    out = self.route(active, role, qa_task=qa_task)
                    expected = ("cli", "opencode", "opencode-go/deepseek-v4.1-flash") if opencode \
                        else ("native", "claude", None)
                    self.assertEqual((out["method"], out["provider"]), expected[:2])
                    if expected[2]:
                        self.assertEqual(out["model_id"], expected[2])
            with self.subTest(active=active, role="researcher"):
                out = self.route(active, "researcher")
                if antigravity:
                    self.assertEqual((out["method"], out["provider"], out["model_id"], out["effort"],
                                      out["tier"]),
                                     ("cli", "antigravity", "gemini-4-neon-medium", "medium", "mid"))
                else:
                    self.assertEqual((out["method"], out["provider"]), ("native", "claude"))
            with self.subTest(active=active, role="reviewer:second-opinion"):
                out = self.route(active, "reviewer", second_opinion=True)
                if codex:
                    self.assertEqual((out["ok"], out["method"], out["provider"], out["model_id"], out["effort"],
                                      out["tier"], out["role"]),
                                     (True, "cli", "codex", "gpt-6.2-sol", "high", "top",
                                      "reviewer:second-opinion"))
                else:
                    self.assertFalse(out["ok"])
                    self.assertIn("Codex is off", out["error"])

    def test_second_opinion_and_researcher_use_provider_config(self) -> None:
        routing = {"routing": {"providers": {
            "codex": {"tier": "mid", "effort": "medium"},
            "antigravity": {"tier": "top", "effort": "high"},
        }}}
        second = compute_route({"execution": {"active": ("codex",)}}, {}, routing, "reviewer",
                               host_override="claude-code", chat_override="claude",
                               second_opinion=True, save=False)
        self.assertEqual((second["tier"], second["model_id"], second["effort"]),
                         ("mid", "gpt-6.1-terra", "medium"))
        research = compute_route({"execution": {"active": ("antigravity",)}}, {}, routing, "researcher",
                                 host_override="claude-code", chat_override="claude", save=False)
        self.assertEqual((research["tier"], research["model_id"], research["effort"]),
                         ("top", "gemini-4-carbon-high", "high"))
        self.assertIn(("gemini", "antigravity"), self.seen)
        self.assertIn(("codex", ""), self.seen)

    def test_without_ignores_only_that_provider(self) -> None:
        active = ("opencode", "codex", "antigravity")
        research = self.route(active, "researcher", without=("antigravity",), extra_signals=["contract"])
        self.assertEqual((research["method"], research["provider"], research["tier"]),
                         ("native", "claude", "mid"), "never top while OpenCode is on")
        only_none = self.route(active, "researcher", without=("antigravity", "opencode"),
                               extra_signals=["contract"])
        self.assertEqual((only_none["method"], only_none["provider"], only_none["tier"]),
                         ("native", "claude", "top"))
        second = self.route(active, "reviewer", second_opinion=True, without=("codex",))
        self.assertFalse(second["ok"])
        self.assertIn("Codex is off", second["error"])
        coder = self.route(active, "coder", without=("opencode",))
        self.assertEqual((coder["method"], coder["provider"]), ("native", "claude"))
        planner = self.route(active, "planner", without=("opencode",))
        self.assertEqual((planner["method"], planner["provider"]), ("native", "claude"))

    def test_hosts_codex_antigravity_and_t3_stay_as_before(self) -> None:
        legacy = {"execution": {"workers": "deepseek"}}
        with patch("aidw_core.routing.policy.resolve_provider_models", side_effect=self._resolve), \
                patch("aidw_core.execution.opencode.cli_flash", return_value=OPENCODE_INFO), \
                patch("aidw_core.routing.policy.resolve_t3_flash_capability",
                      return_value=OPENCODE_INFO):
            for host, chat in (("codex", "codex"), ("antigravity", "gemini")):
                coder = compute_route(legacy, {}, {}, "coder", host_override=host, chat_override=chat,
                                      save=False)
                self.assertEqual((coder["method"], coder["provider"]), ("cli", "opencode"))
                planner = compute_route(legacy, {}, {}, "planner", host_override=host, chat_override=chat,
                                        save=False)
                self.assertEqual((planner["method"], planner["provider"]), ("inline", chat))
                researcher = compute_route(legacy, {}, {}, "researcher", host_override=host,
                                           chat_override=chat, save=False)
                self.assertEqual((researcher["method"], researcher["provider"]), ("native", chat))
            t3 = compute_route(legacy, {}, {}, "coder", host_override="t3-code", chat_override="claude",
                               capabilities={"opencode": {"cross_provider": True}}, save=False)
            self.assertEqual((t3["method"], t3["provider"]), ("t3", "opencode"))
            t3_researcher = compute_route(legacy, {}, {}, "researcher", host_override="t3-code",
                                          chat_override="claude",
                                          capabilities={"opencode": {"cross_provider": True}}, save=False)
            self.assertEqual((t3_researcher["method"], t3_researcher["provider"]), ("t3", "opencode"))
            # Active providers are a Claude Code concept; other hosts keep the workers switch.
            codex_host = compute_route({"execution": {"active": ("opencode", "codex", "antigravity")}}, {},
                                       {}, "researcher", host_override="codex", chat_override="codex",
                                       save=False)
            self.assertEqual((codex_host["method"], codex_host["provider"]), ("native", "codex"))

    def test_second_opinion_is_refused_outside_claude_code(self) -> None:
        for host, chat in (("codex", "codex"), ("antigravity", "gemini")):
            with self.subTest(host=host):
                out = self.route(("codex",), "reviewer", host=host, chat=chat, second_opinion=True)
                self.assertFalse(out["ok"])
                self.assertIn("only for Claude Code", out["error"])

    def test_second_opinion_route_keeps_the_reviewer_route(self) -> None:
        reviewer = self.route(("codex",), "reviewer")
        second = self.route(("codex",), "reviewer", second_opinion=True)
        data: dict = {}

        def load(_path):
            return copy.deepcopy(data)

        def write(_path, value):
            data.update(copy.deepcopy(value))

        with patch.object(routing_state, "load_demand_routes", side_effect=load), \
                patch.object(routing_state, "write_json_atomic", side_effect=write), \
                patch.object(routing_state, "file_lock", lambda path: nullcontext()):
            routing_state.save_demand_route(Path("/demand"), reviewer)
            routing_state.save_demand_route(Path("/demand"), second)
        self.assertEqual(data["active"]["reviewer"]["provider"], "claude")
        self.assertEqual(data["active"]["reviewer"]["method"], "native")
        self.assertEqual(data["active"]["reviewer:second-opinion"]["provider"], "codex")
        self.assertEqual([h["role"] for h in data["history"]], ["reviewer", "reviewer:second-opinion"])

    def test_provider_routing_config_defaults_and_validation(self) -> None:
        self.assertEqual(routing_config.provider_routing({}, "codex"), {"tier": "top", "effort": "high"})
        self.assertEqual(routing_config.provider_routing({}, "antigravity"), {"tier": "mid", "effort": "medium"})
        override = {"routing": {"providers": {"codex": {"effort": "medium"}}}}
        self.assertEqual(routing_config.provider_routing(override, "codex"), {"tier": "top", "effort": "medium"})

        invalid = {"routing": {"providers": {
            "unknown": {"tier": "top", "effort": "high"},
            "codex": {"tier": "huge", "effort": "high", "bogus": 1},
            "antigravity": {"tier": "mid", "effort": "extreme"},
        }}}
        rep = Report(quiet=True)
        with patch.object(routing_config, "ROUTING_FILE"), \
                patch.object(routing_config, "load_toml", return_value=invalid):
            routing_config.load_routing(rep)
        joined = "\n".join(rep.errors)
        for expected in ("unknown provider", "codex", "invalid tier", "bogus", "antigravity", "invalid effort"):
            self.assertIn(expected, joined)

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
