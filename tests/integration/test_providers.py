"""`aidw.py providers`: which providers T3 Code uses, who performs each function and with which model."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from support.apply_support import make_sandbox, run_aidw

CAPS = {"providers": [
    {"providerInstanceId": "codex", "canRunChildTask": True,
     "models": [{"id": "gpt-6.1-terra", "options": [{"id": "reasoningEffort",
                                                     "options": [{"id": "medium"}, {"id": "high"}]}]}]},
]}


class ProvidersTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="aidw-providers-", ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root = make_sandbox(self.tmp, "claude", "native", "exemplo")
        self.assertEqual(run_aidw(self.root, "apply").returncode, 0)
        self.state = self.root / ".aidw" / "providers-claude.json"

    def providers(self, *args: str, code: int = 0) -> dict:
        proc = run_aidw(self.root, "providers", *args, "--json")
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def saved(self) -> dict:
        return json.loads(self.state.read_text(encoding="utf-8"))

    def test_assign_functions_survive_off_and_on(self) -> None:
        data = self.providers()
        self.assertEqual([row["name"] for row in data["providers"]],
                         ["claude", "opencode", "codex", "antigravity"])
        functions = {f["name"]: f for f in data["functions"]}
        self.assertEqual(list(functions), ["explore", "code", "docs", "tests", "research"])
        self.assertEqual((functions["code"]["provider"], functions["code"]["options"]),
                         ("claude", ["claude", "opencode", "codex"]))
        self.assertFalse(self.state.exists())

        self.providers("assign", "code", "codex")
        self.assertEqual(self.saved(), {"active": ["codex"], "functions": {"code": "codex"}})
        data = self.providers("off", "codex")
        self.assertEqual({f["name"]: f["provider"] for f in data["functions"]}["code"], "claude")
        self.assertEqual(self.saved(), {"active": [], "functions": {"code": "codex"}})
        data = self.providers("on", "codex")
        self.assertEqual({f["name"]: f["provider"] for f in data["functions"]}["code"], "codex")
        text = run_aidw(self.root, "providers")
        self.assertTrue(any(line.split() == ["code", "codex"] for line in text.stdout.splitlines()), text.stdout)

        caps = self.tmp / "caps.json"
        caps.write_text(json.dumps(CAPS), encoding="utf-8")
        proc = run_aidw(self.root, "route", "--host", "t3-code", "--chat-provider", "claude", "--role", "coder",
                        "--capabilities", str(caps), "--no-save", "--json")
        routed = json.loads(proc.stdout)
        self.assertEqual((routed["ok"], routed["method"], routed["provider"], routed["model_id"]),
                         (True, "t3", "codex", "gpt-6.1-terra"), routed)

    def test_model_family_is_validated_and_cleared(self) -> None:
        data = self.providers("model", "code", "opus")
        functions = {f["name"]: f for f in data["functions"]}
        self.assertEqual((functions["code"]["provider"], functions["code"]["model"]), ("claude", "opus"))
        self.assertEqual(self.saved(), {"active": [], "models": {"code": {"claude": "opus"}}})
        before = self.state.read_bytes()
        failed = self.providers("model", "code", "nope", code=1)
        self.assertIn("valid:", failed["error"])
        self.assertEqual(self.state.read_bytes(), before)
        self.providers("model", "code", "auto")
        self.assertEqual(self.saved(), {"active": []})

    def test_invalid_options_and_context_block(self) -> None:
        self.assertIn("claude, opencode, codex", self.providers("assign", "code", "antigravity", code=1)["error"])
        self.assertIn("explore, code, docs, tests, research",
                      self.providers("assign", "nope", "codex", code=1)["error"])
        self.assertFalse(self.state.exists())
        ctx = self.root / "contexts" / "exemplo" / "context.toml"
        ctx.write_text(ctx.read_text(encoding="utf-8")
                       + '\n[execution]\nproviders = ["claude", "opencode", "codex"]\n', encoding="utf-8")
        data = self.providers("assign", "explore", "antigravity", code=1)
        self.assertIn("blocked by the active context", data["error"])
        functions = {f["name"]: f for f in data["functions"]}
        self.assertEqual(functions["research"]["options"], ["claude"])
        self.assertFalse(self.state.exists())

    def test_settings_of_an_older_version_only_warn(self) -> None:
        cfg = self.root / "aidw.config.toml"
        cfg.write_text(cfg.read_text(encoding="utf-8") + '\n[workers]\nmode = "deepseek"\n', encoding="utf-8")
        self.state.write_text(json.dumps({"active": ["codex"], "functions": {"second_opinion": "codex"}}),
                              encoding="utf-8")
        data = self.providers()
        self.assertEqual(data["error"], "")
        proc = run_aidw(self.root, "providers")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("workers", proc.stderr)
        self.assertIn("second_opinion", proc.stderr)


if __name__ == "__main__":
    unittest.main()
