"""Unit tests for core status derivation and sprint transition rules."""
from __future__ import annotations

import pytest

from logic import (
    can_perform,
    can_transition_sprint,
    derive_requirement_status,
    derive_sprint_summary,
    derive_test_status,
    normalize_role,
    normalize_step_status,
)


def test_derive_test_status_any_step_failed_fails_test():
    assert derive_test_status(["passed", "failed", "not_run"]) == "failed"
    assert derive_test_status(["failed"]) == "failed"
    assert derive_test_status(["not_run", "failed"]) == "failed"


def test_derive_test_status_all_steps_passed_passes_test():
    assert derive_test_status(["passed"]) == "passed"
    assert derive_test_status(["passed", "passed", "passed"]) == "passed"


def test_derive_test_status_incomplete_or_empty_is_not_run():
    assert derive_test_status([]) == "not_run"
    assert derive_test_status(["not_run", "not_run"]) == "not_run"
    assert derive_test_status(["passed", "not_run"]) == "not_run"


def test_derive_requirement_status_all_tests_passed_is_verified():
    assert derive_requirement_status(["passed"]) == "verified"
    assert derive_requirement_status(["passed", "passed"]) == "verified"


def test_derive_requirement_status_any_test_failed_is_failed():
    assert derive_requirement_status(["passed", "failed"]) == "failed"
    assert derive_requirement_status(["failed", "not_run"]) == "failed"


def test_derive_requirement_status_waiting_when_empty_or_unrun():
    assert derive_requirement_status([]) == "waiting_for_tests"
    assert derive_requirement_status(["not_run"]) == "waiting_for_tests"
    assert derive_requirement_status(["passed", "not_run"]) == "waiting_for_tests"


def test_derive_sprint_summary_counts_and_verification_rate():
    summary = derive_sprint_summary(
        ["verified", "verified", "failed", "waiting_for_tests"]
    )
    assert summary == {
        "total": 4,
        "verified": 2,
        "failed": 1,
        "waiting_for_tests": 1,
        "verification_rate": 50,
    }
    assert derive_sprint_summary([]) == {
        "total": 0,
        "verified": 0,
        "failed": 0,
        "waiting_for_tests": 0,
        "verification_rate": 0,
    }


@pytest.mark.parametrize(
    ("current", "target", "expected"),
    [
        ("planned", "active", True),
        ("active", "completed", True),
        ("completed", "archived", True),
        ("planned", "completed", False),
        ("planned", "archived", False),
        ("active", "planned", False),
        ("archived", "active", False),
    ],
)
def test_sprint_state_transitions(current, target, expected):
    assert can_transition_sprint(current, target) is expected


def test_normalize_step_status_handles_invalid_values():
    assert normalize_step_status("PASSED") == "passed"
    assert normalize_step_status(" failed ") == "failed"
    assert normalize_step_status("unknown") == "not_run"
    assert normalize_step_status(None) == "not_run"


def test_role_permissions_matrix():
    assert normalize_role("ADMIN") == "pm"
    assert normalize_role("member") == "pm"
    assert normalize_role("invalid") == "qa"

    assert can_perform("pm", "manage_projects") is True
    assert can_perform("pm", "manage_sprints") is True
    assert can_perform("pm", "manage_demo") is True

    assert can_perform("ba", "manage_requirements") is True
    assert can_perform("ba", "manage_epics") is True
    assert can_perform("ba", "manage_projects") is False
    assert can_perform("ba", "run_tests") is False

    assert can_perform("qa", "manage_tests") is True
    assert can_perform("qa", "run_tests") is True
    assert can_perform("qa", "manage_requirements") is False
    assert can_perform("qa", "manage_projects") is False
    assert can_perform("qa", "manage_demo") is False
