import copy
import unittest

from aidw_core.execution.contracts import contract_error


class WorkerContractTest(unittest.TestCase):
    def setUp(self):
        self.result = {
            "state": "implementation_complete", "delivery": "E1", "files_changed": ["src/app.py"],
            "diff_file": "", "tests": ["tests/test_app.py"],
            "validation": {"build": "skipped", "typecheck": "skipped", "tests": "passed", "lint": "skipped"},
            "commands": ["python -m unittest"], "covers": ["CA1"], "errors": [], "questions": [],
            "approvals": [], "mcp_used": [], "notes": ["CA1 tested; other checks unavailable."],
        }

    def test_states_are_role_specific(self):
        self.assertTrue(contract_error("coder", None))
        self.assertTrue(contract_error("coder", []))
        self.assertTrue(contract_error("coder", {}))
        self.assertTrue(contract_error("unknown", {"state": "tests_passed"}))
        self.assertTrue(contract_error("coder", {"state": "tests_passed"}))
        self.assertEqual("", contract_error("qa", {"state": "tests_passed"}))
        self.assertEqual("", contract_error("coder", {"state": "implementation_has_open_questions"}))

    def test_success(self):
        self.assertEqual("", contract_error("coder", self.result, "E1"))

    def test_success_rejects_wrong_delivery_missing_fields_and_blockers(self):
        self.assertTrue(contract_error("coder", self.result, "E2"))
        for field in ("delivery", "diff_file", "files_changed", "tests", "commands", "covers", "errors",
                      "questions", "approvals", "mcp_used", "notes", "validation"):
            with self.subTest(field=field):
                result = copy.deepcopy(self.result)
                del result[field]
                self.assertTrue(contract_error("coder", result))
        for field in ("errors", "questions", "approvals"):
            with self.subTest(field=field):
                result = copy.deepcopy(self.result)
                result[field] = ["pending"]
                self.assertTrue(contract_error("coder", result))

    def test_checks_and_test_paths(self):
        for field, value in (("tests", ["python -m unittest"]), ("tests", ["test.py; echo x"]),
                             ("commands", []), ("notes", []), ("files_changed", [None])):
            with self.subTest(field=field, value=value):
                result = copy.deepcopy(self.result)
                result[field] = value
                self.assertTrue(contract_error("coder", result))
        for value in ("failed", "unknown", None):
            result = copy.deepcopy(self.result)
            result["validation"]["lint"] = value
            self.assertTrue(contract_error("coder", result))
        result = copy.deepcopy(self.result)
        result["tests"] = ["tests/fixtures with spaces/test_app.py"]
        self.assertEqual("", contract_error("coder", result))


if __name__ == "__main__":
    unittest.main()
