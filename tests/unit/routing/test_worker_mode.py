"""DeepSeek Flash on T3 Code: the model, the failures that count and the move from High to Max."""
import unittest
from unittest.mock import patch

from aidw_core.routing.policy import compute_route
from aidw_core.routing.models import resolve_t3_flash_capability
from aidw_core.routing.state import consecutive_worker_failures


class WorkerModeTest(unittest.TestCase):
    def test_stable_numeric_flash_only(self):
        ids = ["opencode-go/deepseek-v4.1-flash", "opencode-go/deepseek-v4.10-flash",
               "opencode-go/deepseek-v5-flash-fast", "opencode-go/deepseek-v5-pro",
               "other/deepseek-v8-flash"]
        cap = {"available": True, "models": [{"slug": slug, "efforts": ["high"]} for slug in ids]}
        self.assertEqual(resolve_t3_flash_capability({"opencode": cap})["tiers"]["fast"]["model_id"], ids[1])
        self.assertEqual(resolve_t3_flash_capability({"opencode": cap})["tiers"]["fast"]["efforts"], ["high"])
        cap["models"][1]["efforts"] = ["max"]
        self.assertFalse(resolve_t3_flash_capability({"opencode": cap})["available"])
        cap["models"][1]["efforts"] = ["max", "low", "high"]
        self.assertEqual(resolve_t3_flash_capability({"opencode": cap})["tiers"]["fast"]["efforts"],
                         ["high", "max"], "only worker efforts the catalog advertises, in order")
        cap["models"][1]["efforts"] = ["low"]
        self.assertFalse(resolve_t3_flash_capability({"opencode": cap})["available"])

    def test_consecutive_failures(self):
        def run(ok, kind="default", delivery="E1", role="coder", provider=None):
            out = {"role": role, "delivery": delivery, "kind": kind, "ok": ok}
            if provider:
                out["provider"] = provider
            return out
        for name, runs, kind, expected in (
                ("no runs", [], "default", 0),
                ("one failure", [run(False)], "default", 1),
                ("a failed run followed by its fix is one failure", [run(False)], "fix", 1),
                ("two failures in a row", [run(False), run(False, "fix")], "fix", 2),
                ("work sent back once", [run(True)], "fix", 1),
                ("work sent back twice", [run(True), run(True, "fix")], "fix", 2),
                ("a new task that ends well clears it", [run(False), run(True)], "default", 0),
                ("another delivery and another role do not count",
                 [run(False, delivery="E2"), run(False, role="qa")], "default", 0),
                ("a run without a delivery counts for it", [run(False, delivery=""), run(False)], "default", 2),
                ("codex and antigravity failures do not count for opencode",
                 [run(False, provider="codex"), run(False, provider="antigravity")], "default", 0),
                ("opencode failures still count beside codex",
                 [run(False, provider="codex"), run(False, provider="opencode")], "default", 1)):
            with self.subTest(name):
                self.assertEqual(consecutive_worker_failures(runs, "coder", "e1", kind), expected)
        self.assertEqual(consecutive_worker_failures(
            [run(False, provider="codex"), run(False, provider="codex")], "coder", "e1", provider="codex"), 2)

    def test_escalates_to_max_and_never_swaps_silently(self):
        cap = {"opencode": {"available": True, "cross_provider": True, "models": [
            {"slug": "opencode-go/deepseek-v4.1-flash", "efforts": ["high", "max"]}]}}
        flash = resolve_t3_flash_capability(cap)
        self.assertEqual(flash["tiers"]["fast"]["efforts"], ["high", "max"], "T3 keeps the catalog Max")

        def route(failures, info=flash, routing=None):
            with patch("aidw_core.routing.policy.resolve_t3_flash_capability", return_value=info), \
                    patch("aidw_core.routing.policy.consecutive_worker_failures", return_value=failures):
                return compute_route({}, {}, routing or {}, "coder", host_override="t3-code",
                                     chat_override="claude", capabilities=cap, save=False)
        for failures, effort in ((0, "high"), (1, "high"), (2, "max"), (3, "max")):
            out = route(failures)
            self.assertEqual((out["model_id"], out["effort"], out["escalated"]),
                             ("opencode-go/deepseek-v4.1-flash", effort, failures >= 2))
        self.assertIn("take it to the user", " ".join(route(4)["warnings"]))
        self.assertEqual(route(1, routing={"routing": {"workers": {"escalate_after": 1}}})["escalated"], True)
        missing = route(2, {"available": False, "reason": "no Flash here"})
        self.assertFalse(missing["ok"])
        self.assertIn("no Flash here", missing["error"])
