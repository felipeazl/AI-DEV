"""Validate worker output without accessing paths or executing returned commands."""

from __future__ import annotations

import re


ROLE_STATES = {
    "coder": {"implementation_complete", "implementation_failed", "environment_blocked",
              "implementation_has_open_questions", "policy_requires_approval"},
    "documenter": {"task_complete", "pr_ready", "environment_blocked", "policy_requires_approval"},
    "explorer": {"exploration_complete", "environment_blocked"},
    "planner": {"plan_ready", "plan_has_open_questions", "plan_needs_exploration"},
    "qa": {"test_plan_ready", "test_plan_has_open_questions", "tests_passed", "tests_failed",
           "manual_test_required", "test_adjustment_needed", "environment_blocked", "policy_requires_approval"},
    "researcher": {"research_complete", "environment_blocked"},
    "reviewer": {"review_findings", "review_approved", "pr_review_done"},
}

_LISTS = ("files_changed", "tests", "commands", "covers", "errors", "questions", "approvals", "mcp_used", "notes")
_CHECKS = ("build", "typecheck", "tests", "lint")
_OPTIONAL_CHECKS = ("verify",)
_RESULTS = ("passed", "failed", "skipped")
_COMMAND = re.compile(r"^(?:python(?:\d+(?:\.\d+)*)?|pytest|npm|npx|dotnet|node|git|bash|sh|powershell|pwsh|cmd|uv|poetry|make)\s", re.IGNORECASE)


def contract_error(role: str, output: object, delivery: str = "") -> str:
    """Return a short validation error, or an empty string when the result is valid."""
    if not isinstance(output, dict):
        return "missing or invalid output object"
    states = ROLE_STATES.get(role)
    if states is None or not isinstance(output.get("state"), str) or output["state"] not in states:
        return "invalid state for role"
    if role != "coder" or output["state"] != "implementation_complete":
        return ""
    current_delivery = output.get("delivery")
    if not isinstance(current_delivery, str) or not current_delivery.strip():
        return "missing delivery"
    if delivery and current_delivery != delivery:
        return "delivery does not match route"
    if not isinstance(output.get("diff_file"), str):
        return "invalid diff_file"
    for field in _LISTS:
        value = output.get(field)
        if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
            return f"invalid {field} list"
    if any(output[field] for field in ("errors", "questions", "approvals")):
        return "successful output has unresolved blockers"
    if any(_COMMAND.match(path.lstrip()) or re.search(r"[\r\n|;&<>]", path) for path in output["tests"]):
        return "tests must contain file paths"
    validation = output.get("validation")
    if not isinstance(validation, dict) or any(validation.get(check) not in _RESULTS for check in _CHECKS):
        return "invalid validation checks"
    if any(check in validation and validation[check] not in _RESULTS for check in _OPTIONAL_CHECKS):
        return "invalid validation checks"
    checks = (*_CHECKS, *_OPTIONAL_CHECKS)
    if any(validation.get(check) == "failed" for check in checks):
        return "successful output has failed validation"
    if any(validation.get(check) == "skipped" for check in checks) and not output["notes"]:
        return "skipped validation needs notes"
    if validation["tests"] == "passed" and not output["commands"]:
        return "passed tests need commands"
    return ""
