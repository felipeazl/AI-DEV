from __future__ import annotations
import json
import tempfile
import unittest
from pathlib import Path
from support.apply_support import WorktreeSupport, make_sandbox, run_aidw


class RoutingAndRulerTest(WorktreeSupport, unittest.TestCase):
    """Model family ruler (`models`), complexity parser, floors/escalation, local execution
    profiles, cross-provider review, round stickiness, `routes.json`, `metrics.md` level/signals and `--report`."""

    def test_model_ruler_newest_version_chat_only_and_unknown_family(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            codex_home = root.parent / "codex-home"
            codex_home.mkdir(parents=True)
            (codex_home / "models_cache.json").write_text(json.dumps({
                "models": [
                    {"slug": "gpt-6.3-astra", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}]},
                    {"slug": "gpt-6-sol", "supported_reasoning_levels": [{"effort": "medium"}, {"effort": "high"}]},
                    {"slug": "gpt-6.2-sol", "supported_reasoning_levels": [{"effort": "medium"}, {"effort": "high"}]},
                    {"slug": "gpt-6.1-terra", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}, {"effort": "high"}]},
                    {"slug": "gpt-6-luna", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}]},
                    {"slug": "gpt-7-nova", "supported_reasoning_levels": [{"effort": "high"}]},
                ]
            }), encoding="utf-8")
            wt = self
            code, data = wt.aidw_json(root, "models", "--json")
            self.assertEqual(code, 0, data)
            codex = data["providers"]["codex"]
            self.assertTrue(codex["available"])
            self.assertEqual(codex["tiers"]["top"]["model_id"], "gpt-6.2-sol", "newest version of family sol wins")
            self.assertEqual(codex["tiers"]["mid"]["model_id"], "gpt-6.1-terra")
            self.assertEqual(codex["tiers"]["fast"]["model_id"], "gpt-6-luna")
            self.assertIn("gpt-6.3-astra", codex["chat_only"]["models"], "astra stays chat-only, never for agents")
            self.assertEqual(codex["unknown_families"], {"nova": ["gpt-7-nova"]}, "new family is flagged")
            self.assertFalse(data["providers"]["gemini"]["available"], "never assumes Gemini without a catalog")

            # One-line user override puts `nova` into `top`
            cfg_file = root / "aidw.config.toml"
            cfg_file.write_text(cfg_file.read_text(encoding="utf-8") + '\n[models.codex]\ntop = "nova"\n',
                                encoding="utf-8")
            code, data2 = wt.aidw_json(root, "models", "--json")
            self.assertEqual(code, 0)
            self.assertEqual(data2["providers"]["codex"]["tiers"]["top"]["model_id"], "gpt-7-nova")
            self.assertNotIn("nova", data2["providers"]["codex"]["unknown_families"])

            # With a capabilities file carrying Gemini & Claude T3 slugs, both resolve dynamically without false '5' warnings
            caps = root.parent / "caps.json"
            caps.write_text(json.dumps({
                "providers": [
                    {"provider": "claudeAgent", "providerInstanceId": "claudeAgent", "canRunChildTask": True,
                     "models": [{"id": "claude-opus-4-6"}, {"id": "claude-opus-5-5"},
                                {"id": "claude-sonnet-5-5"}, {"id": "claude-haiku-5-5"},
                                {"id": "claude-fable-5-2"}]},
                    {"providerInstanceId": "opencode", "canRunChildTask": True,
                     "models": [{"id": "opencode-go/deepseek-v4.1-flash", "options": [{"id": "variant", "values": ["high"]}]}]},
                    {"provider": "antigravity", "providerInstanceId": "antigravity", "canRunChildTask": True,
                     "models": [{"id": "gemini-3.5-carbon"}, {"id": "gemini-4-neon"}, {"id": "gemini-4-hydrogen"},
                                {"id": "claude-opus-5-5"}, {"id": "claude-sonnet-5-5"}]}
                ]
            }), encoding="utf-8")
            code, data3 = wt.aidw_json(root, "models", "--capabilities", str(caps), "--json")
            self.assertEqual(code, 0)
            cl = data3["providers"]["claude"]
            self.assertEqual((cl["tiers"]["top"]["model_id"], cl["tiers"]["mid"]["model_id"],
                              cl["tiers"]["fast"]["model_id"]),
                             ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"))
            self.assertEqual(cl["chat_only"]["models"], ["claude-fable-5-2"])
            self.assertEqual(cl["unknown_families"], {})
            gem = data3["providers"]["gemini"]
            self.assertTrue(gem["available"])
            self.assertEqual((gem["tiers"]["top"]["model_id"], gem["tiers"]["mid"]["model_id"],
                              gem["tiers"]["fast"]["model_id"]),
                             ("gemini-3.5-carbon", "gemini-4-neon", "gemini-4-hydrogen"))
            self.assertEqual(gem["unknown_families"], {}, "claude-* in antigravity catalog must not trigger warnings")

    def test_route_complexity_floors_and_escalation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            demand = root / "contexts" / "exemplo" / "demandas" / "us-42"
            demand.mkdir(parents=True)
            (demand / "demand.json").write_text(json.dumps({"id": "us-42", "step": "IMPLEMENT"}), encoding="utf-8")
            (demand / "plan-us-42.md").write_text(
                "# Plan v1\n\n## Deliveries\n"
                "### E1 — App: rename label\n"
                "- Covers: CA1 · Depends on: — · Worktree: C:/wt/us-42/App · Build: `dotnet build`\n"
                "- Complexity: files=1, systems=1, signals=[none]\n"
                "- Files: `src/Label.cs:10` — rename\n\n"
                "### E2 — Api: auth token migration\n"
                "- Covers: CA2 · Depends on: E1 · Worktree: C:/wt/us-42/Api · Build: `dotnet build`\n"
                "- Complexity: files=4, systems=1, signals=[auth, migration]\n"
                "- Files: `src/Auth.cs:20` — migrate token\n",
                encoding="utf-8")
            wt = self

            # E1 (light): coder -> mid medium; E2 (complex): coder -> top medium (opus)
            code, r1 = wt.aidw_json(root, "route", "--host", "claude-code", "--chat-provider", "claude", "--role", "coder", "--demand", str(demand),
                                    "--delivery", "E1", "--json")
            self.assertEqual((code, r1["level"], r1["tier"], r1["model"], r1["effort"]),
                             (0, "light", "mid", "sonnet", "medium"))
            code, r2 = wt.aidw_json(root, "route", "--host", "claude-code", "--chat-provider", "claude", "--role", "coder", "--demand", str(demand),
                                    "--delivery", "E2", "--json")
            self.assertEqual((code, r2["level"], r2["tier"], r2["model"], r2["effort"]),
                             (0, "complex", "top", "opus", "medium"))
            self.assertIn("auth", r2["signals"])
            self.assertIn("migration", r2["signals"])
            self.assertTrue((demand / "routes.json").is_file(), "route persists routes.json for aidw-mods")

            # First-round reviewer floor: even on light E1, reviewer stays at mid high (floor)
            code, rev1 = wt.aidw_json(root, "route", "--host", "claude-code", "--chat-provider", "claude", "--role", "reviewer", "--demand", str(demand),
                                      "--delivery", "E1", "--round", "1", "--json")
            self.assertEqual((code, rev1["level"], rev1["tier"], rev1["effort"]), (0, "light", "mid", "high"))
            # Fix re-review (round 2, trivial) drops to mid low
            code, rev2 = wt.aidw_json(root, "route", "--host", "claude-code", "--chat-provider", "claude", "--role", "reviewer", "--demand", str(demand),
                                      "--delivery", "E1", "--round", "2", "--kind", "trivial", "--json")
            self.assertEqual((code, rev2["tier"], rev2["effort"]), (0, "mid", "low"))

            # Escalation: requires --reason, allows +1 level only, refuses lowering or +2 jump
            code, bad_no_reason = wt.aidw_json(root, "route", "--host", "claude-code", "--chat-provider", "claude", "--role", "coder", "--demand", str(demand),
                                               "--delivery", "E1", "--raise-to", "standard", "--json")
            self.assertEqual(code, 2)
            self.assertIn("--reason", bad_no_reason["error"])
            code, bad_jump = wt.aidw_json(root, "route", "--host", "claude-code", "--chat-provider", "claude", "--role", "coder", "--demand", str(demand),
                                          "--delivery", "E1", "--raise-to", "complex", "--reason", "too far", "--json")
            self.assertEqual(code, 2)
            code, bad_lower = wt.aidw_json(root, "route", "--host", "claude-code", "--chat-provider", "claude", "--role", "coder", "--demand", str(demand),
                                           "--delivery", "E2", "--raise-to", "standard", "--reason", "cheaper", "--json")
            self.assertEqual(code, 2)
            code, raised = wt.aidw_json(root, "route", "--host", "claude-code", "--chat-provider", "claude", "--role", "coder", "--demand", str(demand),
                                        "--delivery", "E1", "--raise-to", "standard", "--reason", "edge cases", "--json")
            self.assertEqual((code, raised["level"], raised["raised"], raised["effort"]), (0, "standard", True, "high"))

    def test_t3_defaults_match_shipped_routing_file(self) -> None:
        import tomllib
        from support.apply_support import REPO
        from unittest.mock import patch
        import sys

        with patch.object(sys, "path", [str(REPO), *sys.path]):
            from aidw_core.routing.config import t3_effort_matrix
        with (REPO / "orchestrator/config/routing.toml").open("rb") as stream:
            self.assertEqual(tomllib.load(stream)["routing"]["t3"]["variant"], t3_effort_matrix({})["coder"]["standard"])

    def test_invalid_t3_effort_stops_before_delegation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            (root / "contexts" / "exemplo" / "routing.toml").write_text(
                '[routing.t3_effort.coder]\ncomplex = "invalid"\n', encoding="utf-8")
            proc = run_aidw(root, "route", "--role", "coder", "--host", "t3-code",
                            "--chat-provider", "claude", "--signal", "migration", "--json")
            self.assertNotEqual(proc.returncode, 0)
            result = json.loads(proc.stdout)
            self.assertFalse(result["ok"])
            self.assertIn("routing.t3_effort.coder", result["error"])

    def test_host_policy_and_route_report(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            caps = root.parent / "caps.json"
            caps.write_text(json.dumps({
                "providers": [
                    {"provider": "claudeAgent", "providerInstanceId": "claudeAgent", "canRunChildTask": True,
                     "models": [{"id": "opus"}, {"id": "sonnet"}, {"id": "haiku"}]},
                    {"providerInstanceId": "opencode", "canRunChildTask": True,
                     "models": [{"id": "opencode-go/deepseek-v4.1-flash", "options": [{"id": "variant", "values": ["high"]}]}]},
                    {"provider": "antigravity", "providerInstanceId": "antigravity", "canRunChildTask": True,
                     "models": [{"id": "gemini-4-carbon"}, {"id": "gemini-4-neon"}, {"id": "gemini-4-hydrogen"}]},
                    {"provider": "codex", "providerInstanceId": "codex", "canRunChildTask": True,
                     "models": [{"id": "gpt-6.3-astra"}, {"id": "gpt-6.2-sol"}, {"id": "gpt-6.1-terra"},
                                {"id": "gpt-6-luna"}]},
                ]
            }), encoding="utf-8")
            wt = self
            demand = root / "contexts" / "exemplo" / "demandas" / "us-99"
            demand.mkdir(parents=True)

            # T3 keeps planning and review in the current chat and delegates other roles to DeepSeek Flash High.
            cfg_file = root / "aidw.config.toml"
            cfg_file.write_text('[ui]\nlanguage = "en"\n[workspace]\nproject_dirs = []\n'
                                '[execution]\nprofile = "work"\nproviders = ["claude", "gemini", "codex"]\n',
                                encoding="utf-8")
            for role in ("planner", "reviewer", "qa"):
                code, result = wt.aidw_json(root, "route", "--role", role, "--host", "t3-code",
                                            "--chat-provider", "claude", "--no-save", "--json")
                self.assertEqual((code, result["provider"], result["method"], result["model_id"],
                                  result["effective_tier"]), (0, "claude", "inline", "current-chat", None))
            for role in ("coder", "explorer", "researcher", "documenter"):
                code, result = wt.aidw_json(root, "route", "--role", role, "--host", "t3-code",
                                            "--chat-provider", "claude", "--capabilities", str(caps),
                                            "--no-save", "--json")
                self.assertEqual((code, result["provider"], result["method"], result["model_id"],
                                  result["effective_tier"]),
                                 (0, "opencode", "t3", "opencode-go/deepseek-v4.1-flash", "fast"), result)
            code, missing = wt.aidw_json(root, "route", "--role", "coder", "--host", "t3-code",
                                         "--chat-provider", "claude", "--no-save", "--json")
            self.assertNotEqual(code, 0)
            self.assertIn("capabilities", missing["error"].lower())
            for host, provider in (("claude-code", "claude"), ("codex", "codex"), ("gemini", "gemini")):
                code, result = wt.aidw_json(root, "route", "--role", "coder", "--host", host,
                                            "--chat-provider", provider, "--capabilities", str(caps),
                                            "--no-save", "--json")
                self.assertEqual((code, result["provider"], result["method"]), (0, provider, "native"), result)

            # "opencode" is rejected as an unknown provider
            cfg_file.write_text(
                '[ui]\nlanguage = "en"\n[workspace]\nproject_dirs = []\n'
                '[execution]\nprofile = "work"\nproviders = ["claude", "opencode"]\n', encoding="utf-8")
            bad_op = run_aidw(root, "apply", "--dry-run")
            self.assertNotEqual(bad_op.returncode, 0)
            self.assertIn("opencode", bad_op.stdout + bad_op.stderr)

            # 3) Record picks up routes.json level/signals and route --report aggregates metrics + triage
            cfg_file.write_text(
                '[ui]\nlanguage = "en"\n[workspace]\nproject_dirs = []\n'
                '[execution]\nprofile = "native"\nproviders = []\n', encoding="utf-8")
            wt.aidw_json(root, "route", "--host", "claude-code", "--chat-provider", "claude", "--role", "coder", "--demand", str(demand), "--delivery", "E1",
                         "--signal", "migration", "--json")
            code, rec = wt.aidw_json(root, "record", "--agent", "coder", "--label", "e1", "--demand", str(demand),
                                     "--state", "implementation_complete", "--tokens", "42000", "--tool-uses", "8",
                                     "--duration-ms", "12000", "--usage-model", "claude-opus-5-5", "--input", "1000",
                                     "--cache-write", "2000", "--cache-read", "38000", "--output", "1000")
            self.assertEqual((code, rec["level"], rec["model"]), (0, "complex", "opus"))
            metrics_txt = (demand / "metrics.md").read_text(encoding="utf-8")
            self.assertIn("| Level | Signals |", metrics_txt)
            self.assertIn("| complex | migration |", metrics_txt)
            (demand / "review-us-99-r1.md").write_text("### R1-01 — CRITICO — `a.cs:1`\n", encoding="utf-8")
            (demand / "triage-us-99-r1.md").write_text(
                "| ID | Decision | Reason |\n|---|---|---|\n| R1-01 | keep | real bug |\n| R1-02 | discard | noise |\n",
                encoding="utf-8")
            code, rep = wt.aidw_json(root, "route", "--report", "--json")
            self.assertEqual(code, 0)
            row = next(r for r in rep["rows"] if r["level"] == "complex" and r["agent"] == "coder")
            self.assertEqual((row["delegations"], row["review_rounds"], row["kept_findings"], row["discarded_findings"]),
                             (1, 1, 1, 1))
            self.assertGreater(row["cost_usd"], 0)

    def test_t3_record_feeds_high_to_max_and_other_providers_do_not(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            caps = Path(tmp) / "caps.json"
            caps.write_text(json.dumps({"providers": [
                {"providerInstanceId": "opencode", "canRunChildTask": True,
                 "models": [{"id": "opencode-go/deepseek-v4.1-flash",
                             "options": [{"id": "variant", "values": ["high", "max"]}]}]},
            ]}), encoding="utf-8")
            demand = root / "contexts" / "exemplo" / "demandas" / "t3-record"
            demand.mkdir(parents=True)
            wt = self

            def route(delivery: str, *extra: str) -> dict:
                code, result = wt.aidw_json(root, "route", "--host", "t3-code", "--chat-provider", "claude",
                                            "--role", "coder", "--demand", str(demand), "--delivery", delivery,
                                            "--capabilities", str(caps), "--json", *extra)
                self.assertEqual(code, 0, result)
                return result

            first = route("E1")
            self.assertEqual((first["method"], first["effort"], first["variant"], first["escalated"]),
                             ("t3", "high", "high", False))
            route("E2", "--kind", "fix")

            def record(label: str, state: str) -> dict:
                code, out = wt.aidw_json(root, "record", "--agent", "coder", "--label", label, "--demand",
                                         str(demand), "--provider", "opencode", "--host", "t3", "--t3-task",
                                         "task-1", "--model", "opencode-go/deepseek-v4.1-flash", "--effort",
                                         "high", "--delivery", "E1", "--state", state)
                self.assertEqual(code, 0, out)
                return out

            record("e1-r1", "implementation_failed")
            record("e1-r2", "failed")
            runs = [json.loads(line) for line in (demand / "worker-runs.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual([(r["role"], r["provider"], r["delivery"], r["kind"], r["state"], r["ok"]) for r in runs],
                             [("coder", "opencode", "E1", "default", "implementation_failed", False),
                              ("coder", "opencode", "E1", "default", "failed", False)])
            escalated = route("E1")
            self.assertEqual((escalated["effort"], escalated["variant"], escalated["escalated"],
                              escalated["worker_failures"]), ("max", "max", True, 2))
            other_delivery = route("E2")
            self.assertEqual((other_delivery["effort"], other_delivery["escalated"], other_delivery["worker_failures"]),
                             ("high", False, 0))

            other = root / "contexts" / "exemplo" / "demandas" / "other-provider"
            other.mkdir()
            for provider, host in (("claude", "claude-code"), ("codex", "codex")):
                code, out = wt.aidw_json(root, "record", "--agent", "coder", "--label", f"{provider}-r1", "--demand",
                                         str(other), "--provider", provider, "--host", host, "--state",
                                         "implementation_complete", "--tokens", "10")
                self.assertEqual(code, 0, out)
            self.assertFalse((other / "worker-runs.jsonl").exists(), "Claude and Codex never feed worker-runs")
            self.assertFalse((other / "delivery-usage.jsonl").exists(), "nor delivery usage without a delivery")

    def test_delivery_usage_label_resolution_and_accepted_metrics(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            demand = root / "contexts" / "exemplo" / "demandas" / "delivery-metrics"
            demand.mkdir(parents=True)
            wt = self
            for delivery in ("E1", "E10"):
                code, out = wt.aidw_json(root, "route", "--host", "claude-code", "--chat-provider", "claude",
                                         "--role", "coder", "--demand", str(demand), "--delivery", delivery, "--json")
                self.assertEqual(code, 0, out)

            def record(label: str, state: str, *extra: str, folder: Path = demand) -> dict:
                code, out = wt.aidw_json(root, "record", "--agent", "coder", "--label", label, "--demand", str(folder),
                                         "--state", state, *extra)
                self.assertEqual(code, 0, out)
                return out

            record("E10-r1", "implementation_complete", "--tokens", "100", "--duration-ms", "1000",
                   "--usage-model", "claude-opus-5-5", "--input", "1000000")
            usage = [json.loads(line) for line in (demand / "delivery-usage.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(usage), 1)
            self.assertEqual(usage[0]["delivery"], "E10", "E10-r1 must not fall on E1")
            self.assertEqual(set(usage[0]), {"at", "delivery", "agent", "model", "label", "state", "kind",
                                             "duration_s", "tokens_in", "tokens_out", "cost_usd"})

            plain = root / "contexts" / "exemplo" / "demandas" / "no-delivery"
            record("plain", "implementation_complete", "--tokens", "5", folder=plain)
            self.assertFalse((plain / "delivery-usage.jsonl").exists(), "no route and no label: no usage row")

            record("e1-r1", "implementation_complete", "--tokens", "1000", "--duration-ms", "1000",
                   "--usage-model", "claude-opus-5-5", "--input", "1000000")
            record("e1-r2", "implementation_complete", "--tokens", "500", "--duration-ms", "2000",
                   "--usage-model", "claude-opus-5-5", "--input", "0", "--output", "0")
            record("e1-fail-r1", "implementation_failed", "--tokens", "300", "--duration-ms", "4000")
            code, out = wt.aidw_json(root, "route", "--host", "claude-code", "--chat-provider", "claude",
                                     "--role", "coder", "--demand", str(demand), "--delivery", "E1",
                                     "--kind", "fix", "--json")
            self.assertEqual(code, 0, out)
            record("e1-fix-r1", "implementation_complete", "--tokens", "200", "--duration-ms", "1000")
            code, out = wt.aidw_json(root, "record", "--orchestrator", "--demand", str(demand), "--session",
                                     "abcdef12", "--model", "claude-opus-5-5", "--input", "1000000",
                                     "--output", "0", "--duration-ms", "1000")
            self.assertEqual(code, 0, out)

            code, accepted = wt.aidw_json(root, "record", "--accepted", "--delivery", "e1", "--demand", str(demand))
            self.assertEqual(code, 0, accepted)
            self.assertEqual((accepted["ok"], accepted["delivery"], accepted["runs"], accepted["fix_runs"],
                              accepted["failed_runs"], accepted["duration_s"], accepted["tokens_in"],
                              accepted["tokens_out"], accepted["cost_usd"], accepted["unpriced_runs"]),
                             (True, "E1", 4, 1, 1, 8, 2000, 0, 4.0, 3), accepted)
            text = (demand / "delivery-metrics.md").read_text(encoding="utf-8")
            self.assertIn("| Delivery | Accepted at | Runs | Fix runs | Failed runs | Agent time | "
                          "Input tokens (with cache) | Output tokens | Equiv. cost (USD) | Runs without a price |", text)
            self.assertEqual(sum(1 for line in text.splitlines() if line.startswith("| E1 |")), 1)
            self.assertIn("| E1 |", text)
            self.assertIn("| 4 | 1 | 1 | 8s | 2,000 | 0 | 4.0000 | 3 |", text)
            self.assertIn("US$ 4.00", text)
            self.assertIn("not divided by delivery", text)
            code, again = wt.aidw_json(root, "record", "--accepted", "--delivery", "E1", "--demand", str(demand))
            self.assertEqual((code, again["ok"], again["runs"]), (0, True, 4))
            text = (demand / "delivery-metrics.md").read_text(encoding="utf-8")
            self.assertEqual(sum(1 for line in text.splitlines() if line.startswith("| E1 |")), 1,
                             "accepting again updates the same line")

            empty = root / "contexts" / "exemplo" / "demandas" / "empty-delivery"
            code, refused = wt.aidw_json(root, "record", "--accepted", "--delivery", "E1", "--demand", str(empty))
            self.assertEqual((code, refused["ok"]), (2, False), refused)
            self.assertFalse((empty / "delivery-metrics.md").exists())
            self.assertFalse((empty / "delivery-usage.jsonl").exists())

            metrics = (demand / "metrics.md").read_text(encoding="utf-8")
            self.assertIn("| Date | Agent | Model | Effort | Label | State | Turns or tools | Duration | "
                          "Input tokens (with cache) | Output tokens | Cost (USD) | Plan limits | Level | Signals |",
                          metrics)
            self.assertNotIn("Delivery", metrics)
            self.assertNotIn("Kind", metrics)
