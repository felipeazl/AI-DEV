from __future__ import annotations

import json
import subprocess
import unittest
from unittest.mock import patch

from aidw_core.routing import families as fam
from aidw_core.routing.models import opencode_family


class OpenCodeFamilyTest(unittest.TestCase):
    def test_family_examples_from_contract(self):
        for model_id, expected in (
                ("kimi-k3.1-pro-fast", "kimi-pro-fast"),
                ("deepseek-v4.1-flash", "deepseek-flash"),
                ("hy4-flash", "hy-flash"),
                ("qwen4-max", "qwen-max"),
                ("gpt-6-luna", "gpt-luna"),
                ("claude-haiku-5-5", "claude-haiku"),
                ("minimax-m4", "minimax"),
                ("step-5", "step")):
            with self.subTest(model_id=model_id):
                self.assertEqual(opencode_family(model_id), expected)


class FakeHome:
    def __init__(self, files: dict[str, str]):
        self.files = files

    def __truediv__(self, part):
        return FakePath(self.files, part)


class FakePath:
    def __init__(self, files, name):
        self.files = files
        self.name = name

    def read_text(self, encoding="utf-8"):
        if self.name not in self.files:
            raise FileNotFoundError(self.name)
        return self.files[self.name]


class ProviderFamiliesTest(unittest.TestCase):
    def test_claude_families_follow_the_catalog(self):
        catalog = {
            "opus": {"provider": "claude", "alias": "opus", "model_id": "opus", "name": "Claude Opus",
                     "efforts": ["low", "high"]},
            "sonnet": {"provider": "claude", "alias": "sonnet", "model_id": "sonnet",
                       "name": "Claude Sonnet", "efforts": ["low"]},
                "fable": {"provider": "claude", "alias": "fable", "model_id": "fable",
                          "name": "Claude Fable", "efforts": ["high"]},
            "gpt": {"provider": "codex", "model_id": "gpt-6.1-terra", "tiers": ["mid"]},
        }
        with patch.object(fam, "load_catalog", return_value=catalog):
            families, reason = fam.provider_families("claude")
        self.assertEqual(reason, "")
        self.assertEqual([f["family"] for f in families], ["opus", "sonnet", "fable"])
        self.assertEqual(families[0], {"family": "opus", "label": "Opus", "model_id": "opus",
                                       "efforts": ["low", "high"]})

    def test_codex_families_use_visible_cache_entries_and_newest_version(self):
        cache = {"models": [
            {"slug": "gpt-7.9-terra", "visibility": "list", "supported_reasoning_levels": [{"effort": "high"}]},
            {"slug": "gpt-7.10-terra", "visibility": "list",
             "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}]},
            {"slug": "gpt-6.3-astra", "visibility": "list", "supported_reasoning_levels": [{"effort": "high"}]},
            {"slug": "gpt-8-hidden", "visibility": "hide", "supported_reasoning_levels": [{"effort": "high"}]},
            {"slug": "gpt-8-beta-terra", "visibility": "list", "supported_reasoning_levels": [{"effort": "high"}]},
            {"slug": "gpt-6-luna", "supported_reasoning_levels": [{"effort": "medium"}]},
        ]}
        with patch.object(fam, "CODEX_HOME", FakeHome({"models_cache.json": json.dumps(cache)})):
            families, reason = fam.provider_families("codex")
        self.assertEqual(reason, "")
        by_family = {f["family"]: f for f in families}
        self.assertEqual(set(by_family), {"terra", "astra", "luna"})
        self.assertEqual(by_family["terra"]["model_id"], "gpt-7.10-terra")
        self.assertEqual(by_family["terra"]["efforts"], ["low", "high"])
        self.assertEqual(by_family["astra"]["model_id"], "gpt-6.3-astra")
        self.assertEqual(by_family["luna"]["efforts"], ["medium"])
        with patch.object(fam, "CODEX_HOME", FakeHome({})):
            self.assertEqual(fam.provider_families("codex")[0], [])

    def test_antigravity_families_only_its_own_and_newest(self):
        discovered = {"available": True, "models": [
            {"slug": "gemini-4-neon", "efforts": ["medium", "high"],
             "effort_ids": {"medium": "gemini-4-neon-medium", "high": "gemini-4-neon-high"}},
            {"slug": "gemini-3.9-neon", "efforts": ["medium"]},
            {"slug": "gemini-helium", "efforts": ["medium"]},
            {"slug": "gemini-4-carbon", "efforts": ["high"]},
            {"slug": "gemini-4-hydrogen", "efforts": ["low"]},
            {"slug": "orchestrator", "efforts": ["high"]},
            {"slug": "claude-opus", "efforts": ["high"]},
        ]}
        with patch.object(fam, "discover_provider_models", return_value=discovered):
            families, reason = fam.provider_families("antigravity")
        self.assertEqual(reason, "")
        self.assertEqual({f["family"] for f in families}, {"neon", "helium", "carbon", "hydrogen"})
        neon = next(f for f in families if f["family"] == "neon")
        self.assertEqual((neon["model_id"], neon["efforts"]), ("gemini-4-neon", ["medium", "high"]))

    def test_opencode_families_filter_fetch_and_retry(self):
        payload = {"data": [
            {"id": "deepseek-v4.1-flash", "providerID": "opencode-go", "name": "DeepSeek V4.1 Flash",
             "status": "active", "enabled": True, "variants": [{"id": "low"}, {"id": "high"}, {"id": "max"}]},
            {"id": "kimi-k3.1-pro-fast", "providerID": "opencode-go", "name": "Kimi K3.1 Pro Fast",
             "status": "active", "enabled": True, "variants": [{"id": "low"}, {"id": "high"}, {"id": "max"}]},
            {"id": "deepseek-v3-flash", "providerID": "opencode-go", "name": "DeepSeek V3 Flash",
             "status": "active", "enabled": True, "variants": [{"id": "high"}]},
            {"id": "glm-5", "providerID": "opencode-go", "name": "GLM-5", "status": "active", "enabled": True,
             "variants": [{"id": "high"}]},
            {"id": "free-model", "providerID": "opencode-go", "name": "Free", "status": "active", "enabled": True,
             "variants": []},
            {"id": "contributor-x", "providerID": "opencode-go", "name": "Contrib", "status": "active",
             "enabled": True, "variants": []},
            {"id": "other-model", "providerID": "other", "name": "Other", "status": "active", "enabled": True,
             "variants": []},
            {"id": "disabled-model", "providerID": "opencode-go", "name": "Off", "status": "active",
             "enabled": False, "variants": []},
            {"id": "inactive-model", "providerID": "opencode-go", "name": "Inactive", "status": "beta",
             "enabled": True, "variants": []},
            {"id": "deepseek-v4.2-flash-beta", "providerID": "opencode-go", "name": "DeepSeek Beta",
             "status": "active", "enabled": True, "variants": [{"id": "high"}]},
        ]}
        runs = [subprocess.CompletedProcess([], 0, stdout='{"data": []}', stderr=""),
                subprocess.CompletedProcess([], 0, stdout=json.dumps(payload), stderr="")]
        with patch.object(fam.shutil, "which", return_value="/bin/opencode"), \
                patch.object(fam.subprocess, "run", side_effect=runs) as run, \
                patch.object(fam.time, "sleep"):
            families, reason = fam.provider_families("opencode")
        self.assertEqual(reason, "")
        self.assertEqual(run.call_count, 2, "empty answer is retried")
        self.assertEqual(run.call_args.args[0], ["/bin/opencode", "api", "GET", "/api/model"])
        by_family = {f["family"]: f for f in families}
        self.assertEqual(set(by_family), {"deepseek-flash", "kimi-pro-fast", "glm"})
        self.assertEqual(by_family["deepseek-flash"]["model_id"], "opencode-go/deepseek-v4.1-flash")
        self.assertEqual(by_family["deepseek-flash"]["label"], "DeepSeek Flash")
        self.assertEqual(by_family["deepseek-flash"]["efforts"], ["low", "high", "max"])
        self.assertEqual(by_family["kimi-pro-fast"]["label"], "Kimi Pro Fast")
        self.assertEqual(by_family["glm"]["label"], "GLM")
        self.assertEqual(by_family["glm"]["model_id"], "opencode-go/glm-5")

        with patch.object(fam.shutil, "which", return_value=None):
            families, reason = fam.provider_families("opencode")
        self.assertEqual((families, reason), ([], "OpenCode CLI not found"))
        self.assertEqual(fam.provider_families("nope"), ([], "unknown provider 'nope'"))


if __name__ == "__main__":
    unittest.main()
