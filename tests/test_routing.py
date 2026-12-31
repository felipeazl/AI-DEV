from __future__ import annotations

import json
import unittest
from pathlib import Path

from helpers import Sandbox, make_sandbox

PLAN = """# Plan
## Deliveries
### E1 — api: login
- Risk: auth
### E2 — front: label
- Risk: none
"""


class RoutingTest(Sandbox):
    """Each delegation gets the right model."""

    def setUp(self) -> None:
        self.root = make_sandbox(self.temp())

    def route(self, *args: str, host: str = "claude") -> tuple[int, dict]:
        env = {"T3CODE_THREAD_ID": "th-1"} if host == "t3" else {"CLAUDECODE": "1"}
        return self.aidw_json(self.root, "route", *args, "--json", env_extra=env)

    def test_claude_code_model_by_failures_and_risk(self) -> None:
        demand = self.root / "contexts" / "exemplo" / "demandas" / "us-1"
        demand.mkdir(parents=True)
        (demand / "plan-us-1.md").write_text(PLAN, encoding="utf-8")
        cases = [
            (("--role", "explorer"), "haiku", "medium"),
            (("--role", "coder"), "sonnet", "medium"),
            (("--role", "coder", "--failures", "1"), "sonnet", "high"),
            (("--role", "coder", "--failures", "2"), "opus", "medium"),
            (("--role", "reviewer", "--delivery", "E2"), "sonnet", "high"),
            (("--role", "reviewer", "--delivery", "E2", "--round", "2"), "sonnet", "medium"),
            (("--role", "reviewer", "--delivery", "E1"), "opus", "medium"),
            (("--role", "reviewer"), "opus", "medium"),
            (("--role", "reviewer", "--delivery", "E2", "--risk", "migration"), "opus", "medium"),
            (("--role", "reviewer", "--delivery", "E2", "--risk", "complex"), "opus", "medium"),
            (("--role", "reviewer", "--delivery", "E1", "--round", "1"), "opus", "medium"),
            (("--role", "reviewer", "--delivery", "E1", "--round", "2"), "sonnet", "medium"),
            (("--role", "reviewer", "--round", "3", "--risk", "contract,concurrency"), "sonnet", "medium"),
            *((("--role", "reviewer", "--delivery", "E2", "--round", "2", "--risk", risk), "opus", "medium")
              for risk in ("auth", "sql_write", "migration", "complex", "contract,auth")),
            (("--role", "coder", "--round", "2"), "sonnet", "medium"),
            (("--role", "reviewer", "--delivery", "E1"), "opus", "medium"),
        ]
        for args, model, effort in cases:
            with self.subTest(args=args):
                code, d = self.route(*args, "--demand", "us-1")
                self.assertEqual((code, d["provider"], d["model"], d["effort"]), (0, "claude", model, effort), d)
        active = json.loads((demand / "routes.json").read_text(encoding="utf-8"))["active"]
        self.assertEqual((active["reviewer"]["model"], active["reviewer"]["effort"]), ("opus", "medium"))
        code, bad = self.route("--role", "reviewer", "--risk", "bogus")
        self.assertNotEqual(code, 0, bad)

    def capabilities(self) -> str:
        path = self.root / "caps.json"
        path.write_text(json.dumps({"providers": {
            "codex": {"models": [{"id": "gpt-6.1-terra", "efforts": ["low", "medium"]},
                                 {"id": "gpt-6.2-terra", "efforts": ["low", "medium", "high"]},
                                 {"id": "gpt-6.2-sol", "efforts": ["low", "medium"]}]},
            "opencode": {"models": [{"id": "opencode-go/deepseek-v4-flash", "variants": ["high", "max"]},
                                    {"id": "opencode-go/deepseek-v5-flash-preview", "variants": ["high"]},
                                    {"id": "opencode-go/deepseek-v4-flash-fast", "variants": ["high"]}]},
        }}), encoding="utf-8")
        return str(path)

    def providers(self, *args: str) -> None:
        code, out = self.aidw_json(self.root, "providers", *args, "--json")
        self.assertEqual(code, 0, out)

    def test_t3_provider_and_model_choice(self) -> None:
        caps = ("--capabilities", self.capabilities())
        code, d = self.route("--role", "coder", *caps, host="t3")
        self.assertEqual((code, d["provider"], d["model_id"], d["effort"]),
                         (0, "opencode", "opencode-go/deepseek-v4-flash", "high"), d)
        code, d = self.route("--role", "reviewer", *caps, host="t3")
        self.assertEqual((code, d["method"]), (0, "inline"), d)
        self.providers("assign", "review", "codex")
        code, d = self.route("--role", "coder", *caps, host="t3")
        self.assertEqual((code, d["provider"]), (0, "opencode"), "choosing one provider leaves the default on")
        self.providers("assign", "code", "codex")
        code, d = self.route("--role", "coder", "--failures", "3", "--risk", "auth", *caps, host="t3")
        self.assertEqual((d["provider"], d["model_id"], d["effort"]), ("codex", "gpt-6.2-terra", "medium"),
                         "failures and risk change nothing on T3")
        self.providers("model", "code", "sol")
        code, d = self.route("--role", "coder", *caps, host="t3")
        self.assertEqual(d["model_id"], "gpt-6.2-sol", d)

    def test_t3_unavailable_model_or_provider_is_an_error_never_a_swap(self) -> None:
        caps = ("--capabilities", self.capabilities())
        self.providers("assign", "code", "codex")
        self.providers("model", "code", "luna")
        code, d = self.route("--role", "coder", *caps, host="t3")
        self.assertEqual((code != 0, d["ok"]), (True, False), d)
        self.assertIn("luna", d["error"])
        self.providers("off", "codex")
        code, d = self.route("--role", "coder", *caps, host="t3")
        self.assertIn("codex is off", d["error"])


if __name__ == "__main__":
    unittest.main()
