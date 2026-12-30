"""The states each role's result may end in."""

from __future__ import annotations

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
