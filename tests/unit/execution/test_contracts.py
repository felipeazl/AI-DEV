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

    def test_verify_is_optional_and_old_results_stay_valid(self):
        self.assertNotIn("verify", self.result["validation"])
        self.assertEqual("", contract_error("coder", self.result))
        for value in ("passed", "skipped"):
            with self.subTest(value=value):
                result = copy.deepcopy(self.result)
                result["validation"]["verify"] = value
                self.assertEqual("", contract_error("coder", result))

    def test_verify_failed_is_rejected_like_a_failed_validation(self):
        failed = copy.deepcopy(self.result)
        failed["validation"]["verify"] = "failed"
        build_failed = copy.deepcopy(self.result)
        build_failed["validation"]["build"] = "failed"
        self.assertEqual("successful output has failed validation", contract_error("coder", failed))
        self.assertEqual(contract_error("coder", build_failed), contract_error("coder", failed))

    def test_verify_skipped_needs_notes_and_unknown_value_is_invalid(self):
        skipped = copy.deepcopy(self.result)
        skipped["validation"]["verify"] = "skipped"
        skipped["notes"] = []
        self.assertEqual("skipped validation needs notes", contract_error("coder", skipped))
        skipped["notes"] = ["verify unavailable"]
        self.assertEqual("", contract_error("coder", skipped))
        for value in ("unknown", None, 1, True):
            with self.subTest(value=value):
                result = copy.deepcopy(self.result)
                result["validation"]["verify"] = value
                self.assertEqual("invalid validation checks", contract_error("coder", result))


if __name__ == "__main__":
    unittest.main()
