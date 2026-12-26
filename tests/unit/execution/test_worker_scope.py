import copy
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aidw_core.execution.opencode import _worker_definition, _worker_mcp, _worker_prompt, run_opencode
from aidw_core.installation.render_sections import systems_section


class WorkerScopeTest(unittest.TestCase):
    def setUp(self):
        self.ctx = {"systems": {
            "front": {"name": "Frontend", "repos": ["front"], "depends_on": ["api"], "test": "front-test"},
            "api": {"name": "API", "repos": ["api"], "depends_on": ["front"], "build": "api-build"},
            "other": {"name": "Other", "repos": ["other"], "test": "other-test", "notes": ["x" * 500]},
        }}
        self.full = systems_section(self.ctx, detailed=True)
        self.definition = f"# ROLE\n\n{self.full}\n\n# POLICIES\n\nKeep this rule.\n\n# CONTEXT\n\nKeep this context."

    def test_selects_transitive_dependencies_and_handles_cycles_without_mutation(self):
        original = copy.deepcopy(self.ctx)
        result = _worker_definition(self.definition, "AiDW-Systems: front\nImplement", self.ctx)
        self.assertIn("front-test", result)
        self.assertIn("api-build", result)
        self.assertNotIn("other-test", result)
        self.assertIn("# POLICIES\n\nKeep this rule.\n\n# CONTEXT\n\nKeep this context.", result)
        self.assertLess(len(result), len(self.definition))
        self.assertEqual(original, self.ctx)

    def test_invalid_ambiguous_or_legacy_inputs_preserve_full_definition(self):
        for task in ("Implement", "AiDW-Systems: ", "AiDW-Systems: front,", "AiDW-Systems: missing",
                     "AiDW-Systems: front, front", "AiDW-Systems: front\nAiDW-Systems: api"):
            with self.subTest(task=task):
                self.assertEqual(self.definition, _worker_definition(self.definition, task, self.ctx))
        for definition in (self.definition.replace("front-test", "old-test"),
                           self.definition + "\n" + self.full,
                           self.definition.replace(self.full, "prefix" + self.full),
                           self.definition.replace("# POLICIES", "# OLD POLICY"),
                           self.definition + "\n# POLICIES",
                           "# POLICIES\n" + self.full):
            with self.subTest(definition=definition[:80]):
                self.assertEqual(definition, _worker_definition(definition, "AiDW-Systems: front", self.ctx))
        bad_ctx = {"systems": {"front": {"depends_on": ["missing"]}}}
        self.assertEqual(self.definition, _worker_definition(self.definition, "AiDW-Systems: front", bad_ctx))

    def test_only_generated_task_instruction_changes(self):
        path = Path("task.md").resolve().as_posix()
        original = f"Model. Your task is in the file `{path}`: read it and execute it. Finish JSON."
        self.assertEqual(f"Model. Execute the task text below (source: `{path}`). Finish JSON.",
                         _worker_prompt(original, path))
        self.assertEqual("Custom task instruction", _worker_prompt("Custom task instruction", path))

    def test_mcp_selection_only_restricts_already_available_servers(self):
        available = {"context7": {"command": "a"}, "playwright": {"command": "b"}}
        for task in ("Do work", "Do work\nAiDW-MCP: none"):
            self.assertEqual(available, _worker_mcp(task, available))
        for task in ("AiDW-MCP: context7", "AiDW-Systems: front\nAiDW-MCP: context7\nWork"):
            self.assertEqual({"context7": available["context7"]}, _worker_mcp(task, available))
        for task in ("AiDW-MCP: none", "AiDW-MCP:", "AiDW-MCP: context7,", "AiDW-MCP: unknown",
                     "AiDW-MCP: context7, unknown", "AiDW-MCP: none, context7", "AiDW-MCP: context7, context7",
                     "AiDW-MCP: context7\nAiDW-MCP: playwright", "AiDW-MCP! context7"):
            with self.subTest(task=task):
                self.assertEqual({}, _worker_mcp(task, available))
        self.assertIn("api-build", _worker_definition(self.definition,
                         "AiDW-MCP: none\nAiDW-Systems: api\nWork", self.ctx))
        self.assertNotIn("other-test", _worker_definition(self.definition,
                            "AiDW-MCP: none\nAiDW-Systems: api\nWork", self.ctx))
        self.assertNotIn("other-test", _worker_definition(self.definition,
                            "AiDW-Systems: api\nWork\nAiDW-Systems: other", self.ctx))

    def test_run_opencode_filters_mcp_in_config_and_worker_note(self):
        task = "AiDW-MCP: context7\nAiDW-Systems: front\nChange frontend."
        source = Path("task.md").resolve().as_posix()
        args = SimpleNamespace(task=source, demand="demand", worktree="work", label="E1", timeout=10)
        available = {"context7": {"command": "a"}, "playwright": {"command": "b"}}
        output = '{"type":"text","part":{"text":"{}"}}'
        with patch("aidw_core.execution.opencode.wait_for_update"), \
             patch("aidw_core.execution.opencode.Path.read_text", side_effect=[self.definition, task]), \
             patch("aidw_core.execution.opencode.opencode_mcp", return_value=available), \
             patch("aidw_core.execution.opencode.worker_permissions", return_value=[]), \
             patch("aidw_core.execution.opencode.LiveRun"), \
             patch("aidw_core.execution.opencode.shutil.which", return_value="opencode"), \
             patch("aidw_core.execution.opencode.run_streaming", return_value=(output, "", 0)) as run:
            result = run_opencode({"name": "coder"}, "coder", {"model_id": "model"}, "high", "Prompt",
                                  args, self.ctx, {}, {})
        self.assertTrue(result["ok"])
        config = json.loads(run.call_args.kwargs["env"]["OPENCODE_CONFIG_CONTENT"])
        self.assertEqual({"context7": available["context7"]}, config["mcp"]["servers"])
        text = run.call_args.kwargs["text"]
        self.assertIn("MCP servers you have: `context7`", text)
        self.assertNotIn("playwright", text)
        self.assertNotIn("other-test", text)

    def test_run_opencode_sends_reduced_context_and_the_task_once(self):
        task = "AiDW-Systems: front\nChange frontend."
        source = Path("task.md").resolve().as_posix()
        prompt = f"Your task is in the file `{source}`: read it and execute it. End JSON."
        args = SimpleNamespace(task=source, demand="demand", worktree="work", label="E1", timeout=10)
        output = '{"type":"text","part":{"text":"{}"}}'
        with patch("aidw_core.execution.opencode.wait_for_update"), \
             patch("aidw_core.execution.opencode.Path.read_text", side_effect=[self.definition, task]), \
             patch("aidw_core.execution.opencode.opencode_mcp", return_value={}), \
             patch("aidw_core.execution.opencode.worker_permissions", return_value=[]), \
             patch("aidw_core.execution.opencode.LiveRun"), \
             patch("aidw_core.execution.opencode.shutil.which", return_value="opencode"), \
             patch("aidw_core.execution.opencode.run_streaming", return_value=(output, "", 0)) as run:
            result = run_opencode({"name": "coder"}, "coder", {"model_id": "model"}, "high", prompt,
                                  args, self.ctx, {}, {})
        self.assertTrue(result["ok"])
        text = run.call_args.kwargs["text"]
        self.assertNotIn("other-test", text)
        self.assertIn("api-build", text)
        self.assertEqual(1, text.count(task))
        self.assertNotIn("read it and execute it", text)
        self.assertIn("Keep this rule.", text)


if __name__ == "__main__":
    unittest.main()
