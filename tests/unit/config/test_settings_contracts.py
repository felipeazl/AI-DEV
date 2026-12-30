"""Contracts of configuration assembly, independent of filesystem I/O."""
import unittest
from unittest.mock import Mock, patch

from aidw_core.config import agents, store
from aidw_core.infra.report import Report
from aidw_core.routing import config as routing_config


class SettingsContractsTest(unittest.TestCase):
    def test_load_config_overlays_defaults_and_state(self):
        raw = {"context": {"active": "legacy"}, "agents": {"coder": {"name": "custom"}},
               "execution": {"providers": [" claude "]}}
        with patch.object(store, "CONFIG_FILE", Mock(exists=Mock(return_value=True))), \
             patch.object(store, "load_toml", return_value=raw), \
             patch.object(store, "state_active_context", return_value="current"):
            cfg = store.load_config()
        self.assertEqual(cfg["context"]["active"], "current")
        self.assertEqual(cfg["agents"]["coder"]["name"], "custom")
        self.assertIn("reviewer", cfg["agents"])
        self.assertEqual(cfg["execution"]["providers"], ["claude"])
        with patch.object(store, "CONFIG_FILE", Mock(exists=Mock(return_value=True))), \
             patch.object(store, "load_toml", return_value=raw), \
             patch.object(store, "state_active_context", return_value=None):
            self.assertEqual(store.load_config()["context"]["active"], "legacy")
        with patch.object(store, "CONFIG_FILE", Mock(exists=Mock(return_value=False))), \
             patch.object(store, "load_toml") as read:
            self.assertIsNone(store.load_config())
            read.assert_not_called()

    def test_routing_merge_and_invalid_effort(self):
        core = {"rules": {"review_approved": "TEST"}, "routing": {"matrix": {
            "coder": {"complex": {"tier": "top", "effort": "high"}}}}}
        override = {"routing": {"matrix": {"coder": {"complex": {"effort": "invalid"}}}}}
        path = Mock(exists=Mock(return_value=True))
        report = Report(quiet=True)
        with patch.object(routing_config, "ROUTING_FILE", path), \
             patch.object(routing_config, "context_routing_file", return_value="context"), \
             patch.object(routing_config, "load_toml", side_effect=[core, override]):
            routing = routing_config.load_routing(report, {"name": "test"})
        cell = routing_config.routing_matrix(routing)["coder"]["complex"]
        self.assertEqual(cell, {"tier": "top", "effort": "invalid"})
        self.assertIn("review_approved", routing["rules"])
        self.assertIn("reviewer", routing_config.routing_matrix(routing))
        self.assertTrue(any("invalid effort" in error for error in report.errors), report.errors)

    def test_invalid_variant_is_reported_and_base_preserved(self):
        model = {"key": "model", "name": "Model", "provider": "codex", "efforts": ["low", "high"]}
        resolved = {"coder": {"name": "coder", "model": model, "effort": "high"}}
        routing = {"effort": {"variants": {"coder": [{"effort": "invalid", "when": "test"}]}}}
        report = Report(quiet=True)
        agents.attach_variants(resolved, routing, {}, report)
        self.assertEqual(list(resolved["coder"]["variants"]), ["coder"])
        self.assertTrue(any("does not accept effort" in error for error in report.errors), report.errors)
