from __future__ import annotations
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from support.apply_support import REPO, WorktreeSupport, load_aidw, make_sandbox


class ContextTest(WorktreeSupport, unittest.TestCase):
    """aidw.py context list / check / create / use (skill context: list, use, create)."""

    def test_context_overrides_routing_and_workflows(self) -> None:
        """contexts/<name>/routing.toml goes on top of the core; the context's workflows/ replace the same-named
        ones; the card type → workflow map shows in the orchestrator and a missing workflow in the map is an error."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            ctx_dir = root / "contexts" / "exemplo"
            (ctx_dir / "routing.toml").write_text(
                '[rules]\nreview_approved = "TEST"   # the team tests first\n'
                'tests_passed = "PR"\n\n[routing.matrix.qa]\ncomplex = { tier = "top", effort = "medium" }\n',
                encoding="utf-8")
            (ctx_dir / "workflows").mkdir()
            (ctx_dir / "workflows" / "bugfix.yaml").write_text(
                "name: bugfix\ndescription: The context's bug.\nsteps:\n  - id: implement\n    agent: coder\n",
                encoding="utf-8")
            toml = ctx_dir / "context.toml"
            toml.write_text(toml.read_text(encoding="utf-8") + '\n[workflows]\nby_type = { "Bug" = "bugfix" }\n',
                            encoding="utf-8")
            aidw = load_aidw(root)
            rep = aidw.Report(quiet=True)
            b = aidw.build(aidw.load_config(), aidw.load_catalog(), rep)
            self.assertEqual(rep.errors, [])
            self.assertEqual(b["routing"]["rules"]["review_approved"], "TEST", "the context's value replaces")
            self.assertEqual(b["routing"]["rules"]["plan_ready"], "PLAN_APPROVAL", "the rest comes from the core")
            mat = aidw.routing_matrix(b["routing"])
            self.assertEqual(mat["qa"]["complex"], {"tier": "top", "effort": "medium"}, "context matrix override")
            self.assertEqual(mat["coder"]["complex"], {"tier": "top", "effort": "medium"}, "the rest comes from core")
            orq = b["orchestrator_md"]
            # the merged rules reach the prompt, one line each, with the comment of whoever defined the rule
            self.assertIn("a key of the *Routing rules* table below", orq)
            self.assertNotIn("orchestrator/config/routing.toml", orq)
            self.assertIn("(the core rules with the active context's on top)", orq)
            self.assertIn("| `review_approved` | `TEST` | the team tests first |", orq)
            self.assertIn("| `tests_passed` | `PR` |  |", orq, "redefined without a comment: the core's does not stay")
            self.assertIn("| `plan_ready` | `PLAN_APPROVAL` | the orchestrator reads the plan and the user approves; "
                          "adjustment → PLAN_FIX |", orq)
            self.assertNotIn("{{routing_rules}}", orq)
            self.assertIn("## Workflows", orq)
            self.assertIn("The context's bug.", orq)
            self.assertIn("contexts/exemplo/workflows/bugfix.yaml", orq)
            self.assertIn("- Bug → `bugfix`", orq)
            self.assertIn("workflows/development.yaml", orq)

            toml.write_text(toml.read_text(encoding="utf-8").replace('"bugfix" }', '"does-not-exist" }'), encoding="utf-8")
            rep = aidw.Report(quiet=True)
            aidw.build(aidw.load_config(), aidw.load_catalog(), rep)
            self.assertTrue(any("does-not-exist" in e for e in rep.errors), rep.errors)

    def test_demand_keeps_the_tickets_tasks(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            wt = self
            code, d = wt.aidw_json(root, "demand", "set", "us-9", "--task", "front=5001", "--json")
            self.assertEqual((code, d["tasks"]), (0, {"front": "5001"}), d)
            code, d = wt.aidw_json(root, "demand", "set", "us-9", "--task", "api=#5002", "--json")
            self.assertEqual(d["tasks"], {"front": "5001", "api": "5002"}, "adds to the ones already there")
            code, err = wt.aidw_json(root, "demand", "set", "us-9", "--task", "api", "--json")
            self.assertEqual(code, 1, err)
            code, d = wt.aidw_json(root, "demand", "set", "us-9", "--loop", "bug-1234", "--json")
            self.assertEqual(d["loop"], "bug-1234")
            code, d = wt.aidw_json(root, "demand", "set", "us-9", "--loop", "-", "--json")
            self.assertNotIn("loop", d)
            code, err = wt.aidw_json(root, "demand", "set", "us-9", "--loop", "Bug 1", "--json")
            self.assertEqual(code, 1, err)

    def test_context_outside_step(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            wt = self
            code, err = wt.aidw_json(root, "demand", "set", "us-9", "--step", "UX_VALIDATION", "--json")
            self.assertEqual(code, 1, "unless the context declares it, the step does not exist")
            toml = root / "contexts" / "exemplo" / "context.toml"
            toml.write_text(toml.read_text(encoding="utf-8") + (
                '\n[[workflows.external_steps]]\nstep = "UX_VALIDATION"\nname = "UX validation"\nbefore = "CODE_REVIEW"\n'
                'who = "UX"\nwhen = "the card has a UX Owner"\n'), encoding="utf-8")
            code, d = wt.aidw_json(root, "demand", "set", "us-9", "--extra-step", "UX_VALIDATION", "--json")
            self.assertEqual((code, d["extra_steps"]), (0, ["UX_VALIDATION"]), d)
            code, d = wt.aidw_json(root, "demand", "set", "us-9", "--step", "UX_VALIDATION", "--json")
            self.assertEqual((code, d["step"]), (0, "UX_VALIDATION"), d)
            code, d = wt.aidw_json(root, "demand", "set", "us-9", "--extra-step", "-UX_VALIDATION", "--json")
            self.assertNotIn("extra_steps", d)
            code, err = wt.aidw_json(root, "demand", "set", "us-9", "--extra-step", "QA_TEST", "--json")
            self.assertEqual(code, 1, "only a step the context declares")

            aidw = load_aidw(root)
            rep = aidw.Report(quiet=True)
            aidw.check_external_steps({"name": "x", "workflows": {"external_steps": [
                {"step": "REVIEW", "name": "a", "before": "CODE_REVIEW", "when": "b"},
                {"step": "UX", "name": "a", "before": "DONE", "when": "b"},
                {"step": "ux-val", "name": "a", "before": "CODE_REVIEW", "when": "b"},
                {"step": "NO_NAME", "before": "QA_TEST", "when": "b"}]}}, rep)
            self.assertEqual(len(rep.errors), 4, rep.errors)

            # [environments]: every name must be in order; the Runtime lines follow what is declared
            rep = aidw.Report(quiet=True)
            envs = {"order": ["DEV", "QA", "PROD"], "test": "DEV", "test_fallback": "HML", "explore": ["DEV", "X"]}
            aidw.check_environments({"name": "x", "environments": envs}, rep)
            self.assertEqual(len(rep.errors), 2, rep.errors)
            self.assertEqual(aidw.environment_lines({"environments": {}}), [])
            lines = aidw.environment_lines({"environments": {"order": ["DEV", "QA"], "test": "DEV"}})
            self.assertEqual(len(lines), 2, lines)
            self.assertNotIn("only for a step", lines[1], "no fallback declared, none offered")

            # the PR vote scale is gone: a context that still declares [[mods.votes]] gets a warning, not an error
            rep = aidw.Report(quiet=True)
            aidw.check_votes({"name": "x", "mods": {"votes": [{"value": "10", "label": "Approve"}]}}, rep)
            self.assertEqual((len(rep.errors), len(rep.warnings)), (0, 1))

    def test_systems_run_and_verify_fields(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            aidw = load_aidw(root)
            ctx = aidw.load_context(aidw.load_config(), aidw.Report(quiet=True))

            simple = {"systems": {"app": {"name": "App", "build": "b", "test": "t"}}}
            section = aidw.systems_section(simple, detailed=True)
            self.assertTrue(section.endswith("### App (`app`)\n- Build: `b`\n- Test: `t`"), section)
            self.assertNotIn("- Run:", section)
            self.assertNotIn("- Verify:", section)

            simple["systems"]["app"].update(run="python app.py", verify="python -m verify")
            section = aidw.systems_section(simple, detailed=True)
            self.assertTrue(section.endswith(
                "### App (`app`)\n- Build: `b`\n- Test: `t`\n- Run: `python app.py`\n"
                "- Verify: `python -m verify`"), section)

            ctx["systems"]["sistema-a"].update(run="dotnet run", verify="dotnet verify")
            section = aidw.systems_section(ctx, detailed=True)
            self.assertIn(
                "- Test: `dotnet test '<repo>' -v q`\n- Run: `dotnet run`\n- Verify: `dotnet verify`\n"
                "- Notes:\n  - Nota do sistema A.", section)

            toml = root / "contexts" / "exemplo" / "context.toml"
            original = toml.read_text(encoding="utf-8")
            for field, bad in (("run", "42"), ("run", '""'), ("verify", '"   "'), ("verify", '["x"]')):
                with self.subTest(field=field, bad=bad):
                    toml.write_text(original + f"\n[systems.bad]\n{field} = {bad}\n", encoding="utf-8")
                    rep = aidw.Report(quiet=True)
                    aidw.load_context(aidw.load_config(), rep)
                    self.assertTrue(any("system 'bad'" in e and f"`{field}`" in e for e in rep.errors), rep.errors)
            repos = 'repos = ["C:/Repos/Pay"]\n'
            for bad in ("42", '""', "[\"main\"]", "{}", "{ Pay = 1 }", '{ Other = "main" }'):
                with self.subTest(base=bad):
                    toml.write_text(original + f"\n[systems.bad]\n{repos}base = {bad}\n", encoding="utf-8")
                    rep = aidw.Report(quiet=True)
                    aidw.load_context(aidw.load_config(), rep)
                    self.assertTrue(any("system 'bad'" in e and "`base`" in e for e in rep.errors), rep.errors)
            for good in ('"develop"', '{ pay = "develop" }'):
                with self.subTest(base=good):
                    toml.write_text(original + f"\n[systems.bad]\n{repos}base = {good}\n", encoding="utf-8")
                    rep = aidw.Report(quiet=True)
                    aidw.load_context(aidw.load_config(), rep)
                    self.assertEqual([], rep.errors)
            toml.write_text(original + '\n[systems.bad]\nrun = "make run"\nverify = "make verify"\n',
                            encoding="utf-8")
            rep = aidw.Report(quiet=True)
            ctx = aidw.load_context(aidw.load_config(), rep)
            self.assertEqual([], rep.errors)
            self.assertIn("- Run: `make run`\n- Verify: `make verify`",
                          aidw.systems_section(ctx, detailed=True))

            toml.write_text(original + '\n[systems.bad]\nverify = 1\n', encoding="utf-8")
            code, chk = self.aidw_json(root, "context", "check", "exemplo", "--no-fetch", "--json")
            self.assertEqual(code, 1, chk)
            self.assertTrue(any("`verify`" in e for e in chk["errors"]), chk)

    def test_demand_folder_excludes_the_root_claude_md(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            wt = self
            code, d = wt.aidw_json(root, "demand", "set", "us-9", "--step", "UNDERSTAND", "--json")
            settings = Path(d["folder"]) / ".claude" / "settings.json"
            pattern = "**/" + root.as_posix().split(":", 1)[-1].lstrip("/") + "/CLAUDE.md"
            self.assertEqual(json.loads(settings.read_text(encoding="utf-8")), {"claudeMdExcludes": [pattern]},
                             "a chat opened in the demand folder does not load the root's CLAUDE.md with the skill")
            settings.write_text(json.dumps({"claudeMdExcludes": ["**/other/CLAUDE.md"], "model": "x"}), encoding="utf-8")
            wt.aidw_json(root, "demand", "set", "us-9", "--step", "EXPLORE", "--json")
            self.assertEqual(json.loads(settings.read_text(encoding="utf-8")),
                             {"claudeMdExcludes": ["**/other/CLAUDE.md", pattern], "model": "x"}, "what was there stays")

    def test_orchestrator_metrics_sum_per_session_and_model(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            wt = self
            demand = Path(tmp) / "us-9"
            turn = ["record", "--orchestrator", "--demand", str(demand), "--session", "79aafeb8-0000",
                    "--input", "10", "--cache-write", "300000", "--cache-read", "0", "--output", "800",
                    "--duration-ms", "30000"]
            code, r = wt.aidw_json(root, *turn, "--model", "claude-opus-5-5")
            self.assertEqual((code, r["turns"]), (0, 1), r)
            self.assertAlmostEqual(r["cost_usd"], (10 * 4 + 300000 * 8 + 800 * 20) / 1e6,
                                   msg="cache written at 2× the input")
            code, r = wt.aidw_json(root, *turn, "--model", "claude-opus-5-5")
            self.assertEqual(r["turns"], 2, "the same session and model add up in the same row")
            code, r = wt.aidw_json(root, *turn, "--model", "claude-sonnet-5-5")
            self.assertEqual(r["turns"], 1, "another model is another row")
            text = (demand / "orchestrator-metrics.md").read_text(encoding="utf-8")
            rows = [line for line in text.splitlines() if line.startswith("| 79aafeb8 |")]
            self.assertEqual(len(rows), 2, text)
            self.assertIn("| claude-opus-5-5 | 2 | 60s | 20 | 600,000 | 0 | 1,600 |", rows[0])
            code, r = wt.aidw_json(root, "record", "--orchestrator", "--demand", str(demand))
            self.assertEqual((code, r["ok"]), (1, False), "--orchestrator needs --session")

    def test_record_does_not_repeat_what_the_mod_recorded(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            wt = self
            demand = Path(tmp) / "us-9"
            base = ["record", "--agent", "explorer", "--demand", str(demand), "--state", "exploration_complete"]
            code, r = wt.aidw_json(root, *base, "--label", "lev", "--tokens", "1000", "--tool-uses", "5",
                                   "--duration-ms", "60000")
            self.assertEqual((code, r["tokens_in"]), (0, 1000), r)
            f = demand / "metrics.md"
            f.write_text(f.read_text(encoding="utf-8").rstrip("\n"), encoding="utf-8")  # edited by hand, no line break
            code, r = wt.aidw_json(root, *base, "--label", "lev")
            self.assertEqual((code, r["tokens_in"], r["turns"], r["duration_s"]), (0, 1000, 5, 60), r)
            self.assertIn("1,000 tokens", r["resumo"])
            self.assertTrue(any("already recorded" in w for w in r["warnings"]), r)
            wt.aidw_json(root, *base, "--label", "other", "--tokens", "50")
            rows = [x for x in f.read_text(encoding="utf-8").splitlines() if x.startswith("| 2")]
            self.assertEqual([x.split(" | ")[4] for x in rows], ["lev", "other"], "no repeated or glued row")
            self.assertIn("| Plan limits | Level | Signals |", f.read_text(encoding="utf-8"),
                          "v4 metrics.md appends Level and Signals at the end")
            code, r = wt.aidw_json(root, *base, "--level", "standard", "--signals", "files=3", "--label", "x")
            self.assertEqual((code, r["level"]), (0, "standard"), "v4 record accepts --level and --signals")
            code, r = wt.aidw_json(root, "record", "--demand", str(demand), "--label", "x")
            self.assertEqual((code, r["ok"]), (1, False), "without --orchestrator, --agent is required")

    def test_context_cycle(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            wt = self
            code, lst = wt.aidw_json(root, "context", "list", "--json")
            self.assertEqual((lst["active"], [c["name"] for c in lst["contexts"]]), ("exemplo", ["exemplo"]))

            code, made = wt.aidw_json(root, "context", "create", "novo", "--description", "Company — Squad", "--json")
            self.assertEqual(code, 0, made)
            novo = root / "contexts" / "novo"
            self.assertTrue((novo / ".git").exists(), "a new context has its own git repository")
            self.assertIn("[worktree]", (novo / "context.toml").read_text(encoding="utf-8"))
            self.assertIn('language = "en"', (novo / "context.toml").read_text(encoding="utf-8"))
            code, dup = wt.aidw_json(root, "context", "create", "novo", "--json")
            self.assertEqual(code, 1)
            code, chk = wt.aidw_json(root, "context", "check", "novo", "--json")
            self.assertEqual(code, 0, chk)

            code, err = wt.aidw_json(root, "context", "use", "does-not-exist", "--skip-cli", "--json")
            self.assertEqual(code, 1)
            before = (root / "aidw.config.toml").read_text(encoding="utf-8")
            code, used = wt.aidw_json(root, "context", "use", "novo", "--skip-cli", "--json")
            self.assertEqual(code, 0, used)
            state = root / "state" / "config.json"
            self.assertEqual(json.loads(state.read_text(encoding="utf-8"))["context"]["active"], "novo")
            self.assertEqual((root / "aidw.config.toml").read_text(encoding="utf-8"), before,
                             "the active context lives in state/config.json: the config is not touched")
            code, lst = wt.aidw_json(root, "context", "list", "--json")
            self.assertEqual(lst["active"], "novo")
            wt.aidw_json(root, "demand", "set", "us-3", "--status", "active", "--json")
            code, none = wt.aidw_json(root, "context", "use", "", "--skip-cli", "--json")
            self.assertEqual(code, 0, none)
            self.assertEqual(json.loads(state.read_text(encoding="utf-8"))["context"]["active"], "")
            self.assertTrue(any("us-3" in w for w in none["warnings"]), "warns about the active demand that is paused")
            code, back = wt.aidw_json(root, "context", "use", "novo", "--skip-cli", "--json")
            self.assertEqual(code, 0, back)

            toml = novo / "context.toml"
            toml.write_text(toml.read_text(encoding="utf-8").replace(
                'state_dir = "contexts/novo/demandas"', 'state_dir = "contexts/exemplo/demandas"'), encoding="utf-8")
            code, chk = wt.aidw_json(root, "context", "check", "novo", "--json")
            self.assertEqual(code, 1)
            self.assertTrue(any("state_dir" in e for e in chk["errors"]), chk)


class PrivacyGuardTest(WorktreeSupport, unittest.TestCase):
    """Plan v4 (F7): [privacy] terms in context.toml fails doctor and context check on leaks."""

    def test_privacy_check_passes_clean_and_blocks_leaked_term(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            aidw = load_aidw(root)
            (root / ".gitignore").write_text("contexts/\n.aidw/\naidw.config.toml\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "init"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "t@t.local"], check=True,
                           capture_output=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "T"], check=True, capture_output=True)
            # Clean tracked file with benign substrings (`orbital` has `orb`, `zetabyte` has `zeta`, neither a token)
            (root / "clean.md").write_text("See orbital telemetry and zetabyte metrics — clean.\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "add", ".gitignore", "clean.md"], check=True, capture_output=True)

            ctx_dir = root / "contexts" / "exemplo"
            subprocess.run(["git", "-C", str(ctx_dir), "init"], check=True, capture_output=True)
            (ctx_dir / "context.toml").write_text(
                (ctx_dir / "context.toml").read_text(encoding="utf-8")
                + '\n[privacy]\nterms = ["AcmeCorp", "Zeta", "Orb"]\n', encoding="utf-8")
            # Content inside contexts/ contains the private terms and must NOT fail the guard
            (ctx_dir / "secret-notes.md").write_text("AcmeCorp Zeta Orb internal note.\n", encoding="utf-8")

            ctx = aidw.load_context(aidw.load_config(), aidw.Report(quiet=True))
            clean = aidw.privacy_check(ctx, root=root)
            self.assertTrue(clean["ok"], clean)

            # Leaking sensitive terms into a tracked AiDW file outside contexts/ triggers errors
            (root / "leaked.md").write_text("Bug in inv-zeta-timeout using AcmeCorpClient.\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "add", "leaked.md"], check=True, capture_output=True)
            dirty = aidw.privacy_check(ctx, root=root)
            self.assertFalse(dirty["ok"], dirty)
            self.assertEqual(len(dirty["hits"]), 2, dirty["hits"])
            self.assertTrue(any("leaked.md:1" in e and "Zeta" in e for e in dirty["errors"]))
            self.assertTrue(any("leaked.md:1" in e and "AcmeCorp" in e for e in dirty["errors"]))

            wt = self
            code, chk = wt.aidw_json(root, "context", "check", "exemplo", "--no-fetch", "--json")
            self.assertEqual(code, 1)
            self.assertTrue(any("privacy:" in e and "leaked.md:1" in e for e in chk["errors"]), chk)

            # Adding to [privacy] ignore exempts the path
            (ctx_dir / "context.toml").write_text(
                (ctx_dir / "context.toml").read_text(encoding="utf-8").replace(
                    'terms = ["AcmeCorp", "Zeta", "Orb"]',
                    'terms = ["AcmeCorp", "Zeta", "Orb"]\nignore = ["leaked.md"]'),
                encoding="utf-8")
            ctx2 = aidw.load_context(aidw.load_config(), aidw.Report(quiet=True))
            self.assertTrue(aidw.privacy_check(ctx2, root=root)["ok"])

    def test_active_context_privacy_guard_on_real_repo(self) -> None:
        aidw = load_aidw(REPO)
        cfg = aidw.load_config()
        if not cfg:
            return
        ctx = aidw.load_context(cfg, aidw.Report(quiet=True))
        res = aidw.privacy_check(ctx, root=REPO)
        self.assertTrue(res["ok"], res.get("errors"))
