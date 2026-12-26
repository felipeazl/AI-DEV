from __future__ import annotations

import json
import re
import tempfile
import tomllib
import unittest
from pathlib import Path

from support.apply_support import make_sandbox, run_aidw


STATE_RE = re.compile(r'"state"\s*:\s*"([^"]+)"')
STABLE = "SDD delivery contract"


class SddContractIntegrationTest(unittest.TestCase):
    def test_real_agent_states_are_exactly_the_rules_states(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-sdd-contract-") as tmp:
            root = make_sandbox(Path(tmp), "claude", "native", "exemplo")
            rules = tomllib.loads((root / "orchestrator" / "config" / "routing.toml").read_text(encoding="utf-8"))["rules"]
            expected = set(rules)
            self.assertTrue(expected)
            seen: set[str] = set()
            for path in sorted((root / "agents").glob("*/AGENT.md")):
                match = STATE_RE.search(path.read_text(encoding="utf-8"))
                self.assertIsNotNone(match, path)
                states = {value.strip() for value in match.group(1).split("|")}
                self.assertTrue(states <= expected, path)
                seen.update(states)
            self.assertEqual(expected - seen, {"existing_work_found", "agent_wrote", "final_review_approved"})

    def test_generated_claude_codex_and_gemini_prompts_keep_sdd_contract(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-sdd-contract-") as tmp:
            base = Path(tmp)
            root = make_sandbox(base, "claude", "native", "exemplo")
            home = base / "gemini-home"
            home.mkdir()
            (home / "models_cache.json").write_text(
                json.dumps({"models": ["gemini-4-carbon", "gemini-4-neon", "gemini-helium", "gemini-4-hydrogen"]}),
                encoding="utf-8")
            installed = run_aidw(root, "install", "--provider", "all", "--skip-cli")
            self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)
            plugin = root / ".aidw" / "marketplace" / "plugins" / "aidw"
            gemini = base / "gemini-extensions" / "aidw"
            for common, coder in (
                (plugin / "skills/aidw/SKILL.md", plugin / "agents/coder.md"),
                (base / "agents-skills/aidw/SKILL.md", base / "codex-home/agents/aidw-coder.toml"),
                (gemini / "GEMINI.md", gemini / "agents/coder.md"),
            ):
                with self.subTest(provider=common):
                    self.assertIn(STABLE, common.read_text(encoding="utf-8"))
                    text = coder.read_text(encoding="utf-8")
                    self.assertIn("implementation_has_open_questions", text)
                    self.assertIn("contradictory", text)

    def test_t3_profile_contract_is_explicit_and_has_no_provider_fallback(self) -> None:
        """The SDD must describe the fixed T3 target and leave chat-owned roles inline."""
        with tempfile.TemporaryDirectory(prefix="aidw-sdd-t3- contract-") as tmp:
            root = make_sandbox(Path(tmp), "claude", "native", "exemplo")
            routing = (root / "orchestrator" / "config" / "routing.toml").read_text(encoding="utf-8")
            self.assertIn('provider_instance_id = "opencode"', routing)
            self.assertIn('variant = "high"', routing)
            result = run_aidw(root, "install", "--profile", "t3")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            common = (root / ".aidw/t3/common.md").read_text(encoding="utf-8")
            self.assertIn("DeepSeek Flash High", common)
            self.assertIn("planner and reviewer run inline", common)
