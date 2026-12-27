from __future__ import annotations

import json
import tempfile
import tomllib
import unittest
from pathlib import Path

from support.apply_support import make_sandbox, run_aidw


ROLES = ("planner", "explorer", "researcher", "coder", "reviewer", "qa", "documenter")


def write_cache(root: Path, models: dict[str, tuple[str, ...]]) -> None:
    home = root.parent / "codex-home"
    home.mkdir(parents=True, exist_ok=True)
    (home / "models_cache.json").write_text(
        json.dumps({"models": [{"slug": slug, "supported_reasoning_levels":
                                  [{"effort": effort} for effort in efforts]}
                                 for slug, efforts in models.items()]}),
        encoding="utf-8",
    )


def installed_models(root: Path) -> dict[str, tuple[str, str]]:
    home = root.parent / "codex-home" / "agents"
    agents = [tomllib.loads(path.read_text(encoding="utf-8")) for path in home.glob("aidw-*.toml")]
    return {a["name"].removeprefix("aidw-"): (a["model"], a.get("model_reasoning_effort", ""))
            for a in agents}


class CodexNativeModelsTest(unittest.TestCase):
    """Native Codex installation and routing use the same account model catalogue."""

    def test_native_install_matches_delegated_roles_and_keeps_inline_contracts(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-codex-models-") as tmp:
            root = make_sandbox(Path(tmp).resolve(), "codex", "native", "exemplo")
            write_cache(root, {
                "gpt-7.9-terra": ("low", "medium", "high"),
                "gpt-6-luna": ("low", "medium"),
                "gpt-7-sol": ("low", "medium", "high"),
                "gpt-7.10-terra": ("low", "medium", "high"),
                "gpt-7-luna": ("low", "medium"),
            })
            install = run_aidw(root, "install", "--provider", "codex")
            self.assertEqual(install.returncode, 0, install.stdout + install.stderr)
            actual = installed_models(root)
            self.assertEqual(set(actual), set(ROLES))

            routed = run_aidw(root, "route", "--session", "--host", "codex",
                              "--chat-provider", "codex", "--qa-task", "data", "--json")
            self.assertEqual(routed.returncode, 0, routed.stdout + routed.stderr)
            session = json.loads(routed.stdout)
            expected = {item["role"]: (item["standard"]["model_id"], item["standard"]["effort"])
                        for item in session["roles"]}
            for role in ("planner", "reviewer"):
                self.assertEqual(expected.pop(role), ("current-chat", ""))
                self.assertEqual(actual.pop(role), ("gpt-7.10-terra", "high"))
            self.assertEqual(expected, {
                "explorer": ("gpt-7-luna", "medium"),
                "researcher": ("gpt-7.10-terra", "medium"), "coder": ("gpt-7.10-terra", "high"),
                "qa": ("gpt-7.10-terra", "medium"),
                "documenter": ("gpt-7-luna", "medium"),
            })
            self.assertEqual(actual, expected)

    def test_without_models_cache_uses_catalog_fallback_consistently(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-codex-models-") as tmp:
            root = make_sandbox(Path(tmp).resolve(), "codex", "native", "exemplo")
            install = run_aidw(root, "install", "--provider", "codex")
            self.assertEqual(install.returncode, 0, install.stdout + install.stderr)
            routed = run_aidw(root, "route", "--session", "--host", "codex",
                              "--chat-provider", "codex", "--qa-task", "data", "--json")
            self.assertEqual(routed.returncode, 0, routed.stdout + routed.stderr)
            session = json.loads(routed.stdout)
            self.assertTrue(all(item["standard"]["provider"] == "codex" for item in session["roles"]))
            actual = installed_models(root)
            self.assertEqual({role: model for role, (model, _) in actual.items()},
                             {role: "gpt-6-luna" if role in ("explorer", "documenter") else "gpt-6.1-terra"
                              for role in ROLES})
            for role in ("planner", "reviewer"):
                actual.pop(role)
            self.assertEqual(actual,
                             {item["role"]: (item["standard"]["model_id"], item["standard"]["effort"])
                              for item in session["roles"] if item["standard"]["method"] == "native"})

    def test_explicit_codex_pin_is_capped_to_mid_and_never_sol_or_astra(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-codex-models-") as tmp:
            root = make_sandbox(Path(tmp).resolve(), "codex", "native", "exemplo")
            write_cache(root, {"gpt-6-sol": ("low", "medium", "high"),
                               "gpt-6-terra": ("low", "medium", "high"),
                               "gpt-6-luna": ("low", "medium")})
            cfg = root / "aidw.config.toml"
            cfg.write_text(cfg.read_text(encoding="utf-8") +
                           '\n[agents.coder]\nmodel = "gpt-6-sol"\n', encoding="utf-8")
            install = run_aidw(root, "install", "--provider", "codex")
            self.assertEqual(install.returncode, 0, install.stdout + install.stderr)
            self.assertEqual(installed_models(root)["coder"], ("gpt-6-terra", "high"))
            # A static installation pin does not replace dynamic routing for an individual task.
            routed = run_aidw(root, "route", "--role", "coder", "--host", "codex",
                              "--chat-provider", "codex", "--no-save", "--json")
            self.assertEqual(routed.returncode, 0, routed.stdout + routed.stderr)
            self.assertEqual(json.loads(routed.stdout)["model_id"], "gpt-6-terra")

    def test_context_routing_override_changes_standard_codex_route_within_the_mid_ceiling(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-codex-models-") as tmp:
            root = make_sandbox(Path(tmp).resolve(), "codex", "native", "exemplo")
            write_cache(root, {"gpt-7-sol": ("low", "medium", "high"),
                               "gpt-7-terra": ("low", "medium", "high"),
                               "gpt-7-luna": ("low", "medium")})
            (root / "contexts" / "exemplo" / "routing.toml").write_text(
                "[routing.matrix.coder.standard]\ntier = \"top\"\neffort = \"low\"\n", encoding="utf-8")
            routed = run_aidw(root, "route", "--role", "coder", "--host", "codex",
                              "--chat-provider", "codex", "--kind", "default", "--no-save", "--json")
            self.assertEqual(routed.returncode, 0, routed.stdout + routed.stderr)
            result = json.loads(routed.stdout)
            self.assertEqual((result["tier"], result["effective_tier"], result["model_id"], result["effort"]),
                             ("mid", "mid", "gpt-7-terra", "high"))
            install = run_aidw(root, "install", "--provider", "codex")
            self.assertEqual(install.returncode, 0, install.stdout + install.stderr)
            self.assertEqual(installed_models(root)["coder"], ("gpt-7-terra", "high"))

    def test_partial_cache_missing_required_family_fails_without_writing_agents(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-codex-models-") as tmp:
            root = make_sandbox(Path(tmp).resolve(), "codex", "native", "exemplo")
            write_cache(root, {"gpt-7-sol": ("low", "medium", "high"),
                               "gpt-7-terra": ("low", "medium", "high")})
            install = run_aidw(root, "install", "--provider", "codex")
            self.assertNotEqual(install.returncode, 0)
            self.assertIn("family 'luna'", install.stdout)
            agents = root.parent / "codex-home" / "agents"
            self.assertFalse(agents.exists() and any(agents.glob("aidw-*.toml")))
