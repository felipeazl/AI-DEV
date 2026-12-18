"""Reference tests of what AiDW generates (F0 of plan v3; plan v4 F2: the installed plugin, not a project mode).

Each scenario copies the AiDW sources into a temporary folder, writes an aidw.config.toml, runs `install` (the Claude
plugin, the Codex global install) or, for the headless executor, `apply`, and compares the generated files with
tests/golden/<scenario>/. The reference only changes on purpose:

    python -m unittest discover -s tests -v          # runs
    python tests/test_apply.py --update              # rewrites the references (review the diff in git)

The references are generated on Windows (paths, junctions and npx's `cmd /c` depend on the OS); on another OS the
reference tests are skipped.
"""
from __future__ import annotations

import argparse
import contextlib
import difflib
import hashlib
import io
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path

# ignore_cleanup_errors: doctor runs `claude mcp list`, which may leave MCP servers holding the temporary folder on
# Windows; the folder is disposable.
REPO = Path(__file__).resolve().parent.parent
TESTS = REPO / "tests"
GOLDEN = TESTS / "golden"
FIXTURE_CONTEXT = TESTS / "fixtures" / "contexts" / "exemplo"
SOURCES = ["aidw.py", "aidw_guard.py", "config", "agents", "skills", "orchestrator", "workflows"]
# Everything apply/install may generate under the root. The old project mode's files stay listed so the reference
# proves they are no longer written.
GENERATED = ["CLAUDE.md", "AGENTS.md", ".mcp.json", ".aidw", ".claude", ".codex", ".agents"]
# What install writes outside the root (the sandbox's homes, next to it), per scenario command.
OUTSIDE = {"claude": ["claude-home/settings.json"], "codex": ["codex-home/agents", "agents-skills"]}
SKIPPED = ()
UPDATE = os.environ.get("AIDW_UPDATE_GOLDEN") == "1"

# name: (provider, delegation, context). Native → `install`; headless → `apply` (the executor's inputs).
SCENARIOS = {
    "claude-native-contexto": ("claude", "native", "exemplo"),
    "claude-headless-sem-contexto": ("claude", "headless", ""),
    "codex-native-contexto": ("codex", "native", "exemplo"),
}


def load_aidw(root: Path):
    spec = importlib.util.spec_from_file_location(f"aidw_{root.name}", root / "aidw.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_sandbox(tmp: Path, provider: str, mode: str, context: str, copy_context: bool = True) -> Path:
    root = tmp / "aidw"
    root.mkdir()
    for name in SOURCES:
        src = REPO / name
        if src.is_dir():
            shutil.copytree(src, root / name, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(src, root / name)
    if context and copy_context:
        shutil.copytree(FIXTURE_CONTEXT, root / "contexts" / context)
    aidw = load_aidw(root)
    cfg = aidw.default_config(provider)
    cfg["delegation"]["mode"] = mode
    cfg["context"]["active"] = context
    cfg["worktree"]["root"] = (tmp / "wt").as_posix()  # never the machine's real root
    (root / "aidw.config.toml").write_text(aidw.render_config(cfg), encoding="utf-8", newline="\n")
    aidw.save_config_state(cfg)  # the active context lives in state/config.json
    return root


def run_aidw(root: Path, *args: str, env_extra: dict | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "CODEX_HOME": str(root.parent / "codex-home"), "PYTHONIOENCODING": "utf-8",
           "CLAUDE_CONFIG_DIR": str(root.parent / "claude-home"),  # never the real ~/.claude
           "AIDW_CODEX_SKILLS_DIR": str(root.parent / "agents-skills"),
           "GEMINI_HOME": str(root.parent / "gemini-home"),
           "AIDW_GEMINI_EXTENSIONS_DIR": str(root.parent / "gemini-extensions")}
    for k in ("T3_ACP_MCP_CALL", "T3_ACP_MCP_NODE", "T3_ACP_MCP_ENTRYPOINT", "T3_ACP_MCP_ENDPOINT",
              "T3_ACP_MCP_AUTHORIZATION"):
        env.pop(k, None)
    for k, v in (env_extra or {}).items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    return subprocess.run([sys.executable, str(root / "aidw.py"), *args], cwd=root, env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


def normalize(text: str, root: Path) -> str:
    """Replaces the temporary folder's path with <ROOT> (and the folder above it, where the test's worktree root
    lives, with <TMP>) in every spelling apply uses."""
    for path, mark in ((root.resolve(), "<ROOT>"), (root.resolve().parent, "<TMP>")):
        win = str(path)
        gitbash = "/" + win[0].lower() + win[2:].replace("\\", "/")  # C:\x → /c/x (install's Git Bash forms)
        for form in (json.dumps(win)[1:-1], win, win.replace("\\", "/"), json.dumps(win.lower())[1:-1],
                     win.lower(), win.lower().replace("\\", "/"), gitbash):
            text = text.replace(form, mark)
    return text


def is_link(p: Path) -> bool:
    return p.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(p))


def snapshot(root: Path, outside: tuple[str, ...] = ()) -> dict[str, str]:
    """{relative path: normalized content}. Links become `-> <relative target>`. `outside`: paths relative to the
    folder above the root (the sandbox's homes), keyed `outside/<path>`. The manifest's hashes and the plugin versions
    (content hashes over paths of this machine) become placeholders."""
    files: dict[str, str] = {}

    def add(p: Path, key: str) -> None:
        if is_link(p):
            target = Path(os.path.realpath(p)).resolve()
            files[key + ".link"] = "-> " + target.relative_to(root.resolve()).as_posix() + "\n"
        elif p.is_dir():
            for child in sorted(p.iterdir()):
                add(child, f"{key}/{child.name}")
        elif not key.startswith(SKIPPED):
            files[key] = normalize(p.read_text(encoding="utf-8"), root)

    for name in GENERATED:
        if (root / name).exists() or is_link(root / name):
            add(root / name, name)
    for name in outside:
        if (root.parent / name).exists():
            add(root.parent / name, f"outside/{name}")
    manifest = ".aidw/install-manifest.json"
    if manifest in files:
        data = json.loads(files[manifest])
        data["files"] = {k: "<sha>" for k in data.get("files", {})}
        if "codex" in data:
            data["codex"]["files"] = {k: "<sha>" for k in data["codex"].get("files", {})}
        files[manifest] = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    version = re.compile(r"\b(\d+\.\d+\.\d+)-[0-9a-f]{10}\b")
    return {k: version.sub(r"\1-<hash>", v) for k, v in files.items()}


def read_golden(name: str) -> dict[str, str]:
    base = GOLDEN / name
    if not base.is_dir():
        return {}
    return {p.relative_to(base).as_posix(): p.read_text(encoding="utf-8")
            for p in sorted(base.rglob("*")) if p.is_file()}


def write_golden(name: str, files: dict[str, str]) -> None:
    base = GOLDEN / name
    if base.exists():
        shutil.rmtree(base)
    for key, content in files.items():
        path = base / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")


def diff_report(expected: dict[str, str], actual: dict[str, str], limit: int = 60) -> str:
    out = []
    for key in sorted(set(expected) - set(actual)):
        out.append(f"- missing: {key}")
    for key in sorted(set(actual) - set(expected)):
        out.append(f"+ new:     {key}")
    for key in sorted(set(expected) & set(actual)):
        if expected[key] != actual[key]:
            out.append(f"~ changed: {key}")
            out += list(difflib.unified_diff(expected[key].splitlines(), actual[key].splitlines(),
                                             "reference", "generated", lineterm="", n=1))[:limit]
    return "\n".join(out)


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
            b = aidw.build(aidw.load_config(), aidw.load_catalog(), rep)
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
            self.assertIsNone(aidw.build(aidw.load_config(), aidw.load_catalog(), rep))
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


class MigrateTest(unittest.TestCase):
    """`aidw.py migrate`: the one-shot migration of the old names (config, context, demand folders and the Codex
    leftovers). A dry run changes nothing, --apply writes, a second run has nothing to do; afterwards everything is
    read by its current name only."""

    def test_migrate(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            wt = WorktreeTest()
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


class LanguageTest(unittest.TestCase):
    """[ui] language (default English) is the language the orchestrator talks in; a context's `language` (inheriting
    it) is the language of the demand artifacts and the agents' reports. File names are always English."""

    def build(self, root: Path) -> tuple[object, dict]:
        aidw = load_aidw(root)
        rep = aidw.Report(quiet=True)
        b = aidw.build(aidw.load_config(), aidw.load_catalog(), rep)
        self.assertEqual(rep.errors, [])
        return aidw, b

    def test_default_and_propagation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            cfg_file = root / "aidw.config.toml"
            self.assertIn('[ui]', cfg_file.read_text(encoding="utf-8"))
            self.assertIn('language = "en"', cfg_file.read_text(encoding="utf-8"))
            # a config from before the setting (no [ui]) defaults to English
            cfg_file.write_text(re.sub(r"\[ui\]\n(?:#[^\n]*\n)*language = \"en\"\n", "",
                                       cfg_file.read_text(encoding="utf-8")), encoding="utf-8")
            self.assertNotIn("[ui]", cfg_file.read_text(encoding="utf-8"))
            aidw, b = self.build(root)
            self.assertEqual(aidw.load_config()["ui"]["language"], "en")
            self.assertIn("talk to the user in English (`en`). Write demand artifacts' content", b["orchestrator_md"])
            self.assertIn("in English (`en`); file names stay in English", b["orchestrator_md"])
            for g in b["agents"].values():
                self.assertIn("- Language: write your reports in English (`en`)", g["prompt"])

            cfg_file.write_text(cfg_file.read_text(encoding="utf-8") + '\n[ui]\nlanguage = "pt-BR"\n', encoding="utf-8")
            aidw, b = self.build(root)
            self.assertIn("talk to the user in Portuguese (Brazil) (`pt-BR`)", b["orchestrator_md"])
            self.assertIn("task files) in Portuguese (Brazil) (`pt-BR`)", b["orchestrator_md"],
                          "the context without `language` inherits the UI language")
            plug = aidw.build_plugin(aidw.load_config(), aidw.load_catalog(), aidw.Report(quiet=True))
            for mode in ("exit", "diff"):
                self.assertIn("Portuguese (Brazil)", plug["files"][f"plugins/aidw/skills/aidw/modes/{mode}.md"].decode("utf-8"))
            go = plug["files"]["plugins/aidw/skills/aidw/SKILL.md"].decode("utf-8")
            self.assertIn("talk to the user in Portuguese (Brazil)", go)
            show = run_aidw(root, "status", "--agents")
            self.assertIn("Language: UI Portuguese (Brazil) (`pt-BR`); demand artifacts Portuguese (Brazil) (`pt-BR`) "
                          "(inherited from the UI)", show.stdout)

    def test_context_language(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            toml = root / "contexts" / "exemplo" / "context.toml"
            toml.write_text(toml.read_text(encoding="utf-8").replace(
                'description = "', 'language = "es"\ndescription = "', 1), encoding="utf-8")
            aidw, b = self.build(root)
            self.assertIn("talk to the user in English (`en`)", b["orchestrator_md"])
            self.assertIn("task files) in Spanish (`es`)", b["orchestrator_md"])
            self.assertIn("write your reports in Spanish (`es`)", b["agents"]["coder"]["prompt"])
            (Path(tmp) / "codex").mkdir()
            codex = make_sandbox(Path(tmp).resolve() / "codex", "codex", "native", "exemplo")
            toml = codex / "contexts" / "exemplo" / "context.toml"
            toml.write_text(toml.read_text(encoding="utf-8").replace(
                'description = "', 'language = "es"\ndescription = "', 1), encoding="utf-8")
            self.assertEqual(run_aidw(codex, "install", "--provider", "codex").returncode, 0)
            role = next((codex.parent / "codex-home" / "agents").glob("aidw-*.toml")).read_text(encoding="utf-8")
            self.assertIn("write your reports in Spanish", role, "Codex agent definitions too")

            # context create: the AiDW language by default, or --language; an invalid tag is refused
            cfg_file = root / "aidw.config.toml"
            cfg_file.write_text(cfg_file.read_text(encoding="utf-8").replace('language = "en"', 'language = "pt-BR"'),
                                encoding="utf-8")
            wt = WorktreeTest()
            code, made = wt.aidw_json(root, "context", "create", "herda", "--json")
            self.assertEqual(code, 0, made)
            self.assertIn('language = "pt-BR"', (root / "contexts" / "herda" / "context.toml").read_text(encoding="utf-8"))
            code, made = wt.aidw_json(root, "context", "create", "outro", "--language", "fr", "--json")
            self.assertEqual(code, 0, made)
            self.assertIn('language = "fr"', (root / "contexts" / "outro" / "context.toml").read_text(encoding="utf-8"))
            code, bad = wt.aidw_json(root, "context", "create", "ruim", "--language", "not a tag", "--json")
            self.assertEqual(code, 1, bad)

    def test_configure_defaults_language(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "")
            proc = run_aidw(root, "configure", "--defaults", "--language", "pt-BR")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn('language = "pt-BR"', (root / "aidw.config.toml").read_text(encoding="utf-8"))
            self.assertEqual(run_aidw(root, "configure", "--defaults", "--language", "x y").returncode, 1)


class InstallTest(unittest.TestCase):
    """install/uninstall in Claude (without the CLI): generated plugin, merge of the user's settings, idempotence,
    conflict with a hand-edited file and removal of only what AiDW added."""

    USER_SETTINGS = {"theme": "dark", "permissions": {"allow": ["Bash(git *)", "Bash(ls *)"]},
                     "env": {"MCP_TIMEOUT": "123"}}

    def marketplace(self, root: Path) -> dict[str, bytes]:
        base = root / ".aidw" / "marketplace"
        return {p.relative_to(base).as_posix(): p.read_bytes() for p in base.rglob("*") if p.is_file()}

    def test_install_uninstall(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            settings = root.parent / "claude-home" / "settings.json"
            settings.parent.mkdir()
            original = json.dumps(self.USER_SETTINGS, indent=2) + "\n"
            settings.write_text(original, encoding="utf-8")

            proc = run_aidw(root, "install", "--skip-cli")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            files = self.marketplace(root)
            base = "plugins/aidw"
            self.assertIn(".claude-plugin/marketplace.json", files)
            self.assertIn(f"{base}/agents/coder.md", files)
            self.assertIn(f"{base}/skills/skill-exemplo/SKILL.md", files)
            orq = files[f"{base}/skills/aidw/SKILL.md"].decode("utf-8")
            go = files[f"{base}/skills/aidw/modes/go.md"].decode("utf-8")
            self.assertIn("disable-model-invocation: true", orq)
            self.assertIn("`aidw:coder", go, "effort table with the plugin name")
            self.assertIn(f'python "{root.as_posix()}/aidw.py" record', orq, "aidw.py by absolute path")
            self.assertIn(f"{(root / '.aidw' / 'marketplace' / base / 'reference').as_posix()}/etapa.md", go)
            self.assertIn("[AiDW]", files[f"{base}/agents/coder.md"].decode("utf-8"))
            exemplo = files[f"{base}/skills/skill-exemplo/SKILL.md"].decode("utf-8")
            self.assertIn("[AiDW]", exemplo)
            self.assertIn("\nuser-invocable: false\n---", exemplo, "flow skill out of the / menu")
            done = files[f"{base}/skills/done/SKILL.md"].decode("utf-8")
            self.assertIn("disable-model-invocation: true", done, "/aidw:done only when the user calls it")
            self.assertNotIn("user-invocable", done, "a command of its own: stays in the / menu")
            for mode_skill in ("knowledge", "context", "suporte-exemplo"):  # modes of /aidw, out of the / menu
                self.assertIn("\nuser-invocable: false\n", files[f"{base}/skills/{mode_skill}/SKILL.md"].decode("utf-8"))
            self.assertEqual(sorted(k.split("/")[3] for k in files if k.startswith(f"{base}/skills/")
                                    and k.endswith("/SKILL.md") and "user-invocable: false"
                                    not in files[k].decode("utf-8")), ["aidw", "done", "list"],
                             "the / menu: /aidw, /aidw:list and /aidw:done")
            self.assertIn(f'python "{root.as_posix()}/aidw.py" context check', done)
            self.assertIn("aidw.py\" session unbind", done, "done takes the session out of the mode without the hook")
            self.assertIn("session unbind", files[f"{base}/skills/aidw/modes/exit.md"].decode("utf-8"))
            self.assertNotIn("user-invocable", orq)
            self.assertIn("session bind --mode <mode>", orq, "the router turns the mode on without the hook")
            self.assertIn("`/aidw suporte-exemplo <número do chamado>`", orq, "a context's mode is offered")
            self.assertNotIn("aidw: admin", done)
            data = json.loads(settings.read_text(encoding="utf-8"))
            self.assertEqual(data["theme"], "dark")
            self.assertIn("Bash(rm -rf *)", data["permissions"]["deny"])
            self.assertIn("Bash(git commit *)", data["permissions"]["ask"])
            for sub in ("record *", "demand *", "worktree *", "project *", "context *"):
                self.assertIn(f'PowerShell(python "{root.as_posix()}/aidw.py" {sub})', data["permissions"]["allow"])
            self.assertEqual(data["env"]["MCP_TIMEOUT"], "123", "the user's value wins")

            before = (self.marketplace(root), settings.read_text(encoding="utf-8"))
            again = run_aidw(root, "install", "--skip-cli")
            self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
            self.assertEqual((self.marketplace(root), settings.read_text(encoding="utf-8")), before,
                             "install is not idempotent")

            edited = root / ".aidw" / "marketplace" / base / "agents" / "coder.md"
            edited.write_text("edited by hand\n", encoding="utf-8")
            conflict = run_aidw(root, "install", "--skip-cli")
            self.assertEqual(conflict.returncode, 1)
            self.assertIn("changed outside AiDW", conflict.stdout)
            self.assertEqual(run_aidw(root, "install", "--skip-cli", "--force").returncode, 0)

            gone = run_aidw(root, "uninstall", "--skip-cli")
            self.assertEqual(gone.returncode, 0, gone.stdout + gone.stderr)
            self.assertEqual(json.loads(settings.read_text(encoding="utf-8")), self.USER_SETTINGS,
                             "uninstall must give the user's settings back as they were")
            self.assertFalse((root / ".aidw" / "marketplace").exists())
            self.assertFalse((root / ".aidw" / "install-manifest.json").exists())

    def sandbox_with_settings(self, tmp: str, mode: str = "native") -> tuple[Path, Path]:
        root = make_sandbox(Path(tmp).resolve(), "claude", mode, "exemplo")
        settings = root.parent / "claude-home" / "settings.json"
        settings.parent.mkdir()
        settings.write_text(json.dumps(self.USER_SETTINGS, indent=2) + "\n", encoding="utf-8")
        return root, settings

    def test_cli_failure_keeps_the_rules_owner(self) -> None:
        """R1-01: the CLI fails after the settings are written; the manifest already records what is AiDW's."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root, settings = self.sandbox_with_settings(tmp)
            no_claude = {"PATH": os.pathsep.join([os.path.dirname(sys.executable),
                                                  os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")])}
            proc = run_aidw(root, "install", env_extra=no_claude)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            manifest = json.loads((root / ".aidw" / "install-manifest.json").read_text(encoding="utf-8"))
            self.assertFalse(manifest["cli_done"])
            self.assertIn("Bash(rm -rf *)", manifest["settings"]["deny"])
            self.assertIn("Bash(rm -rf *)", json.loads(settings.read_text(encoding="utf-8"))["permissions"]["deny"])
            gone = run_aidw(root, "uninstall", "--skip-cli")
            self.assertEqual(gone.returncode, 0, gone.stdout + gone.stderr)
            self.assertEqual(json.loads(settings.read_text(encoding="utf-8")), self.USER_SETTINGS)

    def test_headless_refused(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root, _ = self.sandbox_with_settings(tmp, mode="headless")
            proc = run_aidw(root, "install", "--skip-cli")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("native subagents", proc.stdout)

    def test_uninstall_without_manifest_warns(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root, _ = self.sandbox_with_settings(tmp)
            self.assertEqual(run_aidw(root, "install", "--skip-cli").returncode, 0)
            (root / ".aidw" / "install-manifest.json").unlink()
            proc = run_aidw(root, "uninstall", "--skip-cli")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("manifest missing", proc.stdout)


def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                           *args], capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


class WorktreeTest(unittest.TestCase):
    """worktree create/list/inspect/remove/cleanup, project detect, the WorktreeCreate hook and the guard."""

    def make_repo(self, tmp: Path) -> Path:
        repo = tmp / "repos" / "Aplicação"  # accent in the path: the hook has to read stdin as UTF-8
        repo.mkdir(parents=True)
        git(repo, "init", "-q", "-b", "main")
        (repo / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
        (repo / "app.txt").write_text("v1\n", encoding="utf-8")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "initial")
        (repo / "node_modules" / "lib").mkdir(parents=True)
        (repo / "node_modules" / "lib" / "index.js").write_text("// dependency\n", encoding="utf-8")
        return repo

    def aidw_json(self, root: Path, *args: str, stdin: str | None = None,
                  env_extra: dict | None = None) -> tuple[int, dict | str]:
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "CLAUDE_CONFIG_DIR": str(root.parent / "claude-home"),
               "CODEX_HOME": str(root.parent / "codex-home"), "AIDW_CODEX_SKILLS_DIR": str(root.parent / "agents-skills")}
        for k in ("T3_ACP_MCP_CALL", "T3_ACP_MCP_NODE", "T3_ACP_MCP_ENTRYPOINT", "T3_ACP_MCP_ENDPOINT",
                  "T3_ACP_MCP_AUTHORIZATION"):
            env.pop(k, None)
        for k, v in (env_extra or {}).items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
        proc = subprocess.run([sys.executable, str(root / "aidw.py"), *args], cwd=root, env=env, input=stdin,
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        try:
            return proc.returncode, json.loads(proc.stdout)
        except json.JSONDecodeError:
            return proc.returncode, proc.stdout + proc.stderr

    def guard(self, root: Path, payload: dict) -> str:
        # like Claude Code: UTF-8 JSON without escaping the accents
        proc = subprocess.run([sys.executable, str(root / "aidw_guard.py")],
                              input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                              capture_output=True, timeout=30)
        proc.stdout = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def test_worktree_cycle(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            repo = self.make_repo(tmp)

            code, wt = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-1",
                                      "--slug", "Slug test", "--json")
            self.assertEqual(code, 0, wt)
            path = Path(wt["path"])
            self.assertEqual(path, tmp / "wt" / "us-1" / "Aplicação")
            self.assertEqual(wt["branch"], "feature/1-slug-test")
            self.assertEqual(wt["base"], "main")
            self.assertEqual(wt["links"], ["node_modules"])
            self.assertTrue((path / "node_modules" / "lib" / "index.js").is_file())
            demand = json.loads((root / "contexts" / "exemplo" / "demandas" / "us-1" / "demand.json").read_text(encoding="utf-8"))
            self.assertEqual(demand["repos"][0]["branch"], "feature/1-slug-test")

            code, again = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-1", "--json")
            self.assertEqual((code, again["created"], again["path"]), (0, False, wt["path"]), "create is not idempotent")

            code, det = self.aidw_json(root, "project", "detect", "--path", str(path), "--json")
            self.assertEqual((det["demand"], det["is_worktree"], det["name"]), ("us-1", True, "Aplicação"))

            code, hook = self.aidw_json(root, "worktree", "hook-create",
                                        stdin=json.dumps({"name": "us-1", "cwd": str(tmp)}))
            self.assertEqual((code, hook.strip() if isinstance(hook, str) else hook), (0, str(path)))

            coder = {"hook_event_name": "PreToolUse", "agent_type": "aidw:coder-low", "tool_name": "Write",
                     "cwd": str(repo)}
            self.assertIn('"deny"', self.guard(root, {**coder, "tool_input": {"file_path": str(repo / "app.txt")}}))
            self.assertEqual(self.guard(root, {**coder, "tool_input": {"file_path": str(path / "app.txt")}}), "")
            old_name = {**coder, "agent_type": "aidw:codificador-low"}
            self.assertIn('"deny"', self.guard(root, {**old_name, "tool_input": {"file_path": str(repo / "app.txt")}}),
                          "an agent with the old default name is still an AiDW agent")
            nested = repo / "contexts" / "ctx"
            (nested / ".git").mkdir(parents=True)
            self.assertEqual(self.guard(root, {**coder, "tool_input": {"file_path": str(nested / "demandas" / "x.md")}}), "",
                             "another git repository nested in the repo is not its working copy")
            self.assertIn('"deny"', self.guard(root, {**coder, "tool_input": {"file_path": str(repo / "contexts" / "x.md")}}))
            codex = {"hook_event_name": "PreToolUse", "agent_type": "aidw-coder", "tool_name": "apply_patch",
                     "cwd": str(repo)}
            patch = lambda f: "*** Begin Patch\n*** Update File: " + f + "\n@@\n-v1\n+v2\n*** End Patch"  # noqa: E731
            self.assertIn('"deny"', self.guard(root, {**codex, "tool_input": {"command": patch("app.txt")}}),
                          "the patch's relative path, resolved by the cwd (main working copy)")
            self.assertEqual(self.guard(root, {**codex, "tool_input": {"command": patch(str(path / "app.txt"))}}), "")
            self.assertEqual(self.guard(root, {"hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": str(repo),
                                               "tool_input": {"file_path": str(repo / "app.txt")}}), "",
                             "the main conversation has no rule")
            self.assertEqual(self.guard(root, {"hook_event_name": "PreToolUse", "agent_type": "Explore", "tool_name": "Write",
                                               "tool_input": {"file_path": str(repo / "app.txt")}}), "")

            commit = {"hook_event_name": "PreToolUse", "tool_name": "PowerShell", "cwd": str(tmp),
                      "tool_input": {"command": f'git -C "{path}" add -A && git -C "{path}" commit -m x'}}
            (path / "Mock.cs").write_text("// AIDW-TEST A1\n", encoding="utf-8")
            self.assertIn("AIDW-TEST", self.guard(root, commit), "commit with a test adjustment in the worktree")
            self.assertEqual(self.guard(root, {**commit, "tool_input": {"command": f'git -C "{path}" status'}}), "")
            (path / "Mock.cs").write_text("// AIDW-TESTE A1\n", encoding="utf-8")
            self.assertIn("AIDW-TEST", self.guard(root, commit), "the old mark is still caught")
            (path / "Mock.cs").unlink()
            self.assertEqual(self.guard(root, commit), "", "without the mark, the commit goes to the permission prompt")

            (path / "app.txt").write_text("v2\n", encoding="utf-8")
            code, err = self.aidw_json(root, "worktree", "remove", "us-1", "--json")
            self.assertEqual(code, 1)
            self.assertIn("uncommitted", err["error"])
            git(path, "commit", "-q", "-am", "change")
            code, err = self.aidw_json(root, "worktree", "remove", "us-1", "--json")
            self.assertEqual(code, 1)
            self.assertIn("unpublished", err["error"])
            git(path, "reset", "-q", "--keep", "main")  # drops the test commit (disposable worktree)
            code, done = self.aidw_json(root, "worktree", "remove", "us-1", "--json")
            self.assertEqual(code, 0, done)
            self.assertFalse(path.exists())
            self.assertTrue((repo / "node_modules" / "lib" / "index.js").is_file(), "the junction must not delete the source")
            self.assertIn("feature/1-slug-test", git(repo, "branch"), "the branch is kept")

            code, wt2 = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-2", "--json")
            self.assertEqual(code, 0, wt2)
            os.rmdir(Path(wt2["path"]) / "node_modules")  # removes only the junction
            shutil.rmtree(wt2["path"])
            code, clean = self.aidw_json(root, "worktree", "cleanup", "--json")
            self.assertEqual(clean["removed_from_registry"], [wt2["path"]])
            code, listed = self.aidw_json(root, "worktree", "list", "--json")
            self.assertEqual(listed["worktrees"], [])

    def test_pr_worktree(self) -> None:
        """`worktree create --pr`: worktree detached at the PR merged into the target (refs/pull/<n>/merge), diff in
        the demand folder, update when the author changes the PR (only what changed) and removal without a branch."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            origin = tmp / "origin"
            origin.mkdir()
            git(origin, "init", "-q", "-b", "main")
            (origin / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
            (origin / "app.txt").write_text("v1\n", encoding="utf-8")
            git(origin, "add", ".")
            git(origin, "commit", "-q", "-m", "initial")

            def publish_pr(content: str) -> None:  # the server builds the PR's merge with the target
                git(origin, "checkout", "-q", "-B", "feature/author")
                (origin / "app.txt").write_text(content, encoding="utf-8")
                git(origin, "commit", "-q", "-am", f"author: {content.strip()}")
                git(origin, "checkout", "-q", "--detach", "main")
                git(origin, "merge", "-q", "--no-ff", "-m", "PR merge", "feature/author")
                git(origin, "update-ref", "refs/pull/1/merge", "HEAD")
                git(origin, "checkout", "-q", "main")

            publish_pr("v2\n")
            repo = tmp / "repos" / "Aplicação"
            repo.parent.mkdir(parents=True)
            subprocess.run(["git", "clone", "-q", str(origin), str(repo)], check=True, capture_output=True)
            (repo / "node_modules" / "lib").mkdir(parents=True)
            (repo / "node_modules" / "lib" / "index.js").write_text("// dependency\n", encoding="utf-8")
            folder = root / "contexts" / "exemplo" / "demandas" / "us-7"

            code, err = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-7",
                                       "--pr", "9", "--json")
            self.assertEqual(code, 1)
            self.assertIn("refs/pull/9/merge", err["error"])

            code, wt = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-7",
                                      "--pr", "1", "--json")
            self.assertEqual(code, 0, wt)
            path = Path(wt["path"])
            self.assertEqual((wt["branch"], wt["pr"]), ("pr/1", "1"))
            self.assertEqual(git(path, "rev-parse", "--abbrev-ref", "HEAD").strip(), "HEAD", "detached, no branch")
            self.assertEqual((path / "app.txt").read_text(encoding="utf-8"), "v2\n")
            self.assertTrue((path / "node_modules" / "lib" / "index.js").is_file())
            self.assertNotIn("feature/", git(repo, "branch"), "no local branch is created")
            diff = (folder / "diff-pr1-Aplicação.patch").read_text(encoding="utf-8")
            self.assertIn("+v2", diff)
            self.assertEqual(json.loads((folder / "demand.json").read_text(encoding="utf-8"))["repos"][0]["pr"], "1")

            code, same = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-7",
                                        "--pr", "1", "--json")
            self.assertEqual((code, same["updated"]), (0, False))
            code, other = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-7", "--json")
            self.assertEqual(code, 1, "the demand already has the PR in that repository")

            publish_pr("v3\n")
            code, upd = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-7",
                                       "--pr", "1", "--json")
            self.assertEqual((code, upd["updated"], upd["round"]), (0, True, 2), upd)
            self.assertEqual((path / "app.txt").read_text(encoding="utf-8"), "v3\n")
            incremental = (folder / "diff-pr1-Aplicação-r2.patch").read_text(encoding="utf-8")
            self.assertIn("-v2", incremental)
            self.assertIn("+v3", incremental)
            self.assertIn("+v3", (folder / "diff-pr1-Aplicação.patch").read_text(encoding="utf-8"))

            code, done = self.aidw_json(root, "worktree", "remove", "us-7", "--json")
            self.assertEqual(code, 0, done)
            self.assertFalse(path.exists())
            self.assertTrue((repo / "node_modules" / "lib" / "index.js").is_file(), "the junction must not delete the source")
            self.assertEqual(git(repo, "for-each-ref", "refs/aidw").strip(), "", "the PR ref goes too")

    def test_guard_mcp_per_agent(self) -> None:
        """Codex does not limit MCP per agent: the guard refuses a server outside the role and a tool blocked by the
        context; the CLI's own MCP and the main conversation pass."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "codex", "native", "exemplo")
            proc = run_aidw(root, "apply")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            def call(agent: str | None, tool: str) -> str:
                return self.guard(root, {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {},
                                         **({"agent_type": agent} if agent else {})})

            self.assertIn('"deny"', call("aidw-coder", "mcp__servidor-exemplo__escrever"), "blocked by the context")
            self.assertIn('"deny"', call("aidw:coder-high", "mcp__servidor-exemplo__escrever"), "a Claude variant")
            self.assertEqual(call("aidw-coder", "mcp__servidor-exemplo__ler"), "")
            self.assertIn('"deny"', call("aidw-explorer", "mcp__playwright__browser_click"), "not the role's")
            self.assertEqual(call("aidw-qa", "mcp__playwright__browser_click"), "")
            self.assertEqual(call("aidw-explorer", "mcp__node_repl__js"), "", "Codex's own MCP")
            self.assertEqual(call(None, "mcp__servidor-exemplo__escrever"), "", "the main conversation")

    def test_worktree_link_of_neighbor_folders(self) -> None:
        """The system's `worktree_link`: the relative path the code uses (HintPath `..\\..\\X`) becomes a junction
        next to the worktree; outside the worktree root it is refused; remove does not delete the shared junction."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            repo = self.make_repo(tmp)
            (tmp / "repos" / "Vizinho" / "bin").mkdir(parents=True)
            (tmp / "repos" / "Vizinho" / "bin" / "lib.dll").write_text("dll\n", encoding="utf-8")
            with open(root / "contexts" / "exemplo" / "context.toml", "a", encoding="utf-8") as f:
                f.write(f'\n[systems.app]\nname = "App"\nrepos = ["{repo.as_posix()}"]\n'
                        'worktree_link = ["../Vizinho", "../../fora", "../../../escapa"]\n')
            code, wt = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-5", "--json")
            self.assertEqual(code, 0, wt)
            self.assertEqual(wt["system"], "app")
            self.assertEqual(wt["outside_links"], ["../Vizinho"])
            neighbor = tmp / "wt" / "us-5" / "Vizinho"
            self.assertTrue((neighbor / "bin" / "lib.dll").is_file(), "the HintPath ..\\Vizinho resolves from the worktree")
            self.assertTrue(any("does not exist" in w for w in wt["warnings"]), wt["warnings"])
            self.assertTrue(any("ignored" in w for w in wt["warnings"]), wt["warnings"])
            self.assertFalse((tmp / "escapa").exists(), "never creates a junction outside the worktree root")
            code, wt2 = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-6", "--json")
            self.assertEqual(wt2["outside_links"], ["../Vizinho"], "each demand has its own, in its folder")
            self.assertTrue((tmp / "wt" / "us-6" / "Vizinho" / "bin" / "lib.dll").is_file())
            (tmp / "outra").mkdir()
            (tmp / "wt" / "us-7").mkdir()
            load_aidw(root).make_link(tmp / "wt" / "us-7" / "Vizinho", tmp / "outra")
            code, wt3 = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-7", "--json")
            self.assertEqual(wt3["outside_links"], [], "a junction to somewhere else is not reused")
            self.assertTrue(any("somewhere else" in w for w in wt3["warnings"]), wt3["warnings"])

            namesake = tmp / "outros" / "Aplicação"  # same name, another repository (e.g. New/App x Legacy/App)
            namesake.mkdir(parents=True)
            git(namesake, "init", "-q", "-b", "main")
            (namesake / "b.txt").write_text("b\n", encoding="utf-8")
            git(namesake, "add", ".")
            git(namesake, "commit", "-q", "-m", "initial")
            code, wt4 = self.aidw_json(root, "worktree", "create", "--repo", str(namesake), "--demand", "us-5", "--json")
            self.assertEqual(code, 0, wt4)
            self.assertEqual(Path(wt4["path"]), tmp / "wt" / "us-5" / "Aplicação.outros", "does not take the namesake's folder")
            code, done = self.aidw_json(root, "worktree", "remove", "us-5", "--repo", str(repo), "--json")
            self.assertEqual(code, 0, done)
            self.assertTrue((neighbor / "bin" / "lib.dll").is_file(), "the demand still has a worktree: the junction stays")
            code, done = self.aidw_json(root, "worktree", "remove", "us-5", "--repo", str(namesake), "--json")
            self.assertEqual(code, 0, done)
            self.assertFalse((tmp / "wt" / "us-5").exists(), "without worktrees, the demand folder goes with the junctions")
            self.assertTrue((tmp / "repos" / "Vizinho" / "bin" / "lib.dll").is_file(), "never deletes through the junction")

            # the demand also changes the neighbor: its junction becomes the demand's worktree
            aidw = load_aidw(root)
            viz = tmp / "repos" / "Vizinho"
            git(viz, "init", "-q", "-b", "main")
            git(viz, "add", ".")
            git(viz, "commit", "-q", "-m", "initial")
            code, w8 = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-8", "--json")
            self.assertEqual(code, 0, w8)
            junction = tmp / "wt" / "us-8" / "Vizinho"
            self.assertTrue(aidw.is_link(junction))
            code, err = self.aidw_json(root, "worktree", "create", "--repo", str(viz), "--demand", "us-8",
                                       "--base", "does-not-exist", "--json")
            self.assertEqual(code, 1, err)
            self.assertTrue(aidw.is_link(junction), "an error in create does not remove the junction the build needs")
            code, w8v = self.aidw_json(root, "worktree", "create", "--repo", str(viz), "--demand", "us-8", "--json")
            self.assertEqual((code, Path(w8v["path"])), (0, junction), w8v)
            self.assertFalse(aidw.is_link(junction))
            self.assertTrue(any("was a junction" in w for w in w8v["warnings"]), w8v["warnings"])
            self.assertTrue((viz / "bin" / "lib.dll").is_file())
            (tmp / "wt" / "us-8" / "notes.txt").write_text("x\n", encoding="utf-8")
            for r in (repo, viz):
                code, rm = self.aidw_json(root, "worktree", "remove", "us-8", "--repo", str(r), "--json")
                self.assertEqual(code, 0, rm)
            self.assertTrue((tmp / "wt" / "us-8" / "notes.txt").is_file(), "with another file, the demand folder stays")

    def test_worktree_in_the_old_layout(self) -> None:
        """Worktrees created before the per-demand folder (`<root>/<repo>/<demand>`, no `layout` in the registry)
        still work: list, the `<demand>/<folder>` hook, open and remove."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            repo = self.make_repo(tmp)
            old = tmp / "wt" / repo.name / "us-40"
            git(repo, "worktree", "add", "-q", "-b", "feature/40", str(old), "main")
            reg = root / "state" / "worktrees.json"
            reg.parent.mkdir(parents=True, exist_ok=True)
            reg.write_text(json.dumps({"worktrees": [
                {"demand": "us-40", "repo": repo.as_posix(), "path": old.as_posix(), "branch": "feature/40",
                 "base": "main", "links": [], "status": "active", "context": "exemplo"}]}), encoding="utf-8")
            code, lst = self.aidw_json(root, "worktree", "list", "--json")
            self.assertEqual(lst["worktrees"][0]["folder"], repo.name)
            code, hook = self.aidw_json(root, "worktree", "hook-create",
                                        stdin=json.dumps({"name": f"us-40/{repo.name}", "cwd": str(tmp)}))
            self.assertEqual((code, Path(hook.strip())), (0, old))
            code, out = self.aidw_json(root, "open", "--demand", "us-40", "--print")
            self.assertIn(f"Opening claude in {old}", out)
            code, rm = self.aidw_json(root, "worktree", "remove", "us-40", "--json")
            self.assertEqual(code, 0, rm)
            self.assertFalse(old.exists())

    def test_status_and_open(self) -> None:
        """F7: `status` joins active demand and worktree and points out what needs attention; `open --demand` opens
        in the worktree calling the orchestrator (only if AiDW is installed in that provider)."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            repo = self.make_repo(tmp)
            code, wt = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-1", "--json")
            self.assertEqual(code, 0, wt)
            self.aidw_json(root, "demand", "set", "us-1", "--step", "IMPLEMENT", "--title", "Test")
            code, st = self.aidw_json(root, "status", "--json")
            self.assertEqual(code, 0, st)
            self.assertEqual([(d["id"], d["step"]) for d in st["demands"]], [("us-1", "IMPLEMENT")])
            w = st["demands"][0]["worktrees"][0]
            self.assertEqual((w["path"], w["dirty"], w["ahead"]), (wt["path"], False, 0))
            self.assertFalse(st["claude"]["installed"])
            self.assertEqual(st["attention"], [])

            code, out = self.aidw_json(root, "open", "--demand", "1", "--print")
            self.assertEqual(code, 0, out)
            self.assertIn(f"Opening claude in {Path(wt['path'])}", out)
            self.assertIn("not installed", out)
            self.assertNotRegex(out.strip().splitlines()[-1], r"(:|aidw-)go\b", "without the plugin, the command does not exist")
            manifest = root / ".aidw" / "install-manifest.json"
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text(json.dumps({"plugins": ["aidw@aidw-local"], "context": "exemplo", "codex": {"files": {}}}),
                                encoding="utf-8")
            code, out = self.aidw_json(root, "open", "--demand", "us-1", "--print")
            self.assertIn('"/aidw:aidw go us-1"', out)
            self.assertIn("--add-dir", out)
            code, out = self.aidw_json(root, "open", "--demand", "us-1", "--provider", "codex", "--print")
            self.assertIn("--enable multi_agent_v2", out)
            self.assertNotIn("--profile", out, "on Codex AiDW installs no profile")
            self.assertIn('"$aidw go us-1"', out)
            code, out = self.aidw_json(root, "open", "--demand", "us-1", "--no-orchestrate", "--print")
            self.assertNotRegex(out, r"(:|aidw-)go\b")
            code, out = self.aidw_json(root, "open", "--demand", "us-9", "--print")
            self.assertEqual(code, 1)

            # back and front in the same demand: opens in the demand folder; --repo opens in one, the other by --add-dir
            front = tmp / "repos" / "Front"
            front.mkdir(parents=True)
            git(front, "init", "-q", "-b", "main")
            (front / "a.txt").write_text("a\n", encoding="utf-8")
            git(front, "add", ".")
            git(front, "commit", "-q", "-m", "initial")
            code, wtf = self.aidw_json(root, "worktree", "create", "--repo", str(front), "--demand", "us-1", "--json")
            self.assertEqual(code, 0, wtf)
            code, out = self.aidw_json(root, "open", "--demand", "us-1", "--print")
            self.assertEqual(code, 0, out)
            self.assertIn(f"Opening claude in {Path(wt['path']).parent}", out, "opens in the demand folder")
            self.assertNotIn(f"--add-dir {Path(wtf['path'])}", out, "the worktrees are already inside it")
            code, out = self.aidw_json(root, "open", "--demand", "us-1", "--repo", "Front", "--print")
            self.assertIn(f"Opening claude in {Path(wtf['path'])}", out)
            self.assertIn(f"--add-dir {Path(wt['path'])}", out)
            code, out = self.aidw_json(root, "open", "--demand", "us-1", "--repo", "None", "--print")
            self.assertEqual(code, 1, out)
            code, wtb = self.aidw_json(root, "worktree", "create", "--repo", str(front), "--demand", "bug-1",
                                       "--slug", "other", "--json")
            self.assertEqual(code, 0, wtb)
            code, out = self.aidw_json(root, "open", "--demand", "1", "--print")
            self.assertEqual(code, 1, "1 matches us-1 and bug-1: it does not choose")
            self.assertIn("more than one demand", out)
            for demand in ("us-1", "bug-1"):
                code, rm = self.aidw_json(root, "worktree", "remove", demand, "--repo", str(front), "--json")
                self.assertEqual(code, 0, rm)
            self.aidw_json(root, "demand", "set", "bug-1", "--status", "done")

            self.aidw_json(root, "demand", "set", "us-1", "--status", "done")
            (Path(wt["path"]) / "app.txt").write_text("v2\n", encoding="utf-8")
            code, st = self.aidw_json(root, "status", "--json")
            self.assertEqual(st["demands"], [])
            self.assertEqual(len(st["attention"]), 1, st["attention"])
            self.assertIn("uncommitted", st["attention"][0])
            git(Path(wt["path"]), "checkout", "--", "app.txt")
            code, st = self.aidw_json(root, "status", "--json")
            self.assertIn("worktree remove us-1", st["attention"][0])
            code, text = self.aidw_json(root, "status")
            self.assertEqual(code, 0, text)
            self.assertIn("Active demands (0)", text)
            (root / "contexts" / "exemplo" / "demandas" / "us-1" / "demand.json").unlink()
            code, st = self.aidw_json(root, "status", "--json")
            self.assertIn("without demand.json", st["attention"][0], "a worktree without demand.json must not vanish")
            manifest.write_text(json.dumps({"plugins": ["aidw@aidw-local"], "context": "exemplo", "cli_done": False}),
                                encoding="utf-8")
            code, text = self.aidw_json(root, "status")
            self.assertIn("the last install stopped", text, "an incomplete install is not 'up to date'")

    def test_creation_and_detection_scenarios(self) -> None:
        """F4 exit criteria: subfolder, outside git, existing branch, branch used by another worktree, git failure on
        remove (fail-safe) and the hook filtering by repository."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            repo = self.make_repo(tmp)
            (repo / "src").mkdir()
            code, det = self.aidw_json(root, "project", "detect", "--path", str(repo / "src"), "--json")
            self.assertEqual((det["git"], det["main"], det["is_worktree"]), (True, repo.as_posix(), False))
            code, det = self.aidw_json(root, "project", "detect", "--path", str(tmp), "--json")
            self.assertFalse(det["git"])

            git(repo, "branch", "feature/7-existing")
            code, wt = self.aidw_json(root, "worktree", "create", "--repo", str(repo / "src"), "--demand", "us-7",
                                      "--slug", "existing", "--json")
            self.assertEqual((code, wt["branch"]), (0, "feature/7-existing"), wt)
            git(repo, "branch", "feature/8")
            git(repo, "worktree", "add", str(tmp / "manual"), "feature/8")
            code, err = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-8", "--json")
            self.assertEqual(code, 1)
            self.assertIn("git worktree add failed", err["error"])

            other = tmp / "repos" / "Outro"
            other.mkdir(parents=True)
            git(other, "init", "-q", "-b", "main")
            (other / "a.txt").write_text("a\n", encoding="utf-8")
            git(other, "add", ".")
            git(other, "commit", "-q", "-m", "initial")
            code, hook = self.aidw_json(root, "worktree", "hook-create", stdin=json.dumps({"name": "us-7", "cwd": str(other)}))
            self.assertEqual(code, 0, hook)
            self.assertEqual(Path(hook.strip()), tmp / "wt" / "us-7" / "Outro", "the hook must not lead to another repository")

            # chat opened at the AiDW root (also a repository): enters the worktree the demand already has
            git(root, "init", "-q", "-b", "main")
            code, hook = self.aidw_json(root, "worktree", "hook-create", stdin=json.dumps({"name": "us-7", "cwd": str(root)}))
            self.assertEqual((code, Path(hook.strip())), (0, Path(wt["path"])),
                             "us-7 has worktrees in two repositories: the root enters the first one created")
            # diff skill: `<demand>/<folder>` leads to that repository's worktree, from any folder
            code, hook = self.aidw_json(root, "worktree", "hook-create",
                                        stdin=json.dumps({"name": "us-7/outro", "cwd": str(repo)}))
            self.assertEqual((code, Path(hook.strip())), (0, tmp / "wt" / "us-7" / "Outro"))
            code, det = self.aidw_json(root, "project", "detect", "--path", str(tmp / "wt" / "us-7"), "--json")
            self.assertEqual((det["demand"], [w["folder"] for w in det["worktrees"]]), ("us-7", ["Aplicação", "Outro"]),
                             "the demand folder (not git) is recognized")
            code, err = self.aidw_json(root, "worktree", "hook-create",
                                       stdin=json.dumps({"name": "us-7/None", "cwd": str(repo)}))
            self.assertEqual(code, 1, err)
            code, wt9 = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-9", "--json")
            self.assertEqual(code, 0, wt9)
            code, hook = self.aidw_json(root, "worktree", "hook-create", stdin=json.dumps({"name": "us-9", "cwd": str(root)}))
            self.assertEqual((code, Path(hook.strip())), (0, Path(wt9["path"])), "no worktree of AiDW itself")
            self.assertFalse((tmp / "wt" / "us-9" / root.name).exists())
            self.aidw_json(root, "demand", "set", "us-10", "--status", "active", "--json")
            code, err = self.aidw_json(root, "worktree", "hook-create", stdin=json.dumps({"name": "us-10", "cwd": str(root)}))
            self.assertEqual(code, 1, "demand without a worktree: the AiDW root does not become its worktree")
            self.assertIn("worktree create --repo", err)
            self.assertFalse((tmp / "wt" / "us-10").exists())

            path = Path(wt["path"])
            (path / "new.txt").write_text("x\n", encoding="utf-8")
            git(path, "add", ".")
            git(path, "commit", "-q", "-m", "unpublished")
            git(repo, "branch", "-m", "main", "principal")  # the base is gone: git fails to count the commits
            code, err = self.aidw_json(root, "worktree", "remove", "us-7", "--repo", str(repo), "--json")
            self.assertEqual(code, 1, err)
            self.assertIn("could not check", err["error"])
            self.assertTrue(path.is_dir(), "a git failure never removes the worktree")

    def test_worktree_list_handles_broken_worktree_error(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            broken_dir = tmp / "wt" / "us-broken" / "App"
            broken_dir.mkdir(parents=True)
            reg_file = root / "contexts" / "exemplo" / "demandas"
            # state/worktrees.json lives under ROOT / state / worktrees.json
            state_dir = root / "state"
            state_dir.mkdir(parents=True, exist_ok=True)
            (state_dir / "worktrees.json").write_text(json.dumps({
                "worktrees": [{
                    "demand": "us-broken", "repo": str(tmp / "repos" / "App"),
                    "path": broken_dir.as_posix(), "branch": "feature/broken",
                    "base": "origin/main", "links": [], "outside_links": [],
                    "status": "active", "context": "exemplo", "layout": "demanda",
                }]
            }), encoding="utf-8")
            proc = run_aidw(root, "worktree", "list")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("us-broken", proc.stdout)
            self.assertIn("could not check", proc.stdout)

    def test_worktree_cleanup_closed_and_dry_run(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            repo = self.make_repo(tmp)
            old_ts = (datetime.now() - timedelta(days=20)).isoformat(timespec="seconds")
            recent_ts = (datetime.now() - timedelta(days=2)).isoformat(timespec="seconds")

            created = {}
            for did, status, ts in (
                ("us-10", "done", old_ts),
                ("us-11", "done", recent_ts),
                ("us-12", "dropped", old_ts),
                ("us-13", "active", old_ts),
            ):
                code, wt = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", did, "--json")
                self.assertEqual(code, 0, wt)
                created[did] = Path(wt["path"])
                self.assertEqual(self.aidw_json(root, "demand", "set", did, "--status", status, "--json")[0], 0)
                df = root / "contexts" / "exemplo" / "demandas" / did / "demand.json"
                data = json.loads(df.read_text(encoding="utf-8"))
                data["updated"] = ts
                df.write_text(json.dumps(data, indent=2), encoding="utf-8")

            (created["us-12"] / "dirty.txt").write_text("wip\n", encoding="utf-8")

            code, err = self.aidw_json(root, "worktree", "cleanup", "--older-than", "14", "--json")
            self.assertEqual(code, 1, err)

            code, dry = self.aidw_json(root, "worktree", "cleanup", "--closed", "--older-than", "14", "--dry-run", "--json")
            self.assertEqual(code, 0, dry)
            self.assertTrue(dry["dry_run"])
            self.assertEqual([x["demand"] for x in dry["removed_closed"]], ["us-10"])
            self.assertEqual({x["demand"] for x in dry["skipped_closed"]}, {"us-11", "us-12"})
            self.assertGreater(dry["freed_bytes"], 0)
            self.assertTrue(created["us-10"].is_dir(), "dry-run must not delete")

            code, real = self.aidw_json(root, "worktree", "cleanup", "--closed", "--older-than", "14", "--json")
            self.assertEqual(code, 0, real)
            self.assertFalse(real["dry_run"])
            self.assertEqual([x["demand"] for x in real["removed_closed"]], ["us-10"])
            self.assertFalse(created["us-10"].exists())
            self.assertTrue(created["us-11"].is_dir())
            self.assertTrue(created["us-12"].is_dir())
            self.assertTrue(created["us-13"].is_dir())
            self.assertTrue((repo / "node_modules" / "lib" / "index.js").is_file())

    def test_worktree_cleanup_prune_build(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            repo = self.make_repo(tmp)
            (repo / ".gitignore").write_text("src/bin/\nsrc/obj/\n", encoding="utf-8")
            (repo / "Legacy" / "bin").mkdir(parents=True)
            (repo / "Legacy" / "bin" / "vendor.dll").write_bytes(b"dll")
            git(repo, "add", ".gitignore", "Legacy/bin/vendor.dll")
            git(repo, "commit", "-q", "-m", "gitignore and tracked vendor dll")

            code, wt = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", "us-20", "--json")
            self.assertEqual(code, 0, wt)
            path = Path(wt["path"])
            (path / "src" / "bin" / "Debug").mkdir(parents=True)
            (path / "src" / "bin" / "Debug" / "app.dll").write_bytes(b"x" * 2048)
            (path / "src" / "obj" / "Debug").mkdir(parents=True)
            (path / "src" / "obj" / "Debug" / "app.pdb").write_bytes(b"y" * 1024)
            (path / "Extra" / "bin").mkdir(parents=True)
            (path / "Extra" / "bin" / "keep.txt").write_text("keep\n", encoding="utf-8")

            code, dry = self.aidw_json(root, "worktree", "cleanup", "--prune-build", "--dry-run", "--json")
            self.assertEqual(code, 0, dry)
            self.assertEqual(dry["pruned_build"][0]["dirs"], ["src/bin", "src/obj"])
            self.assertEqual(dry["freed_bytes"], 3072)
            self.assertTrue((path / "src" / "bin" / "Debug" / "app.dll").is_file())

            code, real = self.aidw_json(root, "worktree", "cleanup", "--prune-build", "--json")
            self.assertEqual(code, 0, real)
            self.assertEqual(real["pruned_build"][0]["dirs"], ["src/bin", "src/obj"])
            self.assertEqual(real["freed_bytes"], 3072)
            self.assertFalse((path / "src" / "bin").exists())
            self.assertFalse((path / "src" / "obj").exists())
            self.assertTrue((path / "Legacy" / "bin" / "vendor.dll").is_file(), "tracked files in bin/ must stay")
            self.assertTrue((path / "Extra" / "bin" / "keep.txt").is_file(), "unignored files in bin/ must stay")
            self.assertTrue((repo / "node_modules" / "lib" / "index.js").is_file())

    def t3_mock(self, tmp: Path, projects: list) -> tuple[Path, Path]:
        """A T3 MCP bridge (`T3_ACP_MCP_CALL`) over a JSON file: project list/create/update."""
        state = tmp / "t3-projects.json"
        state.write_text(json.dumps({"projects": projects}), encoding="utf-8")
        mock_py = tmp / "mock_t3_mcp.py"
        mock_py.write_text(
            "import json, sys\n"
            "from pathlib import Path\n"
            f"state_path = Path({repr(str(state))})\n"
            "req = json.loads(sys.stdin.read())\n"
            "name, args = req['name'], req.get('arguments') or {}\n"
            "data = json.loads(state_path.read_text(encoding='utf-8'))\n"
            "if name == 't3_project_list':\n"
            "    out = data\n"
            "elif name == 't3_project_create':\n"
            "    pid = 'proj-' + str(len(data['projects']) + 1)\n"
            "    data['projects'].append({'id': pid, 'title': args['title'], 'workspaceRoot': args['workspaceRoot'],\n"
            "                             'trackedFolders': args.get('trackedFolders', [])})\n"
            "    state_path.write_text(json.dumps(data), encoding='utf-8')\n"
            "    out = {'projectId': pid}\n"
            "elif name == 't3_project_update':\n"
            "    for p in data['projects']:\n"
            "        if p['id'] == args['projectId']:\n"
            "            p['trackedFolders'] = args['trackedFolders']\n"
            "    state_path.write_text(json.dumps(data), encoding='utf-8')\n"
            "    out = {'ok': True}\n"
            "else:\n"
            "    raise SystemExit(1)\n"
            "print(json.dumps({'content': [], 'structuredContent': out, 'isError': False}))\n",
            encoding="utf-8")
        if os.name == "nt":
            mock_cmd = tmp / "mock_t3_mcp.cmd"
            mock_cmd.write_text(f'@echo off\r\n"{sys.executable}" "{mock_py}" %*\r\n', encoding="utf-8")
        else:
            mock_cmd = mock_py
            os.chmod(mock_cmd, 0o755)
        return mock_cmd, state

    def t3_env(self, tmp: Path, mock: Path | None, thread: str = "th-1") -> dict:
        userdata = tmp / "t3-userdata"
        userdata.mkdir(exist_ok=True)
        (userdata / "environment-id").write_text("env-1\n", encoding="utf-8")
        return {"T3CODE_THREAD_ID": thread, "AIDW_T3_USERDATA": str(userdata),
                "AIDW_T3_WORKTREES": str(tmp / "t3wt"), "T3_ACP_MCP_CALL": str(mock) if mock else None}

    def add_system(self, root: Path, *repos: Path) -> None:
        with open(root / "contexts" / "exemplo" / "context.toml", "a", encoding="utf-8") as f:
            f.write(f'\n[systems.app]\nname = "App"\nrepos = [{", ".join(json.dumps(r.as_posix()) for r in repos)}]\n')

    def test_t3_context_project(self) -> None:
        """`t3 project`: creates the context project (plain root, repositories + demand folder, never the context
        root), updates it preserving the user's entries, prunes the old demand worktrees from the current project and,
        without the ACP bridge, prints the exact MCP action."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            repo = self.make_repo(tmp)
            self.add_system(root, repo)
            ctx_dir = root / "contexts" / "exemplo"
            demands = ctx_dir / "demandas"
            stale = tmp / "wt" / "us-1" / "Aplicação"
            mock, state = self.t3_mock(tmp, [{"id": "proj-aidw", "title": "AiDW", "workspaceRoot": str(root),
                                              "trackedFolders": [{"path": str(stale), "name": "us-1/Aplicação"},
                                                                 {"path": str(tmp / "mine"), "name": "mine"}]}])
            env = self.t3_env(tmp, mock)
            code, res = self.aidw_json(root, "t3", "project", "--json", env_extra=env)
            self.assertEqual(code, 0, res)
            self.assertTrue(res["created"], res)
            projects = json.loads(state.read_text(encoding="utf-8"))["projects"]
            ctx_proj = projects[1]
            self.assertEqual((ctx_proj["title"], ctx_proj["workspaceRoot"]),
                             ("exemplo", os.path.normpath(str(tmp / "wt" / ".t3-exemplo"))))
            self.assertTrue((tmp / "wt" / ".t3-exemplo").is_dir(), "the plain root folder is created")
            self.assertEqual(ctx_proj["trackedFolders"], [{"path": os.path.normpath(str(repo)), "name": "Aplicação"},
                                                          {"path": os.path.normpath(str(demands)), "name": "demandas"}])
            self.assertEqual(projects[0]["trackedFolders"], [{"path": str(tmp / "mine"), "name": "mine"}],
                             "the old demand worktree leaves the current project; the user's entry stays")
            saved = json.loads((root / "state" / "t3-projects.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["exemplo"]["id"], ctx_proj["id"])

            data = json.loads(state.read_text(encoding="utf-8"))
            data["projects"][1]["trackedFolders"] = [
                {"path": str(tmp / "extra"), "name": "extra", "discovered": True},
                {"path": str(ctx_dir), "name": "exemplo"}]
            state.write_text(json.dumps(data), encoding="utf-8")
            code, res = self.aidw_json(root, "t3", "project", "--json", env_extra=env)
            self.assertEqual((code, res["created"]), (0, False), res)
            folders = json.loads(state.read_text(encoding="utf-8"))["projects"][1]["trackedFolders"]
            self.assertEqual([f["name"] for f in folders], ["extra", "Aplicação", "demandas"],
                             "keeps the user's entry, drops the context root, adds what is missing")
            self.assertNotIn(os.path.normpath(str(ctx_dir)), [os.path.normpath(f["path"]) for f in folders])
            self.assertEqual(folders[0], {"path": str(tmp / "extra"), "name": "extra"})
            code, res = self.aidw_json(root, "t3", "project", "--json", env_extra=env)
            self.assertEqual((res["added"], res["removed"]), ([], []), "idempotent")

            proc = run_aidw(root, "t3", "project", env_extra={**env, "T3_ACP_MCP_CALL": None})
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("[action] T3 Code:", proc.stdout)
            self.assertIn("mcp__t3-code__t3_project_create", proc.stdout)
            self.assertIn(json.dumps(os.path.normpath(str(demands)))[1:-1], proc.stdout)

    def test_t3_launch_adopt_and_remove(self) -> None:
        """`t3-launch` payload (branch/base as `create`, one baseRef, the explicit first steps), `adopt` in the T3
        task folder (registration, junctions, re-point to its own base, thread link, idempotent), `session bind`
        and `demand list` pointing to the thread, and the removal that keeps what the junctions reach."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            origin = self.make_repo(tmp)
            repo = tmp / "clones" / "Aplicação"
            repo.parent.mkdir(parents=True)
            subprocess.run(["git", "clone", "-q", str(origin), str(repo)], check=True, capture_output=True)
            (repo / "node_modules" / "lib").mkdir(parents=True)
            (repo / "node_modules" / "lib" / "index.js").write_text("// dependency\n", encoding="utf-8")
            front = tmp / "repos" / "Front"
            front.mkdir(parents=True)
            git(front, "init", "-q", "-b", "main")
            (front / "a.txt").write_text("a\n", encoding="utf-8")
            git(front, "add", ".")
            git(front, "commit", "-q", "-m", "initial")
            git(front, "checkout", "-q", "-b", "dep")
            (front / "dep.txt").write_text("dep\n", encoding="utf-8")
            git(front, "add", ".")
            git(front, "commit", "-q", "-m", "dependency")
            git(front, "checkout", "-q", "main")
            dep_sha = git(front, "rev-parse", "dep")
            self.add_system(root, repo, front)
            mock, _ = self.t3_mock(tmp, [])
            env = self.t3_env(tmp, mock)
            self.aidw_json(root, "demand", "set", "us-12", "--status", "active", "--title", "Short title")

            code, res = self.aidw_json(root, "worktree", "t3-launch", "--demand", "us-12", "--repo", str(repo),
                                       "--repo", str(front), "--slug", "slug", "--base-for", "Front=dep",
                                       "--json", env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            self.assertEqual(code, 0, res)
            launch = res["launch"]
            self.assertEqual(launch["title"], "us-12 · Short title")
            self.assertTrue(launch["projectId"].startswith("proj-"), launch)
            self.assertEqual(launch["workspaceStrategy"], {
                "type": "worktree", "branch": "feature/12-slug", "baseRef": "origin/main", "startFromOrigin": True,
                "repositories": [{"path": os.path.normpath(str(repo))}, {"path": os.path.normpath(str(front))}]})
            self.assertNotIn("modelSelection", launch, "the model is inherited")
            aidw_abs = (root / "aidw.py").as_posix()
            self.assertIn(f'1) run `python "{aidw_abs}" session bind --demand us-12 --mode go`', launch["message"])
            self.assertIn(f'2) run `python "{aidw_abs}" worktree adopt --demand us-12`', launch["message"])
            self.assertIn("3) continue `/aidw go us-12`", launch["message"])
            self.assertEqual([r["repoint"] for r in res["repos"]], [False, True])
            self.assertFalse(res["already_here"])

            # T3 creates the task folder: a mirror of each repository path plus an empty anchor folder
            task = tmp / "t3wt" / "workspace" / "feature-12-slug-ab12"
            wt_app, wt_front = task / "clones" / "Aplicação", task / "repos" / "Front"
            git(repo, "worktree", "add", "-q", "-b", "feature/12-slug", str(wt_app), "origin/main")
            git(front, "worktree", "add", "-q", "-b", "feature/12-slug", str(wt_front), "main")
            (task / "wt" / ".t3-exemplo").mkdir(parents=True)
            code, ad = self.aidw_json(root, "worktree", "adopt", "--demand", "us-12", "--path", str(wt_app), "--json",
                                      env_extra=env)
            self.assertEqual(code, 0, ad)
            self.assertEqual(sorted(Path(e["path"]).name for e in ad["worktrees"]), ["Aplicação", "Front"])
            self.assertTrue(all(e["layout"] == "t3" and e["task_root"] == task.as_posix() for e in ad["worktrees"]))
            self.assertTrue((wt_app / "node_modules" / "lib" / "index.js").is_file(), "dependency junction")
            self.assertEqual(git(wt_front, "rev-parse", "HEAD"), dep_sha, "re-pointed to its own base")
            self.assertEqual(ad["t3_thread"]["link"], "t3-thread://v2/env-1/th-1")
            demand = json.loads((root / "contexts" / "exemplo" / "demandas" / "us-12" / "demand.json")
                                .read_text(encoding="utf-8"))
            self.assertEqual(sorted(Path(r["path"]).name for r in demand["repos"]), ["Aplicação", "Front"])
            code, again = self.aidw_json(root, "worktree", "adopt", "--demand", "us-12", "--path", str(wt_app),
                                         "--json", env_extra=env)
            self.assertEqual(code, 0, again)
            code, lst = self.aidw_json(root, "worktree", "list", "--json")
            self.assertEqual(len(lst["worktrees"]), 2, "adopt is idempotent")
            self.assertEqual({w["folder"] for w in lst["worktrees"]}, {"Aplicação", "Front"})

            code, here = self.aidw_json(root, "session", "bind", "--demand", "us-12", "--session", "s1", "--json",
                                        env_extra=env)
            self.assertTrue(here["in_workspace"], here)
            proc = run_aidw(root, "session", "bind", "--demand", "us-12", "--session", "s2",
                            env_extra={**env, "T3CODE_THREAD_ID": "th-2"})
            self.assertIn("continue in t3-thread://v2/env-1/th-1", proc.stdout)
            proc = run_aidw(root, "demand", "list", "--active")
            self.assertIn("continue in t3-thread://v2/env-1/th-1", proc.stdout)
            code, res = self.aidw_json(root, "worktree", "t3-launch", "--demand", "us-12", "--repo", str(repo),
                                       "--json", env_extra=env)
            self.assertTrue(res["already_here"], "the demand's own thread does not launch another")
            code, res = self.aidw_json(root, "worktree", "t3-launch", "--demand", "us-12", "--repo", str(repo),
                                       "--json", env_extra={**env, "T3CODE_THREAD_ID": "th-2"})
            self.assertEqual(res["existing_thread"], "t3-thread://v2/env-1/th-1", "another chat gets the link")
            self.assertNotIn("launch", res)

            for r in (repo, front):
                code, rm = self.aidw_json(root, "worktree", "remove", "us-12", "--repo", str(r), "--json")
                self.assertEqual(code, 0, rm)
            self.assertFalse(task.exists(), "the empty task folders (anchor included) go with the last worktree")
            self.assertTrue((repo / "node_modules" / "lib" / "index.js").is_file(), "never deletes through a junction")
            self.assertIn("feature/12-slug", git(repo, "branch"), "a development branch is kept")

    def test_t3_pr_review(self) -> None:
        """pr-review in T3: `review/pr-<n>` from the target, adopt brings the PR as pending changes, commit/push are
        blocked, remove deletes the review branch; on conflict it falls back to the detached PR worktree."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            origin = tmp / "origin"
            origin.mkdir()
            git(origin, "init", "-q", "-b", "main")
            (origin / "app.txt").write_text("v1\n", encoding="utf-8")
            git(origin, "add", ".")
            git(origin, "commit", "-q", "-m", "initial")
            git(origin, "checkout", "-q", "-B", "feature/author")
            (origin / "app.txt").write_text("v2\n", encoding="utf-8")
            git(origin, "commit", "-q", "-am", "author")
            git(origin, "checkout", "-q", "--detach", "main")
            git(origin, "merge", "-q", "--no-ff", "-m", "PR merge", "feature/author")
            git(origin, "update-ref", "refs/pull/1/merge", "HEAD")
            git(origin, "checkout", "-q", "main")
            repo = tmp / "repos" / "Aplicação"
            repo.parent.mkdir(parents=True)
            subprocess.run(["git", "clone", "-q", str(origin), str(repo)], check=True, capture_output=True)
            self.add_system(root, repo)
            mock, _ = self.t3_mock(tmp, [])
            env = self.t3_env(tmp, mock)
            self.aidw_json(root, "demand", "set", "us-7", "--status", "active")
            code, res = self.aidw_json(root, "worktree", "t3-launch", "--demand", "us-7", "--repo", str(repo),
                                       "--pr", "1", "--json", env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            self.assertEqual(code, 0, res)
            ws = res["launch"]["workspaceStrategy"]
            self.assertEqual((ws["branch"], ws["baseRef"]), ("review/pr-1", "origin/main"))
            self.assertIn("--mode pr-review", res["launch"]["message"])
            self.assertIn("worktree adopt --demand us-7 --pr 1", res["launch"]["message"])

            task = tmp / "t3wt" / "workspace" / "review-pr-1-x"
            wt = task / "repos" / "Aplicação"
            git(repo, "worktree", "add", "-q", "-b", "review/pr-1", str(wt), "origin/main")
            code, ad = self.aidw_json(root, "worktree", "adopt", "--demand", "us-7", "--path", str(wt), "--json",
                                      env_extra=env)
            self.assertEqual(code, 0, ad)
            self.assertEqual((ad["worktrees"][0]["pr"], ad["worktrees"][0]["review"]), ("1", True))
            self.assertEqual((wt / "app.txt").read_text(encoding="utf-8"), "v2\n", "the PR as pending changes")
            self.assertIn("app.txt", git(wt, "diff", "--cached", "--name-only"))
            code, again = self.aidw_json(root, "worktree", "adopt", "--demand", "us-7", "--path", str(wt), "--json",
                                         env_extra=env)
            self.assertEqual(code, 0, again)

            for cmd in (f'git -C "{wt}" commit -m x', f'git -C "{wt}" push origin HEAD', "git push origin review/pr-1"):
                out = self.guard(root, {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(tmp),
                                        "tool_input": {"command": cmd}})
                self.assertIn('"deny"', out, cmd)
                self.assertIn("review", out)
            self.assertEqual(self.guard(root, {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(tmp),
                                               "tool_input": {"command": f'git -C "{wt}" status'}}), "")

            code, rm = self.aidw_json(root, "worktree", "remove", "us-7", "--json")
            self.assertEqual(code, 0, rm)
            self.assertFalse(wt.exists())
            self.assertNotIn("review/pr-1", git(repo, "branch"), "the review branch had no commits of its own")

            # conflict: the review branch already changed app.txt; adopt falls back to the AiDW PR worktree
            self.aidw_json(root, "demand", "set", "us-8", "--status", "active")
            self.aidw_json(root, "worktree", "t3-launch", "--demand", "us-8", "--repo", str(repo), "--pr", "1",
                           "--json", env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            task2 = tmp / "t3wt" / "workspace" / "review-pr-1-y"
            wt2 = task2 / "repos" / "Aplicação"
            git(repo, "worktree", "add", "-q", "-b", "review/pr-1", str(wt2), "origin/main")
            (wt2 / "app.txt").write_text("local\n", encoding="utf-8")
            git(wt2, "commit", "-q", "-am", "local change")
            code, ad = self.aidw_json(root, "worktree", "adopt", "--demand", "us-8", "--path", str(wt2), "--json",
                                      env_extra={**env, "T3CODE_THREAD_ID": "th-8"})
            self.assertEqual(code, 0, ad)
            self.assertEqual(ad["worktrees"], [])
            self.assertTrue(any("fell back" in w for w in ad["warnings"]), ad["warnings"])
            self.assertEqual(git(wt2, "status", "--porcelain"), "", "the conflicted merge was undone")
            self.assertEqual(Path(ad["fallbacks"][0]["path"]), tmp / "wt" / "us-8" / "Aplicação")

    def make_old_demand(self, root: Path, repo: Path, demand: str) -> Path:
        code, wt = self.aidw_json(root, "worktree", "create", "--repo", str(repo), "--demand", demand, "--json")
        self.assertEqual(code, 0, wt)
        path = Path(wt["path"])
        (path / "app.txt").write_text("changed\n", encoding="utf-8")
        (path / "staged.txt").write_text("staged\n", encoding="utf-8")
        git(path, "add", "staged.txt")
        (path / "notes").mkdir()
        (path / "notes" / "u.txt").write_text("untracked\n", encoding="utf-8")
        return path

    def test_t3_migrate(self) -> None:
        """`t3-migrate`: backup (changes + untracked files, branch, HEAD), detach, launch on the same branch;
        `adopt` restores, checks and only then removes the old worktree; idempotent; on failure the old worktree
        stays usable and the backup stays."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            repo = self.make_repo(tmp)
            self.add_system(root, repo)
            mock, _ = self.t3_mock(tmp, [])
            env = self.t3_env(tmp, mock)
            old = self.make_old_demand(root, repo, "us-30")
            git(old, "commit", "-q", "-m", "local commit", "--", "staged.txt")
            (old / "staged.txt").write_text("staged v2\n", encoding="utf-8")
            git(old, "add", "staged.txt")
            head = git(old, "rev-parse", "HEAD")
            code, bind = self.aidw_json(root, "session", "bind", "--demand", "us-30", "--session", "s1", "--json",
                                        env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            self.assertTrue(bind["t3_migrate"], bind)
            code, res = self.aidw_json(root, "worktree", "t3-launch", "--demand", "us-30", "--repo", str(repo),
                                       "--json", env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            self.assertTrue(res["t3_migrate"], res)

            code, mig = self.aidw_json(root, "worktree", "t3-migrate", "--demand", "us-30", "--json",
                                       env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            self.assertEqual(code, 0, mig)
            backup = Path(mig["backup"])
            self.assertTrue(str(backup).startswith(str(root / "state" / "migrations")), backup)
            self.assertTrue((backup / "Aplicação" / "changes.patch").stat().st_size > 0)
            self.assertTrue((backup / "Aplicação" / "untracked" / "notes" / "u.txt").is_file())
            manifest = json.loads((backup / "Aplicação" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual((manifest["branch"], manifest["head"]), ("feature/30", head))
            self.assertEqual(manifest["files"], ["app.txt", "notes/u.txt", "staged.txt"])
            self.assertEqual(git(old, "rev-parse", "--abbrev-ref", "HEAD"), "HEAD", "the old worktree is detached")
            self.assertEqual((old / "app.txt").read_text(encoding="utf-8"), "changed\n", "nothing lost there")
            ws = mig["launch"]["workspaceStrategy"]
            self.assertEqual((ws["branch"], ws["baseRef"], ws["startFromOrigin"]), ("feature/30", "feature/30", False))
            code, mig2 = self.aidw_json(root, "worktree", "t3-migrate", "--demand", "us-30", "--json",
                                        env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            self.assertEqual((code, mig2["backup"]), (0, mig["backup"]), "idempotent: the same backup")

            task = tmp / "t3wt" / "workspace" / "feature-30-x"
            new = task / "repos" / "Aplicação"
            # like T3: an existing branch is never reused, it creates `feature/30-2` on the same commit
            git(repo, "worktree", "add", "-q", "-b", "feature/30-2", str(new), "feature/30")
            code, ad = self.aidw_json(root, "worktree", "adopt", "--demand", "us-30", "--path", str(new), "--json",
                                      env_extra=env)
            self.assertEqual(code, 0, ad)
            self.assertEqual(ad["migrated"], [old.as_posix()])
            self.assertEqual(git(new, "rev-parse", "--abbrev-ref", "HEAD"), "feature/30", "back on its own branch")
            self.assertEqual(git(repo, "branch", "--list", "feature/30-2"), "", "the T3 copy is deleted")
            self.assertEqual(ad["worktrees"][0]["branch"], "feature/30")
            self.assertEqual((new / "app.txt").read_text(encoding="utf-8"), "changed\n")
            self.assertEqual((new / "staged.txt").read_text(encoding="utf-8"), "staged v2\n")
            self.assertEqual((new / "notes" / "u.txt").read_text(encoding="utf-8"), "untracked\n")
            self.assertEqual(git(new, "rev-parse", "HEAD"), head, "the local commit came along")
            self.assertFalse(old.exists(), "the old worktree goes only after the restore is checked")
            self.assertTrue((repo / "node_modules" / "lib" / "index.js").is_file(), "never deletes through a junction")
            self.assertTrue(backup.is_dir(), "the backup is never deleted automatically")
            demand = json.loads((root / "contexts" / "exemplo" / "demandas" / "us-30" / "demand.json")
                                .read_text(encoding="utf-8"))
            self.assertEqual(demand["t3_migration"]["status"], "done")
            code, again = self.aidw_json(root, "worktree", "adopt", "--demand", "us-30", "--path", str(new), "--json",
                                         env_extra=env)
            self.assertEqual((code, again["migrated"]), (0, []), again)
            self.assertEqual((new / "app.txt").read_text(encoding="utf-8"), "changed\n")

            # failure: T3 put the new worktree on another branch -> stop, keep the old one on its branch
            old31 = self.make_old_demand(root, repo, "us-31")
            code, mig = self.aidw_json(root, "worktree", "t3-migrate", "--demand", "us-31", "--json",
                                       env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            self.assertEqual(code, 0, mig)
            task31 = tmp / "t3wt" / "workspace" / "other-x"
            wrong = task31 / "repos" / "Aplicação"
            git(repo, "worktree", "add", "-q", "-b", "other", str(wrong), "main")
            code, err = self.aidw_json(root, "worktree", "adopt", "--demand", "us-31", "--path", str(wrong), "--json",
                                       env_extra={**env, "T3CODE_THREAD_ID": "th-31"})
            self.assertEqual(code, 1, err)
            self.assertIn("Nothing was removed", err["error"])
            self.assertTrue(old31.is_dir())
            self.assertEqual(git(old31, "rev-parse", "--abbrev-ref", "HEAD"), "feature/31", "back on its branch")
            self.assertEqual((old31 / "app.txt").read_text(encoding="utf-8"), "changed\n")
            self.assertTrue((old31 / "notes" / "u.txt").is_file())
            self.assertTrue(Path(mig["backup"]).is_dir())
            code, lst = self.aidw_json(root, "worktree", "list", "--json")
            self.assertIn(old31.as_posix(), [w["path"] for w in lst["worktrees"]], "still registered")

    def test_t3_migrate_multi_repo_distinct_branches(self) -> None:
        """`t3-migrate` + `adopt` when a demand has multiple repositories on different branches."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            portal = self.make_repo(tmp)
            api_origin = tmp / "api-origin"
            api_origin.mkdir()
            git(api_origin, "init", "-q", "-b", "main")
            (api_origin / "api.txt").write_text("base\n", encoding="utf-8")
            git(api_origin, "add", ".")
            git(api_origin, "commit", "-q", "-m", "initial")
            api = tmp / "repos" / "Api"
            api.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "clone", "-q", str(api_origin), str(api)], check=True, capture_output=True)
            self.add_system(root, portal, api)
            mock, _ = self.t3_mock(tmp, [])
            env = self.t3_env(tmp, mock)

            code, w0 = self.aidw_json(root, "worktree", "create", "--repo", str(portal), "--demand", "m-32",
                                      "--slug", "portal", "--json")
            self.assertEqual(code, 0, w0)
            old_portal = Path(w0["path"])
            (old_portal / "app.txt").write_text("portal commit\n", encoding="utf-8")
            git(old_portal, "commit", "-q", "-am", "portal local")
            (old_portal / "app.txt").write_text("portal dirty\n", encoding="utf-8")
            (old_portal / "portal-extra.txt").write_text("untracked portal\n", encoding="utf-8")
            head_portal = git(old_portal, "rev-parse", "HEAD")

            code, w1 = self.aidw_json(root, "worktree", "create", "--repo", str(api), "--demand", "m-32",
                                      "--slug", "api", "--json")
            self.assertEqual(code, 0, w1)
            old_api = Path(w1["path"])
            (old_api / "api.txt").write_text("api commit\n", encoding="utf-8")
            git(old_api, "commit", "-q", "-am", "api local")
            (old_api / "api.txt").write_text("api dirty\n", encoding="utf-8")
            (old_api / "api-extra.txt").write_text("untracked api\n", encoding="utf-8")
            head_api = git(old_api, "rev-parse", "HEAD")

            code, mig = self.aidw_json(root, "worktree", "t3-migrate", "--demand", "m-32", "--json",
                                       env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            self.assertEqual(code, 0, mig)
            ws = mig["launch"]["workspaceStrategy"]
            self.assertEqual((ws["branch"], ws["baseRef"], ws["startFromOrigin"]),
                             ("feature/32-portal", "main", False))
            self.assertEqual(len(ws["repositories"]), 2)
            self.assertEqual(git(old_portal, "rev-parse", "--abbrev-ref", "HEAD"), "HEAD")
            self.assertEqual(git(old_api, "rev-parse", "--abbrev-ref", "HEAD"), "HEAD")

            # Idempotent second call keeps the same shared baseRef and backup
            code, mig2 = self.aidw_json(root, "worktree", "t3-migrate", "--demand", "m-32", "--json",
                                        env_extra={**env, "T3CODE_THREAD_ID": "th-0"})
            self.assertEqual((code, mig2["backup"]), (0, mig["backup"]))
            self.assertEqual(mig2["launch"]["workspaceStrategy"]["baseRef"], "main")

            # T3 creates `<launch_branch>-2` in portal (since branch already exists) and `<launch_branch>` in api
            task = tmp / "t3wt" / "workspace" / "feature-32-portal-x"
            new_portal, new_api = task / "repos" / "Aplicação", task / "repos" / "Api"
            git(portal, "worktree", "add", "-q", "-b", "feature/32-portal-2", str(new_portal), "main")
            git(api, "worktree", "add", "-q", "-b", "feature/32-portal", str(new_api), "main")

            code, ad = self.aidw_json(root, "worktree", "adopt", "--demand", "m-32", "--path", str(new_portal),
                                      "--json", env_extra=env)
            self.assertEqual(code, 0, ad)
            self.assertEqual(sorted(ad["migrated"]), sorted([old_portal.as_posix(), old_api.as_posix()]))
            self.assertEqual(git(new_portal, "rev-parse", "--abbrev-ref", "HEAD"), "feature/32-portal")
            self.assertEqual(git(new_api, "rev-parse", "--abbrev-ref", "HEAD"), "feature/32-api")
            self.assertEqual(git(portal, "branch", "--list", "feature/32-portal-2"), "")
            self.assertEqual(git(api, "branch", "--list", "feature/32-portal"), "")
            self.assertEqual(git(new_portal, "rev-parse", "HEAD"), head_portal)
            self.assertEqual(git(new_api, "rev-parse", "HEAD"), head_api)
            self.assertEqual((new_portal / "app.txt").read_text(encoding="utf-8"), "portal dirty\n")
            self.assertEqual((new_portal / "portal-extra.txt").read_text(encoding="utf-8"), "untracked portal\n")
            self.assertEqual((new_api / "api.txt").read_text(encoding="utf-8"), "api dirty\n")
            self.assertEqual((new_api / "api-extra.txt").read_text(encoding="utf-8"), "untracked api\n")
            self.assertFalse(old_portal.exists())
            self.assertFalse(old_api.exists())
            demand = json.loads((root / "contexts" / "exemplo" / "demandas" / "m-32" / "demand.json")
                                .read_text(encoding="utf-8"))
            self.assertEqual(demand["t3_migration"]["status"], "done")

    def test_context_refuses_code_in_demand_folder(self) -> None:
        """`context check` (and so `/aidw:done`) refuses a .git, a gitlink or a junction under the context's
        demand folder."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            ctx = root / "contexts" / "exemplo"
            demands = ctx / "demandas"
            git(ctx, "init", "-q", "-b", "main")

            def errors() -> list[str]:
                code, chk = self.aidw_json(root, "context", "check", "exemplo", "--no-fetch", "--json")
                return [e for e in chk["errors"] if "demand folder" in e or "gitlink" in e]

            self.assertEqual(errors(), [])
            (demands / "us-1" / "code" / ".git").mkdir(parents=True)
            self.assertTrue(any("Git repository" in e for e in errors()))
            shutil.rmtree(demands / "us-1" / "code")
            (tmp / "elsewhere").mkdir()
            (tmp / "elsewhere" / "keep.txt").write_text("keep\n", encoding="utf-8")
            load_aidw(root).make_link(demands / "us-1" / "link", tmp / "elsewhere")
            self.assertTrue(any("junction/symlink" in e for e in errors()))
            load_aidw(root).remove_link(demands / "us-1" / "link")
            self.assertTrue((tmp / "elsewhere" / "keep.txt").is_file())
            sha = "1" * 40
            git(ctx, "update-index", "--add", "--cacheinfo", f"160000,{sha},demandas/us-2/sub")
            self.assertTrue(any("gitlink" in e for e in errors()))


class SessionModeTest(unittest.TestCase):
    """F5: demand set/show/list, `session bind --mode` and the session hooks (UserPromptSubmit ends the mode;
    SessionStart reminds it)."""

    def test_demand_and_orchestrator_mode(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            wt = WorktreeTest()
            code, d = wt.aidw_json(root, "demand", "set", "us-5", "--status", "active", "--step", "UNDERSTAND",
                                   "--title", "Test", "--json")
            self.assertEqual((code, d["step"], d["status"]), (0, "UNDERSTAND", "active"), d)
            code, d = wt.aidw_json(root, "demand", "set", "us-5", "--step", "IMPLEMENT", "--json")
            self.assertEqual([h["step"] for h in d["history"]], ["UNDERSTAND", "IMPLEMENT"])
            code, bad = wt.aidw_json(root, "demand", "set", "us-5", "--step", "ANYTHING", "--json")
            self.assertEqual(code, 1)
            wt.aidw_json(root, "demand", "set", "us-6", "--status", "done", "--json")
            code, lst = wt.aidw_json(root, "demand", "list", "--active", "--json")
            self.assertEqual([x["id"] for x in lst["demands"]], ["us-5"])
            code, show = wt.aidw_json(root, "demand", "show", "us-5")
            self.assertEqual(show["title"], "Test")
            self.assertNotIn("mode", lst["demands"][0], "the session mode left in flow v3")
            proc = run_aidw(root, "demand", "set", "us-5", "--note", "waiting")
            self.assertEqual((proc.returncode, proc.stdout.strip()), (0, "us-5: IMPLEMENT (active)"),
                             "without --json, one line: the whole demand.json would only weigh on the orchestrator chat")
            proc = run_aidw(root, "demand", "set", "us-5", "--step", "ANYTHING")
            self.assertEqual(proc.returncode, 1)
            self.assertTrue(proc.stdout.startswith("error: unknown step"), proc.stdout)
            # panel V2: summary, steps outside AiDW and PR per repository
            code, d = wt.aidw_json(root, "demand", "set", "us-5", "--summary", "Line 1\nLine 2", "--step",
                                   "CODE_REVIEW", "--json")
            self.assertEqual((code, d["summary"], d["step"]), (0, "Line 1\nLine 2", "CODE_REVIEW"), d)
            code, bad = wt.aidw_json(root, "demand", "set", "us-5", "--summary", "1\n2\n3\n4\n5", "--json")
            self.assertEqual(code, 1, "summary over 4 lines")
            code, bad = wt.aidw_json(root, "demand", "set", "us-5", "--pr", "Front=7789", "--json")
            self.assertEqual(code, 1, "a repository the demand does not have")
            code, bad = wt.aidw_json(root, "demand", "set", "us-5", "--pr", "Front", "--json")
            self.assertEqual(code, 1, "--pr without a number")
            code, d = wt.aidw_json(root, "demand", "set", "us-5", "--step", "QA_TEST", "--json")
            self.assertEqual(d["history"][-1]["step"], "QA_TEST")
            demand_file = Path(d["folder"]) / "demand.json"
            data = json.loads(demand_file.read_text(encoding="utf-8"))
            data["repos"] = [{"repo": "C:/p/App.Front", "path": "C:/wt/us-5/App.Front", "branch": "b"}]
            demand_file.write_text(json.dumps(data), encoding="utf-8")
            code, d = wt.aidw_json(root, "demand", "set", "us-5", "--pr", "app.front=7789", "--json")
            self.assertEqual((code, d["repos"][0]["pr"]), (0, "7789"), d)
            # /aidw:list: dropped closes like done; --active groups by whose turn it is, with idle days and PRs
            code, lst = wt.aidw_json(root, "demand", "list", "--active", "--json")
            self.assertEqual((lst["demands"][0]["group"], lst["demands"][0]["prs"], lst["demands"][0]["idle_days"]),
                             ("outside", ["App.Front=7789"], 0), "QA_TEST waits outside AiDW")
            wt.aidw_json(root, "demand", "set", "us-8", "--status", "paused", "--json")
            code, d = wt.aidw_json(root, "demand", "set", "us-9", "--status", "active", "--step", "PLAN", "--json")
            old = json.loads((Path(d["folder"]) / "demand.json").read_text(encoding="utf-8"))
            old["updated"] = "2020-01-01T00:00:00"
            (Path(d["folder"]) / "demand.json").write_text(json.dumps(old), encoding="utf-8")
            wt.aidw_json(root, "demand", "set", "us-10", "--status", "active", "--step", "PLAN", "--json")
            code, d = wt.aidw_json(root, "demand", "set", "us-10", "--status", "dropped", "--json")
            self.assertEqual((code, d["status"]), (0, "dropped"), d)
            code, lst = wt.aidw_json(root, "demand", "list", "--active", "--json")
            self.assertEqual({x["id"]: x["group"] for x in lst["demands"]},
                             {"us-5": "outside", "us-8": "paused", "us-9": "stale"}, "dropped and done are closed")
            code, all_ = wt.aidw_json(root, "demand", "list", "--json")
            self.assertNotIn("group", next(x for x in all_["demands"] if x["id"] == "us-10"))
            proc = run_aidw(root, "demand", "list", "--active")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertLess(proc.stdout.index("Waiting outside AiDW"), proc.stdout.index("Paused"))
            self.assertLess(proc.stdout.index("Paused"), proc.stdout.index("Idle for more than 14 days"))
            self.assertIn("PR App.Front=7789", proc.stdout)
            self.assertNotIn("us-10", proc.stdout)
            self.assertIn("Idle for more than 30 days",
                          run_aidw(root, "demand", "list", "--active", "--stale-days", "30").stdout)

            hook = lambda payload: subprocess.run([sys.executable, str(root / "aidw_guard.py")],  # noqa: E731
                                                  input=json.dumps(payload), capture_output=True, text=True,
                                                  encoding="utf-8", timeout=30).stdout
            base = {"session_id": "s1", "cwd": str(tmp)}
            self.assertEqual(hook({**base, "hook_event_name": "UserPromptSubmit", "prompt": "hi, how are you?"}), "")
            self.assertFalse((root / "state" / "sessions.json").exists(), "a plain message writes nothing")
            self.assertEqual(hook({**base, "hook_event_name": "SessionStart", "source": "compact"}), "")
            sessions = lambda: json.loads((root / "state" / "sessions.json").read_text(encoding="utf-8"))  # noqa: E731
            bind = lambda sid, *a: wt.aidw_json(root, "session", "bind", "--session", sid, *a, "--json")  # noqa: E731
            # `/aidw <text>` does not turn the mode on by itself: the router does, once the mode is chosen
            hook({**base, "hook_event_name": "UserPromptSubmit", "prompt": "/aidw go us-5 continue"})
            self.assertEqual(hook({**base, "hook_event_name": "SessionStart", "source": "compact"}), "")
            code, d = bind("s1", "--mode", "go", "--request", "us-5 continue")
            self.assertEqual((code, d["mode"], d["argument"]), (0, "go", "us-5 continue"), d)
            out = json.loads(hook({**base, "hook_event_name": "SessionStart", "source": "compact"}))
            ctx = out["hookSpecificOutput"]["additionalContext"]
            self.assertIn("orchestrator mode", ctx)
            self.assertIn("aidw/skills/aidw/SKILL.md and ", ctx)
            self.assertIn("aidw/skills/aidw/modes/go.md", ctx)
            self.assertIn("us-5 continue", ctx)
            self.assertIn("/aidw exit", ctx)
            self.assertLess(len(ctx.encode()), 2000, "the hook only injects ~2 KB")
            self.assertEqual(hook({"session_id": "s2", "hook_event_name": "SessionStart", "source": "compact"}), "")
            code, d = bind("s1", "--mode", "diff")
            self.assertEqual(code, 1, "diff, exit and the skills are not orchestrator modes")
            hook({**base, "hook_event_name": "UserPromptSubmit", "prompt": "/aidw exit"})
            self.assertNotIn("s1", sessions(), "/aidw exit leaves the mode")
            for n, leave in enumerate(("/aidw:aidw exit", "/aidw:done", "/aidw:exit", "$aidw exit", "$aidw-done")):
                sx = f"x{n}"
                bind(sx, "--mode", "survey")
                hook({"session_id": sx, "cwd": str(tmp), "hook_event_name": "UserPromptSubmit", "prompt": leave})
                self.assertNotIn(sx, sessions(), leave)
            for keep in ("/aidw exited the room", "/aidw diff", "/aidw:list", "$aidw go 5"):
                bind("k1", "--mode", "go")
                hook({"session_id": "k1", "cwd": str(tmp), "hook_event_name": "UserPromptSubmit", "prompt": keep})
                self.assertIn("k1", sessions(), keep)
            # each mode resumes with its own file; a Codex session with the Codex skill
            for n, mode in enumerate(("survey", "ask", "fix", "kb-review")):
                bind(f"m{n}", "--mode", mode)
                out = json.loads(hook({"session_id": f"m{n}", "hook_event_name": "SessionStart", "source": "compact"}))
                self.assertIn(f"aidw/skills/aidw/modes/{mode}.md", out["hookSpecificOutput"]["additionalContext"])
            registry = sessions()
            registry["c1"] = {**registry["m0"], "provider": "codex", "mode": "investigate"}
            (root / "state" / "sessions.json").write_text(json.dumps(registry), encoding="utf-8")
            ctx_codex = json.loads(hook({"session_id": "c1", "hook_event_name": "SessionStart", "source": "compact"}))[
                "hookSpecificOutput"]["additionalContext"]
            self.assertIn("/aidw/modes/investigate.md", ctx_codex)
            self.assertNotIn("marketplace", ctx_codex)
            self.assertIn("$aidw exit", ctx_codex)
            code, d = wt.aidw_json(root, "demand", "set", "us-8", "--step", "ESTIMATE", "--json")
            self.assertEqual((code, d["step"]), (0, "ESTIMATE"), d)

            # session bind: the demand comes from the registry, with context and folder, for any id (a free demand
            # without a number)
            with unittest.mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "t1"}):
                code, d = wt.aidw_json(root, "session", "bind", "--json")
                self.assertEqual((code, d.get("demand")), (0, None), d)
                code, d = wt.aidw_json(root, "session", "bind", "--demand", "feat-does-not-exist", "--json")
                self.assertEqual(code, 1, "a demand without demand.json does not bind")
                code, d = wt.aidw_json(root, "demand", "set", "feat-panel-v5", "--status", "active", "--json")
                self.assertEqual(code, 0, d)
                entry = sessions()["t1"]
                self.assertEqual((entry["demand"], entry["context"]), ("feat-panel-v5", d["context"]))
                self.assertTrue(entry["folder"].endswith("/feat-panel-v5"), entry)
                code, d = wt.aidw_json(root, "session", "bind", "--demand", "us-8", "--json")
                self.assertEqual((code, sessions()["t1"]["demand"]), (0, "us-8"), d)
            out = json.loads(hook({"session_id": "t1", "hook_event_name": "SessionStart", "source": "compact"}))
            self.assertIn("on demand us-8", out["hookSpecificOutput"]["additionalContext"])
            with unittest.mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "t3"}):
                wt.aidw_json(root, "session", "bind", "--json")
                code, d = wt.aidw_json(root, "demand", "set", "inv-api-timeout", "--step", "ANSWER", "--json")
                self.assertEqual((code, d["step"]), (0, "ANSWER"), d)
            out = json.loads(hook({"session_id": "t3", "hook_event_name": "SessionStart", "source": "compact"}))
            self.assertIn("aidw/skills/aidw/modes/investigate.md", out["hookSpecificOutput"]["additionalContext"],
                          "bound without --mode (an older bind): the demand's prefix gives the mode")
            with unittest.mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "t2"}):
                wt.aidw_json(root, "demand", "set", "us-8", "--step", "DONE", "--json")
            self.assertNotIn("t2", sessions(), "demand set outside orchestrator mode does not bind the session")
            code, d = wt.aidw_json(root, "session", "unbind", "--session", "t1", "--json")
            self.assertNotIn("t1", sessions())

    def test_context_and_corrupt_file(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            wt = WorktreeTest()
            folder = root / "contexts" / "exemplo" / "demandas"
            (folder / "us-8").mkdir(parents=True)
            (folder / "us-8" / "demand.json").write_text(json.dumps({"id": "us-8", "context": "other"}), encoding="utf-8")
            code, lst = wt.aidw_json(root, "demand", "list", "--json")
            self.assertEqual(lst["demands"], [], "a demand of another context does not show")
            code, err = wt.aidw_json(root, "demand", "set", "us-8", "--step", "IMPLEMENT", "--json")
            self.assertEqual(code, 1)
            self.assertIn("context", err["error"])
            (folder / "us-9").mkdir()
            (folder / "us-9" / "demand.json").write_text("{broken", encoding="utf-8")
            code, d = wt.aidw_json(root, "demand", "set", "us-9", "--step", "IMPLEMENT", "--json")
            self.assertEqual(code, 0, d)
            self.assertIn("unreadable", d["warning"])
            self.assertTrue(list((folder / "us-9").glob("demand.json.*.bak")), "the unreadable file is kept")

    def test_plugin_carries_hooks_and_protocol(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            aidw = load_aidw(root)
            plug = aidw.build_plugin(aidw.load_config(), aidw.load_catalog(), aidw.Report(quiet=True))
            files = plug["files"]
            hooks = json.loads(files["plugins/aidw/hooks/hooks.json"])["hooks"]
            self.assertEqual(set(hooks), {"PreToolUse", "UserPromptSubmit", "SessionStart", "WorktreeCreate",
                                          "WorktreeRemove"})
            self.assertEqual(hooks["SessionStart"][0]["matcher"], "startup|compact|resume")
            self.assertIn("aidw_guard.py", hooks["UserPromptSubmit"][0]["hooks"][0]["command"])
            market = json.loads(files[".claude-plugin/marketplace.json"])
            self.assertEqual([p["name"] for p in market["plugins"]], ["aidw"])
            skill = files["plugins/aidw/skills/aidw/SKILL.md"].decode("utf-8")
            mode = lambda m: files[f"plugins/aidw/skills/aidw/modes/{m}.md"].decode("utf-8")  # noqa: E731
            orq = mode("go")
            self.assertIn("| `plan_ready` | `PLAN_APPROVAL` |", orq, "the go mode carries the routing rules")
            for step in ("project detect --json", "demand list --active --json", "do not start over",
                         "demand set <id> --step <ACTION>", "EnterWorktree"):
                self.assertIn(step, orq)
            self.assertLess(orq.index("When called"), orq.index("# ROLE"), "the protocol comes before the rest")
            # the router: the modes, the suggestion, the question and the bind, then the shared part once
            for part in ("name: aidw", "disable-model-invocation: true", "$ARGUMENTS", "**The first word is a mode**",
                         "AskUserQuestion", "session bind --mode <mode>", "`pr-review` is `go` with the request",
                         "Skill tool", "| `suporte-exemplo` | `/aidw suporte-exemplo <número do chamado>` |",
                         "`/aidw diff [repo\\|exit]`", "## Runtime", "## How to delegate", "## Skills", "# Policies"):
                self.assertIn(part, skill)
            self.assertLess(skill.index("## 2. Start the mode"), skill.index("## Runtime"))
            for m in ("go", "fix", "survey", "ask", "investigate", "card", "kb-review", "refine", "explain", "exit",
                      "diff"):
                for shared in ("\n## Runtime\n", "\n## How to delegate\n", "\n# Policies\n", "\n## Systems\n"):
                    self.assertNotIn(shared, mode(m), f"{m}: the shared part is only in SKILL.md")
                self.assertNotIn("---\nname:", mode(m), "a mode file is not a skill")
            listing = files["plugins/aidw/skills/list/SKILL.md"].decode("utf-8")
            for part in ("name: list", "disable-model-invocation: true", "demand list --active", "--status dropped",
                         "/aidw go <id>", "/aidw:done", "Never close on your own"):
                self.assertIn(part, listing)
            diff = mode("diff")
            for step in ("ExitWorktree", 'action: "keep"', 'name: "<demand>/<folder>"', "worktree list --json",
                         "**after**", "`exit`: the demand folder"):
                self.assertIn(step, diff)
            self.assertIn("/aidw diff exit", orq)
            self.assertIn("workflow `survey`", orq)
            survey = mode("survey")
            self.assertIn("**Survey:**", survey)
            # the survey's lean orchestrator: only the explorer, the procedure inside, without development
            self.assertLess(survey.index("**Survey:**"), survey.index("# ROLE"))
            for part in ("# STEPS", "`UNDERSTAND` → `EXPLORE` → `ESTIMATE` → `FINAL_REVIEW`", "## 4. Estimate",
                         "/aidw go <id>", "`aidw:explorer`", "`aidw:researcher`"):
                self.assertIn(part, survey)
            for gone in ("# WORKFLOW", "## Workflows", "**Panel**", "`aidw:coder`", "EnterWorktree",
                         "*survey* `"):
                self.assertNotIn(gone, survey)
            self.assertLess(len(survey), len(orq), "smaller than the go mode, even with the procedure inside")
            # the other lean modes: their own prompt, only the roles they delegate to, no workflows
            lean = {"ask": ("`ask-<slug>`", "answer-<id>.md", ("`aidw:researcher`",)),
                    "investigate": ("`inv-<slug>`", "investigation-<id>.md", ("`aidw:researcher`", "`aidw:documenter`")),
                    "card": ("`card-<slug>`", "workitem-<id>.md", ("`aidw:documenter`",)),
                    "kb-review": ("`kb-review-<YYYY-MM-DD>`", "kb-review-<id>.md", ()),
                    "refine": ("`ref-<slug>`", "refine-<card>.md", ("`aidw:researcher`",)),
                    "explain": ("`exp-<slug>`", "explain-<topic>.md", ("`aidw:researcher`",))}
            for m, (demand_id, artifact, roles) in lean.items():
                text = mode(m)
                for part in (demand_id, artifact, "`UNDERSTAND` → `EXPLORE`", "`ANSWER`", "`aidw:explorer`", *roles):
                    self.assertIn(part, text, m)
                for gone in ("# WORKFLOW", "## Workflows", "`aidw:coder`", "`aidw:reviewer`", "EnterWorktree"):
                    self.assertNotIn(gone, text, m)
                self.assertLess(len(text), len(orq), m)
            self.assertNotIn("`aidw:documenter`", mode("ask"))
            fix = mode("fix")
            for part in ("**Fix (short path):**", "*short-path*", "suggest `/aidw go <id>`",
                         "skills/aidw/modes/go.md` and follow it"):
                self.assertIn(part, fix)
            self.assertNotIn("# WORKFLOW", fix, "fix reads go's file instead of a copy of it")
            self.assertIn("plugins/aidw/reference/survey.md", files)
            for ref in ("short-path", "testing", "pr-triage", "pr-review"):
                self.assertIn(f"plugins/aidw/reference/{ref}.md", files)
            for old in ("caminho-curto", "testes", "triagem-pr", "levantamento"):
                self.assertNotIn(f"plugins/aidw/reference/{old}.md", files, "old reference names are not generated")
            self.assertIn("--status paused", mode("exit"))
            self.assertIn("session unbind", mode("exit"))
            for old in ("lev", "sair", "conhecimento", "contexto-usar", "preparar-worktree", "verificar-premissa"):
                self.assertNotIn(f"plugins/aidw/skills/{old}/SKILL.md", files, "old names are not generated")


class RouterTest(unittest.TestCase):
    """Plan v4 F3: the single entry `/aidw <text>` — the router's suggestion, the first-word shortcut, one file per
    mode and the same instructions per mode as the old commands had (only deduplicated)."""

    def test_suggestion_and_shortcut(self) -> None:
        aidw = load_aidw(REPO)
        modes = (*aidw.MODE_SOURCES, "knowledge", "context", "suporte-exemplo")
        cases = {
            # first word: straight to the mode (any case), the request is the rest
            "survey 1234": ("survey", True), "FIX us-1 bug 5": ("fix", True), "context use x": ("context", True),
            "pr-review 77": ("pr-review", True), "suporte-exemplo 991": ("suporte-exemplo", True),
            "exit": ("exit", True), "diff front": ("diff", True), "": ("go", True), "   ": ("go", True),
            # otherwise: the suggestion the router asks about
            "estimar o card 1234": ("survey", False), "how many points is us-1234?": ("survey", False),
            "https://dev.azure.com/org/p/_git/repo/pullrequest/5678": ("pr-review", False),
            "https://github.com/o/r/pull/12": ("pr-review", False), "1234 pr 5678": ("pr-review", False),
            "revisa a PR do João": ("pr-review", False),
            "how does the token expire?": ("ask", False), "como funciona o login": ("ask", False),
            "onde é decidido o frete": ("ask", False),
            "1234": ("go", False), "us-1234": ("go", False), "https://dev.azure.com/o/p/_workitems/edit/1234": ("go", False),
            "add a dark mode to the settings screen": ("go", False),
            "us-1234 bug 5678 returned by QA": ("fix", False), "ajustar o texto do botão na us-77": ("fix", False),
            "NullReferenceException in the log of the import job": ("investigate", False),
            "erro 500 ao emitir o pedido": ("investigate", False),
            "refinamento da sprint 48": ("refine", False), "explica o card 1234": ("explain", False),
            "criar uma dívida técnica para o retry": ("card", False),
            "revisar as notas da base de conhecimento do sistema A": ("kb-review", False),
            "o que sabemos do sistema A": ("knowledge", False), "trocar de contexto": ("context", False),
            "analisar o suporte-exemplo 55": ("suporte-exemplo", False),
        }
        for text, expected in cases.items():
            self.assertEqual(aidw.suggest_mode(text, modes), expected, text)
        # a mode that is not installed is never suggested (knowledge without the skill → the next rule)
        self.assertEqual(aidw.suggest_mode("o que sabemos do sistema A?", tuple(aidw.MODE_SOURCES)), ("ask", False))
        self.assertEqual(aidw.suggest_mode("knowledge x", tuple(aidw.MODE_SOURCES))[1], False)
        for mode, _, why in aidw.ROUTER_RULES:
            self.assertIn(mode, modes, f"rule for an unknown mode: {mode}")
            self.assertTrue(why, mode)

    def test_every_mode_has_its_file_and_its_instructions(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            aidw = load_aidw(root)
            plug = aidw.build_plugin(aidw.load_config(), aidw.load_catalog(), aidw.Report(quiet=True))
            files, b = plug["files"], plug["build"]
            skill = files["plugins/aidw/skills/aidw/SKILL.md"].decode("utf-8")
            mode_file = lambda m: files[f"plugins/aidw/skills/aidw/modes/{m}.md"].decode("utf-8")  # noqa: E731
            written = sorted(k.rsplit("/", 1)[1][:-3] for k in files if k.startswith("plugins/aidw/skills/aidw/modes/"))
            self.assertEqual(written, sorted(m for m in aidw.MODE_SOURCES if m != "pr-review"),
                             "one file per mode (pr-review is go with `pr <n>`)")
            for m in aidw.MODE_SOURCES:
                self.assertIn(f"| `{m}` | `/aidw {m}", skill, f"{m} in the router table")
                if aidw.MODE_SOURCES[m]:
                    self.assertTrue(aidw.MODE_SOURCES[m].is_file(), m)
            for name in ("knowledge", "context", "suporte-exemplo"):
                self.assertIn(f"| `{name}` | `/aidw {name}", skill, f"the skill mode {name} is offered")
            self.assertNotIn("| `done` |", skill, "done stays a command of its own")
            # the shared part is written once, in SKILL.md; each mode keeps exactly its own text
            self.assertEqual(skill.count(b["common_md"].strip()), 1)
            for m, data in b["modes"].items():
                text = mode_file(m)
                if data["intro"]:
                    self.assertIn(data["intro"], text, m)
                self.assertIn(f"# {data['title']}", text, m)
                if data.get("base"):  # fix: go's file, after its own intro
                    self.assertIn(f"skills/aidw/modes/{data['base']}.md` and follow it", text)
                    continue
                self.assertIn(data["md"].strip(), text, m)
                self.assertNotIn(b["common_md"].strip()[:400], text, f"{m}: no copy of the shared part")
                roles = aidw.csv_field(data.get("roles", ""))
                team = text.split("## Team", 1)[1].split("##", 1)[0]
                for role, a in b["resolved"].items():
                    if role != aidw.ORCHESTRATOR and a["enabled"]:
                        self.assertEqual(f"`aidw:{a['name']}`" in team, not roles or role in roles, f"{m}: {role}")
            # go gets the whole orchestrator (routing rules, workflows) and the survey its procedure inline
            go = mode_file("go")
            self.assertIn("## Routing rules", go)
            self.assertIn("## Workflows", go)
            self.assertIn(b["orchestrator_refs"]["survey"]["body"][:300], mode_file("survey"))
            self.assertEqual(b["orchestrator_md"], b["modes"]["go"]["md"] + "\n" + b["common_md"])

    def test_docs_list_the_entry_and_not_the_old_commands(self) -> None:
        aidw = load_aidw(REPO)
        docs = [REPO / "docs" / "commands.md", REPO / "docs" / "pt-BR" / "commands.md"]
        for doc in docs:
            text = doc.read_text(encoding="utf-8")
            for m in (*aidw.MODE_SOURCES, "knowledge", "context"):
                self.assertIn(f"`/aidw {m}", text, f"{doc.name}: {m}")
            for cmd in ("`/aidw:list", "`/aidw:done`", "`/aidw <"):
                self.assertIn(cmd, text, doc)
        old = re.compile(r"/aidw:(?:go|survey|fix|ask|investigate|card|kb-review|refine|explain|knowledge|context|"
                         r"exit|diff)\b|\$aidw-(?:go|survey|fix|ask|investigate|card|kb-review|refine|explain|exit)\b")
        sources = [REPO / "README.md", REPO / "README.pt-BR.md", *sorted((REPO / "docs").rglob("*.md")),
                   *sorted((REPO / "orchestrator").rglob("*.md")), *sorted((REPO / "skills").rglob("*.md")),
                   REPO / "aidw.py"]
        for path in sources:
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if old.search(line):
                    self.assertRegex(line, r"\b(?:now|agora)\b", f"{path.relative_to(REPO)}:{n}: an old command "
                                     "only as \"now `/aidw ...`\"")


class ContextTest(unittest.TestCase):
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
            wt = WorktreeTest()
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
            wt = WorktreeTest()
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

    def test_demand_folder_excludes_the_root_claude_md(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            wt = WorktreeTest()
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
            wt = WorktreeTest()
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
            wt = WorktreeTest()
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
            wt = WorktreeTest()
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


class KnowledgeTest(unittest.TestCase):
    """`aidw.py kb`: the context's knowledge base (notes linked by [[links]])."""

    def test_show_brief_and_collect(self) -> None:
        """Flow v3: `kb show --brief` without the list of who cites the note, and `kb collect <id>` gathering what the
        demand learned (*Knowledge base* sections, learnings, the summary's notes and the plan's decisions) for
        /aidw:done."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            full = run_aidw(root, "kb", "show", "sistema-a")
            brief = run_aidw(root, "kb", "show", "sistema-a", "--brief")
            self.assertEqual(brief.returncode, 0, brief.stderr)
            self.assertIn("## Cited by", full.stdout)
            self.assertNotIn("## Cited by", brief.stdout)
            self.assertIn("cited by 2 note(s)", brief.stdout)

            demand = root / "contexts" / "exemplo" / "demandas" / "us-9"
            demand.mkdir(parents=True)
            (demand / "exploration-route.md").write_text(
                "# Exploration\n\n## Q1 where\n- fact\n\n## Knowledge base\n- new → [[sistema-a]]: route X — `a.cs:1`\n",
                encoding="utf-8")
            (demand / "plan-us-9.md").write_text(
                "# Plan v1\n\n## Decisions made\n| 1 | Topic | Decision | user, 2026-10-23 |\n\n## Goal\nx\n",
                encoding="utf-8")
            (demand / "plan-us-9-v1.md").write_text("## Decisions made\nstale\n", encoding="utf-8")
            (demand / "review-us-9-r1.md").write_text("### R1-01 — SUGGESTION — `a.cs:2`\n", encoding="utf-8")
            (demand / "learnings-us-9.md").write_text("- Tech Lead decision → [[sistema-a]]\n", encoding="utf-8")
            (demand / "summary-us-9.md").write_text("# Summary\n\n## Knowledge\n- `sistemas/sistema-a.md` — core\n",
                                                    encoding="utf-8")
            (demand / "metrics.md").write_text("## Knowledge base\n- never collected\n", encoding="utf-8")
            out = run_aidw(root, "kb", "collect", "us-9")
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            text = (demand / "collect-us-9.md").read_text(encoding="utf-8")
            self.assertIn("## exploration-route.md", text)
            self.assertIn("route X", text)
            self.assertNotIn("## Q1", text, "only the report's Knowledge base section")
            self.assertIn("user, 2026-10-23", text)
            self.assertNotIn("stale", text, "the plan's old version does not go in")
            self.assertNotIn("review-us-9-r1.md", text, "a report without the section does not go in")
            self.assertIn("Tech Lead decision", text)
            self.assertIn("(notes cited by the summary)", text)
            self.assertNotIn("never collected", text, "the metrics are not collected")
            self.assertNotEqual(run_aidw(root, "kb", "collect", "does-not-exist").returncode, 0)

            # a refinement: the answered questions of each card are decisions; the open ones are not collected
            ref = root / "contexts" / "exemplo" / "demandas" / "ref-sprint-48"
            ref.mkdir(parents=True)
            (ref / "refine-us-1.md").write_text(
                "# Refinamento\n\n## Dúvidas\n\n**Escopo**\n- **D1. Ainda aberta?** contexto *Para:* PO\n\n"
                "**Respondidas em 01/12**\n- **D2.** Só os 5 campos do card (PO, 01/12). *Para:* PO\n\n"
                "## Fontes\nsummary-us-1.md\n", encoding="utf-8")
            (ref / "refine-ref-sprint-48.md").write_text("# Refinamento\n\n## Quem responde\n**PO** — us-1 D1\n",
                                                         encoding="utf-8")
            out = run_aidw(root, "kb", "collect", "ref-sprint-48")
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            text = (ref / "collect-ref-sprint-48.md").read_text(encoding="utf-8")
            self.assertIn("## refine-us-1.md", text)
            self.assertIn("Só os 5 campos do card (PO, 01/12)", text)
            self.assertIn("**Respondidas em 01/12**", text)
            self.assertNotIn("Ainda aberta", text, "open questions are not decisions")
            self.assertNotIn("summary-us-1.md", text, "the next heading ends the group")
            self.assertNotIn("refine-ref-sprint-48.md", text, "the index has no answered group")

    def test_collect_effort_of_a_surveyed_demand(self) -> None:
        """A surveyed demand that reached the PR: the collect measures it from what the flow recorded, without the
        survey's own exploration (also the one of its open questions) and apart from what came after the PR."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            demand = root / "contexts" / "exemplo" / "demandas" / "dt-7"
            demand.mkdir(parents=True)
            (demand / "survey-dt-7.md").write_text(
                "## Estimate\n| Block | With AiDW (h) |\n|---|---|\n| x | 1–2 |\n| **Total dev** | **6–9 h · ~2 days to the PR** |\n\n"
                "- **Story points:** 8 — two systems\n", encoding="utf-8")
            steps = [("UNDERSTAND", "2026-11-04T09:00"), ("EXPLORE", "2026-11-04T09:10"), ("ESTIMATE", "2026-11-04T10:00"),
                     ("FINAL_REVIEW", "2026-11-04T10:30"), ("EXPLORE", "2026-11-05T09:00"),
                     ("FINAL_REVIEW", "2026-11-05T09:30"), ("DONE", "2026-11-09T08:00"), ("EXPLORE", "2026-11-09T08:05"),
                     ("PLAN", "2026-11-09T09:00"), ("IMPLEMENT", "2026-11-09T10:00"), ("REVIEW", "2026-11-09T11:00"),
                     ("CODER_FIX", "2026-11-10T09:00"), ("REVIEW", "2026-11-10T10:00"), ("PR", "2026-11-10T11:00"),
                     ("CODE_REVIEW", "2026-11-10T11:05"), ("CODER_FIX", "2026-11-12T09:00"),
                     ("CODE_REVIEW", "2026-11-12T10:00")]
            (demand / "demand.json").write_text(json.dumps(
                {"id": "dt-7", "history": [{"step": s, "at": a} for s, a in steps]}), encoding="utf-8")
            (demand / "metrics.md").write_text(
                "# Metrics\n\n| Date | Agent | Model | Effort | Label | State | Tool uses | Duration |\n|---|---|---|---|---|---|---|---|\n"
                "| 2026-11-04 | busca | sonnet | high | survey | exploration_complete | 40 | 3600s |\n"
                "| 2026-11-09 | busca | haiku | medium | levantamento-duvidas | exploration_complete | 9 | 600s |\n"
                "| 2026-11-09 | dev | sonnet | high | E1 | implementation_complete | 50 | 5400s |\n"
                "| 2026-11-10 | revisao | sonnet | high | E1 | review_approved | 20 | 1800s |\n"
                "| 2026-11-12 | dev | sonnet | medium | cr | implementation_complete | 10 | 720s |\n", encoding="utf-8")
            (demand / "orchestrator-metrics.md").write_text(
                "# Orchestrator metrics\n\n| Session | Duration |\n|---|---|\n| abc | 999s |\n\n## By step\n\n"
                "| Step | Turns | Duration |\n|---|---|---|\n| ESTIMATE | 3 | 900s |\n| PLAN | 2 | 600s |\n"
                "| REVIEW | 4 | 1200s |\n| CODE_REVIEW | 1 | 300s |\n", encoding="utf-8")
            out = run_aidw(root, "kb", "collect", "dt-7", "--json")
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            e = json.loads(out.stdout)["effort"]
            self.assertEqual((e["estimate_sp"], e["estimate_total"]), (8, "6–9 h · ~2 days to the PR"))
            self.assertEqual((e["dev_start"], e["pr_at"], e["days_to_pr"]), ("2026-11-09T08:05", "2026-11-10T11:00", 2))
            self.assertEqual((e["agents_hours_to_pr"], e["agents_hours_after_pr"]), (2.0, 0.2))
            self.assertEqual((e["orchestrator_hours_dev"], e["orchestrator_measured"]), (0.5, True))
            self.assertEqual((e["review_rounds"], e["fix_rounds"], e["returns_after_pr"]), (2, 1, 1))
            text = (demand / "collect-dt-7.md").read_text(encoding="utf-8")
            self.assertIn("## Effort (calibration of the survey)", text)
            self.assertIn("2 working day(s)", text)

    def test_knowledge_base(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            wt = WorktreeTest()
            kb = root / "contexts" / "exemplo" / "conhecimento"
            code, chk = wt.aidw_json(root, "kb", "check", "--json")
            self.assertEqual((code, chk["errors"], chk["notes"]), (0, [], 4), chk)

            code, a = wt.aidw_json(root, "kb", "show", "sistema-a", "--json")
            self.assertEqual(code, 0, a)
            self.assertEqual([l["key"] for l in a["links"]], ["sistema-b", "contrato-ab", "solicitacao"])
            self.assertEqual([b["key"] for b in a["backlinks"]], ["contrato-ab", "solicitacao"],
                             "[[sistemas/sistema-a.md|A]] also counts as a link to sistema-a")
            code, b = wt.aidw_json(root, "kb", "show", "sistema-b", "--json")
            self.assertEqual(b["meta"]["sistemas"], ["sistema-b"], "a block list, as Obsidian writes it")
            code, alias = wt.aidw_json(root, "kb", "show", "Protocolo", "--json")
            self.assertEqual(alias["key"], "solicitacao", "found by the alias, case-insensitive")
            code, miss = wt.aidw_json(root, "kb", "show", "does-not-exist", "--json")
            self.assertEqual(code, 1)

            code, found = wt.aidw_json(root, "kb", "search", "solicitacao", "--json")
            self.assertEqual(found["hits"][0]["key"], "solicitacao", "without the accent finds 'Solicitação'; the title weighs more")
            self.assertEqual({h["key"] for h in found["hits"]}, {"solicitacao", "sistema-a"})

            code, idx = wt.aidw_json(root, "kb", "index", "--json")
            index = (kb / "index.md").read_text(encoding="utf-8")
            self.assertIn("## Systems (2)", index)
            self.assertIn("| [[solicitacao\\|Solicitação]] | pedido, request |", index)
            code, chk = wt.aidw_json(root, "kb", "check", "--json")
            self.assertEqual(chk["errors"], [], "the generated index does not break the check")

            self.assertEqual(run_aidw(root, "apply").returncode, 0)
            gen = (root / ".aidw" / "agents" / "coder.md").read_text(encoding="utf-8")
            self.assertIn(f"- Knowledge: `{(kb / 'sistemas' / 'sistema-a.md').as_posix()}`", gen)
            self.assertIn("kb show <system|note>", gen)
            self.assertIn("a fact, not a rule", gen, "the note describes; the team guide and the policies decide")

            long_note = kb / "integracoes" / "contrato-ab.md"
            long_note.write_text(long_note.read_text(encoding="utf-8").replace("atualizado: 2026-10-07", "atualizado: 2020-01-01")
                                 + "".join(f"- line {i}\n" for i in range(160)), encoding="utf-8")
            code, chk = wt.aidw_json(root, "kb", "check", "--json")
            self.assertEqual(chk["errors"], [], "size and age are warnings, not errors")
            warnings = "\n".join(chk["warnings"])
            self.assertIn("contrato-ab.md: 1", warnings)
            self.assertIn("split into linked notes", warnings)
            self.assertIn("last checked on 2020-01-01", warnings)
            self.assertNotIn("solicitacao.md: last checked", warnings)

            (kb / "sistemas" / "sistema-b.md").unlink()
            (kb / "integracoes" / "quebrada.md").write_text(
                "---\ntipo: integracao\nresumo: x\nsistemas: [sistema-z]\natualizado: 2026-10-07\n---\n\n"
                "See [[inexistente]]. Password=abc12345\n", encoding="utf-8")
            (kb / "conceitos" / "sistema-a.md").write_text("---\ntipo: conceito\nresumo: x\n---\n", encoding="utf-8")
            code, chk = wt.aidw_json(root, "kb", "check", "--json")
            self.assertEqual(code, 1)
            errors = "\n".join(chk["errors"])
            for expected in ("repeated name 'sistema-a'", "broken link [[sistema-b]]", "broken link [[inexistente]]",
                             "`fontes` is missing", "sistema-z", "looks like a secret"):
                self.assertIn(expected, errors)
            self.assertTrue(any("system 'sistema-b' has no note" in w for w in chk["warnings"]), chk["warnings"])
            code, ctx = wt.aidw_json(root, "context", "check", "exemplo", "--json")
            self.assertEqual(code, 1)
            self.assertTrue(any(e.startswith("knowledge base:") for e in ctx["errors"]), ctx)

            code, made = wt.aidw_json(root, "context", "create", "novo", "--description", "Novo", "--json")
            novo = root / "contexts" / "novo"
            self.assertIn('[knowledge]\ndir = "conhecimento"', (novo / "context.toml").read_text(encoding="utf-8"))
            self.assertIn("# Knowledge base — Novo", (novo / "conhecimento" / "README.md").read_text(encoding="utf-8"))
            self.assertTrue((novo / "conhecimento" / "demandas").is_dir())
            graph = json.loads((novo / ".obsidian" / "graph.json").read_text(encoding="utf-8"))
            self.assertIn("path:conhecimento/sistemas", [g["query"] for g in graph["colorGroups"]],
                          "the vault is the context folder: the colors point inside the base")

    def test_vault_in_the_context_upstream_and_harvest(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            wt = WorktreeTest()
            ctx_dir = root / "contexts" / "exemplo"
            kb = ctx_dir / "conhecimento"
            note = kb / "sistemas" / "sistema-b.md"
            note.write_text(note.read_text(encoding="utf-8") + "\nFollows the policy [[regra]].\n", encoding="utf-8")
            code, chk = wt.aidw_json(root, "kb", "check", "--json")
            self.assertEqual(chk["errors"], [], "[[regra]] finds policies/regra.md: the vault is the context folder")
            code, b = wt.aidw_json(root, "kb", "show", "sistema-b", "--json")
            self.assertTrue(b["links"][0]["outside"][0].endswith("policies/regra.md"), b["links"])

            (kb / "conceitos" / "guia.md").write_text(
                "---\ntipo: conceito\nresumo: x\natualizado: 2026-10-07\n---\n\n[[sistema-a]]\n", encoding="utf-8")
            wt.aidw_json(root, "kb", "index", "--json")
            code, chk = wt.aidw_json(root, "kb", "check", "--json")
            self.assertTrue(any("'guia' also exists in shared/guia.md" in w for w in chk["warnings"]), chk)
            self.assertFalse(any("index.md out of date" in w for w in chk["warnings"]))
            (kb / "conceitos" / "guia.md").unlink()
            code, chk = wt.aidw_json(root, "kb", "check", "--json")
            self.assertTrue(any("index.md out of date" in w for w in chk["warnings"]), chk)
            wt.aidw_json(root, "kb", "index", "--json")
            self.assertIn("[[conhecimento/README|README]]", (kb / "index.md").read_text(encoding="utf-8"))

            guide = tmp / "guideline"
            guide.mkdir()
            for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"],
                         ["commit", "-q", "--allow-empty", "-m", "first"]):
                subprocess.run(["git", "-C", str(guide), *args], check=True)
            first = subprocess.run(["git", "-C", str(guide), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
            toml = ctx_dir / "context.toml"
            toml.write_text(toml.read_text(encoding="utf-8") + f'\n[upstream.guia]\nrepo = "{guide.as_posix()}"\n'
                            f'synced = "{first}"\ncovers = ["shared/guia.md"]\n', encoding="utf-8")
            code, ctx = wt.aidw_json(root, "context", "check", "exemplo", "--json")
            self.assertFalse(any("upstream" in w for w in ctx["warnings"]), "up to date: no warning")
            subprocess.run(["git", "-C", str(guide), "commit", "-q", "--allow-empty", "-m", "AutoMapper forbidden"], check=True)
            code, ctx = wt.aidw_json(root, "context", "check", "exemplo", "--json")
            self.assertTrue(any("upstream guia" in w and "AutoMapper forbidden" in w for w in ctx["warnings"]), ctx)

            # a checkout with a remote: `context check --upstream` fetches and compares with the remote, not the checkout
            clone = tmp / "guideline-clone"
            subprocess.run(["git", "clone", "-q", str(guide), str(clone)], check=True, capture_output=True)
            head = subprocess.run(["git", "-C", str(guide), "rev-parse", "HEAD"], capture_output=True,
                                  text=True).stdout.strip()
            toml.write_text(toml.read_text(encoding="utf-8").replace(f'repo = "{guide.as_posix()}"\nsynced = "{first}"',
                            f'repo = "{clone.as_posix()}"\nsynced = "{head}"'), encoding="utf-8")
            code, up = wt.aidw_json(root, "context", "check", "--upstream", "--json")
            self.assertEqual((code, up["warnings"]), (0, []), "clone up to date")
            subprocess.run(["git", "-C", str(guide), "commit", "-q", "--allow-empty", "-m", "New rule"], check=True)
            code, up = wt.aidw_json(root, "context", "check", "--upstream", "--no-fetch", "--json")
            self.assertEqual(up["warnings"], [], "without fetch the remote ref is the old one")
            code, up = wt.aidw_json(root, "context", "check", "--upstream", "--json")
            self.assertTrue(any("after" in w and "New rule" in w for w in up["warnings"]), up)
            self.assertTrue(any("behind" in w and "pull" in w for w in up["warnings"]), up)
            # the full check (default: the active context) fetches the upstreams too; --no-fetch does not
            subprocess.run(["git", "-C", str(guide), "commit", "-q", "--allow-empty", "-m", "Newer rule"], check=True)
            code, ctx = wt.aidw_json(root, "context", "check", "--no-fetch", "--json")
            self.assertFalse(any("Newer rule" in w for w in ctx["warnings"]), ctx)
            code, ctx = wt.aidw_json(root, "context", "check", "--json")
            self.assertTrue(any("upstream guia" in w and "Newer rule" in w for w in ctx["warnings"]), ctx)
            code, out = wt.aidw_json(root, "context", "check", "outro", "--upstream", "--json")
            self.assertEqual(code, 1, "--upstream is the active context's")

            wt.aidw_json(root, "demand", "set", "us-9", "--status", "done", "--json")
            demand_dir = root / "contexts" / "exemplo" / "demandas" / "us-9"
            (demand_dir / "learnings-us-9.md").write_text("- fact\n", encoding="utf-8")
            code, st = wt.aidw_json(root, "status", "--json")
            self.assertTrue(any("us-9" in a and "/aidw:done" in a for a in st["attention"]), st["attention"])
            (kb / "demandas").mkdir(exist_ok=True)
            (kb / "demandas" / "us-9.md").write_text("---\ntipo: demanda\nresumo: x\n---\n", encoding="utf-8")
            code, st = wt.aidw_json(root, "status", "--json")
            self.assertFalse(any("us-9" in a for a in st["attention"]), "harvested: no more warning")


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
            aidw.claude_cli = lambda args, rep, dry: calls.append(args) or True
            aidw.installed_plugins = lambda: {"aidw-exemplo@aidw-local": "1.0.0"}
            aidw.known_marketplaces = lambda: {"aidw-local"}
            aidw.user_mcp_servers = lambda: {}
            with contextlib.redirect_stdout(io.StringIO()):
                ok = aidw.install(aidw.load_config(), aidw.load_catalog(), dry=False, force=False, skip_cli=False)
            self.assertTrue(ok)
            self.assertIn(["plugin", "uninstall", "aidw-exemplo@aidw-local"], calls)
            self.assertIn(["plugin", "install", "aidw@aidw-local"], calls)
            manifest = json.loads((root / ".aidw" / "install-manifest.json").read_text(encoding="utf-8"))
            self.assertEqual((manifest["plugins"], manifest["context"]),
                             (["aidw@aidw-local"], "exemplo"))


class CodexInstallTest(unittest.TestCase):
    """install/uninstall --provider codex: only agents and aidw-* skills (the leftovers of old installs are
    `migrate`'s: MigrateTest); the user's hooks.json is not touched."""

    def test_install_uninstall_codex(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "exemplo")
            home, skills = tmp / "codex-home", tmp / "agents-skills"
            home.mkdir()
            user_hook = {"hooks": [{"type": "command", "command": "echo my-hook"}]}
            (home / "hooks.json").write_text(json.dumps({"hooks": {"Stop": [user_hook]}}), encoding="utf-8")

            proc = run_aidw(root, "install", "--provider", "codex")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue((home / "agents" / "aidw-coder.toml").is_file())
            entry = skills / "aidw"
            orq = (entry / "SKILL.md").read_text(encoding="utf-8")
            go = (entry / "modes" / "go.md").read_text(encoding="utf-8")
            self.assertIn("name: aidw\n", orq)
            self.assertIn("$aidw exit", go)
            self.assertIsNone(re.search(r"`/aidw[ :`]", orq + go), "Codex calls are `$aidw`")
            self.assertNotIn("`EnterWorktree` with the demand id", go, "Codex has no EnterWorktree")
            self.assertNotIn("AskUserQuestion", orq, "Codex asks in the chat")
            self.assertIn("/aidw-<name>/SKILL.md` and follow it", orq, "a skill mode: read its SKILL.md")
            self.assertNotIn("session bind", orq + go, "Codex sessions are not bound")
            self.assertNotIn("--profile aidw", go, "on Codex AiDW installs no profile")
            self.assertFalse((entry / "modes" / "diff.md").exists(), "Codex has no EnterWorktree: no diff mode")
            self.assertNotIn("`diff`", orq.split("## Runtime")[0])
            self.assertIn("allow_implicit_invocation: false", (entry / "agents" / "openai.yaml").read_text())
            self.assertTrue((entry / "reference" / "short-path.md").is_file(), "the references next to the skill")
            for old in ("go", "survey", "fix", "ask", "exit", "knowledge-x"):
                self.assertFalse((skills / f"aidw-{old}").exists(), f"aidw-{old} is now a mode of $aidw")
            survey = (entry / "modes" / "survey.md").read_text(encoding="utf-8")
            self.assertIn("`$aidw go <id>`", survey)
            self.assertNotIn("# WORKFLOW", survey)
            self.assertNotIn("disable-model-invocation", orq)
            listing = (skills / "aidw-list" / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("name: aidw-list", listing)
            self.assertIn("$aidw go <id>", listing)
            self.assertNotIn("disable-model-invocation", listing)
            to_spec = (skills / "aidw-to-spec" / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("name: aidw-to-spec", to_spec)
            self.assertNotIn("user-invocable", to_spec, "a Claude key; Codex does not hide skills")
            done = (skills / "aidw-done" / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("name: aidw-done", done)
            self.assertNotIn("disable-model-invocation", done, "a Claude key; on Codex openai.yaml applies")
            self.assertIn("allow_implicit_invocation: false", (skills / "aidw-done" / "agents" / "openai.yaml").read_text())
            self.assertFalse((skills / "aidw-to-spec" / "agents" / "openai.yaml").exists())

            # only agents and skills: no rules, no profile, and the user's hooks.json stays as it was
            self.assertFalse((home / "rules" / "aidw.rules").exists(), "the Codex install writes no rules")
            self.assertFalse((home / "aidw.config.toml").exists(), "the Codex install writes no profile")
            self.assertEqual(json.loads((home / "hooks.json").read_text(encoding="utf-8")),
                             {"hooks": {"Stop": [user_hook]}}, "the user's hook stays")
            manifest_path = root / ".aidw" / "install-manifest.json"
            written = json.loads(manifest_path.read_text(encoding="utf-8"))["codex"]["files"]
            self.assertTrue(all(Path(k).is_relative_to(home / "agents") or Path(k).is_relative_to(skills) for k in written),
                            "the Codex manifest only has agents and skills")
            self.assertIn("multi_agent_v2", proc.stdout, "warns that spawn_agent needs multi_agent_v2")

            again = run_aidw(root, "install", "--provider", "codex")
            self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
            self.assertIn("0 file(s) changed", again.stdout, "idempotent")

            # renamed skill (aidw-lev → aidw-survey): the manifest's old file goes, and the folder with it
            old_skill = skills / "aidw-lev"
            (old_skill / "agents").mkdir(parents=True)
            old_files = {old_skill / "SKILL.md": b"---\nname: aidw-lev\n---\n",
                         old_skill / "agents" / "openai.yaml": b"policy:\n  allow_implicit_invocation: false\n"}
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            for f, content in old_files.items():
                f.write_bytes(content)
                data["codex"]["files"][str(f)] = hashlib.sha256(content).hexdigest()
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            renamed = run_aidw(root, "install", "--provider", "codex")
            self.assertEqual(renamed.returncode, 0, renamed.stdout + renamed.stderr)
            self.assertFalse(old_skill.exists(), "the old skill's folder does not stay empty")

            (home / "config.toml").write_text("[features]\nmulti_agent_v2 = true\n", encoding="utf-8")
            quiet = run_aidw(root, "install", "--provider", "codex")
            self.assertNotIn("turn on `multi_agent_v2`", quiet.stdout, "with the feature on, no warning")

            both = run_aidw(root, "install", "--skip-cli")  # no --provider: an installed Codex is updated too
            self.assertEqual(both.returncode, 0, both.stdout + both.stderr)
            self.assertIn("Global install in Codex", both.stdout)
            self.assertIn("codex", json.loads(manifest_path.read_text(encoding="utf-8")),
                          "the Claude install does not erase the Codex record")

            gone = run_aidw(root, "uninstall", "--provider", "codex")
            self.assertEqual(gone.returncode, 0, gone.stdout + gone.stderr)
            self.assertEqual(json.loads((home / "hooks.json").read_text(encoding="utf-8")), {"hooks": {"Stop": [user_hook]}})
            self.assertFalse((home / "agents" / "aidw-coder.toml").exists())
            self.assertFalse((skills / "aidw").exists())
            code = run_aidw(root, "open", "--provider", "codex", "--path", str(tmp), "--print")
            self.assertIn("--enable multi_agent_v2", code.stdout)
            self.assertNotIn("--profile", code.stdout)


class SetupDoctorTest(unittest.TestCase):
    """Setup creates the missing folders; doctor ends with the verdict and the right exit code."""

    def test_setup_creates_folders(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp, "claude", "native", "")
            shutil.rmtree(root / "contexts", ignore_errors=True)
            proc = run_aidw(root, "setup", "--skip-tools")
            for path in (root / "contexts", root / "state", tmp / "wt"):
                self.assertTrue(path.is_dir(), f"setup should create {path}\n{proc.stdout}{proc.stderr}")
            self.assertIn("== Result ==", proc.stdout, proc.stderr)
            self.assertIn("up to date with the sources", proc.stdout, "doctor right after apply must say it is up to date")

    def test_doctor_not_ready_with_missing_context(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "inexistente", copy_context=False)
            proc = run_aidw(root, "doctor")
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("NOT READY", proc.stdout)
            self.assertIn("context 'inexistente' not found", proc.stdout)


class ConfigTest(unittest.TestCase):
    """Plan v4, C4: the user config has a few keys and every default lives in code; [agents] merges role by role;
    the active context lives in state/config.json; [execution] is stored, validated and shown."""

    def test_lean_config_and_state(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            cfg_file, state = root / "aidw.config.toml", root / "state" / "config.json"
            text = cfg_file.read_text(encoding="utf-8")
            for section in ("[ui]", "[workspace]", "[execution]", 'profile = "native"', "providers = []",
                            "[worktree]"):  # the sandbox's worktree root differs from the default
                self.assertIn(section, text)
            for absent in ("[context]", "[agents.", "[policies]", "[provider]", "[delegation]", "[mcp]"):
                self.assertNotIn(absent, text, "defaults stay in code")
            self.assertEqual(json.loads(state.read_text(encoding="utf-8"))["context"]["active"], "exemplo")
            aidw = load_aidw(root)
            default = aidw.load_config()

            # one custom name: every other role keeps its default (the merge used to be all or nothing)
            cfg_file.write_text(text + '\n[agents.coder]\nname = "Dev"\n\n[agents.explorer]\neffort = "medium"\n',
                                encoding="utf-8")
            cfg = aidw.load_config()
            self.assertEqual(set(cfg["agents"]), set(default["agents"]))
            self.assertEqual((cfg["agents"]["coder"]["name"], cfg["agents"]["coder"]["effort"]), ("Dev", "high"))
            self.assertEqual(cfg["agents"]["planner"], default["agents"]["planner"])
            rep = aidw.Report(quiet=True)
            b = aidw.build(cfg, aidw.load_catalog(), rep)
            self.assertEqual(rep.errors, [])
            self.assertEqual(b["resolved"]["explorer"]["effort"], "medium", "an advanced override is honored")
            rendered = aidw.render_config(cfg)
            self.assertIn('[agents.coder]\nname = "Dev"', rendered)
            self.assertIn('[agents.explorer]\neffort = "medium"', rendered, "a rewrite keeps what differs")
            self.assertNotIn("[agents.planner]", rendered)

            # an older config: [context] active is read while the state has none, then recorded there
            state.unlink()
            old = text + '\n[context]\nactive = "exemplo"\n\n[provider]\nname = "claude"\n\n[agents.planner]\n' \
                         'model = "sonnet"\neffort = "high"\n'
            cfg_file.write_text(old, encoding="utf-8")
            self.assertEqual(aidw.load_config()["context"]["active"], "exemplo")
            hints = " ".join(aidw.config_hints(aidw.load_catalog()))
            for expected in ("[context] active moved to state/config.json", "[provider] name",
                             "[agents.planner] model", "[agents.planner] effort"):
                self.assertIn(expected, hints)
            dry = run_aidw(root, "apply", "--dry-run")
            self.assertIn("config: [context] active moved", dry.stdout)
            self.assertFalse(state.exists(), "dry-run writes nothing")
            self.assertEqual(run_aidw(root, "apply").returncode, 0)
            self.assertEqual(json.loads(state.read_text(encoding="utf-8"))["context"]["active"], "exemplo")
            self.assertEqual(cfg_file.read_text(encoding="utf-8"), old, "the user's config is not rewritten")
            wt = WorktreeTest()
            wt.aidw_json(root, "context", "use", "", "--skip-cli", "--json")
            self.assertEqual(load_aidw(root).load_config()["context"]["active"], "", "the state wins from then on")

            # [execution]: stored, validated and shown
            cfg_file.write_text(text.replace('profile = "native"', 'profile = "work"')
                                .replace("providers = []", 'providers = ["claude", "codex"]'), encoding="utf-8")
            code, st = wt.aidw_json(root, "status", "--json")
            self.assertEqual(st["execution"], {"profile": "work", "providers": ["claude", "codex"]})
            self.assertIn("Execution profile: work · providers: claude, codex", run_aidw(root, "status").stdout)
            self.assertIn("Execution profile: work", run_aidw(root, "status", "--agents").stdout)
            for bad, message in (('profile = "fast"', "[execution] profile = 'fast' is unknown"),
                                 ('providers = ["claude", "nope"]', "unknown provider 'nope'")):
                key = bad.split(" =")[0]
                cfg_file.write_text(re.sub(rf"(?m)^{key} = .*$", lambda _: bad, text), encoding="utf-8")
                proc = run_aidw(root, "apply", "--dry-run")
                self.assertEqual(proc.returncode, 1, proc.stdout)
                self.assertIn(message, proc.stdout)

            proc = run_aidw(root, "configure", "--defaults")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn('profile = "native"', cfg_file.read_text(encoding="utf-8"))

    def test_apply_removes_project_mode(self) -> None:
        """What the old project mode wrote at the root goes; whatever the user wrote there stays."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            mark = "<!-- Generated by aidw.py apply -->\n"
            (root / "CLAUDE.md").write_text(mark + "orchestrator\n", encoding="utf-8")
            (root / ".claude" / "agents").mkdir(parents=True)
            (root / ".claude" / "agents" / "coder.md").write_text("---\n---\n" + mark, encoding="utf-8")
            (root / ".claude" / "agents" / "mine.md").write_text("my own agent\n", encoding="utf-8")
            (root / ".codex").mkdir()
            (root / ".codex" / "config.toml").write_text("# Generated by aidw.py apply\nmodel = \"x\"\n",
                                                         encoding="utf-8")
            (root / ".aidw" / "reference").mkdir(parents=True)
            (root / ".aidw" / "reference" / "testing.md").write_text("ref\n", encoding="utf-8")
            managed = {"allow": ["Bash(aidw *)"], "ask": [], "deny": [], "additionalDirectories": [],
                       "enabledMcpjsonServers": ["playwright"], "env": {}}
            (root / ".aidw" / "runtime.json").write_text(json.dumps({"claude_settings": managed}), encoding="utf-8")
            (root / ".claude" / "settings.local.json").write_text(json.dumps(
                {"permissions": {"allow": ["Bash(aidw *)", "Bash(mine *)"]}, "enabledMcpjsonServers": ["playwright"]}),
                encoding="utf-8")
            (root / ".mcp.json").write_text(json.dumps({"mcpServers": {"playwright": {}, "mine": {}}}), encoding="utf-8")

            proc = run_aidw(root, "apply")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            for gone in ("CLAUDE.md", ".claude/agents/coder.md", ".codex", ".aidw/reference"):
                self.assertFalse((root / gone).exists(), f"{gone} should be removed\n{proc.stdout}")
            self.assertTrue((root / ".claude" / "agents" / "mine.md").is_file(), "the user's own file stays")
            self.assertEqual(json.loads((root / ".claude" / "settings.local.json").read_text(encoding="utf-8")),
                             {"permissions": {"allow": ["Bash(mine *)"]}})
            self.assertEqual(json.loads((root / ".mcp.json").read_text(encoding="utf-8")), {"mcpServers": {"mine": {}}})
            runtime = json.loads((root / ".aidw" / "runtime.json").read_text(encoding="utf-8"))
            self.assertNotIn("claude_settings", runtime)
            self.assertEqual(runtime["context"], "exemplo")
            again = run_aidw(root, "apply")
            for word in ("created", "updated", "removed"):
                self.assertNotIn(f"[ok]    {word}", again.stdout, "the 2nd apply changes nothing")


class RoutingAndRulerTest(unittest.TestCase):
    """Plan v4 (F4): model family ruler (`models`), complexity parser, floors/escalation, local execution
    profiles, cross-provider review, round stickiness, `routes.json`, `metrics.md` level/signals and `--report`."""

    def test_model_ruler_newest_version_chat_only_and_unknown_family(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            codex_home = root.parent / "codex-home"
            codex_home.mkdir(parents=True)
            (codex_home / "models_cache.json").write_text(json.dumps({
                "models": [
                    {"slug": "gpt-6.3-astra", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}]},
                    {"slug": "gpt-6-sol", "supported_reasoning_levels": [{"effort": "medium"}, {"effort": "high"}]},
                    {"slug": "gpt-6.2-sol", "supported_reasoning_levels": [{"effort": "medium"}, {"effort": "high"}]},
                    {"slug": "gpt-6.1-terra", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}, {"effort": "high"}]},
                    {"slug": "gpt-6-luna", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}]},
                    {"slug": "gpt-7-nova", "supported_reasoning_levels": [{"effort": "high"}]},
                ]
            }), encoding="utf-8")
            wt = WorktreeTest()
            code, data = wt.aidw_json(root, "models", "--json")
            self.assertEqual(code, 0, data)
            codex = data["providers"]["codex"]
            self.assertTrue(codex["available"])
            self.assertEqual(codex["tiers"]["top"]["model_id"], "gpt-6.2-sol", "newest version of family sol wins")
            self.assertEqual(codex["tiers"]["mid"]["model_id"], "gpt-6.1-terra")
            self.assertEqual(codex["tiers"]["fast"]["model_id"], "gpt-6-luna")
            self.assertIn("gpt-6.3-astra", codex["chat_only"]["models"], "astra stays chat-only, never for agents")
            self.assertEqual(codex["unknown_families"], {"nova": ["gpt-7-nova"]}, "new family is flagged")
            self.assertFalse(data["providers"]["gemini"]["available"], "never assumes Gemini without a catalog")

            # One-line user override puts `nova` into `top`
            cfg_file = root / "aidw.config.toml"
            cfg_file.write_text(cfg_file.read_text(encoding="utf-8") + '\n[models.codex]\ntop = "nova"\n',
                                encoding="utf-8")
            code, data2 = wt.aidw_json(root, "models", "--json")
            self.assertEqual(code, 0)
            self.assertEqual(data2["providers"]["codex"]["tiers"]["top"]["model_id"], "gpt-7-nova")
            self.assertNotIn("nova", data2["providers"]["codex"]["unknown_families"])

            # With a capabilities file carrying Gemini & Claude T3 slugs, both resolve dynamically without false '5' warnings
            caps = root.parent / "caps.json"
            caps.write_text(json.dumps({
                "providers": [
                    {"provider": "claudeAgent", "providerInstanceId": "claudeAgent", "canRunChildTask": True,
                     "models": [{"id": "claude-opus-4-6"}, {"id": "claude-opus-5-5"},
                                {"id": "claude-sonnet-5-5"}, {"id": "claude-haiku-5-5"},
                                {"id": "claude-fable-5-2"}]},
                    {"provider": "antigravity", "providerInstanceId": "antigravity", "canRunChildTask": True,
                     "models": [{"id": "gemini-3.5-carbon"}, {"id": "gemini-4-neon"}, {"id": "gemini-4-hydrogen"},
                                {"id": "claude-opus-5-5"}, {"id": "claude-sonnet-5-5"}]}
                ]
            }), encoding="utf-8")
            code, data3 = wt.aidw_json(root, "models", "--capabilities", str(caps), "--json")
            self.assertEqual(code, 0)
            cl = data3["providers"]["claude"]
            self.assertEqual((cl["tiers"]["top"]["model_id"], cl["tiers"]["mid"]["model_id"],
                              cl["tiers"]["fast"]["model_id"]),
                             ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"))
            self.assertEqual(cl["chat_only"]["models"], ["claude-fable-5-2"])
            self.assertEqual(cl["unknown_families"], {})
            gem = data3["providers"]["gemini"]
            self.assertTrue(gem["available"])
            self.assertEqual((gem["tiers"]["top"]["model_id"], gem["tiers"]["mid"]["model_id"],
                              gem["tiers"]["fast"]["model_id"]),
                             ("gemini-3.5-carbon", "gemini-4-neon", "gemini-4-hydrogen"))
            self.assertEqual(gem["unknown_families"], {}, "claude-* in antigravity catalog must not trigger warnings")

    def test_route_complexity_floors_and_escalation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            demand = root / "contexts" / "exemplo" / "demandas" / "us-42"
            demand.mkdir(parents=True)
            (demand / "demand.json").write_text(json.dumps({"id": "us-42", "step": "IMPLEMENT"}), encoding="utf-8")
            (demand / "plan-us-42.md").write_text(
                "# Plan v1\n\n## Deliveries\n"
                "### E1 — App: rename label\n"
                "- Covers: CA1 · Depends on: — · Worktree: C:/wt/us-42/App · Build: `dotnet build`\n"
                "- Complexity: files=1, systems=1, signals=[none]\n"
                "- Files: `src/Label.cs:10` — rename\n\n"
                "### E2 — Api: auth token migration\n"
                "- Covers: CA2 · Depends on: E1 · Worktree: C:/wt/us-42/Api · Build: `dotnet build`\n"
                "- Complexity: files=4, systems=1, signals=[auth, migration]\n"
                "- Files: `src/Auth.cs:20` — migrate token\n",
                encoding="utf-8")
            wt = WorktreeTest()

            # E1 (light): coder -> mid medium; E2 (complex): coder -> top medium (opus)
            code, r1 = wt.aidw_json(root, "route", "--role", "coder", "--demand", str(demand),
                                    "--delivery", "E1", "--json")
            self.assertEqual((code, r1["level"], r1["tier"], r1["model"], r1["effort"]),
                             (0, "light", "mid", "sonnet", "medium"))
            code, r2 = wt.aidw_json(root, "route", "--role", "coder", "--demand", str(demand),
                                    "--delivery", "E2", "--json")
            self.assertEqual((code, r2["level"], r2["tier"], r2["model"], r2["effort"]),
                             (0, "complex", "top", "opus", "medium"))
            self.assertIn("auth", r2["signals"])
            self.assertIn("migration", r2["signals"])
            self.assertTrue((demand / "routes.json").is_file(), "route persists routes.json for aidw-mods")

            # First-round reviewer floor: even on light E1, reviewer stays at mid high (floor)
            code, rev1 = wt.aidw_json(root, "route", "--role", "reviewer", "--demand", str(demand),
                                      "--delivery", "E1", "--round", "1", "--json")
            self.assertEqual((code, rev1["level"], rev1["tier"], rev1["effort"]), (0, "light", "mid", "high"))
            # Fix re-review (round 2, trivial) drops to mid low
            code, rev2 = wt.aidw_json(root, "route", "--role", "reviewer", "--demand", str(demand),
                                      "--delivery", "E1", "--round", "2", "--kind", "trivial", "--json")
            self.assertEqual((code, rev2["tier"], rev2["effort"]), (0, "mid", "low"))

            # Escalation: requires --reason, allows +1 level only, refuses lowering or +2 jump
            code, bad_no_reason = wt.aidw_json(root, "route", "--role", "coder", "--demand", str(demand),
                                               "--delivery", "E1", "--raise-to", "standard", "--json")
            self.assertEqual(code, 2)
            self.assertIn("--reason", bad_no_reason["error"])
            code, bad_jump = wt.aidw_json(root, "route", "--role", "coder", "--demand", str(demand),
                                          "--delivery", "E1", "--raise-to", "complex", "--reason", "too far", "--json")
            self.assertEqual(code, 2)
            code, bad_lower = wt.aidw_json(root, "route", "--role", "coder", "--demand", str(demand),
                                           "--delivery", "E2", "--raise-to", "standard", "--reason", "cheaper", "--json")
            self.assertEqual(code, 2)
            code, raised = wt.aidw_json(root, "route", "--role", "coder", "--demand", str(demand),
                                        "--delivery", "E1", "--raise-to", "standard", "--reason", "edge cases", "--json")
            self.assertEqual((code, raised["level"], raised["raised"], raised["effort"]), (0, "standard", True, "high"))

    def test_profiles_cross_provider_review_stickiness_and_report(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            caps = root.parent / "caps.json"
            caps.write_text(json.dumps({
                "providers": [
                    {"provider": "claudeAgent", "providerInstanceId": "claudeAgent", "canRunChildTask": True,
                     "models": [{"id": "opus"}, {"id": "sonnet"}, {"id": "haiku"}]},
                    {"provider": "antigravity", "providerInstanceId": "antigravity", "canRunChildTask": True,
                     "models": [{"id": "gemini-4-carbon"}, {"id": "gemini-4-neon"}, {"id": "gemini-4-hydrogen"}]},
                    {"provider": "codex", "providerInstanceId": "codex", "canRunChildTask": True,
                     "models": [{"id": "gpt-6.3-astra"}, {"id": "gpt-6.2-sol"}, {"id": "gpt-6.1-terra"},
                                {"id": "gpt-6-luna"}]},
                ]
            }), encoding="utf-8")
            wt = WorktreeTest()
            demand = root / "contexts" / "exemplo" / "demandas" / "us-99"
            demand.mkdir(parents=True)

            # 1) Profile `work` with claude + gemini + codex: primary Claude (planner/coder/explorer/qa),
            #    secondary Gemini (reviewer/documenter), Codex fallback only after both Claude and Gemini fail.
            cfg_file = root / "aidw.config.toml"
            cfg_file.write_text(
                '[ui]\nlanguage = "en"\n[workspace]\nproject_dirs = []\n'
                '[execution]\nprofile = "work"\nproviders = ["claude", "gemini", "codex"]\n', encoding="utf-8")
            for role in ("planner", "coder", "explorer", "qa"):
                code, r = wt.aidw_json(root, "route", "--role", role, "--demand", str(demand), "--delivery", "E1",
                                       "--host", "t3-code", "--chat-provider", "claude", "--capabilities", str(caps),
                                       "--json")
                self.assertEqual((code, r["provider"], r["method"]), (0, "claude", "native"), (role, r))
            code, rev = wt.aidw_json(root, "route", "--role", "reviewer", "--demand", str(demand), "--delivery", "E1",
                                     "--round", "1", "--host", "t3-code", "--chat-provider", "claude",
                                     "--capabilities", str(caps), "--json")
            self.assertEqual((code, rev["provider"], rev["model_id"], rev["method"]),
                             (0, "gemini", "gemini-4-neon", "t3"))
            code, doc = wt.aidw_json(root, "route", "--role", "documenter", "--demand", str(demand),
                                     "--host", "t3-code", "--chat-provider", "claude",
                                     "--capabilities", str(caps), "--json")
            self.assertEqual((code, doc["provider"], doc["model_id"], doc["method"]),
                             (0, "gemini", "gemini-4-hydrogen", "t3"))
            for kind, exp_model, exp_eff in (("default", "gemini-4-neon", "medium"),
                                             ("deep", "gemini-4-carbon", "high"),
                                             ("light", "gemini-4-hydrogen", "medium")):
                code, res = wt.aidw_json(root, "route", "--role", "researcher", "--demand", str(demand),
                                         "--kind", kind, "--host", "t3-code", "--chat-provider", "claude",
                                         "--capabilities", str(caps), "--no-save", "--json")
                self.assertEqual((code, res["provider"], res["model_id"], res["effort"], res["method"]),
                                 (0, "gemini", exp_model, exp_eff, "t3"), (kind, res))

            # Cross-provider review when coder ran on Gemini: picks Claude (not Codex)
            code, rev_gem_dev = wt.aidw_json(root, "route", "--role", "reviewer", "--round", "1",
                                             "--dev-provider", "gemini", "--host", "t3-code", "--chat-provider", "claude",
                                             "--capabilities", str(caps), "--no-save", "--json")
            self.assertEqual((code, rev_gem_dev["provider"], rev_gem_dev["method"]), (0, "claude", "native"))

            # Gemini unavailable while Claude and Codex are available: falls back to Claude (Codex does NOT jump ahead)
            caps_no_gemini = root.parent / "caps-no-gemini.json"
            caps_no_gemini.write_text(json.dumps({
                "providers": [
                    {"provider": "claudeAgent", "providerInstanceId": "claudeAgent", "canRunChildTask": True,
                     "models": [{"id": "opus"}, {"id": "sonnet"}, {"id": "haiku"}]},
                    {"provider": "codex", "providerInstanceId": "codex", "canRunChildTask": True,
                     "models": [{"id": "gpt-6.2-sol"}, {"id": "gpt-6.1-terra"}, {"id": "gpt-6-luna"}]},
                ]
            }), encoding="utf-8")
            code, rev_claude_fb = wt.aidw_json(root, "route", "--role", "reviewer", "--round", "1",
                                               "--dev-provider", "claude", "--host", "t3-code",
                                               "--chat-provider", "claude", "--capabilities", str(caps_no_gemini),
                                               "--no-save", "--json")
            self.assertEqual((code, rev_claude_fb["provider"], rev_claude_fb["method"]), (0, "claude", "native"))
            self.assertTrue(any("same-provider review" in w for w in rev_claude_fb["warnings"]),
                            rev_claude_fb["warnings"])
            code, doc_claude_fb = wt.aidw_json(root, "route", "--role", "documenter", "--host", "t3-code",
                                               "--chat-provider", "claude", "--capabilities", str(caps_no_gemini),
                                               "--no-save", "--json")
            self.assertEqual((code, doc_claude_fb["provider"], doc_claude_fb["method"]), (0, "claude", "native"))
            code, res_claude_fb = wt.aidw_json(root, "route", "--role", "researcher", "--host", "t3-code",
                                               "--chat-provider", "claude", "--capabilities", str(caps_no_gemini),
                                               "--no-save", "--json")
            self.assertEqual((code, res_claude_fb["provider"], res_claude_fb["method"]), (0, "claude", "native"))

            # Both Claude and Gemini unavailable, Codex available: Codex enters as fallback
            caps_only_codex = root.parent / "caps-only-codex.json"
            caps_only_codex.write_text(json.dumps({
                "providers": [
                    {"provider": "claudeAgent", "providerInstanceId": "claudeAgent", "canRunChildTask": False,
                     "reason": "quota exhausted", "models": []},
                    {"provider": "antigravity", "providerInstanceId": "antigravity", "canRunChildTask": False,
                     "reason": "unavailable", "models": []},
                    {"provider": "codex", "providerInstanceId": "codex", "canRunChildTask": True,
                     "models": [{"id": "gpt-6.2-sol"}, {"id": "gpt-6.1-terra"}, {"id": "gpt-6-luna"}]},
                ]
            }), encoding="utf-8")
            for role in ("coder", "reviewer", "documenter", "researcher"):
                code, r_codex = wt.aidw_json(root, "route", "--role", role, "--host", "t3-code",
                                             "--chat-provider", "claude", "--capabilities", str(caps_only_codex),
                                             "--no-save", "--json")
                self.assertEqual((code, r_codex["provider"], r_codex["method"]), (0, "codex", "t3"), (role, r_codex))

            # Round stickiness: round 2 keeps round 1's provider (gemini) when available, switches cleanly if unavailable
            code, rev_r2 = wt.aidw_json(root, "route", "--role", "reviewer", "--demand", str(demand), "--delivery", "E1",
                                        "--round", "2", "--host", "t3-code", "--chat-provider", "claude",
                                        "--capabilities", str(caps), "--json")
            self.assertEqual((code, rev_r2["provider"]), (0, "gemini"))
            code, rev_fb = wt.aidw_json(root, "route", "--role", "reviewer", "--demand", str(demand), "--delivery", "E1",
                                        "--round", "2", "--host", "t3-code", "--chat-provider", "claude", "--json")
            self.assertEqual((code, rev_fb["provider"], rev_fb["method"]), (0, "claude", "native"))
            self.assertTrue(any("same-provider review" in w for w in rev_fb["warnings"]), rev_fb["warnings"])

            # 2) Profile `personal` NEVER selects Claude; Gemini for reviewer/documenter, Codex for others
            cfg_file.write_text(
                '[ui]\nlanguage = "en"\n[workspace]\nproject_dirs = []\n'
                '[execution]\nprofile = "personal"\nproviders = ["claude", "codex", "gemini"]\n', encoding="utf-8")
            for role in ("planner", "coder", "reviewer", "explorer", "researcher", "qa", "documenter"):
                code, r = wt.aidw_json(root, "route", "--role", role, "--host", "t3-code", "--chat-provider", "codex",
                                       "--capabilities", str(caps), "--no-save", "--json")
                self.assertEqual(code, 0, r)
                self.assertNotEqual(r["provider"], "claude", f"personal must never select Claude ({role})")
                self.assertNotIn("astra", r["model_id"], f"astra is chat-only ({role})")
                expected = "gemini" if role in ("reviewer", "documenter", "researcher") else "codex"
                self.assertEqual(r["provider"], expected, (role, r))

            # "opencode" is rejected as an unknown provider
            cfg_file.write_text(
                '[ui]\nlanguage = "en"\n[workspace]\nproject_dirs = []\n'
                '[execution]\nprofile = "work"\nproviders = ["claude", "opencode"]\n', encoding="utf-8")
            bad_op = run_aidw(root, "apply", "--dry-run")
            self.assertNotEqual(bad_op.returncode, 0)
            self.assertIn("opencode", bad_op.stdout + bad_op.stderr)

            # 3) Record picks up routes.json level/signals and route --report aggregates metrics + triage
            cfg_file.write_text(
                '[ui]\nlanguage = "en"\n[workspace]\nproject_dirs = []\n'
                '[execution]\nprofile = "native"\nproviders = []\n', encoding="utf-8")
            wt.aidw_json(root, "route", "--role", "coder", "--demand", str(demand), "--delivery", "E1",
                         "--signal", "migration", "--json")
            code, rec = wt.aidw_json(root, "record", "--agent", "coder", "--label", "e1", "--demand", str(demand),
                                     "--state", "implementation_complete", "--tokens", "42000", "--tool-uses", "8",
                                     "--duration-ms", "12000", "--usage-model", "claude-opus-5-5", "--input", "1000",
                                     "--cache-write", "2000", "--cache-read", "38000", "--output", "1000")
            self.assertEqual((code, rec["level"], rec["model"]), (0, "complex", "opus"))
            metrics_txt = (demand / "metrics.md").read_text(encoding="utf-8")
            self.assertIn("| Level | Signals |", metrics_txt)
            self.assertIn("| complex | migration |", metrics_txt)
            (demand / "review-us-99-r1.md").write_text("### R1-01 — CRITICO — `a.cs:1`\n", encoding="utf-8")
            (demand / "triage-us-99-r1.md").write_text(
                "| ID | Decision | Reason |\n|---|---|---|\n| R1-01 | keep | real bug |\n| R1-02 | discard | noise |\n",
                encoding="utf-8")
            code, rep = wt.aidw_json(root, "route", "--report", "--json")
            self.assertEqual(code, 0)
            row = next(r for r in rep["rows"] if r["level"] == "complex" and r["agent"] == "coder")
            self.assertEqual((row["delegations"], row["review_rounds"], row["kept_findings"], row["discarded_findings"]),
                             (1, 1, 1, 1))
            self.assertGreater(row["cost_usd"], 0)


class Phase5AdaptersAndT3Test(unittest.TestCase):
    """Plan v4 (F5): host detection, SessionStart T3 hook, worktree guard (snapshot/check), provider adapters
    (Claude, Codex, Gemini), cross-provider executor outside T3, Gemini CLI extension install/uninstall,
    t3-capabilities.json autoload and record --host t3 --t3-task."""

    def test_host_detection_and_session_start_hook(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            run_aidw(root, "apply")
            clean_env = {"T3CODE_THREAD_ID": None, "CLAUDE_CODE_ENTRYPOINT": None, "CLAUDECODE": None,
                         "CODEX_THREAD_ID": None, "GEMINI_CLI": None, "GEMINI_SESSION_ID": None}

            p_t3 = run_aidw(root, "host", env_extra={**clean_env, "T3CODE_THREAD_ID": "th-1", "CLAUDECODE": "1",
                                                     "CLAUDE_CODE_ENTRYPOINT": "t3-code"})
            self.assertEqual(p_t3.returncode, 0, p_t3.stderr)
            self.assertEqual(json.loads(p_t3.stdout),
                             {"host": "t3-code", "provider": "claude", "surface": "t3-code", "thread": "th-1"})

            p_cc = run_aidw(root, "host", env_extra={**clean_env, "CLAUDECODE": "1", "CLAUDE_CODE_ENTRYPOINT": "cli"})
            self.assertEqual(json.loads(p_cc.stdout), {"host": "claude-code", "provider": "claude", "surface": "cli"})

            p_cx = run_aidw(root, "host", env_extra={**clean_env, "CODEX_THREAD_ID": "cx-1"})
            self.assertEqual(json.loads(p_cx.stdout)["provider"], "codex")

            p_gm = run_aidw(root, "host", env_extra={**clean_env, "GEMINI_CLI": "1"})
            self.assertEqual((json.loads(p_gm.stdout)["host"], json.loads(p_gm.stdout)["provider"]), ("gemini", "gemini"))

            # SessionStart hook: injects T3 host line inside T3 Code, nothing outside T3 Code
            payload = json.dumps({"hook_event_name": "SessionStart", "source": "startup", "session_id": "s-new"})
            env_in = {**os.environ, "T3CODE_THREAD_ID": "th-1", "CLAUDE_CODE_ENTRYPOINT": "t3-code"}
            hook_in = subprocess.run([sys.executable, str(root / "aidw_guard.py")], input=payload, cwd=root,
                                     env=env_in, capture_output=True, text=True)
            self.assertEqual(hook_in.returncode, 0)
            ctx_line = json.loads(hook_in.stdout)["hookSpecificOutput"]["additionalContext"]
            self.assertIn("AiDW host: T3 Code", ctx_line)
            self.assertIn("t3-capabilities.json", ctx_line)

            env_out = {k: v for k, v in os.environ.items()
                       if k not in ("T3CODE_THREAD_ID", "CLAUDE_CODE_ENTRYPOINT")}
            hook_out = subprocess.run([sys.executable, str(root / "aidw_guard.py")], input=payload, cwd=root,
                                      env=env_out, capture_output=True, text=True)
            self.assertEqual((hook_out.returncode, hook_out.stdout.strip()), (0, ""), "silent outside T3 Code")

    def test_guard_snapshot_and_check_catches_edits(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            wt_dir = Path(tmp).resolve() / "repo"
            wt_dir.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=wt_dir, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=wt_dir, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=wt_dir, check=True)
            (wt_dir / "app.txt").write_text("v1\n", encoding="utf-8")
            subprocess.run(["git", "add", "app.txt"], cwd=wt_dir, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=wt_dir, check=True)
            demand = root / "contexts" / "exemplo" / "demandas" / "us-55"
            demand.mkdir(parents=True)

            snap = run_aidw(root, "guard", "snapshot", "--worktree", str(wt_dir), "--demand", str(demand), "--json")
            self.assertEqual(snap.returncode, 0, snap.stdout + snap.stderr)
            self.assertTrue(json.loads(snap.stdout)["ok"])

            ok = run_aidw(root, "guard", "check", "--worktree", str(wt_dir), "--demand", str(demand), "--json")
            self.assertEqual(ok.returncode, 0)
            self.assertEqual(json.loads(ok.stdout)["changed"], False)

            (wt_dir / "app.txt").write_text("v2 edited by reviewer\n", encoding="utf-8")
            bad = run_aidw(root, "guard", "check", "--worktree", str(wt_dir), "--demand", str(demand), "--json")
            self.assertEqual(bad.returncode, 1)
            data = json.loads(bad.stdout)
            self.assertEqual((data["changed"], data["state"]), (True, "agent_wrote"))

    def test_provider_adapter_contracts_claude_codex_gemini(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            self.assertEqual(run_aidw(root, "apply").returncode, 0)
            aidw = load_aidw(root)
            cfg, catalog = aidw.load_config(), aidw.load_catalog()
            rep = aidw.Report(quiet=True)
            ctx = aidw.load_context(cfg, rep)
            resolved = aidw.resolve(cfg, catalog, ctx, aidw.available_skills(ctx, rep), rep)
            servers = aidw.resolve_mcp(cfg, rep)
            demand = root / "contexts" / "exemplo" / "demandas" / "us-70"
            demand.mkdir(parents=True)
            ns = argparse.Namespace(demand=str(demand), max_turns=None, timeout=60)

            # Claude adapter: read-only denies Edit/Write; coder allows them; parses stream-json result
            c_rev, _, _ = aidw.build_claude_cmd(resolved["reviewer"], "reviewer", resolved["reviewer"]["model"],
                                                "high", "review", ns, ctx, cfg, servers, exe="claude")
            self.assertIn("--disallowedTools", c_rev)
            self.assertIn("--effort", c_rev)
            c_dev, _, _ = aidw.build_claude_cmd(resolved["coder"], "coder", resolved["coder"]["model"],
                                                "high", "code", ns, ctx, cfg, servers, exe="claude")
            self.assertNotIn("--disallowedTools", c_dev)
            c_out = aidw.parse_claude_output(
                json.dumps({"type": "result", "is_error": False, "result": 'ok\n{"state": "review_approved"}',
                            "num_turns": 4, "duration_ms": 5000, "total_cost_usd": 0.12,
                            "usage": {"input_tokens": 100, "cache_creation_input_tokens": 50,
                                      "cache_read_input_tokens": 200, "output_tokens": 80}}) + "\n",
                "", 0, 5)
            self.assertEqual((c_out["ok"], c_out["tokens_in"], c_out["tokens_out"], c_out["turns"]),
                             (True, 350, 80, 4))

            # Codex adapter: read-only uses `-s read-only`; coder uses `-s workspace-write`; parses JSONL
            codex_model = {"model_id": "gpt-6.2-sol", "name": "GPT Sol", "efforts": ["low", "medium", "high"]}
            x_rev, x_in, x_last = aidw.build_codex_cmd(resolved["reviewer"], "reviewer", codex_model,
                                                       "high", "review", ns, ctx, cfg, servers, exe="codex")
            self.assertEqual(x_rev[x_rev.index("-s") + 1], "read-only")
            self.assertIn("# Agent definition", x_in)
            x_dev, _, _ = aidw.build_codex_cmd(resolved["coder"], "coder", codex_model,
                                               "high", "code", ns, ctx, cfg, servers, exe="codex")
            self.assertEqual(x_dev[x_dev.index("-s") + 1], "workspace-write")
            x_out = aidw.parse_codex_output(
                "\n".join([
                    json.dumps({"type": "thread.started", "thread_id": "t-1"}),
                    json.dumps({"type": "turn.completed", "usage": {"input_tokens": 500, "output_tokens": 120,
                                                                    "reasoning_output_tokens": 30}}),
                    json.dumps({"item": {"type": "agent_message", "text": 'done\n{"state": "review_approved"}'}}),
                ]), "", 0, 8, x_last)
            self.assertEqual((x_out["ok"], x_out["tokens_in"], x_out["tokens_out"], x_out["turns"]),
                             (True, 500, 150, 1))

            # Gemini adapter: read-only uses `--approval-mode plan`; coder omits it; parses Gemini CLI JSON
            gem_model = {"model_id": "gemini-4-neon", "name": "Gemini Neon", "efforts": ["low", "medium", "high"]}
            g_rev, g_in, _ = aidw.build_gemini_cmd(resolved["reviewer"], "reviewer", gem_model,
                                                   "high", "review", ns, ctx, cfg, servers, exe="gemini")
            self.assertIn("--approval-mode", g_rev)
            self.assertEqual(g_rev[g_rev.index("--approval-mode") + 1], "plan")
            self.assertEqual(g_rev[g_rev.index("-m") + 1], "gemini-4-neon")
            self.assertIn("# Agent definition", g_in)
            g_dev, _, _ = aidw.build_gemini_cmd(resolved["coder"], "coder", gem_model,
                                                "high", "code", ns, ctx, cfg, servers, exe="gemini")
            self.assertNotIn("--approval-mode", g_dev)
            g_out = aidw.parse_gemini_output(json.dumps({
                "session_id": "g-1",
                "response": 'all good\n{"state": "review_approved"}',
                "stats": {"models": {"gemini-4-neon": {
                    "api": {"totalRequests": 3},
                    "tokens": {"prompt": 1000, "cached": 400, "candidates": 200, "thoughts": 50},
                }}},
            }), "", 0, 6)
            self.assertEqual((g_out["ok"], g_out["tokens_in"], g_out["tokens_out"], g_out["turns"]),
                             (True, 1400, 250, 3))

    def test_cross_provider_executor_and_read_only_guard(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            self.assertEqual(run_aidw(root, "apply").returncode, 0)
            aidw = load_aidw(root)
            wt_dir = Path(tmp).resolve() / "wt-repo"
            wt_dir.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=wt_dir, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=wt_dir, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=wt_dir, check=True)
            (wt_dir / "file.cs").write_text("class A {}\n", encoding="utf-8")
            subprocess.run(["git", "add", "file.cs"], cwd=wt_dir, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=wt_dir, check=True)
            demand = root / "contexts" / "exemplo" / "demandas" / "us-71"
            demand.mkdir(parents=True)
            task = demand / "task-reviewer-e1.md"
            task.write_text("Review E1.\n", encoding="utf-8")

            gemini_json = json.dumps({
                "session_id": "gem-99",
                "response": 'Looks clean.\n{"state": "review_approved"}',
                "stats": {"models": {"gemini-4-neon": {
                    "api": {"totalRequests": 2},
                    "tokens": {"prompt": 800, "cached": 200, "candidates": 150, "thoughts": 0},
                }}},
            })
            args = argparse.Namespace(provider="gemini", agent="reviewer", model="gemini-4-neon", effort="high",
                                      task=str(task), demand=str(demand), worktree=str(wt_dir), label="e1-r1",
                                      max_turns=None, timeout=60)
            cfg, catalog = aidw.load_config(), aidw.load_catalog()

            real_run = subprocess.run

            def fake_run_clean(cmd, **kw):
                if cmd[0] == "git":
                    return real_run(cmd, **kw)
                return subprocess.CompletedProcess(cmd, 0, stdout=gemini_json, stderr="")

            buf = io.StringIO()
            with unittest.mock.patch.object(aidw.shutil, "which", return_value="gemini"), \
                 unittest.mock.patch.object(aidw.subprocess, "run", side_effect=fake_run_clean), \
                 contextlib.redirect_stdout(buf):
                rc = aidw.delegate(cfg, catalog, args)
            out = json.loads(buf.getvalue())
            self.assertEqual((rc, out["provider"], out["model"], out["state"], out["guard"]["changed"]),
                             (0, "gemini", "gemini-4-neon", "review_approved", False))
            self.assertIn("gemini-4-neon", (demand / "metrics.md").read_text(encoding="utf-8"))

            # If a read-only cross-provider agent edits the worktree, the guard overrides state to `agent_wrote`
            def fake_run_dirty(cmd, **kw):
                if cmd[0] == "git":
                    return real_run(cmd, **kw)
                (wt_dir / "file.cs").write_text("class A { /* oops */ }\n", encoding="utf-8")
                return subprocess.CompletedProcess(cmd, 0, stdout=gemini_json, stderr="")

            buf2 = io.StringIO()
            with unittest.mock.patch.object(aidw.shutil, "which", return_value="gemini"), \
                 unittest.mock.patch.object(aidw.subprocess, "run", side_effect=fake_run_dirty), \
                 contextlib.redirect_stdout(buf2):
                rc2 = aidw.delegate(cfg, catalog, args)
            out2 = json.loads(buf2.getvalue())
            self.assertEqual((rc2, out2["state"], out2["guard"]["changed"]), (1, "agent_wrote", True))

    def test_gemini_extension_install_uninstall_and_t3_record(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            gem_home = root.parent / "gemini-home"
            gem_home.mkdir(parents=True)
            (gem_home / "models_cache.json").write_text(json.dumps({
                "models": ["gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen"]
            }), encoding="utf-8")

            # Install Gemini CLI extension
            inst = run_aidw(root, "install", "--provider", "gemini")
            self.assertEqual(inst.returncode, 0, inst.stdout + inst.stderr)
            ext = root.parent / "gemini-extensions" / "aidw"
            ext_json = json.loads((ext / "gemini-extension.json").read_text(encoding="utf-8"))
            self.assertEqual((ext_json["name"], ext_json["contextFileName"]), ("aidw", "GEMINI.md"))
            self.assertIn("playwright", ext_json["mcpServers"])
            self.assertTrue((ext / "GEMINI.md").is_file())
            self.assertEqual(len(list((ext / "agents").glob("*.md"))), 7, "7 base agents in Gemini extension")
            self.assertIn("model: gemini-4-neon", (ext / "agents" / "reviewer.md").read_text(encoding="utf-8"))

            # Outside T3, profile `work` routes reviewer to Gemini via `executor` using gemini-home/models_cache.json
            (root / "aidw.config.toml").write_text(
                '[ui]\nlanguage = "en"\n[workspace]\nproject_dirs = []\n'
                '[execution]\nprofile = "work"\nproviders = ["claude", "gemini"]\n', encoding="utf-8")
            wt = WorktreeTest()
            clean_env = {"T3CODE_THREAD_ID": None, "CLAUDE_CODE_ENTRYPOINT": None}
            p_rt = run_aidw(root, "route", "--role", "reviewer", "--host", "claude-code", "--chat-provider", "claude",
                            "--no-save", "--json", env_extra=clean_env)
            self.assertEqual(p_rt.returncode, 0, p_rt.stdout + p_rt.stderr)
            rt_out = json.loads(p_rt.stdout)
            self.assertEqual((rt_out["provider"], rt_out["model_id"], rt_out["method"]),
                             ("gemini", "gemini-4-neon", "executor"))

            # Inside T3, saving t3-capabilities.json in state_dir auto-loads without --capabilities
            state_dir = root / "contexts" / "exemplo" / "demandas"
            state_dir.mkdir(parents=True, exist_ok=True)
            (state_dir / "t3-capabilities.json").write_text(json.dumps({
                "providers": [
                    {"provider": "claudeAgent", "providerInstanceId": "claudeAgent", "canRunChildTask": True,
                     "models": [{"id": "opus"}, {"id": "sonnet"}, {"id": "haiku"}]},
                    {"provider": "antigravity", "providerInstanceId": "antigravity", "canRunChildTask": True,
                     "models": [{"id": "gemini-4.5-carbon"}, {"id": "gemini-4.5-neon"}, {"id": "gemini-4.5-hydrogen"}]},
                ]
            }), encoding="utf-8")
            p_t3 = run_aidw(root, "route", "--role", "reviewer", "--host", "t3-code", "--chat-provider", "claude",
                            "--no-save", "--json")
            t3_out = json.loads(p_t3.stdout)
            self.assertEqual((t3_out["provider"], t3_out["model_id"], t3_out["method"]),
                             ("gemini", "gemini-4.5-neon", "t3"))

            # `record --host t3 --t3-task --provider gemini` formats header with provider and never estimates tokens
            demand = state_dir / "us-88"
            demand.mkdir(parents=True)
            code, rec = wt.aidw_json(root, "record", "--agent", "reviewer", "--provider", "gemini",
                                     "--model", "gemini-4.5-neon", "--effort", "high", "--host", "t3",
                                     "--t3-task", "t3-task-42", "--demand", str(demand), "--label", "e1-r1",
                                     "--state", "review_approved")
            self.assertEqual(code, 0, rec)
            self.assertEqual(rec["header"], "## Reviewer - gemini-4.5-neon High")
            self.assertIn("no usage reported", rec["resumo"])
            self.assertIn("t3:t3-task-42", rec["resumo"])

            # Uninstall Gemini extension cleanly
            uninst = run_aidw(root, "uninstall", "--provider", "gemini")
            self.assertEqual(uninst.returncode, 0, uninst.stdout + uninst.stderr)
            self.assertFalse(ext.exists(), "Gemini extension removed cleanly")

    def test_t3_antigravity_options_missing_action_and_autofetch(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            (root / "aidw.config.toml").write_text(
                '[ui]\nlanguage = "en"\n[workspace]\nproject_dirs = []\n'
                '[execution]\nprofile = "work"\nproviders = ["claude", "gemini", "codex"]\n', encoding="utf-8")
            state_dir = root / "contexts" / "exemplo" / "demandas"
            demand = state_dir / "us-99"
            demand.mkdir(parents=True)
            caps_payload = {
                "providers": [
                    {"providerInstanceId": "claudeAgent", "driverKind": "claudeAgent", "canRunChildTask": True,
                     "models": [{"id": "claude-opus-5-5", "options": [{"id": "effort", "values": ["low", "medium", "high", "ultrathink"]}]},
                                {"id": "claude-sonnet-5-5", "options": [{"id": "effort", "values": ["low", "medium", "high"]}]},
                                {"id": "claude-haiku-5-5", "options": [{"id": "effort", "values": ["low", "medium", "high"]}]}]},
                    {"providerInstanceId": "antigravity", "driverKind": "antigravity", "canRunChildTask": True,
                     "models": [
                         {"id": "gemini-4-neon", "options": [{"id": "thought_level", "values": ["low", "medium", "high", "xhigh"]}]},
                         {"id": "gemini-4-carbon", "options": [{"id": "thought_level", "values": ["low", "medium", "high"]}]},
                         {"id": "gemini-4-hydrogen", "options": [{"id": "thought_level", "values": ["low", "medium", "high", "xhigh"]}]},
                         {"id": "gemini-pro-orchestrator-neon"},
                         {"id": "gemini-pro-orchestrator"},
                         {"id": "claude-opus-5-5"},
                         {"id": "claude-sonnet-5-5"},
                     ]},
                ]
            }
            caps_file = state_dir / "t3-capabilities.json"
            caps_file.write_text(json.dumps(caps_payload), encoding="utf-8")
            t3_env_no_bridge = {"T3CODE_THREAD_ID": "t-1", "CLAUDE_CODE_ENTRYPOINT": "t3-code", "CLAUDECODE": "1"}

            # 1. Real Antigravity + Claude T3 options + chat_only + native vs T3: stdout lines
            p_mod = run_aidw(root, "models", "--json", env_extra=t3_env_no_bridge)
            self.assertEqual(p_mod.returncode, 0, p_mod.stdout + p_mod.stderr)
            providers_mod = json.loads(p_mod.stdout)["providers"]
            cl = providers_mod["claude"]
            self.assertEqual((cl["tiers"]["top"]["model_id"], cl["tiers"]["mid"]["model_id"],
                              cl["tiers"]["fast"]["model_id"]),
                             ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"))
            self.assertEqual(cl["unknown_families"], {})
            gem = providers_mod["gemini"]
            self.assertEqual(gem["effort_option"], "thought_level")
            self.assertEqual((gem["tiers"]["top"]["model_id"], gem["tiers"]["mid"]["model_id"],
                              gem["tiers"]["fast"]["model_id"]),
                             ("gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen"))
            self.assertEqual(sorted(gem["chat_only"]["models"]),
                             ["gemini-pro-orchestrator", "gemini-pro-orchestrator-neon"])
            self.assertEqual(gem["unknown_families"], {})

            # Native Claude roles stay on Claude (do NOT fall back to Gemini); researcher routes to Gemini via t3
            for cl_role, exp_alias in (("qa", "sonnet"), ("explorer", "haiku")):
                p_cl_j = run_aidw(root, "route", "--role", cl_role, "--demand", str(demand), "--no-save", "--json",
                                  env_extra=t3_env_no_bridge)
                self.assertEqual(p_cl_j.returncode, 0, p_cl_j.stdout + p_cl_j.stderr)
                cl_rt = json.loads(p_cl_j.stdout)
                self.assertEqual((cl_rt["provider"], cl_rt["method"], cl_rt["model"]), ("claude", "native", exp_alias))
                p_cl_t = run_aidw(root, "route", "--role", cl_role, "--demand", str(demand), "--no-save",
                                  env_extra=t3_env_no_bridge)
                self.assertEqual(p_cl_t.returncode, 0, p_cl_t.stdout + p_cl_t.stderr)
                self.assertIn(f"claude {exp_alias}", p_cl_t.stdout)

            p_res_j = run_aidw(root, "route", "--role", "researcher", "--demand", str(demand), "--no-save", "--json",
                               env_extra=t3_env_no_bridge)
            self.assertEqual(p_res_j.returncode, 0, p_res_j.stdout + p_res_j.stderr)
            res_rt = json.loads(p_res_j.stdout)
            self.assertEqual((res_rt["provider"], res_rt["t3_provider"], res_rt["effort_option"], res_rt["method"]),
                             ("gemini", "antigravity", "thought_level", "t3"))

            p_rt_json = run_aidw(root, "route", "--role", "reviewer", "--demand", str(demand), "--no-save",
                                 "--json", env_extra=t3_env_no_bridge)
            self.assertEqual(p_rt_json.returncode, 0, p_rt_json.stdout + p_rt_json.stderr)
            rt = json.loads(p_rt_json.stdout)
            self.assertEqual((rt["provider"], rt["t3_provider"], rt["effort_option"], rt["method"], rt["model_id"]),
                             ("gemini", "antigravity", "thought_level", "t3", "gemini-4-neon"))

            p_rt_txt = run_aidw(root, "route", "--role", "reviewer", "--demand", str(demand), "--no-save",
                                env_extra=t3_env_no_bridge)
            self.assertEqual(p_rt_txt.returncode, 0, p_rt_txt.stdout + p_rt_txt.stderr)
            self.assertIn("T3:", p_rt_txt.stdout)
            self.assertIn("'antigravity'", p_rt_txt.stdout)
            self.assertIn("'thought_level'", p_rt_txt.stdout)

            # 2. Missing t3-capabilities.json without ACP bridge reports needs_capabilities & [action] T3 Code:
            caps_file.unlink()
            p_miss_json = run_aidw(root, "route", "--role", "reviewer", "--demand", str(demand), "--no-save",
                                   "--json", env_extra=t3_env_no_bridge)
            self.assertEqual(p_miss_json.returncode, 0, p_miss_json.stdout + p_miss_json.stderr)
            miss = json.loads(p_miss_json.stdout)
            self.assertTrue(miss.get("needs_capabilities"), miss)
            self.assertTrue(miss.get("capabilities_path", "").endswith("t3-capabilities.json"), miss)

            p_miss_txt = run_aidw(root, "route", "--role", "reviewer", "--demand", str(demand), "--no-save",
                                  env_extra=t3_env_no_bridge)
            self.assertEqual(p_miss_txt.returncode, 0, p_miss_txt.stdout + p_miss_txt.stderr)
            self.assertIn("[action] T3 Code:", p_miss_txt.stdout)
            self.assertIn("mcp__t3-code__orchestrator_capabilities", p_miss_txt.stdout)

            # 3. Auto-fetch t3-capabilities.json inside T3 Code WITH ACP bridge
            mock_py = Path(tmp).resolve() / "mock_t3_caps.py"
            mock_py.write_text(
                "import json, sys\n"
                "assert sys.argv[1] == 'orchestrator_capabilities', sys.argv\n"
                f"print(json.dumps({caps_payload!r}))\n",
                encoding="utf-8",
            )
            if os.name == "nt":
                mock_cmd = Path(tmp).resolve() / "mock_t3_caps.cmd"
                mock_cmd.write_text(f'@echo off\r\n"{sys.executable}" "{mock_py}" %*\r\n', encoding="utf-8")
            else:
                mock_cmd = mock_py
                os.chmod(mock_cmd, 0o755)
            p_auto = run_aidw(root, "route", "--role", "reviewer", "--demand", str(demand), "--no-save", "--json",
                              env_extra={**t3_env_no_bridge, "T3_ACP_MCP_CALL": str(mock_cmd)})
            self.assertEqual(p_auto.returncode, 0, p_auto.stdout + p_auto.stderr)
            auto_out = json.loads(p_auto.stdout)
            self.assertTrue(caps_file.is_file(), "t3-capabilities.json must be auto-saved")
            self.assertEqual((auto_out["provider"], auto_out["t3_provider"], auto_out["effort_option"],
                              auto_out["method"]),
                             ("gemini", "antigravity", "thought_level", "t3"))


class PrivacyGuardTest(unittest.TestCase):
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

            wt = WorktreeTest()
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


if __name__ == "__main__":
    if "--update" in sys.argv:
        sys.argv.remove("--update")
        os.environ["AIDW_UPDATE_GOLDEN"] = "1"
        UPDATE = True
    unittest.main(verbosity=2)
