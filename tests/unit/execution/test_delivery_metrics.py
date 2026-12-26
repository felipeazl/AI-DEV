import unittest

from aidw_core.execution.metrics import (
    delivery_runs,
    delivery_from_label,
    orchestrator_cost_from_text,
    record_delivery,
    render_delivery_metrics,
    summarize_delivery,
)


class DeliveryMetricsTest(unittest.TestCase):
    def test_label_picks_the_longest_delivery(self):
        history = [{"delivery": "E1"}, {"delivery": "E10"}, {"delivery": "E1-P1"}]
        self.assertEqual(delivery_from_label(history, "E10-r1"), "E10")
        self.assertEqual(delivery_from_label(history, "e1-p1-r1"), "E1-P1")
        self.assertEqual(delivery_from_label(history, "e1-r1"), "E1")
        self.assertEqual(delivery_from_label(history, "E2-r1"), "")

    def test_record_delivery_prefers_flag_then_label_then_active_route(self):
        routes = {"active": {"coder": {"delivery": "E2"}}, "history": [{"delivery": "E1"}]}
        self.assertEqual(record_delivery(routes, "coder", "E1-r1", "E3"), "E3")
        self.assertEqual(record_delivery(routes, "coder", "E1-r1"), "E1")
        self.assertEqual(record_delivery(routes, "coder", "other"), "E2")
        self.assertEqual(record_delivery({}, "coder", "other"), "")

    def test_summarize_delivery_counts_runs_fixes_failures_and_prices(self):
        runs = [
            {"kind": "default", "state": "implementation_complete", "duration_s": 10,
             "tokens_in": 1_000, "tokens_out": 100, "cost_usd": 0.25},
            {"kind": "fix", "state": "implementation_failed", "duration_s": 5,
             "tokens_in": None, "tokens_out": None, "cost_usd": 0},
            {"kind": "default", "state": "failed", "duration_s": None,
             "tokens_in": 50, "tokens_out": 10, "cost_usd": None},
        ]
        self.assertEqual(summarize_delivery(runs), {
            "runs": 3, "fix_runs": 1, "failed_runs": 2, "duration_s": 15,
            "tokens_in": 1_050, "tokens_out": 110, "cost_usd": 0.25, "unpriced_runs": 2,
        })
        self.assertIsNone(summarize_delivery([{"state": "implementation_complete", "cost_usd": 0}])["cost_usd"])

    def test_the_parts_of_a_split_delivery_count_for_it(self):
        entries = [{"delivery": d} for d in ("E1", "E1-P1", "E1-P2", "E10", "E2-P1")]
        entries.append({"delivery": "E1", "accepted": True})
        self.assertEqual([e["delivery"] for e in delivery_runs(entries, "E1")], ["E1", "E1-P1", "E1-P2"])

    def test_render_uses_dash_without_a_price_and_keeps_chat_cost_apart(self):
        accepted = {"E1": "2026-12-26T10:00:00"}
        usage = [{"delivery": "E1", "state": "implementation_complete", "kind": "default",
                  "duration_s": 4, "tokens_in": 1_000, "tokens_out": 50, "cost_usd": None}]
        text = render_delivery_metrics(accepted, usage, 0.125)
        self.assertIn("| Delivery | Accepted at | Runs | Fix runs | Failed runs | Agent time | "
                      "Input tokens (with cache) | Output tokens | Equiv. cost (USD) | Runs without a price |", text)
        self.assertIn("| E1 | 2026-12-26T10:00:00 | 1 | 0 | 0 | 4s | 1,000 | 50 | — | 1 |", text)
        self.assertIn("US$ 0.12", text)
        self.assertIn("not divided by delivery", text)
        self.assertTrue(text.endswith("\n"))

    def test_orchestrator_cost_sums_only_the_session_table(self):
        text = (
            "| Session | Started | Updated | Model | Turns | Duration | Input | Cache written | Cache read | "
            "Output | Equiv. cost (USD) |\n|---|---|---|---|---|---|---|---|---|---|---|\n"
            "| 79aafeb8 | a | a | claude-opus-5-5 | 1 | 1s | 1 | 1 | 1 | 1 | 0.25 |\n"
            "| 79aafeb8 | a | a | claude-sonnet-5-5 | 1 | 1s | 1 | 1 | 1 | 1 | — |\n"
            "| 12ab34cd | a | a | claude-opus-5-5 | 1 | 1s | 1 | 1 | 1 | 1 | 0.50 |\n\n"
            "## By step\n\n| Step | Turns | Duration | Input | Cache written | Cache read | Output | "
            "Equiv. cost (USD) |\n|---|---|---|---|---|---|---|---|\n| IMPLEMENT | 2 | 2s | 2 | 2 | 2 | 2 | 0.75 |\n"
        )
        self.assertEqual(orchestrator_cost_from_text(text), 0.75)
        self.assertIsNone(orchestrator_cost_from_text("| Session | x |\n"))


if __name__ == "__main__":
    unittest.main()
