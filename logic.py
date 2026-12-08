"""Pure business logic for deriving test, requirement, and sprint statuses."""
from __future__ import annotations

from collections.abc import Sequence

VALID_STEP_STATUSES = {"passed", "failed", "not_run"}
VALID_ROLES = {"pm", "ba", "qa"}

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "pm": {
        "manage_projects",
        "manage_epics",
        "manage_requirements",
        "manage_tests",
        "manage_sprints",
        "run_tests",
        "manage_demo",
    },
    "ba": {
        "manage_epics",
        "manage_requirements",
    },
    "qa": {
        "manage_tests",
        "run_tests",
    },
}

SPRINT_TRANSITIONS: dict[str, set[str]] = {
    "planned": {"active"},
    "active": {"completed"},
    "completed": {"archived"},
    "archived": set(),
}


def normalize_role(role: str | None) -> str:
    """Normalize role name to pm, ba, or qa ('admin' and 'member' map to 'pm')."""
    cleaned = (role or "qa").strip().lower()
    if cleaned in {"member", "admin"}:
        return "pm"
    return cleaned if cleaned in VALID_ROLES else "qa"


def can_perform(role: str | None, permission: str) -> bool:
    """Return True if the given role is allowed to perform the specified permission."""
    return permission in ROLE_PERMISSIONS.get(normalize_role(role), set())


def can_transition_sprint(current_state: str, target_state: str) -> bool:
    """Return True only when moving from current_state to target_state is valid."""
    return target_state in SPRINT_TRANSITIONS.get(current_state, set())


def normalize_step_status(status: str | None) -> str:
    """Normalize a raw step status value to passed, failed, or not_run."""
    cleaned = (status or "not_run").strip().lower()
    return cleaned if cleaned in VALID_STEP_STATUSES else "not_run"


def derive_test_status(step_statuses: Sequence[str]) -> str:
    """Derive a test case's status from its ordered step results.

    Rules:
    - Any step failed -> 'failed'
    - All steps passed (and at least one step exists) -> 'passed'
    - Otherwise -> 'not_run'
    """
    normalized = [normalize_step_status(s) for s in step_statuses]
    if "failed" in normalized:
        return "failed"
    if normalized and all(s == "passed" for s in normalized):
        return "passed"
    return "not_run"


def derive_requirement_status(test_statuses: Sequence[str]) -> str:
    """Derive a requirement's status from its linked test case statuses.

    Rules:
    - Any linked test failed -> 'failed'
    - All linked tests passed (and at least one test exists) -> 'verified'
    - No tests or some tests not run yet -> 'waiting_for_tests'
    """
    normalized = [(s or "not_run").strip().lower() for s in test_statuses]
    if not normalized:
        return "waiting_for_tests"
    if "failed" in normalized:
        return "failed"
    if all(s == "passed" for s in normalized):
        return "verified"
    return "waiting_for_tests"


def derive_sprint_summary(requirement_statuses: Sequence[str]) -> dict[str, int]:
    """Compute live summary counts and verification percentage for a sprint."""
    counts = {
        "total": 0,
        "verified": 0,
        "failed": 0,
        "waiting_for_tests": 0,
        "verification_rate": 0,
    }
    for raw in requirement_statuses:
        status = (raw or "waiting_for_tests").strip().lower()
        counts["total"] += 1
        if status == "verified":
            counts["verified"] += 1
        elif status == "failed":
            counts["failed"] += 1
        else:
            counts["waiting_for_tests"] += 1

    if counts["total"] > 0:
        counts["verification_rate"] = round((counts["verified"] / counts["total"]) * 100)
    return counts
