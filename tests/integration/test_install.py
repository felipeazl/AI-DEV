from __future__ import annotations
from support.apply_support import WorktreeSupport
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from support.apply_support import load_aidw, make_sandbox, run_aidw


class LanguageTest(WorktreeSupport, unittest.TestCase):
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
            rules = aidw.build_context_rules(aidw.load_config(), aidw.load_catalog(), aidw.Report(quiet=True))
            for name in ("", "exemplo"):
                self.assertIn("talk to the user in Portuguese (Brazil)", rules[name]["orchestrator.md"].decode("utf-8"))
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
            wt = self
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
            rules = root / ".aidw" / "contexts" / "exemplo"
            self.assertTrue((rules / "skills" / "skill-exemplo" / "SKILL.md").is_file(), "a context's skill is its own")
            self.assertNotIn(f"{base}/skills/skill-exemplo/SKILL.md", files, "the plugin is neutral")
            shared = (rules / "orchestrator.md").read_text(encoding="utf-8")
            orq = files[f"{base}/skills/aidw/SKILL.md"].decode("utf-8")
            go = (rules / "modes" / "go.md").read_text(encoding="utf-8")
            self.assertIn("disable-model-invocation: true", orq)
            self.assertIn("`aidw:coder", go, "effort table with the plugin name")
            self.assertIn(f'python "{root.as_posix()}/aidw.py" record', shared, "aidw.py by absolute path")
            self.assertIn(f"{(rules / 'reference').as_posix()}/etapa.md", go)
            self.assertIn("[AiDW]", files[f"{base}/agents/coder.md"].decode("utf-8"))
            done = files[f"{base}/skills/done/SKILL.md"].decode("utf-8")
            self.assertIn("disable-model-invocation: true", done, "/aidw:done only when the user calls it")
            self.assertNotIn("user-invocable", done, "a command of its own: stays in the / menu")
            for mode_skill in ("knowledge", "context", "providers"):  # modes of /aidw, out of the / menu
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
            modes = json.loads((rules / "runtime.json").read_text(encoding="utf-8"))["modes"]
            self.assertEqual((list(modes), modes["suporte-exemplo"]["args"]), (["suporte-exemplo"], "<número do chamado>"),
                             "a context's mode comes from its package")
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

    def test_managed_rules_cover_orchestrator_commands(self) -> None:
        """M2: frequent orchestrator subcommands are allowed in every spelling; installers stay out; ask and deny
        are unchanged."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve(), "claude", "native", "exemplo")
            settings = root.parent / "claude-home" / "settings.json"
            settings.parent.mkdir()
            settings.write_text(json.dumps(self.USER_SETTINGS, indent=2) + "\n", encoding="utf-8")
            proc = run_aidw(root, "install", "--skip-cli")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            perms = json.loads(settings.read_text(encoding="utf-8"))["permissions"]
            posix, windows = (root / "aidw.py").as_posix(), str(root / "aidw.py")
            drive = re.match(r"^([A-Za-z]):/(.*)$", posix)
            gitbash = f"/{drive.group(1).lower()}/{drive.group(2)}" if drive else posix
            forms = {"Bash": list(dict.fromkeys([f'"{posix}"', posix, f'"{windows}"', gitbash])),
                     "PowerShell": list(dict.fromkeys([f'"{posix}"', posix, f'"{windows}"', windows]))}
            allowed = ("route *", "guard *", "host", "host *", "models", "models *", "delegate *",
                       "providers", "providers *", "workers", "workers *", "opencode", "updates", "updates check", "updates check *", "updates models", "updates models *")
            blocked = ("install", "install *", "apply", "apply *", "setup", "setup *", "configure", "configure *",
                       "uninstall", "uninstall *", "migrate", "migrate *", "opencode *")
            for tool, tool_forms in forms.items():
                for form in tool_forms:
                    for sub in allowed:
                        self.assertIn(f"{tool}(python {form} {sub})", perms["allow"])
                    for sub in blocked:
                        self.assertNotIn(f"{tool}(python {form} {sub})", perms["allow"])
            expected_ask = ["Bash(sqlcmd *)"] + [
                f"{tool}({git}{sub}{suffix})"
                for tool in ("Bash", "PowerShell") for sub in ("commit", "push", "branch -D")
                for git, suffix in (("git ", ""), ("git ", " *"), ("git -C * ", ""), ("git -C * ", " *"))]
            expected_deny = [
                "Bash(git push --force *)", "Bash(git push -f *)", "Bash(git reset --hard *)", "Bash(git clean -f *)",
                "PowerShell(git push --force *)", "PowerShell(git push -f *)", "PowerShell(git reset --hard *)",
                "PowerShell(git clean -f *)", "Read(**/.env)", "Read(**/.env.*)", "Bash(rm -rf *)"]
            self.assertEqual(perms["ask"], expected_ask)
            self.assertEqual(perms["deny"], expected_deny)

    def test_coexisting_provider_manifests_survive_claude_removal(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            base = Path(tmp).resolve()
            root = make_sandbox(base, "claude", "native", "exemplo")
            gem_home = base / "gemini-home"
            gem_home.mkdir()
            (gem_home / "models_cache.json").write_text(json.dumps({
                "models": ["gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen", "gemini-helium"]
            }), encoding="utf-8")
            manifest = root / ".aidw" / "install-manifest.json"

            def run(*args: str) -> None:
                proc = run_aidw(root, *args)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            def read_manifest() -> dict:
                return json.loads(manifest.read_text(encoding="utf-8"))

            run("install", "--provider", "gemini")
            gemini = read_manifest()["gemini"]
            run("install", "--provider", "codex")
            before = read_manifest()
            self.assertEqual(before["gemini"], gemini)
            codex = before["codex"]
            run("install", "--provider", "claude", "--skip-cli")
            self.assertEqual(read_manifest()["gemini"], gemini)
            self.assertEqual(read_manifest()["codex"], codex)
            run("uninstall", "--provider", "claude", "--skip-cli")
            remaining = read_manifest()
            self.assertEqual(remaining["gemini"], gemini)
            self.assertEqual(remaining["codex"], codex)
            self.assertFalse((root / ".aidw" / "marketplace").exists())
            self.assertTrue((base / "antigravity-plugins" / "aidw").is_dir())
            self.assertTrue((base / "codex-home" / "agents" / "aidw-coder.toml").is_file())
            run("uninstall", "--provider", "codex")
            self.assertEqual(read_manifest()["gemini"], gemini)
            self.assertNotIn("codex", read_manifest())
            self.assertFalse((base / "codex-home" / "agents" / "aidw-coder.toml").exists())
            self.assertTrue((base / "antigravity-plugins" / "aidw").is_dir())
            run("uninstall", "--provider", "gemini")
            self.assertFalse((base / "antigravity-plugins" / "aidw").exists())
            if manifest.exists():
                self.assertNotIn("gemini", read_manifest())
                self.assertNotIn("codex", read_manifest())
            self.assertTrue((gem_home / "models_cache.json").is_file())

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


class ConfigTest(WorktreeSupport, unittest.TestCase):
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
            wt = self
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
