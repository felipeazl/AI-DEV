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

GEMINI_INFO = {
    "available": True, "reason": "", "t3_provider": "antigravity", "effort_option": "thought_level",
    "tiers": {
        "fast": {**_model("hydrogen", "gemini-4-hydrogen", ("low", "medium", "high", "xhigh")),
                 "effort_ids": {"medium": "gemini-4-hydrogen-medium"}},
        "mid": {**_model("neon", "gemini-4-neon", ("low", "medium", "high", "xhigh")),
                "effort_ids": {"medium": "gemini-4-neon-medium", "high": "gemini-4-neon-high"}},
        "top": {**_model("carbon", "gemini-4-carbon", ("low", "medium", "high", "xhigh")),
                "effort_ids": {"high": "gemini-4-carbon-high"}},
    },
    "implementation_models": [
        {"slug": "gemini-helium", "efforts": ["low", "medium", "high", "xhigh"]},
    ],
    "families": [
        {"family": "carbon", "label": "Carbon", "name": "Carbon", "model_id": "gemini-4-carbon",
         "efforts": ["low", "medium", "high", "xhigh"]},
        {"family": "neon", "label": "Neon", "name": "Neon", "model_id": "gemini-4-neon",
         "efforts": ["low", "medium", "high", "xhigh"],
         "effort_ids": {"medium": "gemini-4-neon-medium", "high": "gemini-4-neon-high"}},
        {"family": "hydrogen", "label": "Hydrogen", "name": "Hydrogen", "model_id": "gemini-4-hydrogen",
         "efforts": ["low", "medium", "high", "xhigh"]},
        {"family": "helium", "label": "Helium", "name": "Helium", "model_id": "gemini-helium",
         "efforts": ["low", "medium", "high", "xhigh"]},
    ],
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


class CodexAntigravityPolicyTest(unittest.TestCase):
    def test_all_combinations_use_own_models_and_never_top(self) -> None:
        roles = ("planner", "explorer", "researcher", "coder", "reviewer", "qa", "documenter")
        qa_tasks = ("plan", "manual", "data", "automated")
        files_by_level = {"light": 1, "standard": 3, "complex": 8}
        for host, chat, info in (("codex", "codex", CODEX_INFO), ("antigravity", "gemini", GEMINI_INFO),
                                 ("gemini", "gemini", GEMINI_INFO)):
            for role in roles:
                for qa_task in qa_tasks:
                    for level, files in files_by_level.items():
                        for raise_kind in ("", "up"):
                            if raise_kind and level == "complex":
                                continue
                            ctx = {"files": files, "systems": 1, "signals": []}
                            extra = {}
                            effective_level = level
                            if raise_kind:
                                expected_raise = "standard" if level == "light" else "complex"
                                effective_level = expected_raise
                                extra = {"raise_to": expected_raise, "reason": "edge cases"}
                            with self.subTest(host=host, role=role, qa_task=qa_task, level=level, raised=bool(extra)):
                                route = evaluate_route(
                                    cfg={}, routing={}, role=role, host=host, chat_provider=chat,
                                    ctx_signals=ctx, qa_task=qa_task, provider_info=info, **extra)
                                self.assertTrue(route.get("ok"), route)
                                inline = role in ("planner", "reviewer") or (
                                    role == "qa" and qa_task in ("plan", "manual"))
                                if inline:
                                    self.assertEqual(route["method"], "inline")
                                    self.assertEqual(route["provider"], chat)
                                    continue
                                self.assertEqual(route["method"], "native")
                                self.assertEqual(route["provider"], chat)
                                self.assertNotEqual(route["provider"], "opencode")
                                self.assertNotEqual(route["tier"], "top")
                                self.assertNotIn("sol", route["model_id"])
                                self.assertNotIn("astra", route["model_id"])
                                self.assertNotIn("carbon", route["model_id"])
                                if role == "coder":
                                    expected = {
                                        "light": ("fast", "medium"),
                                        "standard": ("mid", "high"),
                                        "complex": ("mid", "xhigh"),
                                    }[effective_level]
                                    self.assertEqual((route["tier"], route["effort"]), expected)
                                    if host == "antigravity":
                                        self.assertEqual(route["model_id"], "gemini-helium")

    def test_codex_and_antigravity_refuse_deepseek_workers_and_second_opinion(self) -> None:
        for host, chat in (("codex", "codex"), ("antigravity", "gemini")):
            with self.subTest(host=host):
                route = evaluate_route(cfg={"execution": {"workers": "deepseek"}}, routing={},
                                       role="coder", host=host, chat_provider=chat,
                                       ctx_signals={"files": 3, "systems": 1, "signals": []})
                self.assertFalse(route["ok"])
                self.assertIn("own models", route["error"])
                second = evaluate_route(cfg={}, routing={}, role="reviewer", host=host, chat_provider=chat,
                                        ctx_signals={}, second_opinion=True)
                self.assertFalse(second["ok"])
                self.assertIn("only for Claude Code", second["error"])


class ChosenModelTest(unittest.TestCase):
    def route(self, *, cfg, role, host="claude-code", chat="claude", info, qa_task="plan",
              worker_failures=0, capabilities=None):
        return evaluate_route(cfg=cfg, routing={}, role=role, host=host, chat_provider=chat,
                              ctx_signals={"files": 3, "systems": 1, "signals": []}, qa_task=qa_task,
                              provider_info=info, worker_failures=worker_failures, capabilities=capabilities)

    def test_claude_native_family_and_research_choice_keeps_top(self) -> None:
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

        complex_ctx = {"files": 8, "systems": 1, "signals": []}
        research_cfg = {"execution": {"active": ("opencode",), "functions": {"research": "claude"},
                                      "models": {"research": {"claude": "opus"}}}}
        research = evaluate_route(cfg=research_cfg, routing={}, role="researcher", host="claude-code",
                                  chat_provider="claude", ctx_signals=complex_ctx, provider_info=CLAUDE_INFO)
        self.assertTrue(research["ok"], research)
        self.assertEqual((research["model"], research["tier"], research["chosen_model"]),
                         ("opus", "top", True))
        capped = evaluate_route(cfg={"execution": {"active": ("opencode",)}}, routing={}, role="researcher",
                                host="claude-code", chat_provider="claude", ctx_signals=complex_ctx,
                                provider_info=CLAUDE_INFO)
        self.assertEqual((capped["model"], capped["tier"]), ("sonnet", "mid"))

    def test_codex_antigravity_and_opencode_choices(self) -> None:
        codex = self.route(cfg={"execution": {"active": ("codex",), "functions": {"code": "codex"},
                                               "models": {"code": {"codex": "astra"}}}},
                           role="coder", info=CODEX_INFO)
        self.assertTrue(codex["ok"], codex)
        self.assertEqual((codex["provider"], codex["method"], codex["model_id"], codex["effort"],
                          codex["chosen_model"]),
                         ("codex", "cli", "gpt-6.3-astra", "high", True))
        ag = self.route(cfg={"execution": {"active": ("antigravity",), "functions": {"explore": "antigravity"},
                                             "models": {"explore": {"antigravity": "neon"}}}},
                        role="explorer", info=GEMINI_INFO)
        self.assertTrue(ag["ok"], ag)
        self.assertEqual((ag["provider"], ag["method"], ag["model_id"], ag["effort"], ag["chosen_model"]),
                         ("antigravity", "cli", "gemini-4-neon-medium", "medium", True))
        oc = self.route(cfg={"execution": {"active": ("opencode",),
                                             "models": {"code": {"opencode": "kimi-pro-fast"}}}},
                        role="coder", info=_opencode_info(["low", "high", "max"]))
        self.assertTrue(oc["ok"], oc)
        self.assertEqual((oc["provider"], oc["method"], oc["model_id"], oc["effort"], oc["variant"],
                          oc["chosen_model"]),
                         ("opencode", "cli", "opencode-go/kimi-k3.1-pro-fast", "high", "high", True))

    def test_missing_family_stops_with_reason_and_command(self) -> None:
        gone = _opencode_info([])
        gone["families"] = [{"family": "other", "label": "Other", "name": "Other",
                             "model_id": "opencode-go/other", "efforts": ["high"]}]
        gone["reason"] = "catalog refreshed"
        route = self.route(cfg={"execution": {"active": ("opencode",),
                                              "models": {"code": {"opencode": "kimi-pro-fast"}}}},
                           role="coder", info=gone)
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
                first = self.route(cfg=cfg, role="coder", info=info)
                self.assertTrue(first["ok"], first)
                self.assertEqual((first["effort"], first["chosen_model"]), (expected, True))
                failed = self.route(cfg=cfg, role="coder", info=info, worker_failures=2)
                self.assertTrue(failed["ok"], failed)
                self.assertEqual((failed["effort"], failed["escalated"]), (after_failures, escalated))
                for warning in failed["warnings"]:
                    self.assertNotIn("DeepSeek Flash", warning)
                    if "Max" in warning or "XHigh" in warning or "failing" in warning:
                        self.assertIn("Kimi Pro Fast", warning)

        no_max = _opencode_info(["low", "high"])
        stay = self.route(cfg=cfg, role="coder", info=no_max, worker_failures=2)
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
        second = self.t3(role="reviewer", second_opinion=True, info=OPENCODE_INFO)
        self.assertFalse(second["ok"])
        self.assertIn("only for Claude Code", second["error"])


if __name__ == "__main__":
    unittest.main()
