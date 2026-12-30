from __future__ import annotations

import unittest

from unittest.mock import patch

from aidw_core.routing.families import families_from_capability
from aidw_core.routing.policy import compute_route, evaluate_route


def _model(family: str, model_id: str, efforts=("low", "medium", "high", "xhigh", "max")) -> dict:
    return {"family": family, "model_id": model_id, "label": family.capitalize(), "name": family.capitalize(),
            "efforts": list(efforts)}


CLAUDE_INFO = {
    "available": True, "reason": "", "t3_provider": "claudeAgent", "effort_option": "effort",
    "tiers": {
        "fast": _model("haiku", "haiku", ("low", "medium", "high")),
        "mid": _model("sonnet", "sonnet"),
        "top": _model("opus", "opus"),
    },
    "families": [
        {"family": "opus", "label": "Opus", "name": "Claude Opus", "model_id": "opus",
         "efforts": ["low", "medium", "high", "xhigh", "max"]},
        {"family": "sonnet", "label": "Sonnet", "name": "Claude Sonnet", "model_id": "sonnet",
         "efforts": ["low", "medium", "high", "xhigh", "max"]},
        {"family": "haiku", "label": "Haiku", "name": "Claude Haiku", "model_id": "haiku",
         "efforts": ["low", "medium", "high"]},
        {"family": "fable", "label": "Fable", "name": "Claude Fable", "model_id": "fable",
         "efforts": ["low", "medium", "high", "xhigh", "max"]},
    ],
}

CODEX_FAMILIES = [
    {"family": "terra", "label": "Terra", "name": "Terra", "model_id": "gpt-6.1-terra",
     "efforts": ["low", "medium", "high", "xhigh"]},
    {"family": "luna", "label": "Luna", "name": "Luna", "model_id": "gpt-6-luna",
     "efforts": ["low", "medium", "high", "xhigh"]},
    {"family": "sol", "label": "Sol", "name": "Sol", "model_id": "gpt-6.2-sol",
     "efforts": ["low", "medium", "high", "xhigh"]},
    {"family": "astra", "label": "Astra", "name": "Astra", "model_id": "gpt-6.3-astra",
     "efforts": ["low", "medium", "high", "xhigh"]},
]
CODEX_INFO = {
    "available": True, "reason": "", "t3_provider": "codex", "effort_option": "reasoningEffort",
    "tiers": {
        "fast": _model("luna", "gpt-6-luna", ("low", "medium", "high", "xhigh")),
        "mid": _model("terra", "gpt-6.1-terra", ("low", "medium", "high", "xhigh")),
        "top": _model("sol", "gpt-6.2-sol", ("low", "medium", "high", "xhigh")),
    },
    "families": CODEX_FAMILIES,
}

OPENCODE_INFO = {
    "available": True, "reason": "", "t3_provider": "opencode", "effort_option": "variant",
    "tiers": {"fast": {**_model("deepseek-flash", "opencode-go/deepseek-v4.1-flash", ("high", "max")),
                       "variant": "high"}},
    "families": [],
}


def _opencode_info(efforts) -> dict:
    return {
        "available": True, "reason": "", "t3_provider": "", "effort_option": "variant",
        "families": [{"family": "kimi-pro-fast", "label": "Kimi Pro Fast", "name": "Kimi Pro Fast",
                      "model_id": "opencode-go/kimi-k3.1-pro-fast", "efforts": list(efforts)}],
    }


CAPS = {
    "opencode": {
        "available": True, "provider_instance_id": "opencode", "effort_option": "variant", "cross_provider": True,
        "models": [
            {"slug": "opencode-go/deepseek-v4.1-flash", "efforts": ["high", "max"]},
            {"slug": "opencode-go/kimi-k3.1-pro-fast", "efforts": ["low", "high", "max"]},
        ],
    },
    "codex": {
        "available": True, "provider_instance_id": "codex", "effort_option": "reasoningEffort",
        "models": [{"slug": "gpt-6.1-terra", "efforts": ["low", "high"]}],
    },
    "gemini": {
        "available": True, "provider_instance_id": "antigravity", "effort_option": "thought_level",
        "models": [{"slug": "gemini-4-neon", "efforts": ["medium", "high"]}],
    },
    "claude": {
        "available": True, "provider_instance_id": "claudeAgent", "effort_option": "effort",
        "models": [
            {"slug": "claude-opus-5-5", "efforts": ["low", "high"]},
            {"slug": "claude-sonnet-5-5", "efforts": ["low", "high"]},
        ],
    },
}


def _caps_info(provider: str, effort_option: str, t3_provider: str) -> dict:
    cap_key = "gemini" if provider == "antigravity" else provider
    return {
        "available": True, "reason": "", "t3_provider": t3_provider, "effort_option": effort_option,
        "families": families_from_capability(provider, CAPS[cap_key]["models"]),
    }


class ChosenModelTest(unittest.TestCase):
    def route(self, *, cfg, role, host="claude-code", chat="claude", info, qa_task="plan",
              worker_failures=0, capabilities=None):
        return evaluate_route(cfg=cfg, routing={}, role=role, host=host, chat_provider=chat,
                              ctx_signals={"files": 3, "systems": 1, "signals": []}, qa_task=qa_task,
                              provider_info=info, worker_failures=worker_failures, capabilities=capabilities)

    def test_claude_native_family_choice(self) -> None:
        cfg = {"execution": {"active": (), "functions": {"code": "claude"},
                             "models": {"code": {"claude": "haiku"}}}}
        chosen = self.route(cfg=cfg, role="coder", info=CLAUDE_INFO)
        self.assertTrue(chosen["ok"], chosen)
        self.assertEqual((chosen["model"], chosen["model_id"], chosen["method"], chosen["effort"],
                          chosen["chosen_model"]),
                         ("haiku", "haiku", "native", "high", True))
        plain = self.route(cfg={"execution": {"active": ()}}, role="coder", info=CLAUDE_INFO)
        self.assertNotIn("chosen_model", plain)
        self.assertEqual((plain["model"], plain["model_id"], plain["effort"]), ("sonnet", "sonnet", "high"))

    def test_missing_family_stops_with_reason_and_command(self) -> None:
        gone = _opencode_info([])
        gone["families"] = [{"family": "other", "label": "Other", "name": "Other",
                             "model_id": "opencode-go/other", "efforts": ["high"]}]
        gone["reason"] = "catalog refreshed"
        route = self.route(cfg={"execution": {"active": ("opencode",),
                                              "models": {"code": {"opencode": "kimi-pro-fast"}}}},
                           role="coder", info=gone, host="t3-code", capabilities=CAPS)
        self.assertFalse(route["ok"])
        self.assertIn("kimi-pro-fast", route["error"])
        self.assertIn("catalog refreshed", route["error"])
        self.assertIn("providers model code", route["error"])

    def test_opencode_effort_choices_and_escalation(self) -> None:
        cfg = {"execution": {"active": ("opencode",),
                             "models": {"code": {"opencode": "kimi-pro-fast"}}}}
        for efforts, expected, after_failures, escalated in (
                (["low", "high", "max"], "high", "max", True),
                (["none", "low", "medium", "xhigh"], "xhigh", "xhigh", False),
                (["max"], "max", "max", False),
                ([], "", "", False)):
            with self.subTest(efforts=efforts):
                info = _opencode_info(efforts)
                first = self.route(cfg=cfg, role="coder", info=info, host="t3-code", capabilities=CAPS)
                self.assertTrue(first["ok"], first)
                self.assertEqual((first["effort"], first["chosen_model"]), (expected, True))
                failed = self.route(cfg=cfg, role="coder", info=info, host="t3-code", capabilities=CAPS,
                                    worker_failures=2)
                self.assertTrue(failed["ok"], failed)
                self.assertEqual((failed["effort"], failed["escalated"]), (after_failures, escalated))
                for warning in failed["warnings"]:
                    self.assertNotIn("DeepSeek Flash", warning)
                    if "Max" in warning or "XHigh" in warning or "failing" in warning:
                        self.assertIn("Kimi Pro Fast", warning)

        no_max = _opencode_info(["low", "high"])
        stay = self.route(cfg=cfg, role="coder", info=no_max, host="t3-code", capabilities=CAPS,
                          worker_failures=2)
        self.assertEqual((stay["effort"], stay["escalated"]), ("high", False))
        self.assertTrue(any("Kimi Pro Fast" in warning and "staying on High" in warning
                            for warning in stay["warnings"]), stay["warnings"])


class T3FunctionsTest(unittest.TestCase):
    def t3(self, *, active=("opencode",), functions=None, models=None, role="coder", qa_task="plan",
           info=None, capabilities=CAPS, provider_info=True, **extra):
        execution = {"active": tuple(active)}
        if functions is not None:
            execution["functions"] = functions
        if models is not None:
            execution["models"] = models
        return evaluate_route(
            cfg={"execution": execution}, routing={}, role=role, host="t3-code", chat_provider="claude",
            qa_task=qa_task, ctx_signals={"files": 3, "systems": 1, "signals": []},
            capabilities=capabilities, provider_info=info if provider_info else None, **extra)

    def test_auto_with_only_opencode_on_is_identical_to_before(self) -> None:
        route = self.t3(info=OPENCODE_INFO)
        self.assertTrue(route["ok"], route)
        self.assertEqual((route["method"], route["provider"], route["model_id"], route["effort"],
                          route["variant"], route["effective_tier"], route["t3_provider"]),
                         ("t3", "opencode", "opencode-go/deepseek-v4.1-flash", "high", "high", "fast",
                          "opencode"))
        self.assertNotIn("chosen_model", route)
        for role, qa_task in (("planner", "plan"), ("reviewer", "plan"), ("qa", "plan"), ("qa", "manual")):
            inline = self.t3(role=role, qa_task=qa_task, active=(), capabilities=None, info={})
            self.assertEqual((inline["method"], inline["provider"], inline["model_id"]),
                             ("inline", "claude", "current-chat"))

    def test_chosen_models_for_each_provider_come_from_capabilities(self) -> None:
        codex_info = _caps_info("codex", "reasoningEffort", "codex")
        codex = self.t3(active=("opencode", "codex"), functions={"code": "codex"},
                        models={"code": {"codex": "terra"}}, info=codex_info)
        self.assertTrue(codex["ok"], codex)
        self.assertEqual((codex["method"], codex["provider"], codex["model_id"], codex["effort"],
                          codex["t3_provider"], codex["effort_option"], codex["chosen_model"]),
                         ("t3", "codex", "gpt-6.1-terra", "high", "codex", "reasoningEffort", True))

        ag_info = _caps_info("antigravity", "thought_level", "antigravity")
        antigravity = self.t3(active=("opencode", "antigravity"), functions={"research": "antigravity"},
                              models={"research": {"antigravity": "neon"}}, role="researcher", info=ag_info)
        self.assertTrue(antigravity["ok"], antigravity)
        self.assertEqual((antigravity["method"], antigravity["provider"], antigravity["model_id"],
                          antigravity["effort"], antigravity["t3_provider"], antigravity["chosen_model"]),
                         ("t3", "antigravity", "gemini-4-neon", "medium", "antigravity", True))

        claude_info = _caps_info("claude", "effort", "claudeAgent")
        claude = self.t3(active=("opencode",), functions={"code": "claude"},
                         models={"code": {"claude": "opus"}}, info=claude_info)
        self.assertTrue(claude["ok"], claude)
        self.assertEqual((claude["method"], claude["provider"], claude["model_id"], claude["effort"],
                          claude["t3_provider"], claude["chosen_model"]),
                         ("t3", "claude", "claude-opus-5-5", "high", "claudeAgent", True))

        opencode = self.t3(active=("opencode",), functions={"code": "opencode"},
                           models={"code": {"opencode": "kimi-pro-fast"}},
                           info=_opencode_info(["low", "high", "max"]))
        self.assertTrue(opencode["ok"], opencode)
        self.assertEqual((opencode["method"], opencode["provider"], opencode["model_id"], opencode["effort"],
                          opencode["chosen_model"]),
                         ("t3", "opencode", "opencode-go/kimi-k3.1-pro-fast", "high", True))

        auto_codex = self.t3(active=("codex",), functions={"code": "codex"},
                             info={"available": True, "t3_provider": "codex", "effort_option": "reasoningEffort",
                                   "tiers": {"mid": _model("terra", "gpt-6.1-terra", ("low", "high"))}})
        self.assertTrue(auto_codex["ok"], auto_codex)
        self.assertEqual((auto_codex["provider"], auto_codex["model_id"], auto_codex["effort"]),
                         ("codex", "gpt-6.1-terra", "high"))
        self.assertNotIn("chosen_model", auto_codex)

    def test_compute_route_resolves_t3_choice_from_capabilities(self) -> None:
        cfg = {"execution": {"active": ("opencode", "codex"), "functions": {"code": "codex"},
                             "models": {"code": {"codex": "terra"}}}}
        with patch("aidw_core.routing.policy.resolve_provider_models",
                   return_value={"available": True, "reason": "", "tiers": {}}):
            route = compute_route(cfg, {}, {}, "coder", host_override="t3-code", chat_override="claude",
                                  capabilities=CAPS, save=False)
        self.assertTrue(route.get("ok"), route)
        self.assertEqual((route["method"], route["provider"], route["model_id"], route["chosen_model"]),
                         ("t3", "codex", "gpt-6.1-terra", True))

    def test_disabled_or_missing_provider_names_it(self) -> None:
        off_chosen = self.t3(active=("opencode",), functions={"code": "codex"}, info=CODEX_INFO)
        self.assertFalse(off_chosen["ok"])
        self.assertIn("codex", off_chosen["error"])
        off_auto = self.t3(active=(), info=OPENCODE_INFO)
        self.assertFalse(off_auto["ok"])
        self.assertIn("opencode", off_auto["error"])
        missing = self.t3(active=("opencode", "codex"), functions={"code": "codex"},
                          capabilities={"opencode": CAPS["opencode"]}, info=CODEX_INFO)
        self.assertFalse(missing["ok"])
        self.assertIn("codex", missing["error"])
        self.assertIn("capabilities", missing["error"])
        no_caps = self.t3(active=("opencode",), capabilities=None, info=OPENCODE_INFO)
        self.assertFalse(no_caps["ok"])
        self.assertIn("opencode", no_caps["error"])
        self.assertIn("capabilities", no_caps["error"])


if __name__ == "__main__":
    unittest.main()
