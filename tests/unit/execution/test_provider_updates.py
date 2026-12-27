from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta
import json
import os
import subprocess
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from aidw_core.execution import provider_updates as pu


FAMILIES = [
    {"family": "terra", "label": "Terra", "model_id": "gpt-6.1-terra", "efforts": ["low", "high"]},
]


class _OsNamed:
    """`os` with another `name`, for the module under test only: patching the real `os.name` changes pathlib too."""

    def __init__(self, name):
        self.name = name

    def __getattr__(self, attr):
        return getattr(os, attr)


def on_os(name):
    return patch.object(pu, "os", _OsNamed(name))


def result(command, stdout="", returncode=0, stderr=""):
    return subprocess.CompletedProcess(command, returncode, stdout=stdout, stderr=stderr)


class FakeStore:
    def __init__(self):
        self.lock = threading.RLock()
        self.data = None

    @contextmanager
    def file_lock(self, path, timeout=10.0):
        with self.lock:
            yield

    def read_text(self, path):
        with self.lock:
            if self.data is None:
                raise FileNotFoundError(str(path))
            return json.dumps(self.data)

    def write_json(self, path, data):
        with self.lock:
            self.data = json.loads(json.dumps(data))


class FakeLocks:
    def __init__(self):
        self.lock = threading.Lock()
        self.busy = set()

    def acquire(self, name):
        with self.lock:
            if name in self.busy:
                return False
            self.busy.add(name)
            return True

    def release(self, name):
        with self.lock:
            self.busy.discard(name)

    def updating(self, name):
        with self.lock:
            return name in self.busy


class ProviderUpdatesTest(unittest.TestCase):
    def setUp(self):
        self.store = FakeStore()
        self.locks = FakeLocks()
        self.now = datetime(2026, 12, 26, 22, 40, 0)
        self.out = []
        self.commands = []
        self.paths = {"claude": "/bin/claude", "opencode": "/bin/opencode", "codex": "/bin/codex", "agy": "/bin/agy"}
        self.families = lambda name: ([], "offline")
        self.respond = None
        self.opencode_result = lambda check: {"installed": "2.6.7", "latest": "2.6.7", "state": "current",
                                               "message": "OpenCode 2.6.7 is the latest version"}
        self.opencode_calls = []
        self.from_npm = True
        self.backups = []
        self.restores = []
        self.removed = []

        def which(cli):
            return self.paths.get(cli)

        def run(*command, timeout=60):
            self.commands.append((command, timeout))
            if self.respond is None:
                raise AssertionError(f"unexpected command: {command}")
            return self.respond(command, timeout)

        def opencode_update(check=False):
            self.opencode_calls.append(check)
            return self.opencode_result(check)

        patches = (
            patch.object(pu, "UPDATES_FILE", Path("/fake/state/provider-updates.json")),
            patch.object(pu, "AGY_PREVIOUS", Path("/fake/state/agy-previous.exe")),
            patch.object(pu, "STATE_DIR", Path("/fake/state")),
            patch.object(pu, "file_lock", self.store.file_lock),
            patch.object(pu, "_read_text", self.store.read_text),
            patch.object(pu, "write_json_atomic", self.store.write_json),
            patch.object(pu, "_acquire_lock", self.locks.acquire),
            patch.object(pu, "_release_lock", self.locks.release),
            patch.object(pu, "_now", lambda: self.now),
            patch.object(pu, "_write", self.out.append),
            patch.object(pu, "_run", run),
            patch.object(pu.shutil, "which", which),
            patch.object(pu, "provider_families", lambda name: self.families(name)),
            patch.object(pu.opencode_update, "update", opencode_update),
            patch.object(pu, "_from_npm", lambda: self.from_npm),
            patch.object(pu, "_backup_agy", lambda exe: self.backups.append(str(exe))),
            patch.object(pu, "_restore_agy", lambda exe: (self.restores.append(str(exe)), True)[1]),
            patch.object(pu, "_remove_agy_backup", lambda: self.removed.append(True)),
        )
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def cache(self):
        return self.store.data

    def entry(self, name):
        return (self.store.data or {}).get("providers", {}).get(name)

    def text(self):
        return "\n".join(self.out)

    def json_output(self):
        self.assertEqual(len(self.out), 1, self.out)
        return json.loads(self.out[0])

    def seed(self, name, entry):
        data = self.store.data or {"at": "2026-12-26T20:00:00", "providers": {}}
        data["providers"][name] = entry
        self.store.data = data

    def codex_responder(self, installed="0.179.0", latest="0.180.0", install_changes=True, login_ok=True,
                        update_rc=0, npm_view_rc=0, npm_view_error=False):
        state = {"version": installed}

        def respond(command, timeout):
            if command == ("codex", "--version"):
                return result(command, f"codex-cli {state['version']}\n")
            if command == ("npm", "view", "@openai/codex", "version"):
                if npm_view_error:
                    raise subprocess.TimeoutExpired(command, timeout)
                return result(command, latest + "\n", npm_view_rc, "MARKER-NPM-ERROR" if npm_view_rc else "")
            if command == ("npm", "root", "--global"):
                return result(command, "/npm/node_modules\n")
            if command[:2] == ("npm", "install"):
                if state["version"] != installed or install_changes:
                    state["version"] = command[-1].rsplit("@", 1)[1]
                return result(command, "", update_rc)
            if command == ("codex", "login", "status"):
                return result(command, "logged in" if login_ok else "not logged in", 0 if login_ok else 1)
            if command[0] == "powershell":
                return result(command, "[]")
            raise AssertionError(f"unexpected command: {command}")

        return state, respond

    # --- states and independence ---

    def test_claude_is_self_and_never_installs(self):
        state = {"version": "2.1.300"}

        def respond(command, timeout):
            if command == ("claude", "--version"):
                return result(command, f"{state['version']} (Claude Code)\n")
            raise AssertionError(f"unexpected command: {command}")

        self.respond = respond
        self.paths = {"claude": "/bin/claude"}
        self.assertEqual(pu.updates_command("run", "claude"), 0)
        entry = self.entry("claude")
        self.assertEqual((entry["installed"], entry["latest"], entry["state"]),
                         ("2.1.300", "", "self"))
        self.assertIn("updates itself", entry["message"])
        self.assertEqual(self.commands, [(("claude", "--version"), 60)])
        self.assertNotIn("codex", (self.cache() or {}).get("providers", {}))

    def test_codex_states_check_run_major_and_not_npm(self):
        _, self.respond = self.codex_responder()
        self.assertEqual(pu.updates_command("check", "codex"), 0)
        self.assertEqual(self.entry("codex")["state"], "available")
        self.assertFalse(any("install" in " ".join(cmd) for cmd, _ in self.commands))
        self.commands.clear()

        _, self.respond = self.codex_responder()
        self.assertEqual(pu.updates_command("run", "codex"), 0)
        entry = self.entry("codex")
        self.assertEqual((entry["state"], entry["installed"], entry["latest"]), ("updated", "0.180.0", "0.180.0"))
        calls = [" ".join(cmd) for cmd, _ in self.commands]
        self.assertIn("npm install --global @openai/codex@0.180.0", calls)
        self.assertIn("codex login status", calls)

        self.commands.clear()
        _, self.respond = self.codex_responder(latest="0.179.0")
        self.assertEqual(pu.updates_command("check", "codex"), 0)
        self.assertEqual(self.entry("codex")["state"], "current")

        self.commands.clear()
        _, self.respond = self.codex_responder(latest="1.0.0")
        self.assertEqual(pu.updates_command("run", "codex"), 0)
        self.assertEqual(self.entry("codex")["state"], "major")
        self.assertFalse(any("install" in " ".join(cmd) for cmd, _ in self.commands))

        self.commands.clear()
        self.from_npm = False
        _, self.respond = self.codex_responder()
        self.assertEqual(pu.updates_command("run", "codex"), 0)
        entry = self.entry("codex")
        self.assertEqual(entry["state"], "available")
        self.assertIn("codex update", entry["message"])
        self.assertFalse(any("install" in " ".join(cmd) for cmd, _ in self.commands))

    def test_codex_beta_and_network_error_keep_previous_versions(self):
        self.seed("codex", {"installed": "0.178.0", "latest": "0.178.5", "state": "available",
                            "message": "old", "at": "2026-12-25T10:00:00",
                            "families": FAMILIES, "new_models": []})
        _, self.respond = self.codex_responder(installed="0.178.0", latest="0.179.0-beta.1")
        self.assertEqual(pu.updates_command("check", "codex"), 1)
        entry = self.entry("codex")
        self.assertEqual((entry["state"], entry["installed"], entry["latest"]),
                         ("error", "0.178.0", "0.178.5"))
        self.assertEqual(entry["families"], FAMILIES)

        _, self.respond = self.codex_responder(installed="0.178.0", npm_view_error=True)
        self.assertEqual(pu.updates_command("check", "codex"), 1)
        entry = self.entry("codex")
        self.assertEqual((entry["state"], entry["installed"], entry["latest"]),
                         ("error", "0.178.0", "0.178.5"))
        self.assertEqual(entry["message"], "timeout")
        self.assertNotIn("MARKER", json.dumps(self.cache()))

    def test_codex_waiting_and_app_process_does_not_count(self):
        seen = []

        def respond(command, timeout):
            seen.append(command)
            if command == ("codex", "--version"):
                version = "0.180.0" if any(c[:2] == ("npm", "install") for c in seen) else "0.179.0"
                return result(command, f"codex-cli {version}\n")
            if command == ("npm", "view", "@openai/codex", "version"):
                return result(command, "0.180.0\n")
            if command == ("npm", "install", "--global", "@openai/codex@0.180.0"):
                return result(command)
            if command == ("codex", "login", "status"):
                return result(command, "logged in")
            if command == ("npm", "root", "--global"):
                return result(command, "/npm/node_modules\n")
            if command[0] == "powershell":
                return result(command, json.dumps(["/npm/node_modules/@openai/codex/bin/codex.exe"]))
            raise AssertionError(command)

        self.respond = respond
        with on_os("nt"):  # the running processes are only read on Windows
            self.assertEqual(pu.updates_command("run", "codex"), 0)
        entry = self.entry("codex")
        self.assertEqual((entry["state"], entry["installed"]), ("waiting", "0.179.0"))
        self.assertFalse(any("install" in " ".join(cmd) for cmd in seen))

        seen.clear()

        def app_respond(command, timeout):
            if command[0] == "powershell":
                return result(command, json.dumps(["/Apps/Codex/codex.exe"]))
            return respond(command, timeout)

        self.respond = app_respond
        with on_os("nt"):  # the running processes are only read on Windows
            self.assertEqual(pu.updates_command("run", "codex"), 0)
        self.assertEqual(self.entry("codex")["state"], "updated")

    def test_codex_rollback_and_failed_rollback(self):
        state = {"version": "0.179.0", "installs": []}

        def respond(command, timeout):
            if command == ("codex", "--version"):
                return result(command, f"codex-cli {state['version']}\n")
            if command == ("npm", "view", "@openai/codex", "version"):
                return result(command, "0.180.0\n")
            if command[:2] == ("npm", "install"):
                version = command[-1].rsplit("@", 1)[1]
                state["installs"].append(version)
                state["version"] = version
                return result(command)
            if command == ("codex", "login", "status"):
                healthy = state["version"] != "0.180.0"
                return result(command, "", 0 if healthy else 1)
            if command == ("npm", "root", "--global"):
                return result(command, "/npm/node_modules\n")
            if command[0] == "powershell":
                return result(command, "[]")
            raise AssertionError(command)

        self.respond = respond
        self.assertEqual(pu.updates_command("run", "codex"), 1)
        entry = self.entry("codex")
        self.assertEqual(entry["state"], "error")
        self.assertIn("back to 0.179.0", entry["message"])
        self.assertEqual(state["installs"], ["0.180.0", "0.179.0"])
        self.assertEqual(state["version"], "0.179.0")

        state.update({"version": "0.179.0", "installs": []})

        def broken_rollback(command, timeout):
            if command[:2] == ("npm", "install"):
                version = command[-1].rsplit("@", 1)[1]
                state["installs"].append(version)
                state["version"] = version
                return result(command, "", 0 if version == "0.180.0" else 1)
            return respond(command, timeout)

        self.respond = broken_rollback
        self.assertEqual(pu.updates_command("run", "codex"), 1)
        entry = self.entry("codex")
        self.assertEqual(entry["state"], "error")
        self.assertIn("going back failed", entry["message"])
        self.assertIn("@openai/codex@0.179.0", entry["message"])

    def test_opencode_reuses_update_and_translates_to_cache(self):
        self.paths = {"opencode": "/bin/opencode"}
        self.families = lambda name: ([], "offline")
        self.assertEqual(pu.updates_command("check", "opencode"), 0)
        self.assertEqual(self.opencode_calls, [True])
        entry = self.entry("opencode")
        self.assertEqual((entry["installed"], entry["latest"], entry["state"]),
                         ("2.6.7", "2.6.7", "current"))
        self.assertEqual(entry["families"], [])
        self.assertEqual(entry["new_models"], [])

    def test_opencode_wait_delegates_to_existing_lock(self):
        with patch.object(pu.opencode_update, "wait_for_update") as wait, \
                patch.object(pu, "updating", side_effect=AssertionError("generic lock must not be used")):
            pu.wait_for_update("opencode", 7)
        wait.assert_called_once_with(7)

    def test_antigravity_unknown_waiting_updated_current_and_restore(self):
        state = {"version": "1.6.2", "update_rc": 0, "models_rc": 0, "processes": "[]"}

        def respond(command, timeout):
            if command == ("agy", "--version"):
                return result(command, f"agy {state['version']}\n")
            if command == ("agy", "update"):
                if state["update_rc"] == 0:
                    state["version"] = "1.6.3"
                return result(command, "MARKER-AGY-OUTPUT", state["update_rc"])
            if command == ("agy", "models"):
                return result(command, "gemini-4-neon\n", state["models_rc"])
            if command[0] == "powershell":
                return result(command, state["processes"])
            raise AssertionError(command)

        self.respond = respond
        self.paths = {"agy": "/bin/agy"}
        self.assertEqual(pu.updates_command("check", "antigravity"), 0)
        entry = self.entry("antigravity")
        self.assertEqual((entry["state"], entry["installed"], entry["latest"]), ("unknown", "1.6.2", ""))
        self.assertEqual(self.commands, [(("agy", "--version"), 60)])

        state["processes"] = json.dumps(["/bin/agy.exe"])
        with on_os("nt"):  # the running processes are only read on Windows
            self.assertEqual(pu.updates_command("run", "antigravity"), 0)
        self.assertEqual(self.entry("antigravity")["state"], "waiting")
        self.assertEqual(self.backups, [])

        state.update({"processes": "[]", "version": "1.6.2"})
        self.commands.clear()
        self.assertEqual(pu.updates_command("run", "antigravity"), 0)
        entry = self.entry("antigravity")
        self.assertEqual((entry["state"], entry["installed"]), ("updated", "1.6.3"))
        self.assertEqual(self.backups, [str(Path("/bin/agy"))])
        self.assertEqual(self.restores, [])
        self.assertEqual(self.removed, [True])

        state.update({"version": "1.6.3"})
        self.assertEqual(pu.updates_command("run", "antigravity"), 0)
        self.assertEqual(self.entry("antigravity")["state"], "current")

        state.update({"update_rc": 1, "version": "1.6.3"})
        self.assertEqual(pu.updates_command("run", "antigravity"), 1)
        entry = self.entry("antigravity")
        self.assertEqual((entry["state"], entry["installed"]), ("error", "1.6.3"))
        self.assertIn("back to 1.6.3", entry["message"])
        self.assertEqual(self.restores, [str(Path("/bin/agy"))])
        self.assertNotIn("MARKER", json.dumps(self.cache()))

    def test_antigravity_restore_when_models_fail(self):
        state = {"version": "1.6.2", "calls": 0}

        def respond(command, timeout):
            if command == ("agy", "--version"):
                state["calls"] += 1
                return result(command, "agy 1.6.2\n" if state["calls"] == 1 else "agy 1.6.3\n")
            if command == ("agy", "update"):
                return result(command)
            if command == ("agy", "models"):
                return result(command, "", 1)
            if command[0] == "powershell":
                return result(command, "[]")
            raise AssertionError(command)

        self.respond = respond
        self.paths = {"agy": "/bin/agy"}
        self.assertEqual(pu.updates_command("run", "antigravity"), 1)
        entry = self.entry("antigravity")
        self.assertEqual((entry["state"], entry["installed"]), ("error", "1.6.2"))
        self.assertEqual(self.restores, [str(Path("/bin/agy"))])
        self.assertEqual(self.removed, [True])

    # --- models ---

    def test_models_new_models_first_new_expired_and_empty_keeps_previous(self):
        self.paths = {"codex": "/bin/codex"}
        _, self.respond = self.codex_responder(installed="0.180.0", latest="0.180.0")
        current = [FAMILIES[0]]

        self.families = lambda name: (current, "")
        self.assertEqual(pu.updates_command("check", "codex"), 0)
        self.assertEqual(self.entry("codex")["families"], current)
        self.assertEqual(self.entry("codex")["new_models"], [])

        extra = {"family": "astra", "label": "Astra", "model_id": "gpt-6.2-astra", "efforts": ["low"]}
        self.now += timedelta(days=1)
        current = [FAMILIES[0], extra]
        self.assertEqual(pu.updates_command("check", "codex"), 0)
        self.assertEqual(self.entry("codex")["new_models"],
                         [{"model_id": "gpt-6.2-astra", "at": "2026-12-27"}])

        self.assertEqual(pu.updates_command("check", "codex"), 0)
        self.assertEqual(self.entry("codex")["new_models"],
                         [{"model_id": "gpt-6.2-astra", "at": "2026-12-27"}])

        self.now += timedelta(days=6)
        self.assertTrue(self.entry("codex")["new_models"])
        self.now += timedelta(days=1)
        self.assertEqual(pu.updates_command("check", "codex"), 0)
        self.assertEqual(self.entry("codex")["new_models"], [])

        before = self.entry("codex")["families"]
        self.families = lambda name: ([], "network error")
        self.assertEqual(pu.updates_command("check", "codex"), 0)
        self.assertEqual(self.entry("codex")["families"], before)

    def test_models_action_updates_only_families(self):
        self.paths = {"codex": "/bin/codex"}
        self.seed("codex", {"installed": "0.179.0", "latest": "0.180.0", "state": "available",
                            "message": "Codex 0.179.0 → 0.180.0 available", "at": "2026-12-26T20:00:00",
                            "families": [], "new_models": []})
        self.families = lambda name: (FAMILIES, "")
        def unexpected(command, timeout):
            raise AssertionError(command)
        self.respond = unexpected
        self.assertEqual(pu.updates_command("models", "codex"), 0)
        entry = self.entry("codex")
        self.assertEqual(entry["families"], FAMILIES)
        self.assertEqual((entry["installed"], entry["latest"], entry["state"], entry["message"], entry["at"]),
                         ("0.179.0", "0.180.0", "available", "Codex 0.179.0 → 0.180.0 available",
                          "2026-12-26T20:00:00"))
        self.assertEqual(self.commands, [])

    # --- locks, parallel runs, absent providers, output ---

    def test_two_runs_together_keep_both_entries(self):
        self.paths = {"codex": "/bin/codex", "agy": "/bin/agy"}
        barrier = threading.Barrier(2)
        base_families = self.families

        def families(name):
            barrier.wait(timeout=5)
            return base_families(name)

        self.families = families
        state = {"updated": False}

        def respond(command, timeout):
            if command == ("codex", "--version"):
                return result(command, "codex-cli 0.180.0\n")
            if command == ("npm", "view", "@openai/codex", "version"):
                return result(command, "0.180.0\n")
            if command == ("npm", "root", "--global"):
                return result(command, "/npm/node_modules\n")
            if command[0] == "powershell":
                return result(command, "[]")
            if command == ("agy", "--version"):
                return result(command, f"agy {'1.6.3' if state['updated'] else '1.6.2'}\n")
            if command == ("agy", "update"):
                state["updated"] = True
                return result(command)
            if command == ("agy", "models"):
                return result(command, "gemini-4-neon\n")
            raise AssertionError(command)

        self.respond = respond
        errors = []

        def call(name):
            try:
                pu.updates_command("run", name)
            except Exception as exc:  # pragma: no cover - surfaced by the assertion below
                errors.append(exc)

        threads = [threading.Thread(target=call, args=("codex",)), threading.Thread(target=call, args=("antigravity",))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertEqual(errors, [])
        providers = self.cache()["providers"]
        self.assertEqual(set(providers), {"codex", "antigravity"})
        self.assertEqual(providers["codex"]["state"], "current")
        self.assertEqual(providers["antigravity"]["state"], "updated")

    def test_busy_provider_lock_waits_without_overwriting(self):
        self.paths = {"codex": "/bin/codex"}
        self.seed("codex", {"installed": "0.179.0", "latest": "0.180.0", "state": "available", "message": "old",
                            "at": "2026-12-26T20:00:00", "families": FAMILIES, "new_models": []})
        self.locks.busy.add("codex")
        self.assertEqual(pu.updates_command("run", "codex"), 0)
        self.assertEqual(self.entry("codex")["state"], "available")
        self.assertEqual(self.entry("codex")["message"], "old")
        self.assertEqual(self.commands, [])
        self.assertIn("waiting", self.text())

    def test_lock_file_name_pid_and_validity(self):
        self.assertEqual(str(pu._lock_path("codex")), str(Path("/fake/state/provider-update-codex.lock")))
        with patch.object(pu.time, "time", return_value=1000.0):
            payload = json.loads(pu._lock_payload())
        self.assertEqual(payload["pid"], __import__("os").getpid())
        self.assertEqual(payload["expires"], 1600.0)

        class FakePath:
            def __init__(self, text, mtime=0):
                self.text = text
                self.mtime = mtime

            def read_text(self, encoding="utf-8"):
                return self.text

            def stat(self):
                class Stat:
                    st_mtime = self.mtime
                return Stat()

        with patch.object(pu.time, "time", return_value=1000.0):
            self.assertTrue(pu._lock_held(FakePath(json.dumps({"pid": 1, "expires": 1200}))))
            self.assertFalse(pu._lock_held(FakePath(json.dumps({"pid": 1, "expires": 900}))))
            self.assertTrue(pu._lock_held(FakePath("garbage", mtime=900)))
            self.assertFalse(pu._lock_held(FakePath("garbage", mtime=0)))

    def test_wait_for_update_other_provider_polls_until_free(self):
        calls = []
        times = iter([0.0, 0.0, 0.0, 10.0])

        def updating(name):
            calls.append(name)
            return len(calls) == 1

        with patch.object(pu, "updating", side_effect=updating), \
                patch.object(pu.time, "time", side_effect=lambda: next(times)), \
                patch.object(pu.time, "sleep") as sleep:
            pu.wait_for_update("codex", 5)
        self.assertEqual(calls, ["codex", "codex"])
        sleep.assert_called_once_with(1)

    def test_missing_provider_and_independent_failures(self):
        self.paths = {"claude": "/bin/claude", "codex": "/bin/codex"}

        def respond(command, timeout):
            if command == ("claude", "--version"):
                return result(command, "2.1.300 (Claude Code)\n")
            if command == ("codex", "--version"):
                return result(command, "codex-cli 0.179.0\n")
            if command == ("npm", "view", "@openai/codex", "version"):
                return result(command, "", 1, "MARKER-RAW")
            raise AssertionError(command)

        self.respond = respond
        self.assertEqual(pu.updates_command("check"), 1)
        providers = (self.cache() or {})["providers"]
        self.assertEqual(providers["claude"]["state"], "self")
        self.assertEqual(providers["codex"]["state"], "error")
        self.assertNotIn("MARKER", json.dumps(self.cache()))

        self.commands.clear()
        self.out.clear()
        self.assertEqual(pu.updates_command("check", "codex", as_json=True), 1)
        data = self.json_output()
        self.assertEqual(set(data), {"providers", "error"})
        self.assertEqual(data["error"], "")
        self.assertEqual(data["providers"]["codex"]["state"], "error")

        self.commands.clear()
        self.out.clear()
        self.assertEqual(pu.updates_command("check", "antigravity", as_json=True), 1)
        data = self.json_output()
        self.assertEqual(data["providers"], {})
        self.assertIn("not installed", data["error"])
        self.assertEqual(self.commands, [])

        self.out.clear()
        self.assertEqual(pu.updates_command("check", "nope"), 1)
        self.assertIn("unknown provider", self.text())

        self.out.clear()
        self.assertEqual(pu.updates_command(None), 0)
        self.assertIn("Claude", self.text())
        self.assertIn("self", self.text())

    def test_read_updates_never_raises(self):
        with patch.object(pu, "_read_text", side_effect=RuntimeError("boom")):
            self.assertEqual(pu.read_updates(), {})
        with patch.object(pu, "_read_text", return_value="{bad"):
            self.assertEqual(pu.read_updates(), {})
        with patch.object(pu, "_read_text", return_value="[]"):
            self.assertEqual(pu.read_updates(), {})
        with patch.object(pu, "_read_text", return_value=json.dumps({"providers": {}})):
            self.assertEqual(pu.read_updates(), {"providers": {}})

    # --- schedule ---

    def test_schedule_creates_new_then_removes_old_and_unschedule_removes_both(self):
        calls = []

        def respond(command, timeout):
            calls.append(command)
            return result(command)

        self.respond = respond
        with on_os("nt"):
            self.assertEqual(pu.updates_command("schedule"), 0)
        self.assertEqual(calls[0][:6], ("schtasks", "/Create", "/F", "/TN", "AiDW provider updates", "/SC"))
        self.assertIn("HOURLY", calls[0])
        self.assertIn("4", calls[0])
        action = calls[0][calls[0].index("/TR") + 1]
        self.assertIn("updates run", action)
        self.assertIn("aidw.py", action)
        self.assertEqual(calls[1], ("schtasks", "/Delete", "/F", "/TN", "AiDW OpenCode update"))

        calls.clear()
        with on_os("nt"):
            self.assertEqual(pu.updates_command("unschedule"), 0)
        self.assertEqual(calls, [
            ("schtasks", "/Delete", "/F", "/TN", "AiDW provider updates"),
            ("schtasks", "/Delete", "/F", "/TN", "AiDW OpenCode update"),
        ])

    def test_schedule_failure_keeps_old_task_and_non_windows_suggests_cron(self):
        calls = []

        def fail(command, timeout):
            calls.append(command)
            return result(command, "", 1, "ACCESS DENIED")

        self.respond = fail
        with on_os("nt"):
            self.assertEqual(pu.updates_command("schedule"), 1)
        self.assertEqual(len(calls), 1)
        self.assertNotIn("OpenCode update", calls[0])
        self.assertIn("ACCESS DENIED", self.text())

        calls.clear()
        with on_os("posix"):
            self.assertEqual(pu.updates_command("schedule"), 1)
            self.assertIn("cron", self.text())
            self.assertEqual(calls, [])

    def test_is_scheduled_queries_the_single_task(self):
        calls = []

        def respond(command, timeout):
            calls.append(command)
            return result(command, "", 0)

        self.respond = respond
        with on_os("nt"):
            self.assertTrue(pu.is_scheduled())
        self.assertEqual(calls, [("schtasks", "/Query", "/TN", "AiDW provider updates")])
        with on_os("posix"):
            self.assertFalse(pu.is_scheduled())


if __name__ == "__main__":
    unittest.main()
