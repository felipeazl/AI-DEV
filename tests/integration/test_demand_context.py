from __future__ import annotations
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from support.apply_support import load_aidw, make_sandbox, run_aidw

EXAMPLE_WORDS = ("exemplo", "Sistema A", "servidor-exemplo__escrever")


class DemandContextTest(unittest.TestCase):
    """The context is the demand's (`/aidw go -<context>`, `-NC`): the default never changes, two sessions do not mix,
    the plugin carries no context and each agent gets the rules of its session's."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = make_sandbox(Path(tmp.name).resolve(), "claude", "native", "exemplo")

    def aidw(self, *args: str, session: str | None = None, ok: bool = True) -> dict:
        proc = run_aidw(self.root, *args, "--json", env_extra={"CLAUDE_CODE_SESSION_ID": session})
        self.assertEqual(proc.returncode == 0, ok, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def second_context(self) -> None:
        """A context `outro`, with its own system and a block that `exemplo` does not have."""
        self.aidw("context", "create", "outro")
        toml = self.root / "contexts" / "outro" / "context.toml"
        text = toml.read_text(encoding="utf-8")
        toml.write_text(text + '\n[systems.loja]\nname = "Loja"\nrepos = ["C:/repo-loja"]\nbuild = "make loja"\n\n'
                        '[agents.coder]\ndisallowed_tools = ["WebSearch"]\n', encoding="utf-8")

    def install(self) -> None:
        proc = run_aidw(self.root, "install", "--skip-cli")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def hook(self, event: str, session: str, **data) -> dict:
        out = subprocess.run([sys.executable, str(self.root / "aidw_guard.py")], input=json.dumps(
            {"hook_event_name": event, "session_id": session, "cwd": str(self.root), **data}),
            capture_output=True, text=True, encoding="utf-8", timeout=30).stdout
        return json.loads(out)["hookSpecificOutput"] if out.strip() else {}

    def agent_text(self, session: str, agent: str = "aidw:coder") -> str:
        note = self.hook("SubagentStart", session, agent_type=agent).get("additionalContext", "")
        self.assertLess(len(note), 10_000, "Claude Code cuts a longer additionalContext")
        if "read the whole file `" in note:
            return Path(note.split("read the whole file `", 1)[1].split("`", 1)[0]).read_text(encoding="utf-8")
        return note

    def test_selection(self) -> None:
        self.second_context()
        state = self.root / "state" / "config.json"
        before = state.read_bytes()
        # default, by name (any case, with or without the dash) and none
        self.assertEqual(self.aidw("demand", "set", "us-1")["context"], "exemplo")
        self.assertEqual(self.aidw("demand", "set", "us-2", "--context=-OUTRO")["context"], "outro")
        for n, name in enumerate(("NC", "-nc", "no-context")):
            made = self.aidw("demand", "set", f"feat-free-{n}", f"--context={name}")
            self.assertIsNone(made["context"])
            self.assertEqual(Path(made["folder"]), self.root / "state" / f"feat-free-{n}")
        # the demand's own context, without asking for it
        self.assertEqual(self.aidw("demand", "show", "us-2")["context"], "outro")
        self.assertIsNone(self.aidw("demand", "set", "feat-free-0", "--note", "x")["context"])
        # a demand never changes context
        bad = self.aidw("demand", "set", "us-1", "--context", "nc", ok=False)
        self.assertEqual((bad["demand"], bad["demand_context"]), ("us-1", "exemplo"))
        # the same id in two contexts: the default's, or the question
        (self.root / "state" / "us-2").mkdir(parents=True)
        (self.root / "state" / "us-2" / "demand.json").write_text('{"id": "us-2", "context": null}', encoding="utf-8")
        self.assertIn("more than one context", self.aidw("demand", "show", "us-2", ok=False)["error"])
        self.assertIsNone(self.aidw("demand", "show", "us-2", "--context", "nc")["context"])
        # unknown: nothing is created, and the closest name is suggested
        bad = self.aidw("demand", "set", "us-9", "--context", "exenplo", ok=False)
        self.assertEqual((bad["unknown_context"], bad["suggestion"]), ("exenplo", "exemplo"))
        self.assertIsNone(self.aidw("demand", "set", "us-9", "--context", "zzz", ok=False)["suggestion"])
        for reserved in ("nc", "no-context", "none"):
            self.aidw("context", "create", reserved, ok=False)
        listed = {(d["id"], d["context"]) for d in self.aidw("demand", "list", "--all-contexts")["demands"]}
        self.assertLessEqual({("us-1", "exemplo"), ("us-2", "outro"), ("us-2", None), ("feat-free-1", None)}, listed)
        self.assertEqual({d["context"] for d in self.aidw("demand", "list")["demands"]}, {"exemplo"})
        self.assertEqual(state.read_bytes(), before, "the default context never changes")

    def test_sessions_and_agents(self) -> None:
        self.second_context()
        self.install()
        state = (self.root / "state" / "config.json").read_bytes()
        bound = self.aidw("session", "bind", "--mode", "go", "--context", "nc", "--request", "new thing", session="free")
        self.assertIsNone(bound["context"])
        self.assertTrue(all("/contexts/no-context/" in f for f in bound["rules"]), bound)
        self.aidw("session", "bind", "--mode", "go", "--context", "outro", session="other")
        self.aidw("session", "bind", "--mode", "go", session="plain")
        # each session goes on in its own context, without the option
        for session, name in (("free", None), ("other", "outro"), ("plain", "exemplo")):
            made = self.aidw("demand", "set", f"feat-{session}", session=session)
            self.assertEqual(made["context"], name)
            self.assertEqual((self.aidw("status", session=session)["context"] or {}).get("name"), name)
        # asked for by name: a demand of another context is refused, not followed
        self.aidw("session", "bind", "--demand", "feat-plain", session="free", ok=False)
        named = self.aidw("session", "bind", "--context", "nc", "--request", "feat-plain more", session="free")
        self.assertEqual(named["other_context_demands"], [{"demand": "feat-plain", "context": "exemplo"}])
        # not asked for: the demand of the request, or the bound one, chooses
        self.assertEqual(self.aidw("session", "bind", "--request", "go on with feat-other", session="n1")["context"],
                         "outro")
        # a new demand that repeats a slug of another context never takes the chat there in silence
        self.aidw("demand", "set", "feat-free", "--note", "x", session="plain", ok=False)
        self.assertIsNone(json.loads((self.root / "state/feat-free/demand.json").read_text(encoding="utf-8")).get("note"))
        self.assertIsNone(self.aidw("demand", "show", "feat-free", session="plain")["context"], "reading is free")
        moved = self.aidw("session", "bind", "--demand", "feat-other", session="plain")
        self.assertEqual((moved["context"], moved["demand"]), ("outro", "feat-other"))
        self.aidw("session", "bind", "--mode", "go", "--demand", "feat-plain", session="plain")

        # the agents: the rules of their session's context, only the demand's systems in full
        free, other = self.agent_text("free"), self.agent_text("other")
        for word in (*EXAMPLE_WORDS, "Loja"):
            self.assertNotIn(word, free)
        self.assertIn("never read or write `contexts/`", free)
        self.assertIn("Loja", other)
        self.assertNotIn("Sistema A", other)
        plain = self.agent_text("plain")
        self.assertIn("Sistema A", plain)
        self.assertNotIn("dotnet build", plain, "no repository yet: one line per system")
        demand = self.root / "contexts" / "exemplo" / "demandas" / "feat-plain" / "demand.json"
        data = json.loads(demand.read_text(encoding="utf-8"))
        data["repos"] = [{"repo": "C:\\repo-de-teste-inexistente\\SistemaA" if os.name == "nt"
                          else "C:/repo-de-teste-inexistente/SistemaA", "path": "x"}]
        demand.write_text(json.dumps(data), encoding="utf-8")
        plain = self.agent_text("plain")
        self.assertIn("dotnet build", plain)
        self.assertNotIn("npm run build", plain, "the other systems stay one line each")
        self.assertIn("systems/sistema-b.md", plain)
        self.assertIn("exemplo", self.agent_text("never-bound"), "a session that was not bound: the default")
        self.assertEqual(self.hook("SubagentStart", "free", agent_type="aidw:unknown"), {})

        # a block only one of the contexts has is the guard's, by session
        deny = lambda s: self.hook("PreToolUse", s, agent_type="aidw:coder", tool_name="WebSearch", tool_input={})  # noqa: E731
        self.assertEqual(deny("other").get("permissionDecision"), "deny")
        self.assertEqual((deny("plain"), deny("free")), ({}, {}))
        self.assertEqual((self.root / "state" / "config.json").read_bytes(), state)

        # after a compaction, the rules of the same context
        note = self.hook("SessionStart", "free", source="compact")["additionalContext"]
        self.assertIn("/contexts/no-context/orchestrator.md", note)

    def test_plugin_is_neutral(self) -> None:
        self.second_context()
        self.install()
        aidw = load_aidw(self.root)
        cfg, catalog = aidw.load_config(), aidw.load_catalog()
        files = aidw.build_plugin(cfg, catalog, aidw.Report(quiet=True))["files"]
        for path, content in files.items():
            if path.startswith("plugins/aidw/") and path.endswith((".md", ".json")):
                body = content.decode("utf-8")
                if "/agents/" in path:
                    body = body.split("---\n", 2)[2]  # the frontmatter names the tools of every context
                for word in ("contexts/exemplo", "Sistema A", "Loja"):
                    self.assertNotIn(word, body, path)
        coder = files["plugins/aidw/agents/coder.md"].decode("utf-8").split("---\n", 2)[1]
        self.assertIn("mcp__servidor-exemplo", coder)
        self.assertIn("mcp__servidor-exemplo__escrever", coder.split("disallowedTools:", 1)[1],
                      "a block of every context that uses the MCP stays in the definition")
        self.assertNotIn("WebSearch", coder.split("disallowedTools:", 1)[1])
        hooks = json.loads(files["plugins/aidw/hooks/hooks.json"])["hooks"]
        self.assertTrue(hooks["PreToolUse"][0]["matcher"].endswith("|WebSearch"))
        rules = aidw.build_context_rules(cfg, catalog, aidw.Report(quiet=True))
        self.assertEqual(set(rules), {"", "exemplo", "outro"})
        for path, content in rules[""].items():
            for word in EXAMPLE_WORDS:
                self.assertNotIn(word, content.decode("utf-8"), f"no-context/{path}")
        # the CLI workers read the whole definition of the demand's context
        from_none = (self.root / ".aidw/contexts/no-context/workers/coder.md").read_text(encoding="utf-8")
        self.assertNotIn("Sistema A", from_none)
        self.assertIn("Sistema A", (self.root / ".aidw/contexts/exemplo/workers/coder.md").read_text(encoding="utf-8"))
        # a broken context that is not the default is left out; the default one stops the install
        toml = self.root / "contexts" / "outro" / "context.toml"
        toml.write_text(toml.read_text(encoding="utf-8") + '\n[agents.qa]\ninclude = ["missing.md"]\n', encoding="utf-8")
        proc = run_aidw(self.root, "install", "--skip-cli")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("context outro left out", proc.stdout)
        self.assertFalse((self.root / ".aidw/contexts/outro").exists())


if __name__ == "__main__":
    unittest.main()
