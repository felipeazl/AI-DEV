"""The coder example and state reminder must remain compatible with routing."""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from aidw_core.installation.render_agents import final_message_reminder


class CoderOutputContractTest(unittest.TestCase):
    def test_output_example_and_reminder(self):
        source = Path(__file__).resolve().parents[2] / "agents/coder/AGENT.md"
        body = source.read_text(encoding="utf-8")
        output = body.split("# OUTPUT", 1)[1].split("# RULES", 1)[0]
        example = json.loads(re.search(r"```json\s*(.*?)\s*```", output, re.DOTALL).group(1))
        states = {
            "implementation_complete", "implementation_failed", "environment_blocked",
            "implementation_has_open_questions", "policy_requires_approval",
        }
        self.assertIn(example["state"], states)
        self.assertEqual(example["diff_file"], "")
        self.assertEqual(example["tests"], [])
        self.assertEqual(example["commands"], [])
        self.assertEqual(set(example["validation"]), {"build", "typecheck", "tests", "lint"})
        self.assertTrue(all(value == "skipped" for value in example["validation"].values()))
        self.assertTrue(example["notes"])
        reminder = final_message_reminder(body)
        for state in states:
            self.assertIn(f"`{state}`", reminder)
        for phrase in ("paths of test files created or changed", "commands actually run",
                       "only if the patch was produced", "otherwise use an empty string",
                       "needs the reason in `notes`"):
            self.assertIn(phrase, output)


if __name__ == "__main__":
    unittest.main()
