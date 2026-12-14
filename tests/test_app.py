"""Tests for CENG413 Requirements, Sprints & Tests Tracker."""
from __future__ import annotations

import pytest

from app import create_app


@pytest.fixture()
def client():
    test_app = create_app("sqlite:///:memory:", app_users_raw="")
    test_app.config["TESTING"] = True
    yield test_app.test_client()
    test_app.extensions["engine"].dispose()


@pytest.fixture()
def auth_client():
    test_app = create_app(
        "sqlite:///:memory:",
        app_users_raw="alice@example.com:demo-pass-1:pm,bob@example.com:demo-pass-2:qa",
    )
    test_app.config["TESTING"] = True
    yield test_app.test_client()
    test_app.extensions["engine"].dispose()


def test_health_and_ready_probes(client):
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200
    assert client.get("/").status_code == 200


def test_team_login_protects_app_but_keeps_probes_open(auth_client):
    # Health probes MUST stay open (200) even when login is enabled
    assert auth_client.get("/healthz").status_code == 200
    assert auth_client.get("/readyz").status_code == 200

    # Anonymous user is redirected to /login
    anon = auth_client.get("/")
    assert anon.status_code == 302
    assert "/login" in anon.headers["Location"]

    # Wrong password returns 401 on /login
    bad = auth_client.post(
        "/login",
        data={"email": "alice@example.com", "password": "wrong"},
    )
    assert bad.status_code == 401
    assert b"Invalid email or password" in bad.data

    # Valid team member signs in and reaches home page
    ok = auth_client.post(
        "/login",
        data={"email": "alice@example.com", "password": "demo-pass-1"},
        follow_redirects=True,
    )
    assert ok.status_code == 200
    assert b"alice@example.com" in ok.data

    # Signing out clears session and redirects back to /login
    out = auth_client.post("/logout", follow_redirects=False)
    assert out.status_code == 302
    assert "/login" in out.headers["Location"]
    assert auth_client.get("/").status_code == 302


def test_fr01_create_project(client):
    resp = client.post(
        "/projects",
        data={"name": "Campus Portal", "description": "Student management app"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Campus Portal" in resp.data
    assert b"Student management app" in resp.data


def test_fr02_edit_project(client):
    client.post("/projects", data={"name": "Old Name", "description": "Old desc"})
    resp = client.post(
        "/projects/1/edit",
        data={"name": "Updated Portal", "description": "New desc"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Updated Portal" in resp.data
    assert b"New desc" in resp.data
    assert b"Old Name" not in resp.data


def test_fr03_archive_and_restore_project(client):
    client.post("/projects", data={"name": "Legacy App"})
    assert b"Legacy App" in client.get("/").data

    # Archiving hides it from default active list
    client.post("/projects/1/archive")
    assert b"Legacy App" not in client.get("/").data

    # Visible when show_archived=1
    archived_page = client.get("/?show_archived=1").data
    assert b"Legacy App" in archived_page
    assert b"Archived" in archived_page

    # Restoring brings it back to active list
    client.post("/projects/1/archive")
    assert b"Legacy App" in client.get("/").data


def test_fr04_prioritized_epics(client):
    client.post("/projects", data={"name": "Campus Portal"})

    # Add two epics out of rank order and confirm #1 appears before #2
    client.post(
        "/projects/1/epics",
        data={"title": "Reporting", "priority": "low", "priority_rank": "2"},
    )
    client.post(
        "/projects/1/epics",
        data={"title": "Billing Core", "priority": "critical", "priority_rank": "1"},
    )
    page = client.get("/").data
    assert b"#1" in page and b"Billing Core" in page
    assert page.index(b"Billing Core") < page.index(b"Reporting")

    # Edit epic priority and rank
    client.post(
        "/epics/1/edit",
        data={"title": "Analytics & Reports", "priority": "high", "priority_rank": "1"},
    )
    assert b"Analytics &amp; Reports" in client.get("/").data

    # Delete epic
    client.post("/epics/2/delete")
    assert b"Billing Core" not in client.get("/").data


def test_create_requirement_under_epic(client):
    client.post("/projects", data={"name": "Campus Portal"})
    client.post("/projects/1/epics", data={"title": "Auth", "priority": "high"})

    resp = client.post(
        "/epics/1/requirements",
        data={
            "title": "Reset forgotten password",
            "description": "Email reset link flow",
            "acceptance_criteria": "- Reset token expires in 15 minutes",
            "priority": "critical",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"REQ-01" in resp.data
    assert b"Reset forgotten password" in resp.data
    assert b"Reset token expires in 15 minutes" in resp.data


def test_edit_and_delete_requirement(client):
    client.post("/projects", data={"name": "Campus Portal"})
    client.post("/projects/1/epics", data={"title": "Auth", "priority": "high"})
    client.post("/projects/1/epics", data={"title": "Security", "priority": "critical"})
    client.post("/epics/1/requirements", data={"title": "Old Req", "priority": "low"})

    upd = client.post(
        "/requirements/1/edit",
        data={
            "code": "AUTH-01",
            "title": "Enforce strong passwords",
            "description": "Minimum 10 characters",
            "acceptance_criteria": "- Reject short passwords",
            "priority": "high",
            "epic_id": "2",
        },
        follow_redirects=True,
    )
    assert upd.status_code == 200
    assert b"AUTH-01" in upd.data
    assert b"Enforce strong passwords" in upd.data
    assert b"Reject short passwords" in upd.data

    deleted = client.post("/requirements/1/delete", follow_redirects=True)
    assert b"Enforce strong passwords" not in deleted.data


def test_filter_requirements_by_epic_priority_and_query(client):
    client.post("/projects", data={"name": "Campus Portal"})
    client.post("/projects/1/epics", data={"title": "Auth", "priority": "high"})
    client.post("/projects/1/epics", data={"title": "Grades", "priority": "medium"})
    client.post(
        "/epics/1/requirements",
        data={"code": "AUTH-01", "title": "Two-factor login", "priority": "critical"},
    )
    client.post(
        "/epics/2/requirements",
        data={"code": "GRD-01", "title": "Export transcript PDF", "priority": "low"},
    )

    by_query = client.get("/?q=transcript").data
    assert b"Export transcript PDF" in by_query
    assert b"Two-factor login" not in by_query

    by_priority = client.get("/?priority=critical").data
    assert b"Two-factor login" in by_priority
    assert b"Export transcript PDF" not in by_priority

    by_epic = client.get("/?epic_id=1").data
    assert b"Two-factor login" in by_epic
    assert b"Export transcript PDF" not in by_epic


def test_create_edit_delete_test_case(client):
    client.post("/projects", data={"name": "Campus Portal"})
    client.post("/projects/1/epics", data={"title": "Auth"})
    client.post("/epics/1/requirements", data={"title": "User login"})

    created = client.post(
        "/requirements/1/tests",
        data={
            "title": "Happy path login",
            "preconditions": "Active account exists",
            "description": "Checks valid login",
        },
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert b"TC-01" in created.data
    assert b"Happy path login" in created.data
    assert b"1 test" in created.data

    edited = client.post(
        "/tests/1/edit",
        data={"code": "TC-10", "title": "Valid student login", "preconditions": "Verified account"},
        follow_redirects=True,
    )
    assert b"TC-10" in edited.data
    assert b"Valid student login" in edited.data

    deleted = client.post("/tests/1/delete", follow_redirects=True)
    assert b"Valid student login" not in deleted.data


def test_ordered_steps_add_edit_reorder_delete(client):
    client.post("/projects", data={"name": "Campus Portal"})
    client.post("/projects/1/epics", data={"title": "Auth"})
    client.post("/epics/1/requirements", data={"title": "User login"})
    client.post(
        "/requirements/1/tests",
        data={
            "title": "Login steps test",
            "steps": "Open login page | Form loads\nEnter credentials | Dashboard opens",
        },
    )

    client.post(
        "/tests/1/steps",
        data={"action": "Verify welcome banner", "expected_result": "Name shown"},
    )
    page = client.get("/").data
    assert b"Step 1:</strong> Open login page" in page
    assert b"Step 2:</strong> Enter credentials" in page
    assert b"Step 3:</strong> Verify welcome banner" in page

    # Move step 2 up -> becomes Step 1
    client.post("/steps/2/move", data={"direction": "up"})
    reordered = client.get("/").data
    assert b"Step 1:</strong> Enter credentials" in reordered
    assert b"Step 2:</strong> Open login page" in reordered

    # Edit step and delete first step -> remaining renumber cleanly
    client.post("/steps/1/edit", data={"action": "Navigate to /login", "expected_result": "200 OK"})
    assert b"Navigate to /login" in client.get("/").data

    client.post("/steps/2/delete")
    after_del = client.get("/").data
    assert b"Enter credentials" not in after_del
    assert b"Step 1:</strong> Navigate to /login" in after_del
    assert b"Step 2:</strong> Verify welcome banner" in after_del


def test_copy_test_case_clones_steps(client):
    client.post("/projects", data={"name": "Campus Portal"})
    client.post("/projects/1/epics", data={"title": "Auth"})
    client.post("/epics/1/requirements", data={"title": "User login"})
    client.post(
        "/requirements/1/tests",
        data={
            "title": "Login flow",
            "steps": "Open form | Visible\nSubmit | Redirects",
        },
    )

    resp = client.post("/tests/1/copy", follow_redirects=True)
    assert resp.status_code == 200
    assert b"TC-02" in resp.data
    assert b"Login flow (Copy)" in resp.data
    assert resp.data.count(b"Step 1:</strong> Open form") == 2
    assert resp.data.count(b"Step 2:</strong> Submit") == 2


def test_multi_worker_session_key_is_consistent_without_secret_key(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    app1 = create_app("sqlite:///:memory:", app_users_raw="alice@example.com:pass1:pm")
    app2 = create_app("sqlite:///:memory:", app_users_raw="alice@example.com:pass1:pm")
    assert app1.secret_key == app2.secret_key
    app1.extensions["engine"].dispose()
    app2.extensions["engine"].dispose()


def test_sequential_codes_do_not_duplicate_after_deletion(client):
    client.post("/projects", data={"name": "Campus Portal"})
    client.post("/projects/1/epics", data={"title": "Auth"})
    client.post("/epics/1/requirements", data={"title": "First req"})
    client.post("/epics/1/requirements", data={"title": "Second req"})
    client.post("/requirements/1/delete")
    resp = client.post("/epics/1/requirements", data={"title": "Third req"}, follow_redirects=True)
    assert b"REQ-03" in resp.data


def test_create_edit_delete_sprint_and_assign_requirements(client):
    client.post("/projects", data={"name": "Campus Portal"})
    client.post("/projects/1/epics", data={"title": "Auth"})
    client.post("/epics/1/requirements", data={"title": "User login", "priority": "critical"})

    # Create sprint
    created = client.post(
        "/projects/1/sprints",
        data={
            "name": "Sprint 1",
            "goal": "Deliver authentication MVP",
            "start_date": "2026-12-01",
            "end_date": "2026-12-14",
        },
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert b"Sprint 1" in created.data
    assert b"Deliver authentication MVP" in created.data
    assert b"PLANNED" in created.data

    # Edit sprint
    edited = client.post(
        "/sprints/1/edit",
        data={
            "name": "Sprint 1 - Core Auth",
            "goal": "Login and password reset",
            "start_date": "2026-12-02",
            "end_date": "2026-12-15",
        },
        follow_redirects=True,
    )
    assert b"Sprint 1 - Core Auth" in edited.data
    assert b"Login and password reset" in edited.data

    # Add requirement to sprint (and verify duplicate add is safely ignored)
    assigned = client.post(
        "/sprints/1/requirements",
        data={"requirement_id": "1"},
        follow_redirects=True,
    )
    assert assigned.status_code == 200
    assert b"REQ-01 added to Sprint 1" in assigned.data
    dup = client.post(
        "/sprints/1/requirements",
        data={"requirement_id": "1"},
        follow_redirects=True,
    )
    assert dup.status_code == 200

    # Delete sprint (requirement itself stays intact under epic)
    deleted = client.post("/sprints/1/delete", follow_redirects=True)
    assert b"Sprint 1 - Core Auth" not in deleted.data
    assert b"User login" in deleted.data


def test_remove_requirement_from_sprint_and_state_transitions(client):
    client.post("/projects", data={"name": "Campus Portal"})
    client.post("/projects/1/epics", data={"title": "Auth"})
    client.post("/epics/1/requirements", data={"title": "User login"})
    client.post("/projects/1/sprints", data={"name": "Sprint 1"})
    client.post("/sprints/1/requirements", data={"requirement_id": "1"})

    # Remove requirement from sprint without deleting the requirement itself
    removed = client.post(
        "/sprints/1/requirements/1/remove",
        follow_redirects=True,
    )
    assert removed.status_code == 200
    assert b"REQ-01 removed from Sprint 1" in removed.data
    assert b"No requirements assigned to this sprint yet." in removed.data
    assert b"User login" in removed.data

    # Invalid skip transition (planned -> completed) is rejected with 400
    invalid = client.post("/sprints/1/state", data={"state": "completed"})
    assert invalid.status_code == 400

    # Valid lifecycle: planned -> active -> completed -> archived
    for expected in ("active", "completed", "archived"):
        step = client.post(
            "/sprints/1/state",
            data={"state": expected},
            follow_redirects=True,
        )
        assert step.status_code == 200
        assert expected.upper().encode() in step.data

    # Terminal archived state rejects further transitions
    after_archive = client.post("/sprints/1/state", data={"state": "active"})
    assert after_archive.status_code == 400


def test_test_execution_derives_test_and_requirement_statuses(client):
    client.post("/projects", data={"name": "Campus Portal"})
    client.post("/projects/1/epics", data={"title": "Auth"})
    client.post("/epics/1/requirements", data={"title": "User login"})
    client.post(
        "/requirements/1/tests",
        data={
            "title": "Login validation",
            "steps": "Open login | Form shown\nSubmit valid credentials | Home shown",
        },
    )

    # Before running, requirement is WAITING FOR TESTS
    initial = client.get("/").data
    assert b"WAITING FOR TESTS" in initial

    # Start test run
    started = client.post("/tests/1/runs", follow_redirects=True)
    assert started.status_code == 200
    assert b"Run #1" in started.data

    # Pass step 1 only -> test still NOT RUN (incomplete), requirement still WAITING FOR TESTS
    s1 = client.post(
        "/step-results/1",
        data={"status": "passed", "actual_result": "Form rendered"},
        follow_redirects=True,
    )
    assert b"Form rendered" in s1.data
    assert b"WAITING FOR TESTS" in s1.data

    # Fail step 2 -> test immediately FAILED, requirement immediately FAILED
    s2_fail = client.post(
        "/step-results/2",
        data={"status": "failed", "actual_result": "500 error on submit"},
        follow_redirects=True,
    )
    assert b"500 error on submit" in s2_fail.data
    assert b"test is FAILED" in s2_fail.data
    assert b"FAILED" in s2_fail.data

    # Fix and pass step 2 -> all steps passed -> test PASSED and requirement VERIFIED
    s2_pass = client.post(
        "/step-results/2",
        data={"status": "passed", "actual_result": "Redirected to dashboard"},
        follow_redirects=True,
    )
    assert b"test is PASSED" in s2_pass.data
    assert b"VERIFIED" in s2_pass.data


def test_live_sprint_board_summary_and_execution_history_demo_flow(client):
    # Full demo scenario: Project -> Epic -> Requirement -> Test w/ steps -> Sprint -> Live Board
    client.post("/projects", data={"name": "Campus Portal"})
    client.post("/projects/1/epics", data={"title": "Auth", "priority": "critical"})
    client.post("/epics/1/requirements", data={"title": "Student Login", "priority": "high"})
    client.post(
        "/requirements/1/tests",
        data={
            "title": "Valid Login Flow",
            "steps": "Open login | Page loads\nSubmit form | Dashboard opens",
        },
    )
    client.post("/projects/1/sprints", data={"name": "Sprint 1", "goal": "Auth MVP"})
    client.post("/sprints/1/requirements", data={"requirement_id": "1"})
    client.post("/sprints/1/state", data={"state": "active"})

    # 1. Board initially shows requirement in 'waiting_for_tests' column with 0% verification
    board1 = client.get("/sprints/1/board").data.decode()
    assert "Sprint 1" in board1
    assert "0%" in board1
    waiting_idx = board1.index('data-column="waiting_for_tests"')
    failed_idx = board1.index('data-column="failed"')
    verified_idx = board1.index('data-column="verified"')
    card_idx = board1.index('id="board-req-1"')
    assert waiting_idx < card_idx < failed_idx < verified_idx

    # 2. Run test from board and pass both steps -> card moves to 'verified' column (100%)
    client.post("/tests/1/runs", data={"next": "/sprints/1/board"})
    client.post("/step-results/1", data={"status": "passed", "next": "/sprints/1/board"})
    board_pass = client.post(
        "/step-results/2",
        data={"status": "passed", "actual_result": "Logged in", "next": "/sprints/1/board"},
        follow_redirects=True,
    ).data.decode()
    assert "100%" in board_pass
    assert board_pass.index('data-column="verified"') < board_pass.index('id="board-req-1"')

    # 3. Start Run #2 and fail step 2 -> card immediately moves to 'failed' column, history shows 2 runs
    client.post("/tests/1/runs", data={"next": "/sprints/1/board"})
    client.post("/step-results/3", data={"status": "passed", "next": "/sprints/1/board"})
    board_fail = client.post(
        "/step-results/4",
        data={"status": "failed", "actual_result": "Redirect loop", "next": "/sprints/1/board"},
        follow_redirects=True,
    ).data.decode()
    assert "0%" in board_fail
    f_idx = board_fail.index('data-column="failed"')
    v_idx = board_fail.index('data-column="verified"')
    c_idx = board_fail.index('id="board-req-1"')
    assert f_idx < c_idx < v_idx
    assert "Execution History (2 runs)" in board_fail
    assert "Run #2" in board_fail and "Run #1" in board_fail

    # Home page also displays live sprint summary KPI pills and execution history
    home_html = client.get("/").data.decode()
    assert "Total: 1" in home_html
    assert "Failed: 1" in home_html
    assert "Execution History (2 runs)" in home_html
    assert "Redirect loop" in home_html


def test_delete_project_cascades_cleanly(client):
    client.post("/projects", data={"name": "Disposable App", "description": "Temp"})
    client.post("/projects/1/epics", data={"title": "Auth"})
    client.post("/epics/1/requirements", data={"title": "Login"})
    client.post("/projects/1/sprints", data={"name": "Disposable Sprint"})

    resp = client.post("/projects/1/delete", follow_redirects=True)
    assert resp.status_code == 200
    assert b"Project deleted." in resp.data
    assert b"Disposable App" not in resp.data
    assert b"Disposable Sprint" not in resp.data


def test_demo_refresh_expands_original_titles_and_preserves_edits_and_runs(client):
    client.post("/demo/seed")
    client.post("/requirements/3/edit", data={"title": "Stop signup when class is full"})
    refreshed = client.post("/demo/seed", follow_redirects=True)
    assert b"Prevent students from enrolling" in refreshed.data
    client.post("/tests/3/edit", data={"title": "Try to join a full course"})
    client.post("/tests/1/edit", data={"title": "Custom sign-in check"})

    home = client.post("/demo/seed", follow_redirects=True).get_data(as_text=True)
    assert "Demo titles updated" in home
    assert "Old link still changed the password" in home
    for page in (home, client.get("/sprints/1/board").get_data(as_text=True)):
        assert "Requirement</span> · REQ-03" in page
        assert "Test Case</span> · TC-03" in page
        assert "Prevent students from enrolling in a course when no seats are available" in page
        assert "Verify that a full course displays a warning" in page
        assert "Custom sign-in check" in page


def test_demo_seed_creates_sample_project_across_all_board_columns(client):
    resp = client.post("/demo/seed", follow_redirects=True)
    assert resp.status_code == 200
    assert b"Campus Portal (Demo)" in resp.data
    assert b"Sprint 1 - Core MVP" in resp.data

    # Idempotent: calling seed again does not duplicate the demo project
    again = client.post("/demo/seed", follow_redirects=True)
    assert b"Demo project is already loaded." in again.data

    # Live Sprint Board shows 1 requirement in each of the 3 columns
    board = client.get("/sprints/1/board").data.decode()
    w_idx = board.index('data-column="waiting_for_tests"')
    f_idx = board.index('data-column="failed"')
    v_idx = board.index('data-column="verified"')
    assert w_idx < board.index("REQ-03") < f_idx
    assert f_idx < board.index("REQ-02") < v_idx
    assert v_idx < board.index("REQ-01")

    # Reset clears the entire workspace cleanly
    cleared = client.post("/demo/reset", follow_redirects=True)
    assert cleared.status_code == 200
    assert b"All workspace data cleared." in cleared.data
    assert b"Campus Portal (Demo)" not in cleared.data
    assert b"No projects yet." in cleared.data


def test_rbac_qa_cannot_delete_requirement_and_admin_can_switch_roles():
    test_app = create_app(
        "sqlite:///:memory:",
        app_users_raw=(
            "admin@example.com:admin-pw:admin,"
            "qa@example.com:qa-pw:qa,"
            "ba@example.com:ba-pw:ba"
        ),
    )
    test_app.config["TESTING"] = True
    try:
        c = test_app.test_client()

        # Admin logs in and creates baseline data
        c.post("/login", data={"email": "admin@example.com", "password": "admin-pw"})
        c.post("/projects", data={"name": "Portal"})
        c.post("/projects/1/epics", data={"title": "Auth"})
        c.post("/epics/1/requirements", data={"title": "User login"})
        c.post("/requirements/1/tests", data={"title": "Login check", "steps": "Open | OK"})

        # Admin switches active role to QA -> deleting requirement returns 403
        switched = c.post("/session/role", data={"role": "qa"}, follow_redirects=True)
        assert switched.status_code == 200
        assert b"Active role switched to QA." in switched.data
        assert c.post("/requirements/1/delete").status_code == 403
        assert c.post("/demo/reset").status_code == 403

        # QA view CAN run tests and mark steps
        assert c.post("/tests/1/runs").status_code == 302
        assert c.post("/step-results/1", data={"status": "passed"}).status_code == 302

        # Privileged account switches back to PM -> full control restored
        c.post("/session/role", data={"role": "pm"})
        assert c.post("/requirements/1/edit", data={"title": "Updated login"}).status_code == 302
        c.post("/logout")

        # Real QA user logs in -> cannot switch roles (403) and cannot delete requirement (403)
        c.post("/login", data={"email": "qa@example.com", "password": "qa-pw"})
        assert c.post("/session/role", data={"role": "pm"}).status_code == 403
        assert c.post("/requirements/1/delete").status_code == 403
        assert c.post("/projects/1/delete").status_code == 403
        assert c.post("/tests/1/runs").status_code == 302
        c.post("/logout")

        # Real BA user can edit requirements but cannot delete projects (403) or run tests (403)
        c.post("/login", data={"email": "ba@example.com", "password": "ba-pw"})
        assert c.post("/requirements/1/edit", data={"title": "BA refined login"}).status_code == 302
        assert c.post("/projects/1/delete").status_code == 403
        assert c.post("/tests/1/runs").status_code == 403
    finally:
        test_app.extensions["engine"].dispose()
