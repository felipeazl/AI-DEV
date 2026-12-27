"""Host and worker choices remain independent."""
import json
import subprocess
import unittest
from unittest.mock import patch

from aidw_core.execution.opencode import _go_quota, _NoRedirect, parse_events, worker_permissions
from aidw_core.installation.render_mcp import opencode_mcp
from aidw_core.routing.policy import compute_route, evaluate_route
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
                         ["high", "max"], "only CLI efforts the catalog advertises, in order")
        cap["models"][1]["efforts"] = ["low"]
        self.assertFalse(resolve_t3_flash_capability({"opencode": cap})["available"])

    def test_cli_keeps_chat_and_native_host(self):
        cfg = {"execution": {"workers": "deepseek"}}
        info = resolve_t3_flash_capability({"opencode": {"available": True, "models": [
            {"slug": "opencode-go/deepseek-v4.1-flash", "efforts": ["high"]}]}})
        with patch("aidw_core.execution.opencode.cli_flash", return_value=info) as discover:
            host, chat = "claude-code", "claude"

            def route(role, task="plan"):
                return compute_route(cfg, {}, {}, role, host_override=host, chat_override=chat,
                                     qa_task=task, save=False)
            for role in ("planner", "reviewer", "qa"):
                self.assertEqual(route(role)["method"], "inline")
            self.assertEqual(route("qa", "manual")["method"], "inline")
            for role in ("coder", "explorer", "documenter", "qa"):
                out = route(role, "data" if role == "qa" else "plan")
                self.assertEqual((out["host"], out["method"], out["provider"], out["effort"]),
                                 (host, "cli", "opencode", "high"))
            self.assertEqual(discover.call_count, 4)
            for host, chat in (("codex", "codex"), ("antigravity", "gemini")):
                for role in ("coder", "explorer", "documenter", "qa"):
                    out = compute_route(cfg, {}, {}, role, host_override=host, chat_override=chat,
                                        qa_task="data" if role == "qa" else "plan", save=False)
                    self.assertFalse(out["ok"], role)
                    self.assertIn("own models", out["error"])
            failed = compute_route(cfg, {}, {}, "coder", host_override="t3-code", save=False)
            self.assertFalse(failed["ok"])
            self.assertEqual(discover.call_count, 4)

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
        cfg = {"execution": {"workers": "deepseek"}}
        cap = {"opencode": {"available": True, "models": [
            {"slug": "opencode-go/deepseek-v4.1-flash", "efforts": ["high", "max"]}]}}
        flash = resolve_t3_flash_capability(cap)
        self.assertEqual(flash["tiers"]["fast"]["efforts"], ["high", "max"], "T3 keeps the catalog Max")

        def route(failures, info=flash, routing=None):
            with patch("aidw_core.execution.opencode.cli_flash", return_value=info), \
                    patch("aidw_core.routing.policy.consecutive_worker_failures", return_value=failures):
                return compute_route(cfg, {}, routing or {}, "coder", host_override="claude-code",
                                     chat_override="claude", save=False)
        for failures, effort in ((0, "high"), (1, "high"), (2, "max"), (3, "max")):
            out = route(failures)
            self.assertEqual((out["model_id"], out["effort"], out["escalated"]),
                             ("opencode-go/deepseek-v4.1-flash", effort, failures >= 2))
        self.assertIn("take it to the user", " ".join(route(4)["warnings"]))
        self.assertEqual(route(1, routing={"routing": {"workers": {"escalate_after": 1}}})["escalated"], True)
        missing = route(2, {"available": False, "reason": "no Flash here"})
        self.assertFalse(missing["ok"])
        self.assertIn("no Flash here", missing["error"])

    def test_quota_never_leaks_the_login(self):
        saved = json.dumps([{"integrationID": "opencode", "active": True, "value": {"access": "SECRET"}}])
        done = subprocess.CompletedProcess([], 0, stdout=saved, stderr="")
        with patch("aidw_core.execution.opencode.shutil.which", return_value="opencode"), \
                patch("aidw_core.execution.opencode.subprocess.run", return_value=done), \
                patch("aidw_core.execution.opencode.urllib.request.build_opener") as opener:
            opener.return_value.open.side_effect = OSError("401 for SECRET")
            self.assertIsNone(_go_quota())
            request = opener.return_value.open.call_args.args[0]
        self.assertEqual(request.host, "opencode.ai")
        opener.assert_called_once_with(_NoRedirect)
        self.assertIsNone(_NoRedirect().redirect_request(request, None, 302, "", {}, "https://elsewhere.test"))

    def test_worker_permissions(self):
        cfg = {"policies": {"ask": ["Bash(npm publish *)"], "deny": ["Read(**/.env)", "mcp__ado"]}}
        ctx = {"permissions": {"git_ask": ["merge"]},
               "agents": {"coder": {"disallowed_tools": ["mcp__context7__query-docs"]}}}

        def rules(role):
            return [(r["action"], r["resource"], r["effect"]) for r in worker_permissions(role, "C:/d/us-1", cfg, ctx)]
        explorer, coder = rules("explorer"), rules("coder")
        deny, allow = explorer.index(("edit", "*", "deny")), next(
            i for i, r in enumerate(explorer) if r[0] == "edit" and r[2] == "allow")
        self.assertLess(deny, allow, "the last match wins: the demand folder stays writable")
        self.assertNotIn(("edit", "*", "deny"), coder)
        for rule in (("shell", "git push *", "deny"), ("shell", "git -C * commit *", "deny"),
                     ("shell", "git merge *", "deny"), ("shell", "npm publish *", "deny"),
                     ("read", "**/.env", "deny"), ("ado_*", "*", "deny"), ("context7_query-docs", "*", "deny"),
                     ("websearch", "*", "deny"), ("skill", "*", "deny"), ("edit", "?:/*", "deny")):
            self.assertIn(rule, coder)
        self.assertLess(coder.index(("skill", "*", "deny")), coder.index(("skill", "aidw-verify-premise", "allow")))
        self.assertLess(coder.index(("edit", "?:/*", "deny")),
                        next(i for i, r in enumerate(coder) if r[0] == "edit" and r[2] == "allow"))

    def test_worker_servers(self):
        servers = {"browser": {"type": "stdio", "command": "npx", "args": ["-y", "b"], "agents": ["coder"],
                               "worker_args": ["--headless", "--out={demand}/shots"]},
                   "docs": {"type": "stdio", "command": "npx", "args": ["-y", "d"]},
                   "design": {"type": "http", "url": "https://x", "auth": "oauth"}}
        coder = opencode_mcp(servers, "coder", "C:/d/us-1")
        self.assertEqual(set(coder), {"browser", "docs"}, "a server with a login stays with the chat")
        self.assertEqual(coder["browser"]["command"][-4:], ["-y", "b", "--headless", "--out=C:/d/us-1/shots"])
        self.assertEqual(set(opencode_mcp(servers, "explorer", "C:/d/us-1")), {"docs"})

    def test_researcher_stays_on_a_cheaper_native_agent(self):
        info = {"available": True, "tiers": {t: {"family": t, "model_id": t, "label": t, "name": t, "efforts": ["high"]}
                                             for t in ("fast", "mid", "top")}}
        for level, tier in (("light", "fast"), ("standard", "mid"), ("complex", "mid")):
            with patch("aidw_core.routing.policy.classify_complexity", return_value=(level, [])):
                out = evaluate_route(cfg={"execution": {"workers": "deepseek"}}, routing={}, role="researcher",
                                     host="claude-code", chat_provider="claude", ctx_signals={}, provider_info=info)
            self.assertEqual((out["method"], out["provider"], out["model"]), ("native", "claude", tier))

    def test_event_errors_and_denials_reach_the_chat(self):
        error = json.dumps({"type": "error", "error": {"message": "model not allowed in this region"}})
        self.assertIn("not allowed in this region", parse_events(error, 0, 1)["error"])
        denied = json.dumps({"type": "tool_use", "part": {"tool": "shell", "state": {
            "status": "error", "error": "Permission denied: shell", "input": {"command": "git push"}}}})
        text = json.dumps({"type": "text", "part": {"text": "done"}})
        self.assertIn("git push", parse_events(f"{denied}\n{text}", 0, 1)["denials"][0])

    def test_events_omit_thinking_and_fail_closed(self):
        events = [dict(type="reasoning", part={"text": "private"}), dict(type="text", part={"text": "done"}),
                  dict(type="step_finish", part={"tokens": {"input": 4, "output": 2}})]
        stdout = "\n".join(map(json.dumps, events))
        result = parse_events(stdout, 0, 3)
        self.assertEqual((result["text"], result["tokens_in"], result["tokens_out"]), ("done", 4, 2))
        self.assertFalse(parse_events(stdout, 1, 3)["ok"])
        self.assertFalse(parse_events('{"type":"error"}', 0, 3)["ok"])
