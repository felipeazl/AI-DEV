from __future__ import annotations
from support.apply_support import WorktreeSupport
import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from support.apply_support import load_aidw, make_sandbox, run_aidw


class MigrateTest(WorktreeSupport, unittest.TestCase):
    """`aidw.py migrate`: the one-shot migration of the old names (config, context, demand folders and the Codex
    leftovers). A dry run changes nothing, --apply writes, a second run has nothing to do; afterwards everything is
    read by its current name only."""

    def test_migrate(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            wt = self
            # an old config: old core skill name, roles removed in flow v3, no planner and no explorer
            cfg_file = root / "aidw.config.toml"
            text = cfg_file.read_text(encoding="utf-8")
            self.assertNotIn("[agents.planner]", text)
            text += ('\n[agents.orchestrator]\nenabled = true\nskills = [\n  "to-spec",\n  "verificar-premissa",\n'
                     '  "preparar-worktree",\n]\n')
            cfg_file.write_text(text + '\n[agents.api-db]\nenabled = true\n\n[agents.bug-hunter]\nenabled = true\n',
                                encoding="utf-8")
            # an old context: old workflow names, and a workflow file with an old name
            ctx_dir = root / "contexts" / "exemplo"
            toml = ctx_dir / "context.toml"
            toml.write_text(toml.read_text(encoding="utf-8") + '\n[workflows]\nby_type = { "Bug" = "desenvolvimento", '
                            '"Estimate" = "levantamento" }\n', encoding="utf-8")
            (ctx_dir / "workflows").mkdir()
            (ctx_dir / "workflows" / "levantamento.yaml").write_text(
                "name: levantamento\ndescription: Old-name survey of the context.\nsteps:\n"
                "  - id: explore\n    agent: explorer\n", encoding="utf-8")
            # an old demand: Portuguese file names, old steps, the Level column, SEM_ETAPA, prints-ux
            demand = ctx_dir / "demandas" / "us-9"
            demand.mkdir(parents=True)
            (demand / "exploracao-rota.md").write_text(
                "# Exploração\n\n## Q1 onde\n- fato\n\n## Base de conhecimento\n- novo → [[sistema-a]]: rota X — `a.cs:1`\n",
                encoding="utf-8")
            (demand / "plano-us-9.md").write_text(
                "# Plano v1\n\n## Decisões tomadas\n| 1 | Tema | Decisão | usuário, 2026-10-23 |\n\n## Objetivo\nx\n",
                encoding="utf-8")
            (demand / "plano-us-9-v1.md").write_text("## Decisões tomadas\nvelha\n", encoding="utf-8")
            (demand / "plano-testes-us-9.md").write_text("# Plano de testes\n", encoding="utf-8")
            (demand / "triagem-plano-us-9-r1.md").write_text("| ID | Decisão |\n", encoding="utf-8")
            (demand / "aprendizados-us-9.md").write_text("- decisão do Tech Lead → [[sistema-a]]\n", encoding="utf-8")
            (demand / "resumo-us-9.md").write_text("# Resumo\n\n## Conhecimento\n- `sistemas/sistema-a.md` — núcleo\n",
                                                   encoding="utf-8")
            (demand / "metricas.md").write_text(
                "# Métricas\n\n| Data | Agente | Nível | Modelo | Effort | Label | State | Turnos | Duração | Tokens entrada "
                "| Tokens saída | Custo | Limites |\n|---|---|---|---|---|---|---|---|---|---|---|---|---|\n"
                "| 2026-09-28 | revisor | padrao | sonnet | high | plano-r1 | ok | 17 | 278s | 103,974 | — | — | — |\n"
                "\n## Base de conhecimento\n- nunca colhido\n", encoding="utf-8")
            (demand / "metricas-orquestrador.md").write_text("| SEM_ETAPA | 1 | 2s | 3 | 4 | 5 | 6 | — |\n",
                                                             encoding="utf-8")
            (demand / "prints-ux").mkdir()
            (demand / "tarefa-a.md").write_text("old\n", encoding="utf-8")
            (demand / "task-a.md").write_text("new\n", encoding="utf-8")  # both: a conflict, nothing is lost
            (demand / "tarefa-coder-e1.md").write_text(
                "Task: `plano-us-9.md`, delivery E1 (see exploracao-rota.md, prints-ux/a.png); not plano-us-9-v2.md; "
                "tarefa-a.md\n", encoding="utf-8")
            (demand / "demand.json").write_text(json.dumps(
                {"id": "us-9", "context": "exemplo", "status": "active", "step": "TICKETS", "mode": "auto",
                 "history": [{"step": "SPEC", "at": "a"}, {"step": "TICKETS", "at": "b"}], "repos": []}),
                encoding="utf-8")
            # leftovers of an old Codex install: the profile (old mark) and the AiDW group in hooks.json
            home = tmp / "codex-home"
            home.mkdir()
            user_hook = {"hooks": [{"type": "command", "command": "echo my-hook"}]}
            guard = {"matcher": "apply_patch|Bash|mcp__.*",
                     "hooks": [{"type": "command", "command": f'python "{root.as_posix()}/aidw_guard.py"'}]}
            (home / "hooks.json").write_text(json.dumps({"hooks": {"Stop": [user_hook], "PreToolUse": [guard]}}),
                                             encoding="utf-8")
            (home / "aidw.config.toml").write_text("# Gerado por aidw.py install — perfil antigo\n", encoding="utf-8")

            def tree() -> dict[str, bytes]:
                return {p.as_posix(): p.read_bytes() for base in (ctx_dir, home) for p in sorted(base.rglob("*"))
                        if p.is_file()} | {"cfg": cfg_file.read_bytes()}

            before = tree()
            dry = run_aidw(root, "migrate")
            self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
            for line in ("skill verificar-premissa → verify-premise", "skill preparar-worktree → prepare-worktree", "[agents.api-db] removed",
                         "[agents.bug-hunter] removed", "[agents.planner] added", "[agents.explorer] added",
                         "workflow desenvolvimento → development", "workflow levantamento → survey",
                         "levantamento.yaml → survey.yaml", "resumo-us-9.md → summary-us-9.md",
                         "plano-us-9-v1.md → plan-us-9-v1.md", "plano-testes-us-9.md → test-plan-us-9.md",
                         "triagem-plano-us-9-r1.md → triage-plan-us-9-r1.md", "metricas.md → metrics.md",
                         "metricas-orquestrador.md → orchestrator-metrics.md", "prints-ux → ux-screenshots",
                         "step TICKETS → PLAN_APPROVAL", "history step SPEC → PLAN", "session mode removed",
                         "Level column removed", "SEM_ETAPA → NO_STEP", "old AiDW profile removed",
                         "old AiDW hooks removed", "task-a.md already exists", "run `python aidw.py migrate --apply`",
                         "tarefa-coder-e1.md: 3 reference(s) to renamed files updated"):
                self.assertIn(line, dry.stdout)
            self.assertEqual(tree(), before, "a dry run writes nothing")
            self.assertFalse((demand / "ux-screenshots").exists())

            code, done = wt.aidw_json(root, "migrate", "--apply", "--json")
            self.assertEqual((code, done["apply"], done["ok"]), (1, True, False), done)
            self.assertIn("conflicts", done["error"])
            self.assertEqual(tree(), before, "a conflict blocks every write, including the config")
            self.assertFalse((root / "aidw.config.toml.before-migrate.bak").exists())

            (demand / "tarefa-a.md").unlink()
            old_config = cfg_file.read_text(encoding="utf-8")
            code, done = wt.aidw_json(root, "migrate", "--apply", "--json")
            self.assertEqual((code, done["apply"], done["ok"]), (0, True, True), done)
            backup = root / "aidw.config.toml.before-migrate.bak"
            self.assertEqual(backup.read_text(encoding="utf-8"), old_config,
                             "the config before removed role blocks remains recoverable")
            aidw = load_aidw(root)
            cfg = aidw.load_config()
            self.assertNotIn("api-db", cfg["agents"])
            self.assertEqual(cfg["agents"]["orchestrator"]["skills"], ["to-spec", "verify-premise", "prepare-worktree"])
            self.assertIn("verify-premise", cfg["agents"]["planner"]["skills"], "the planner comes with the default")
            rep = aidw.Report(quiet=True)
            b = aidw.build(cfg, aidw.load_catalog(), rep)
            self.assertEqual(rep.errors, [])
            self.assertEqual(b["resolved"]["explorer"]["model"]["key"], "haiku")
            self.assertEqual(b["resolved"]["planner"]["model"]["key"], "sonnet")
            self.assertEqual(b["resolved"]["planner"]["effort"], "high")
            orq = b["orchestrator_md"]
            self.assertIn("the `explorer` agent", orq)
            self.assertIn("route --role <role>", orq, "per-delegation routing table in the prompt")
            self.assertIn("- Bug → `development`", orq)
            self.assertIn("- Estimate → `survey`", orq)
            self.assertIn("Old-name survey of the context.", orq, "the renamed context file replaces the core one")
            self.assertFalse((ctx_dir / "workflows" / "levantamento.yaml").exists())
            state = json.loads((demand / "demand.json").read_text(encoding="utf-8"))
            self.assertEqual((state["step"], [h["step"] for h in state["history"]], "mode" in state),
                             ("PLAN_APPROVAL", ["PLAN", "PLAN_APPROVAL"], False))
            metrics = (demand / "metrics.md").read_text(encoding="utf-8")
            self.assertIn("| Data | Agente | Modelo | Effort |", metrics)
            self.assertIn("| 2026-09-28 | revisor | sonnet | high | plano-r1 | ok | 17 | 278s | 103,974 |", metrics)
            self.assertIn("|---|---|---|---|---|---|---|---|---|---|---|---|\n", metrics)
            self.assertIn("| NO_STEP | 1 |", (demand / "orchestrator-metrics.md").read_text(encoding="utf-8"))
            self.assertTrue((demand / "ux-screenshots").is_dir())
            self.assertEqual((demand / "task-coder-e1.md").read_text(encoding="utf-8"),
                             "Task: `plan-us-9.md`, delivery E1 (see exploration-rota.md, ux-screenshots/a.png); not "
                             "plano-us-9-v2.md; tarefa-a.md\n", "only the exact names of what was renamed change")
            self.assertFalse((demand / "tarefa-a.md").exists(), "the settled old name is gone")
            self.assertEqual((demand / "task-a.md").read_text(), "new\n")
            self.assertFalse((home / "aidw.config.toml").exists(), "the old AiDW profile goes (old Portuguese mark)")
            self.assertEqual(json.loads((home / "hooks.json").read_text(encoding="utf-8")),
                             {"hooks": {"Stop": [user_hook]}}, "only the AiDW group goes; the user's hook stays")

            code, again = wt.aidw_json(root, "migrate", "--json")
            self.assertEqual(again["changes"], [], "idempotent after every conflict is settled")
            self.assertIn("nothing to migrate", run_aidw(root, "migrate").stdout)

            # after the migration, the demand is read by the current names
            out = run_aidw(root, "kb", "collect", "us-9")
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            text = (demand / "collect-us-9.md").read_text(encoding="utf-8")
            for expected in ("## exploration-rota.md", "rota X", "usuário, 2026-10-23", "decisão do Tech Lead",
                             "(notes cited by the summary)", "núcleo"):
                self.assertIn(expected, text)
            for absent in ("## Q1", "velha", "nunca colhido"):
                self.assertNotIn(absent, text)
            self.assertEqual(aidw.artifact_kind("test-plan-us-1.md"), "test-plan-")
            self.assertEqual(aidw.artifact_kind("plan-us-1.md"), "plan-")
            self.assertIsNone(aidw.artifact_kind("plano-us-1.md"), "old names are not read any more")
            self.assertTrue(aidw.is_generated("<!-- Gerado por aidw.py apply -->"), "the old mark is still cleaned up")
            cat = aidw.load_catalog()
            self.assertEqual(aidw.equivalent_model(cat, "opus", "codex"), aidw.tier_model(cat, "codex", "top"))
            self.assertEqual(aidw.equivalent_model(cat, "haiku", "codex"), aidw.tier_model(cat, "codex", "fast"))
            self.assertEqual(aidw.equivalent_model(cat, "sonnet", "claude"), "sonnet")


class PluginMigrationTest(unittest.TestCase):
    """install replaces an old plugin (e.g. `aidw-<context>`) with `aidw`, with the CLI simulated."""

    def test_migrates_old_plugin(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            home = tmp / "claude-home"
            home.mkdir()
            old_env = os.environ.get("CLAUDE_CONFIG_DIR")
            os.environ["CLAUDE_CONFIG_DIR"] = str(home)
            try:
                aidw = load_aidw(root)
            finally:
                if old_env is None:
                    os.environ.pop("CLAUDE_CONFIG_DIR")
                else:
                    os.environ["CLAUDE_CONFIG_DIR"] = old_env
            (root / ".aidw").mkdir(exist_ok=True)
            (root / ".aidw" / "install-manifest.json").write_text(json.dumps(
                {"plugin": "aidw-exemplo", "plugins": ["aidw-exemplo@aidw-local"], "marketplace": "aidw-local",
                 "files": {}, "settings": {}, "mcp_added": [], "cli": True}), encoding="utf-8")
            calls: list[list[str]] = []
            with mock.patch.dict(aidw.install.__globals__, {
                "claude_cli": lambda args, rep, dry: calls.append(args) or True,
                "installed_plugins": lambda: {"aidw-exemplo@aidw-local": "1.0.0"},
                "known_marketplaces": lambda: {"aidw-local"},
                "user_mcp_servers": lambda: {},
            }), contextlib.redirect_stdout(io.StringIO()):
                ok = aidw.install(aidw.load_config(), aidw.load_catalog(), dry=False, force=False, skip_cli=False)
            self.assertTrue(ok)
            self.assertIn(["plugin", "uninstall", "aidw-exemplo@aidw-local"], calls)
            self.assertIn(["plugin", "install", "aidw@aidw-local"], calls)
            self.assertIn(["plugin", "install", "aidw-mods@aidw-local"], calls, "the mods go along")
            manifest = json.loads((root / ".aidw" / "install-manifest.json").read_text(encoding="utf-8"))
            self.assertEqual((manifest["plugins"], manifest["context"]),
                             (["aidw-mods@aidw-local", "aidw@aidw-local"], "exemplo"), "aidw comes last")
