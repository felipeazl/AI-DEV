from __future__ import annotations

import ast
import graphlib
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from support.apply_support import REPO, load_aidw, make_sandbox


def production_paths():
    paths = {"aidw_guard": REPO / "aidw_guard.py"}
    for path in (REPO / "aidw_core").rglob("*.py"):
        parts = list(path.relative_to(REPO).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        paths[".".join(parts)] = path
    return paths


def dependency_graph(paths):
    graph = {}
    for name, path in paths.items():
        dependencies = set()
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        package = name if path.name == "__init__.py" else name.rpartition(".")[0]
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                dependencies.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    base = importlib.util.resolve_name("." * node.level + base, package)
                dependencies.add(base)
                dependencies.update(base + "." + alias.name for alias in node.names)
        graph[name] = (dependencies & paths.keys()) - {name}
    return graph


def forbidden_facade_imports(paths):
    violations = []
    for name, path in paths.items():
        package = name if path.name == "__init__.py" else name.rpartition(".")[0]
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))):
            modules = []
            if isinstance(node, ast.Import):
                modules = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    base = importlib.util.resolve_name("." * node.level + base, package)
                modules = [base] + [base + "." + a.name for a in node.names]
            if any(m == "aidw" or m.startswith("aidw.") for m in modules):
                violations.append(f"{path}:{node.lineno}")
    return violations


class ArchitectureTest(unittest.TestCase):
    def test_cli_help_baseline(self):
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "COLUMNS": "80"}
        results = [subprocess.run([sys.executable, *entry, "--help"], cwd=REPO,
                                  env=env, capture_output=True, encoding="utf-8")
                   for entry in ([str(REPO / "aidw.py")], ["-m", "aidw"])]
        for result in results:
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stderr, "")
        # argparse derives a different program name and wrapping for python -m (since 3.14; before, the file name).
        script_help = results[0].stdout.replace("usage: aidw.py", "usage: aidw", 1)
        module_help = results[1].stdout.replace(f"usage: {Path(sys.executable).name} -m aidw", "usage: aidw", 1)
        module_help = module_help.replace("usage: aidw.py", "usage: aidw", 1)
        self.assertEqual(script_help.split(), module_help.split())
        commands = ("setup configure apply install uninstall open status worktree t3 context demand "
                    "session kb project doctor host guard models route migrate delegate record workers providers").split()
        for command in commands:
            self.assertIn(f"    {command} ", results[0].stdout)

    def test_absolute_script_from_another_directory_and_invalid_option(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "PYTHONIOENCODING": "utf-8", "HOME": tmp, "USERPROFILE": tmp}
            for args, code in ((["--help"], 0), (["--not-a-valid-option"], 2)):
                result = subprocess.run([sys.executable, str(REPO / "aidw.py"), *args], cwd=tmp,
                                        env=env, capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, code, result.stderr)
                if code:
                    self.assertIn("error:", result.stderr)

    def test_imports_in_clean_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "PYTHONPATH": str(REPO), "PYTHONDONTWRITEBYTECODE": "1",
                   "HOME": tmp, "USERPROFILE": tmp, "CODEX_HOME": tmp,
                   "CLAUDE_CONFIG_DIR": tmp, "GEMINI_HOME": tmp}
            for module, path in sorted(production_paths().items()):
                with self.subTest(module=module):
                    result = subprocess.run([sys.executable, "-c", f"import {module}; import sys; assert 'aidw' not in sys.modules"], cwd=tmp,
                                            env=env, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_two_roots_keep_configuration_separate(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            base = Path(tmp)
            (base / "one").mkdir()
            (base / "two").mkdir()
            first = make_sandbox(base / "one", "claude", "native", "")
            second = make_sandbox(base / "two", "codex", "native", "")
            with patch.object(sys, "path", [str(REPO), *sys.path]):
                a, b = load_aidw(first), load_aidw(second)
            self.assertEqual(a.ROOT, first.resolve())
            self.assertEqual(b.ROOT, second.resolve())
            self.assertEqual(a.GEN_REF_DIR, first.resolve() / ".aidw" / "reference")
            self.assertEqual(b.GEN_REF_DIR, second.resolve() / ".aidw" / "reference")
            for entry, root in ((a, first), (b, second)):
                self.assertTrue(Path(entry.apply.__globals__["__file__"]).resolve().is_relative_to(root.resolve()))
            self.assertEqual(a.load_config()["provider"]["name"], "claude")
            self.assertEqual(b.load_config()["provider"]["name"], "codex")


    def test_production_dependencies_are_acyclic(self):
        paths = production_paths()
        graph = dependency_graph(paths)
        package_files = set((REPO / "aidw_core").rglob("*.py"))
        self.assertEqual(package_files, {path for path in paths.values() if path.is_relative_to(REPO / "aidw_core")})
        self.assertEqual(set(graph), set(paths))
        list(graphlib.TopologicalSorter(graph).static_order())

    def test_worktree_modules_do_not_import_command_facade(self):
        graph = dependency_graph(production_paths())
        for name, dependencies in graph.items():
            if name.startswith("aidw_core.workspace.worktree_"):
                with self.subTest(module=name):
                    self.assertNotIn("aidw_core.workspace.worktrees", dependencies)

    def test_renderers_do_not_depend_on_runtime_writes_or_coordinator(self):
        graph = dependency_graph(production_paths())
        for name, dependencies in graph.items():
            if name.startswith("aidw_core.installation.render_"):
                with self.subTest(module=name):
                    self.assertNotIn("aidw_core.installation.render", dependencies)
                    self.assertNotIn("aidw_core.installation.render_runtime", dependencies)

    def test_settings_is_only_a_compatibility_facade(self):
        graph = dependency_graph(production_paths())
        facade = "aidw_core.config.settings"
        self.assertIn(facade, graph)
        self.assertEqual([name for name, deps in graph.items() if facade in deps], [])
        entry = load_aidw(REPO)
        self.assertEqual(entry.load_config.__module__, "aidw_core.config.store")
        self.assertEqual(entry.load_routing.__module__, "aidw_core.routing.config")

    def test_installers_are_independent(self):
        graph = dependency_graph(production_paths())
        facade = "aidw_core.installation.install"
        providers = {f"{facade}_{name}" for name in ("claude", "codex", "gemini")}
        for name in providers | {facade + "_manifest"}:
            with self.subTest(module=name):
                self.assertFalse(graph[name] & (providers | {facade}))
        self.assertFalse([name for name, deps in graph.items() if facade in deps])

    def test_graph_detects_cycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text("import b\n", encoding="utf-8")
            (root / "b.py").write_text("import a\n", encoding="utf-8")
            with self.assertRaises(graphlib.CycleError):
                list(graphlib.TopologicalSorter(dependency_graph({"a": root / "a.py", "b": root / "b.py"})).static_order())

    def test_forbidden_facade_imports_are_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "module.py"
            for source, module in (("import aidw\n", "some.root.module"), ("from aidw import main\n", "some.root.module"), ("from .. import main\n", "aidw.root.module")):
                with self.subTest(source=source):
                    path.write_text(source, encoding="utf-8")
                    self.assertTrue(forbidden_facade_imports({module: path}))

    def test_production_modules_do_not_depend_on_app(self):
        violations = forbidden_facade_imports(production_paths())
        for path in production_paths().values():
            tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
            for node in ast.walk(tree):
                invalid = False
                if isinstance(node, ast.Name):
                    invalid = node.id == "_app"
                elif isinstance(node, ast.arg):
                    invalid = node.arg == "_app" or (node.arg == "app" and not (
                        isinstance(node.annotation, ast.Name) and node.annotation.id == "bool"))
                elif isinstance(node, ast.Attribute):
                    invalid = node.attr == "_app" or (isinstance(node.value, ast.Name) and
                                                       node.value.id in {"app", "_app"})
                elif isinstance(node, ast.Import):
                    invalid = any(alias.name == "aidw" for alias in node.names)
                elif isinstance(node, ast.ImportFrom):
                    invalid = node.module == "aidw"
                if invalid:
                    violations.append(f"{path.name}:{node.lineno}: {ast.unparse(node)}")
        self.assertFalse(violations, "\n".join(violations))

