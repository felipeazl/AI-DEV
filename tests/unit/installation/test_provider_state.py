import json
import subprocess
import unittest
from unittest.mock import patch

from aidw_core.config.context_data import check_provider_config
from aidw_core.infra.report import Report
from aidw_core.installation import provider_state


class FakePath:
    def __init__(self, fs, path):
        self.fs = fs
        self.path = path

    def __truediv__(self, part):
        return FakePath(self.fs, f"{self.path.rstrip('/')}/{part}")

    def __str__(self):
        return self.path

    @property
    def name(self):
        return self.path.rsplit("/", 1)[-1]

    def exists(self):
        return self.path in self.fs.files or self.path in self.fs.dirs or self.path in self.fs.links

    def is_file(self):
        return self.path in self.fs.files

    def read_bytes(self):
        if self.path not in self.fs.files:
            raise FileNotFoundError(self.path)
        return self.fs.files[self.path]

    def read_text(self, encoding="utf-8"):
        return self.read_bytes().decode(encoding)

    def unlink(self, missing_ok=False):
        if self.path in self.fs.files:
            del self.fs.files[self.path]
        elif not missing_ok:
            raise FileNotFoundError(self.path)


class FakeFS:
    def __init__(self):
        self.files = {}
        self.dirs = set()
        self.links = set()

    @property
    def gen_dir(self):
        return FakePath(self, "/root/.aidw")

    def write(self, name, data):
        path = f"/root/.aidw/{name}"
        self.files[path] = data if isinstance(data, bytes) else data.encode("utf-8")
        return path


class ProviderStateTest(unittest.TestCase):
    def setUp(self):
        self.fs = FakeFS()
        self.writes = []

        def write_json_atomic(path, data):
            self.writes.append((path.path, data))
            self.fs.files[path.path] = (json.dumps(data) + "\n").encode("utf-8")

        patches = (
            patch.object(provider_state, "GEN_DIR", self.fs.gen_dir),
            patch.object(provider_state, "is_link", lambda path: path.path in self.fs.links),
            patch.object(provider_state, "write_json_atomic", write_json_atomic),
        )
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_reads_new_legacy_and_absent_state(self):
        self.assertEqual(provider_state.read_state(), ((), ""))
        self.fs.write("workers-claude.txt", b"deepseek")
        self.assertEqual(provider_state.read_state(), (("opencode",), ""))
        self.fs.files.clear()
        self.fs.write("workers-claude.txt", b"native")
        self.assertEqual(provider_state.read_state(), ((), ""))
        self.fs.files.clear()
        self.fs.write("providers-claude.json", json.dumps({"active": ["antigravity", "opencode"]}))
        self.assertEqual(provider_state.read_state(), (("opencode", "antigravity"), ""))

    def test_invalid_state_never_raises_and_names_the_path(self):
        path = "/root/.aidw/providers-claude.json"
        for content in (b"{bad", b"[]", b'{"active": "opencode"}', b'{"active": ["nope"]}', b"\xff"):
            with self.subTest(content=content):
                self.fs.files.clear()
                self.fs.write("providers-claude.json", content)
                active, error = provider_state.read_state()
                self.assertEqual(active, ())
                self.assertIn(path, error)

    def test_set_active_preserves_others_and_retires_legacy(self):
        legacy = self.fs.write("workers-claude.txt", b"deepseek")
        self.assertEqual(provider_state.set_active("codex", True), "")
        self.assertEqual(self.writes[-1], ("/root/.aidw/providers-claude.json",
                                           {"active": ["opencode", "codex"]}))
        self.assertNotIn(legacy, self.fs.files)
        self.assertEqual(provider_state.set_active("antigravity", True), "")
        self.assertEqual(provider_state.set_active("codex", False), "")
        self.assertEqual(provider_state.read_state()[0], ("opencode", "antigravity"))
        self.assertEqual(provider_state.set_active("opencode", False), "")
        self.assertEqual(provider_state.set_active("antigravity", False), "")
        self.assertEqual(self.writes[-1], ("/root/.aidw/providers-claude.json", {"active": []}))

    def test_set_active_leaves_unreadable_state_and_unmanaged_legacy(self):
        path = self.fs.write("providers-claude.json", b"{bad")
        self.assertIn(path, provider_state.set_active("codex", True))
        self.assertEqual(self.writes, [])
        self.assertEqual(self.fs.files[path], b"{bad")
        self.fs.files.clear()
        legacy = self.fs.write("workers-claude.txt", b"custom")
        self.assertEqual(provider_state.set_active("codex", True), "")
        self.assertEqual(self.fs.files[legacy], b"custom")

    def test_links_are_refused(self):
        self.fs.links.add("/root/.aidw/providers-claude.json")
        active, error = provider_state.read_state()
        self.assertEqual(active, ())
        self.assertIn("/root/.aidw/providers-claude.json", error)
        self.assertIn("providers-claude.json", provider_state.set_active("codex", True))
        self.assertEqual(self.writes, [])
        self.fs.links.clear()
        self.fs.links.add("/root/.aidw")
        active, error = provider_state.read_state()
        self.assertEqual(active, ())
        self.assertIn("/root/.aidw", error)

    def test_context_restricts_and_validates_providers(self):
        self.assertEqual(provider_state.allowed(None), ("opencode", "codex", "antigravity"))
        self.assertEqual(provider_state.allowed({"execution": {"providers": ["claude"]}}), ())
        self.assertEqual(provider_state.allowed({"execution": {"providers": ["claude", "codex"]}}), ("codex",))
        self.fs.write("providers-claude.json", json.dumps({"active": ["opencode", "codex"]}))
        self.assertEqual(provider_state.active_providers({"execution": {"providers": ["claude", "codex"]}}),
                         ("codex",))
        self.assertEqual(provider_state.active_providers({"execution": {"providers": ["claude"]}}), ())
        rep = Report(quiet=True)
        check_provider_config({"name": "ctx", "execution": {"providers": ["claude", "opencode"]}}, rep)
        self.assertEqual(rep.errors, [])
        for value in ("opencode", ["nope"], [1]):
            rep = Report(quiet=True)
            check_provider_config({"name": "ctx", "execution": {"providers": value}}, rep)
            self.assertTrue(rep.errors, value)

    def test_read_functions_validates_like_active_state(self):
        path = "/root/.aidw/providers-claude.json"
        self.fs.write("providers-claude.json",
                      json.dumps({"active": ["codex"], "functions": {"code": "codex"}}))
        self.assertEqual(provider_state.read_functions(), ({"code": "codex"}, ""))
        self.assertEqual(provider_state.read_state(), (("codex",), ""))
        for functions, expected in (({"nope": "codex"}, "unknown function"),
                                    ({"code": "nope"}, "invalid provider"),
                                    ({"second_opinion": "claude"}, "invalid provider"),
                                    ({"code": []}, "invalid provider"),
                                    ([], "functions")):
            with self.subTest(functions=functions):
                self.fs.files.clear()
                self.fs.write("providers-claude.json",
                              json.dumps({"active": ["codex"], "functions": functions}))
                chosen, error = provider_state.read_functions()
                self.assertEqual(chosen, {})
                self.assertIn(path, error)
                self.assertIn(expected, error)
                active, state_error = provider_state.read_state()
                self.assertEqual(active, ())
                self.assertIn(path, state_error)

    def test_set_active_preserves_functions(self):
        path = "/root/.aidw/providers-claude.json"
        self.fs.write("providers-claude.json", json.dumps({
            "active": ["opencode", "codex"], "functions": {"code": "codex", "docs": "claude"}}))
        self.assertEqual(provider_state.set_active("opencode", False), "")
        self.assertEqual(self.writes[-1], (path, {
            "active": ["codex"], "functions": {"code": "codex", "docs": "claude"}}))
        self.assertEqual(provider_state.set_active("codex", False), "")
        self.assertEqual(self.writes[-1], (path, {
            "active": [], "functions": {"code": "codex", "docs": "claude"}}))
        self.assertEqual(provider_state.read_functions()[0], {"code": "codex", "docs": "claude"})

    def test_assign_function_writes_choice_and_turns_provider_on_once(self):
        path = "/root/.aidw/providers-claude.json"
        legacy = self.fs.write("workers-claude.txt", b"deepseek")
        self.assertEqual(provider_state.assign_function("code", "codex"), "")
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.writes[-1], (path, {"active": ["opencode", "codex"],
                                                  "functions": {"code": "codex"}}))
        self.assertNotIn(legacy, self.fs.files)
        self.assertEqual(provider_state.assign_function("second_opinion", "none"), "")
        self.assertEqual(self.writes[-1][1], {"active": ["opencode", "codex"],
                                              "functions": {"code": "codex", "second_opinion": "none"}})
        self.assertEqual(provider_state.assign_function("code", "claude"), "")
        self.assertEqual(self.writes[-1][1], {"active": ["opencode", "codex"],
                                              "functions": {"code": "claude", "second_opinion": "none"}})
        writes = list(self.writes)
        invalid = provider_state.assign_function("code", "antigravity")
        self.assertIn("valid: claude, opencode, codex", invalid)
        unknown = provider_state.assign_function("nope", "codex")
        self.assertIn("valid: explore, code, docs, tests, research, second_opinion", unknown)
        self.assertEqual(self.writes, writes, "an invalid choice writes nothing")

    def test_models_state_validates_and_survives_other_changes(self):
        path = "/root/.aidw/providers-claude.json"
        self.fs.write("providers-claude.json", json.dumps({
            "active": ["opencode", "codex"], "functions": {"code": "codex"},
            "models": {"code": {"codex": "terra"}, "research": {"antigravity": "neon"}},
        }))
        self.assertEqual(provider_state.read_models(), (
            {"code": {"codex": "terra"}, "research": {"antigravity": "neon"}}, ""))
        self.assertEqual(provider_state.read_state(), (("opencode", "codex"), ""))
        self.assertEqual(provider_state.set_active("codex", False), "")
        self.assertEqual(self.writes[-1][1]["models"], {
            "code": {"codex": "terra"}, "research": {"antigravity": "neon"}})
        self.assertEqual(provider_state.assign_function("docs", "opencode"), "")
        self.assertEqual(self.writes[-1][1]["models"]["code"]["codex"], "terra")
        self.assertEqual(provider_state.set_model("code", "codex", "sol"), "")
        self.assertEqual(self.writes[-1][1]["models"]["code"], {"codex": "sol"})
        self.assertEqual(provider_state.set_model("code", "codex", ""), "")
        self.assertNotIn("code", self.writes[-1][1]["models"])
        self.assertEqual(provider_state.read_models()[0]["research"], {"antigravity": "neon"})

        for models, expected in (
                ({"nope": {"codex": "terra"}}, "unknown function"),
                ({"code": {"nope": "terra"}}, "invalid model provider"),
                ({"code": {"antigravity": "terra"}}, "invalid model provider"),
                ({"code": {"codex": "Terra!"}}, "invalid model family"),
                ({"code": {"codex": 3}}, "invalid model family"),
                ({"code": ["terra"]}, "invalid models"),
                (["code"], "models")):
            with self.subTest(models=models):
                self.fs.files.clear()
                self.fs.write("providers-claude.json",
                              json.dumps({"active": ["opencode", "codex"], "models": models}))
                chosen, error = provider_state.read_models()
                self.assertEqual(chosen, {})
                self.assertIn(path, error)
                self.assertIn(expected, error)
                active, state_error = provider_state.read_state()
                self.assertEqual(active, ())
                self.assertIn(path, state_error)
        writes = list(self.writes)
        self.assertIn("unknown function", provider_state.set_model("nope", "codex", "terra"))
        self.assertIn("invalid provider", provider_state.set_model("code", "antigravity", "terra"))
        self.assertIn("invalid model family", provider_state.set_model("code", "codex", "Terra!"))
        self.assertEqual(self.writes, writes, "an invalid model choice writes nothing")

    def test_active_functions_respects_the_context(self):
        self.fs.write("providers-claude.json", json.dumps({
            "active": ["opencode", "codex"], "functions": {"code": "codex"}}))
        blocked = provider_state.active_functions({"execution": {"providers": ["claude", "opencode"]}})
        self.assertEqual(blocked[1], "")
        self.assertEqual(blocked[0]["code"], "claude")
        visible = provider_state.active_functions(None)
        self.assertEqual(visible[1], "")
        self.assertEqual(visible[0]["code"], "codex")

    def test_check_ready_missing_cli_and_login(self):
        for name, cli in (("opencode", "opencode"), ("codex", "codex"), ("antigravity", "agy")):
            with self.subTest(name=name):
                with patch.object(provider_state.shutil, "which", return_value=None), \
                        patch.object(provider_state.subprocess, "run") as run:
                    self.assertEqual(provider_state.check_ready(name),
                                     f"not installed: {cli} not found in PATH")
                    run.assert_not_called()
        with patch.object(provider_state.shutil, "which", return_value="/bin/codex"), \
                patch.object(provider_state.subprocess, "run",
                             return_value=subprocess.CompletedProcess([], 1, stdout="raw secret", stderr="")) as run:
            reason = provider_state.check_ready("codex")
        self.assertIn("login", reason)
        self.assertNotIn("raw secret", reason)
        self.assertEqual(run.call_args.args[0], ["/bin/codex", "login", "status"])
        self.assertEqual(run.call_args.kwargs["timeout"], 25)
        with patch.object(provider_state.shutil, "which", return_value="/bin/codex"), \
                patch.object(provider_state.subprocess, "run",
                             return_value=subprocess.CompletedProcess([], 0, stdout="", stderr="")):
            self.assertEqual(provider_state.check_ready("codex"), "")
        with patch.object(provider_state.shutil, "which", return_value="/bin/agy"), \
                patch.object(provider_state.subprocess, "run",
                             return_value=subprocess.CompletedProcess([], 0, stdout="gemini-4-neon\n", stderr="")):
            self.assertEqual(provider_state.check_ready("antigravity"), "")
        with patch.object(provider_state.shutil, "which", return_value="/bin/agy"), \
                patch.object(provider_state.subprocess, "run",
                             return_value=subprocess.CompletedProcess([], 0, stdout="claude-opus", stderr="")):
            reason = provider_state.check_ready("antigravity")
        self.assertIn("not logged in", reason)
        self.assertNotIn("claude-opus", reason)
        with patch.object(provider_state.shutil, "which", return_value="/bin/opencode"), \
                patch("aidw_core.execution.opencode.cli_flash", return_value={"available": True}):
            self.assertEqual(provider_state.check_ready("opencode"), "")
        with patch.object(provider_state.shutil, "which", return_value="/bin/opencode"), \
                patch("aidw_core.execution.opencode.cli_flash",
                      return_value={"available": False, "reason": "opencode models failed"}):
            self.assertEqual(provider_state.check_ready("opencode"), "opencode models failed")


if __name__ == "__main__":
    unittest.main()
