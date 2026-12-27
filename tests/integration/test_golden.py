from __future__ import annotations
import json
import os
import tempfile
import unittest
from pathlib import Path
from support.apply_support import OUTSIDE, SCENARIOS, UPDATE, diff_report, load_aidw, make_sandbox, read_golden, run_aidw, snapshot, write_golden


def sandbox_contents(root: Path) -> dict[str, bytes | None]:
    """Capture files and directories, excluding Python import caches."""
    return {p.relative_to(root).as_posix(): (p.read_bytes() if p.is_file() else None)
            for p in root.rglob("*") if "__pycache__" not in p.relative_to(root).parts}


@unittest.skipUnless(os.name == "nt", "references generated on Windows")
class ApplyGoldenTest(unittest.TestCase):
    maxDiff = None

    def check_scenario(self, name: str) -> None:
        provider, mode, context = SCENARIOS[name]
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), provider, mode, context)

            dry = run_aidw(root, "apply", "--dry-run")
            self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
            self.assertEqual(snapshot(root), {}, "dry-run must not write anything")

            if mode == "headless":  # the plugin is native-only: apply writes the headless executor's inputs
                command, outside = ("apply",), ()
            elif provider == "codex":
                command, outside = ("install", "--provider", "codex"), tuple(OUTSIDE["codex"])
            else:
                command, outside = ("install", "--skip-cli"), tuple(OUTSIDE["claude"])
            first = run_aidw(root, *command)
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            actual = snapshot(root, outside)
            state = "contexts/exemplo/demandas" if context else "state"
            self.assertTrue((root / state).is_dir(), f"{command[0]} should create {state}/")
            for old in ("CLAUDE.md", "AGENTS.md", ".mcp.json", ".claude", ".codex", ".agents"):
                self.assertFalse((root / old).exists(), f"no project mode: {old} is not generated")

            second = run_aidw(root, *command)
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            self.assertEqual(snapshot(root, outside), actual, f"{command[0]} is not idempotent")
            for word in ("created", "updated", "removed", "linked"):
                self.assertNotIn(f"[ok]    {word}", second.stdout, f"the 2nd {command[0]} should change nothing")

        if UPDATE:
            write_golden(name, actual)
            return
        expected = read_golden(name)
        self.assertTrue(expected, f"no reference for {name}: run `python tests/test_apply.py --update`")
        if expected != actual:
            self.fail(f"generated output changed in {name}:\n{diff_report(expected, actual)}\n\n"
                      "If the change is intentional: python tests/test_apply.py --update")

    def test_claude_native_context(self) -> None:
        self.check_scenario("claude-native-contexto")

    def test_claude_headless_no_context(self) -> None:
        self.check_scenario("claude-headless-sem-contexto")

    def test_codex_native_context(self) -> None:
        self.check_scenario("codex-native-contexto")


class OrchestratorReferenceTest(unittest.TestCase):
    """References and `orchestrator_when` policies stay out of the orchestrator prompt, only listed; the agents keep
    the whole policy; the frontmatter never leaks."""

    def test_references_on_demand(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            aidw = load_aidw(root)
            rep = aidw.Report(quiet=True)
            cfg, catalog = aidw.load_config(), aidw.load_catalog()
            before = sandbox_contents(root)
            b = aidw.build(cfg, catalog, rep)
            self.assertEqual(sandbox_contents(root), before, "build must not change sandbox contents")
            self.assertEqual(rep.errors, [])
            orch, refs = b["orchestrator_md"], b["orchestrator_refs"]
            self.assertIn("sob-demanda", refs)
            self.assertIn("etapa", refs)
            self.assertNotIn("TEXTO-POLICY-SOB-DEMANDA", orch)
            self.assertNotIn("TEXTO-REFERENCIA-ORQUESTRADOR", orch)
            self.assertIn("preparar a revisão no contexto de exemplo", orch)
            self.assertIn("orchestrator", refs["etapa"]["content"], "{{agent:}} placeholder rendered")
            for g in b["agents"].values():
                self.assertIn("TEXTO-POLICY-SOB-DEMANDA", g["prompt"])
            for text in (orch, *[g["prompt"] for g in b["agents"].values()], *[r["content"] for r in refs.values()]):
                self.assertNotIn("orchestrator_when", text)

    def test_repeated_name_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            (root / "orchestrator" / "reference" / "etapa.md").write_text(
                "---\nwhen: x\n---\n\nGeneric.\n", encoding="utf-8")
            aidw = load_aidw(root)
            rep = aidw.Report(quiet=True)
            cfg, catalog = aidw.load_config(), aidw.load_catalog()
            before = sandbox_contents(root)
            self.assertIsNone(aidw.build(cfg, catalog, rep))
            self.assertEqual(sandbox_contents(root), before, "failed build must not change sandbox contents")
            self.assertTrue(any("reference name 'etapa'" in e for e in rep.errors), rep.errors)

    def test_agents_and_variants(self) -> None:
        """Plan v4 (F4): 6 base agents (no variant duplicate files); per-delegation tier/effort matrix with floors
        in routing.toml; on Codex, three distinct tiers."""
        expected_roles = {"planner", "explorer", "researcher", "coder", "reviewer", "qa", "documenter"}
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            aidw = load_aidw(root)
            rep = aidw.Report(quiet=True)
            b = aidw.build(aidw.load_config(), aidw.load_catalog(), rep)
            self.assertEqual(rep.errors, [])
            self.assertEqual(set(b["resolved"]) - {"orchestrator"}, expected_roles, "api, bugs and security are gone")
            self.assertEqual(aidw.variant_cells(b["resolved"]), {r: [r] for r in expected_roles},
                             "only the 7 base agents exist")
            plug = aidw.build_plugin(aidw.load_config(), aidw.load_catalog(), aidw.Report(quiet=True))
            agent_files = [k for k in plug["files"] if "/agents/" in k]
            self.assertEqual(len(agent_files), 7, f"7 agent files in plugin, not 14: {agent_files}")
            codex_inst = aidw.build_codex_install(aidw.load_config(), aidw.load_catalog(), aidw.Report(quiet=True))
            codex_roles = [p.name for p in codex_inst["files"] if p.suffix == ".toml"]
            self.assertEqual(len(codex_roles), 7, f"7 Codex role files, not 14: {codex_roles}")
            orq = b["orchestrator_md"]
            self.assertIn("## Agents and effort", orq)
            self.assertIn("route --role <role>", orq)
            self.assertIn("`top` medium", orq)
            self.assertIn("`mid` high", orq)
            cat = aidw.load_catalog()
            tiers = {t: aidw.tier_model(cat, "codex", t) for t in ("top", "mid", "fast")}
            self.assertEqual(len(set(tiers.values())), 3, f"three tiers on Codex: {tiers}")

    def test_policies_and_systems_by_role(self) -> None:
        """Prompts by role (2026-11-11): a policy with `roles` in its frontmatter goes only to those roles (none =
        every role, the orchestrator included); the full *Systems* only for explorer, planner and coder, the short
        table for the others, and the context may change it per role."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            pol = root / "contexts" / "exemplo" / "policies"
            pol.mkdir(parents=True, exist_ok=True)
            (pol / "so-orquestrador.md").write_text("---\nroles: [orchestrator]\n---\n\n# Policy only-orch\n",
                                                   encoding="utf-8")
            aidw = load_aidw(root)
            rep = aidw.Report(quiet=True)
            b = aidw.build(aidw.load_config(), aidw.load_catalog(), rep)
            self.assertEqual(rep.errors, [])
            prompts = {r: g["prompt"] for r, g in b["agents"].items()}
            self.assertIn("# Git policy", prompts["coder"])
            self.assertNotIn("# Git policy", prompts["reviewer"], "git only for coder and orchestrator")
            self.assertIn("# Secrets policy", prompts["documenter"], "no `roles` = every role")
            for role, prompt in prompts.items():
                self.assertNotIn("# Policy only-orch", prompt, role)
            self.assertIn("# Policy only-orch", b["orchestrator_md"])
            self.assertIn("# Git policy", b["orchestrator_md"])
            self.assertIn("Max retries", prompts["coder"])
            self.assertNotIn("Max retries", prompts["reviewer"])
        self.assertEqual(aidw.systems_mode(None, "coder"), "full")
        self.assertEqual(aidw.systems_mode(None, "reviewer"), "short")
        self.assertEqual(aidw.systems_mode({"agents": {"qa": {"systems": "full"}}}, "qa"), "full")
        self.assertEqual(aidw.systems_mode({"agents": {"coder": {"systems": "none"}}}, "coder"), "none")

    def test_settings_lose_only_what_aidw_wrote(self) -> None:
        """The orchestrator's model is the chat's: apply removes `model`/`effortLevel` only when they are the value it
        wrote itself before; the user's choice and the other keys stay."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            aidw = load_aidw(root)
            managed = {"allow": ["Read"], "ask": [], "deny": [], "additionalDirectories": [],
                       "enabledMcpjsonServers": [], "env": {}}
            previous = {"model": "opus", "effortLevel": "high"}
            for model, stays in (("opus", False), ("sonnet", True)):
                aidw.CLAUDE_SETTINGS.parent.mkdir(parents=True, exist_ok=True)
                aidw.CLAUDE_SETTINGS.write_text(json.dumps({"model": model, "effortLevel": "high",
                                                            "env": {"MINE": "1"}}), encoding="utf-8")
                aidw.sync_claude_settings(managed, previous, False, aidw.Report(quiet=True))
                data = json.loads(aidw.CLAUDE_SETTINGS.read_text(encoding="utf-8"))
                self.assertEqual("model" in data, stays, model)
                self.assertNotIn("effortLevel", data)
                self.assertEqual(data["env"], {"MINE": "1"})
                self.assertEqual(data["permissions"]["allow"], ["Read"])
            data["model"] = "opus"  # after that AiDW writes nothing else: a chosen `opus` stays
            aidw.CLAUDE_SETTINGS.write_text(json.dumps(data), encoding="utf-8")
            aidw.sync_claude_settings(managed, {**managed}, False, aidw.Report(quiet=True))
            self.assertEqual(json.loads(aidw.CLAUDE_SETTINGS.read_text(encoding="utf-8"))["model"], "opus")
