from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from support.apply_support import make_sandbox, run_aidw


class GeminiNativeModelsTest(unittest.TestCase):
    def test_no_gemini_cache_or_environment_fails_without_writing_extension(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-gemini-models-") as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            result = run_aidw(root, "install", "--provider", "gemini", env_extra={"AIDW_GEMINI_MODELS": None})
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Gemini catalog unavailable", result.stdout)
            self.assertFalse((root.parent / "antigravity-plugins" / "aidw").exists())

    def test_partial_gemini_cache_missing_family_fails_without_writing_extension(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-gemini-models-") as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            home = root.parent / "gemini-home"
            home.mkdir(parents=True)
            (home / "models_cache.json").write_text(json.dumps({"models": [
                "gemini-4-carbon", "gemini-4-neon",
            ]}), encoding="utf-8")
            result = run_aidw(root, "install", "--provider", "gemini")
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Gemini agent explorer", result.stdout)
            self.assertFalse((root.parent / "antigravity-plugins" / "aidw").exists())

    def test_complete_simple_cache_installs_and_suffixed_models_route_exactly(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-gemini-models-") as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            home = root.parent / "gemini-home"
            home.mkdir(parents=True)
            (home / "models_cache.json").write_text(json.dumps({"models": [
                "gemini-4-carbon", "gemini-4-neon", "gemini-helium", "gemini-4-hydrogen",
            ]}), encoding="utf-8")
            result = run_aidw(root, "install", "--provider", "gemini")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((root.parent / "antigravity-plugins" / "aidw" / "plugin.json").is_file())

            # A stale extension is not "up to date" when the authenticated catalog disappeared.
            (home / "models_cache.json").unlink()
            doctor = run_aidw(root, "doctor", env_extra={"AIDW_GEMINI_MODELS": None})
            self.assertIn("Cannot verify the Antigravity plugin", doctor.stdout + doctor.stderr)

            # AGY's effort IDs are exact model IDs; a medium route must keep the suffix after clamping.
            (home / "models_cache.json").write_text(json.dumps({"models": [
                "gemini-4-carbon-high", "gemini-4-neon-medium", "gemini-helium-medium", "gemini-helium-high",
                "gemini-4-hydrogen-low", "gemini-4-hydrogen-medium",
            ]}), encoding="utf-8")
            route = run_aidw(root, "route", "--role", "explorer", "--host", "gemini",
                             "--chat-provider", "gemini", "--no-save", "--json")
            self.assertEqual(route.returncode, 0, route.stdout + route.stderr)
            self.assertEqual(json.loads(route.stdout)["model_id"], "gemini-4-hydrogen-medium")
            coder = run_aidw(root, "route", "--role", "coder", "--host", "antigravity", "--no-save", "--json")
            self.assertEqual(coder.returncode, 0, coder.stdout + coder.stderr)
            decision = json.loads(coder.stdout)
            self.assertEqual((decision["model_id"], decision["effort"]), ("gemini-helium-medium", "medium"))
            self.assertIn(decision["model_id"], decision["reason"])
            updated = run_aidw(root, "install", "--provider", "gemini")
            self.assertEqual(updated.returncode, 0, updated.stdout + updated.stderr)
            agent = root.parent / "antigravity-plugins" / "aidw" / "agents" / "aidw-coder.md"
            # the file only takes a tier; the exact model goes in the call
            self.assertIn("model: flash\n", agent.read_text(encoding="utf-8"))
            self.assertEqual((decision["subagent_type"], decision["subagent_model"]),
                             ("aidw-coder", "Gemini Helium (Medium)"))
