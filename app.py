"""Requirements, Sprints & Tests Tracker — CENG413 Group 34."""
from __future__ import annotations

import hashlib
import hmac
import os
import platform
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from sqlalchemy import (
    Boolean,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    select,
    text,
)
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship

from logic import (
    VALID_ROLES,
    can_perform,
    can_transition_sprint,
    derive_requirement_status,
    derive_sprint_summary,
    derive_test_status,
    normalize_role,
    normalize_step_status,
)

VALID_PRIORITIES = {"critical", "high", "medium", "low"}
PUBLIC_ENDPOINTS = {"healthz", "readyz", "login", "logout"}


def get_database_url() -> str:
    """Return normalized PostgreSQL URL from DATABASE_URL, or local SQLite fallback."""
    raw = os.environ.get("DATABASE_URL", "").strip()
    if not raw:
        return "sqlite:///./app.db"
    if raw.startswith("postgres://"):
        return "postgresql+psycopg://" + raw[len("postgres://") :]
    if raw.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw[len("postgresql://") :]
    return raw


def parse_team_users(raw: Optional[str]) -> dict[str, tuple[str, str, bool]]:
    """Parse APP_USERS env var ('email:password:role,email2:password2:role2').

    Returns a mapping of lowercase email -> (password, role, can_switch_role).
    Using ':admin' grants role-switching privilege while starting in the 'pm' role.
    When empty or unset, login enforcement is disabled for local development.
    """
    users: dict[str, tuple[str, str, bool]] = {}
    if not raw:
        return users
    switch_list = {
        item.strip().lower()
        for item in os.environ.get("ROLE_SWITCH_USERS", "").split(",")
        if item.strip()
    }
    for entry in raw.split(","):
        parts = [p.strip() for p in entry.split(":")]
        if len(parts) < 2 or not parts[0] or not parts[1]:
            continue
        email = parts[0].lower()
        password = parts[1]
        raw_role = parts[2].lower() if len(parts) >= 3 and parts[2] else "pm"
        can_switch = raw_role == "admin" or email in switch_list
        role = normalize_role(raw_role)
        users[email] = (password, role, can_switch)
    return users


def normalize_priority(value: str | None) -> str:
    cleaned = (value or "medium").strip().lower()
    return cleaned if cleaned in VALID_PRIORITIES else "medium"


def safe_redirect_target(raw_next: str | None, fallback: str) -> str:
    """Allow only local relative redirect paths to avoid open redirects."""
    candidate = (raw_next or "").strip()
    if (
        candidate.startswith("/")
        and not candidate.startswith("//")
        and "\\" not in candidate
        and "\n" not in candidate
        and "\r" not in candidate
    ):
        return candidate
    return fallback


def resolve_secret_key(raw_users: str, db_url: str) -> str:
    """Return SECRET_KEY env var, or a worker-consistent fallback derived from runtime env.

    Without this, Gunicorn multi-worker processes would each generate a different
    random key when SECRET_KEY is unset and randomly log users out across workers.
    """
    explicit = os.environ.get("SECRET_KEY", "").strip()
    if explicit:
        return explicit
    seed = f"{raw_users}|{db_url}".strip("|")
    if seed:
        return hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return secrets.token_hex(32)


def next_code(prefix: str, existing_codes: list[str]) -> str:
    """Generate the next unused sequential code (e.g. REQ-03) even after deletions."""
    pattern = re.compile(rf"^{re.escape(prefix)}-(\d+)$")
    highest = 0
    for code in existing_codes:
        m = pattern.match((code or "").strip().upper())
        if m:
            highest = max(highest, int(m.group(1)))
    candidate = f"{prefix}-{highest + 1:02d}"
    if len(candidate) <= TEXT_LIMITS["code"]:
        return candidate
    # A manually entered maximum sequence number leaves no room for another digit.
    used = {code.strip().upper() for code in existing_codes}
    number = 1
    while f"{prefix}-{number:02d}" in used:
        number += 1
    return f"{prefix}-{number:02d}"


def init_database(engine) -> None:
    """Create tables safely without multi-worker/multi-replica race conditions."""
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_lock(413001)"))
            try:
                Base.metadata.create_all(bind=conn, checkfirst=True)
            finally:
                conn.execute(text("SELECT pg_advisory_unlock(413001)"))
    else:
        Base.metadata.create_all(engine, checkfirst=True)


MAX_EPIC_RANK = 100
SEARCH_LIMIT = 128
TEXT_LIMITS = {
    "acceptance_criteria": 2048,
    "actual_result": 512,
    "code": 16,
    "name": 64,
    "title": 128,
    "description": 2048,
    "preconditions": 512,
    "steps": 2048,
    "action": 512,
    "expected_result": 512,
    "goal": 512,
    "notes": 1024,
}


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    archived: Mapped[bool] = mapped_column(Boolean, default=False)

    epics: Mapped[list[Epic]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="Epic.priority_rank, Epic.id",
    )
    sprints: Mapped[list[Sprint]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="Sprint.id",
    )


class Epic(Base):
    __tablename__ = "epics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    priority: Mapped[str] = mapped_column(String(20), default="medium")
    priority_rank: Mapped[int] = mapped_column(Integer, default=1)

    project: Mapped[Project] = relationship(back_populates="epics")
    requirements: Mapped[list[Requirement]] = relationship(
        back_populates="epic",
        cascade="all, delete-orphan",
        order_by="Requirement.id",
    )


class Requirement(Base):
    __tablename__ = "requirements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    epic_id: Mapped[int] = mapped_column(ForeignKey("epics.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(220), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    acceptance_criteria: Mapped[str] = mapped_column(Text, default="")
    priority: Mapped[str] = mapped_column(String(20), default="medium")

    epic: Mapped[Epic] = relationship(back_populates="requirements")
    tests: Mapped[list[TestCase]] = relationship(
        back_populates="requirement",
        cascade="all, delete-orphan",
        order_by="TestCase.id",
    )
    sprint_links: Mapped[list[SprintRequirement]] = relationship(
        back_populates="requirement",
        cascade="all, delete-orphan",
    )


class TestCase(Base):
    __tablename__ = "test_cases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    requirement_id: Mapped[int] = mapped_column(ForeignKey("requirements.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(220), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    preconditions: Mapped[str] = mapped_column(Text, default="")

    requirement: Mapped[Requirement] = relationship(back_populates="tests")
    steps: Mapped[list[TestStep]] = relationship(
        back_populates="test_case",
        cascade="all, delete-orphan",
        order_by="TestStep.step_order, TestStep.id",
    )
    runs: Mapped[list[TestRun]] = relationship(
        back_populates="test_case",
        cascade="all, delete-orphan",
        order_by="TestRun.id.desc()",
    )


class TestStep(Base):
    __tablename__ = "test_steps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    test_case_id: Mapped[int] = mapped_column(ForeignKey("test_cases.id", ondelete="CASCADE"))
    step_order: Mapped[int] = mapped_column(Integer, default=1)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    expected_result: Mapped[str] = mapped_column(Text, default="")

    test_case: Mapped[TestCase] = relationship(back_populates="steps")


class Sprint(Base):
    __tablename__ = "sprints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    goal: Mapped[str] = mapped_column(Text, default="")
    start_date: Mapped[str] = mapped_column(String(20), default="")
    end_date: Mapped[str] = mapped_column(String(20), default="")
    state: Mapped[str] = mapped_column(String(20), default="planned")

    project: Mapped[Project] = relationship(back_populates="sprints")
    sprint_requirements: Mapped[list[SprintRequirement]] = relationship(
        back_populates="sprint",
        cascade="all, delete-orphan",
        order_by="SprintRequirement.id",
    )


class SprintRequirement(Base):
    __tablename__ = "sprint_requirements"
    __table_args__ = (
        UniqueConstraint("sprint_id", "requirement_id", name="uq_sprint_requirement"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sprint_id: Mapped[int] = mapped_column(ForeignKey("sprints.id", ondelete="CASCADE"))
    requirement_id: Mapped[int] = mapped_column(
        ForeignKey("requirements.id", ondelete="CASCADE")
    )

    sprint: Mapped[Sprint] = relationship(back_populates="sprint_requirements")
    requirement: Mapped[Requirement] = relationship(back_populates="sprint_links")


class TestRun(Base):
    __tablename__ = "test_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    test_case_id: Mapped[int] = mapped_column(ForeignKey("test_cases.id", ondelete="CASCADE"))
    executed_by: Mapped[str] = mapped_column(String(160), default="")
    started_at: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(20), default="not_run")
    notes: Mapped[str] = mapped_column(Text, default="")

    test_case: Mapped[TestCase] = relationship(back_populates="runs")
    step_results: Mapped[list[StepResult]] = relationship(
        back_populates="test_run",
        cascade="all, delete-orphan",
        order_by="StepResult.step_order, StepResult.id",
    )


class StepResult(Base):
    __tablename__ = "step_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    test_run_id: Mapped[int] = mapped_column(ForeignKey("test_runs.id", ondelete="CASCADE"))
    test_step_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("test_steps.id", ondelete="SET NULL"),
        nullable=True,
    )
    step_order: Mapped[int] = mapped_column(Integer, default=1)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    expected_result: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="not_run")
    actual_result: Mapped[str] = mapped_column(Text, default="")

    test_run: Mapped[TestRun] = relationship(back_populates="step_results")


# Previous default titles let an existing demo adopt the new wording without a reset.
DEMO_TITLES = {
    "Student Login": "Student Sign-In and Password Recovery for the Campus Portal",
    "Course Registration": "Course Registration and Enrollment Limits for Full Classes",
    "Sign in with school email": "Allow students to sign in with their university email and password",
    "Reset forgotten password": "Reject password reset requests when the link is more than 15 minutes old",
    "Stop signup when class is full": "Prevent students from enrolling in a course when no seats are available",
    "Normal student login": "Verify that valid university credentials open the student home page",
    "Old password reset link": "Verify that an expired reset link cannot change the student’s password",
    "Try to join a full course": "Verify that a full course displays a warning and leaves the student unenrolled",
}


DEMO_NAME = "Campus Portal (Demo)"
# Each demo step has a prompt before execution and sample observations for both outcomes.
DEMO_NOTES = {
    "Open the login page": {
        "not_run": "Check the login form.",
        "passed": "Login form appeared.",
        "failed": "Login form was missing.",
    },
    "Enter valid email and password": {
        "not_run": "Check the redirect.",
        "passed": "Student home opened.",
        "failed": "Valid login rejected.",
    },
    "Open the old reset link": {
        "not_run": "Check expiry warning.",
        "passed": "Expiry warning shown.",
        "failed": "No expiry warning.",
    },
    "Enter a new password and click Save": {
        "not_run": "Check password change.",
        "passed": "Password unchanged.",
        "failed": "Old link still changed the password",
    },
    "Select the full course": {
        "not_run": "Check the seat count.",
        "passed": "Zero seats shown.",
        "failed": "One seat shown instead of zero.",
    },
    "Click the Join Course button": {
        "not_run": "Check enrollment.",
        "passed": "Full course blocked.",
        "failed": "Enrolled despite no seats.",
    },
}
DEMO_RUN_NOTES = {
    "TC-01": "Check sign-in with an active student account.",
    "TC-02": "Use a reset link older than 15 minutes.",
    "TC-03": "Try to enroll in a course with no seats left.",
}


# Shared by the demo loader and the non-submitting form examples.
DEMO_FIELDS = {
    "project": {
        "name": DEMO_NAME,
        "description": "Student portal demo project for managing login and courses.",
    },
    "epic": {
        "title": DEMO_TITLES["Student Login"],
        "description": "Students use their university account to access the portal and recover a forgotten password.",
        "priority_rank": 1,
    },
    "requirement": {
        "code": "REQ-01",
        "title": DEMO_TITLES["Sign in with school email"],
        "description": "Students can log in using their school email and password.",
        "acceptance_criteria": "- Correct password opens the home page\n- Wrong password shows an error message",
    },
    "test": {
        "code": "TC-01",
        "title": DEMO_TITLES["Normal student login"],
        "preconditions": "Student account is active",
        "description": "Confirm that a student with an active account can reach the home page without a sign-in error.",
    },
    "step": {
        "action": "Open the login page",
        "expected_result": "Login form is shown",
    },
    "second_step": {
        "action": "Enter valid email and password",
        "expected_result": "Home page opens",
    },
    "sprint": {
        "name": "Sprint 1 - Core MVP",
        "goal": "Verify student sign-in, password reset link expiration, and enrollment limits for full courses",
        "start_date": "2026-12-08",
        "end_date": "2026-12-22",
    },
}
DEMO_STEPS = "\n".join(
    f"{step['action']} | {step['expected_result']}"
    for step in (DEMO_FIELDS["step"], DEMO_FIELDS["second_step"])
)


def fill_demo_notes(run: TestRun) -> None:
    case = run.test_case
    if case.requirement.epic.project.name != DEMO_NAME or case.code not in DEMO_RUN_NOTES:
        return
    if not run.notes.strip():
        run.notes = DEMO_RUN_NOTES[case.code]
    for step in run.step_results:
        samples = DEMO_NOTES.get(step.action)
        if samples and (
            not step.actual_result.strip()
            or step.actual_result in samples.values()
            or (step.action == "Open the old reset link" and step.actual_result == "Reset page opened")
        ):
            step.actual_result = samples[step.status]


def refresh_demo_data(project: Project) -> None:
    for epic in project.epics:
        epic.title = DEMO_TITLES.get(epic.title, epic.title)
        for req in epic.requirements:
            req.title = DEMO_TITLES.get(req.title, req.title)
            for case in req.tests:
                case.title = DEMO_TITLES.get(case.title, case.title)
                for run in case.runs:
                    fill_demo_notes(run)


def create_app(
    database_url: Optional[str] = None,
    app_users_raw: Optional[str] = None,
) -> Flask:
    flask_app = Flask(__name__)
    flask_app.jinja_env.globals.update(
        demo=DEMO_FIELDS, demo_steps=DEMO_STEPS, demo_notes=DEMO_NOTES, run_examples=DEMO_RUN_NOTES,
        text_limits=TEXT_LIMITS, max_epic_rank=MAX_EPIC_RANK, search_limit=SEARCH_LIMIT
    )
    raw_users = os.environ.get("APP_USERS", "") if app_users_raw is None else app_users_raw
    team_users = parse_team_users(raw_users)
    auth_enabled = bool(team_users)

    db_url = database_url or get_database_url()
    flask_app.secret_key = resolve_secret_key(raw_users, db_url)
    flask_app.config["SESSION_COOKIE_HTTPONLY"] = True
    flask_app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    flask_app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=7)

    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    engine = create_engine(db_url, pool_pre_ping=True, connect_args=connect_args)
    init_database(engine)
    flask_app.extensions["engine"] = engine

    # Health probes MUST stay registered before auth checks and always return 200
    @flask_app.get("/healthz")
    def healthz():
        return jsonify(status="ok"), 200

    @flask_app.get("/readyz")
    def readyz():
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return jsonify(status="ready", database="ok"), 200
        except SQLAlchemyError:
            return jsonify(status="not_ready"), 503

    @flask_app.before_request
    def require_team_login():
        if not auth_enabled:
            return None
        if request.endpoint in PUBLIC_ENDPOINTS:
            return None
        if not session.get("user_email"):
            return redirect(url_for("login"))
        return None

    def user_can_switch_role() -> bool:
        if not auth_enabled:
            return True
        return bool(session.get("can_switch_role", False))

    def get_base_role() -> str:
        if not auth_enabled:
            return "pm"
        return normalize_role(session.get("user_role"))

    def get_effective_role() -> str:
        if user_can_switch_role():
            override = session.get("active_role")
            if override in VALID_ROLES:
                return override
        return get_base_role()

    def current_permissions() -> dict[str, bool]:
        role = get_effective_role()
        return {
            "manage_projects": can_perform(role, "manage_projects"),
            "manage_epics": can_perform(role, "manage_epics"),
            "manage_requirements": can_perform(role, "manage_requirements"),
            "manage_tests": can_perform(role, "manage_tests"),
            "manage_sprints": can_perform(role, "manage_sprints"),
            "run_tests": can_perform(role, "run_tests"),
            "manage_demo": can_perform(role, "manage_demo"),
        }

    def require_permission(permission: str):
        role = get_effective_role()
        if not can_perform(role, permission):
            return (
                jsonify(
                    error="Forbidden",
                    required_permission=permission,
                    current_role=role,
                ),
                403,
            )
        return None

    def validate_record(permission):
        denied = require_permission(permission)
        if denied:
            return denied
        if permission == "manage_epics":
            rank = request.form.get("priority_rank", "").strip()
            if rank and (not re.fullmatch(r"[0-9]{1,3}", rank) or not 1 <= int(rank) <= MAX_EPIC_RANK):
                return jsonify(error="Invalid rank", field="priority_rank", min=1, max=MAX_EPIC_RANK), 400
        for field, limit in TEXT_LIMITS.items():
            value = request.form.get(field, "").replace("\r\n", "\n")
            if field == "code":
                value = value.upper()
            if len(value) > limit:
                return jsonify(error="Text too long", field=field, limit=limit), 400
        return None

    @flask_app.route("/login", methods=["GET", "POST"])
    def login():
        if not auth_enabled or session.get("user_email"):
            return redirect(url_for("home"))

        error = None
        if request.method == "POST":
            email = (request.form.get("email") or "").strip().lower()
            password = request.form.get("password") or ""
            record = team_users.get(email)
            if record is not None and hmac.compare_digest(record[0], password):
                session.permanent = True
                session["user_email"] = email
                session["user_role"] = record[1]
                session["can_switch_role"] = record[2]
                session.pop("active_role", None)
                return redirect(url_for("home"))
            error = "Invalid email or password."

        return render_template("login.html", error=error), (401 if error else 200)

    @flask_app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login") if auth_enabled else url_for("home"))

    @flask_app.post("/session/role")
    def switch_session_role():
        if not user_can_switch_role():
            return (
                jsonify(error="Forbidden", message="Role switching is restricted to authorized users."),
                403,
            )
        target = (request.form.get("role") or "").strip().lower()
        if target not in VALID_ROLES:
            return jsonify(error="Invalid role"), 400
        session["active_role"] = target
        flash(f"Active role switched to {target.upper()}.")
        return redirect(safe_redirect_target(request.form.get("next"), url_for("home")))

    pages = {
        "projects": "Projects", "epics": "Epics", "requirements": "Requirements",
        "tests": "Test Cases", "sprints": "Sprints", "runs": "Test Runs",
    }

    def workspace_url(page, anchor=None):
        archived = "1" if request.args.get("show_archived") == "1" else None
        return url_for("home", page=page, show_archived=archived, _anchor=anchor)

    def record_redirect(fallback):
        return redirect(safe_redirect_target(request.form.get("next"), fallback))

    @flask_app.get("/")
    def home():
        page = request.args.get("page")
        if page not in pages:
            filters = ("q", "priority", "epic_id")
            page = "requirements" if any(k in request.args for k in filters) else "projects"
        show_archived = request.args.get("show_archived", "0") == "1"
        q = request.args.get("q", "")
        if len(q) > SEARCH_LIMIT:
            return jsonify(error="Text too long", field="q", limit=SEARCH_LIMIT), 400
        q = q.strip()
        priority_filter = (request.args.get("priority") or "").strip().lower()
        epic_filter_raw = (request.args.get("epic_id") or "").strip()
        epic_filter = int(epic_filter_raw) if epic_filter_raw.isdigit() else None
        q_lower = q.lower()

        with Session(engine) as db:
            stmt = select(Project).order_by(Project.archived, Project.id)
            if not show_archived:
                stmt = stmt.where(Project.archived.is_(False))
            projects = list(db.scalars(stmt).all())
            all_epics: list[Epic] = []
            filtered_reqs: dict[int, list[Requirement]] = {}
            project_reqs: dict[int, list[Requirement]] = {}
            sprint_req_ids: dict[int, set[int]] = {}
            sprint_summaries: dict[int, dict[str, int]] = {}
            test_statuses: dict[int, str] = {}
            req_statuses: dict[int, str] = {}

            for p in projects:
                p_reqs: list[Requirement] = []
                for ep in p.epics:
                    all_epics.append(ep)
                    reqs = []
                    for req in ep.requirements:
                        p_reqs.append(req)
                        tc_statuses_for_req: list[str] = []
                        for tc in req.tests:
                            latest = tc.runs[0] if tc.runs else None
                            if latest is not None:
                                tc_status = derive_test_status(
                                    [sr.status for sr in latest.step_results]
                                )
                            else:
                                tc_status = "not_run"
                            test_statuses[tc.id] = tc_status
                            tc_statuses_for_req.append(tc_status)
                        req_statuses[req.id] = derive_requirement_status(tc_statuses_for_req)
                        if priority_filter and req.priority != priority_filter:
                            continue
                        if q_lower:
                            haystack = (
                                f"{req.code} {req.title} {req.description} {req.acceptance_criteria}"
                            ).lower()
                            if q_lower not in haystack:
                                continue
                        reqs.append(req)
                    filtered_reqs[ep.id] = reqs
                project_reqs[p.id] = p_reqs
                for sp in p.sprints:
                    ids: set[int] = set()
                    sp_req_statuses: list[str] = []
                    for link in sp.sprint_requirements:
                        _ = link.requirement
                        ids.add(link.requirement_id)
                        sp_req_statuses.append(
                            req_statuses.get(link.requirement_id, "waiting_for_tests")
                        )
                    sprint_req_ids[sp.id] = ids
                    sprint_summaries[sp.id] = derive_sprint_summary(sp_req_statuses)

            featured_sprint: Optional[Sprint] = None
            for p in projects:
                for sp in p.sprints:
                    if sp.state == "active":
                        featured_sprint = sp
                        break
                    if featured_sprint is None and sp.state != "archived":
                        featured_sprint = sp
                if featured_sprint is not None and featured_sprint.state == "active":
                    break

            workspace_stats = {
                "projects": len(projects),
                "requirements": len(req_statuses),
                "verified": sum(1 for s in req_statuses.values() if s == "verified"),
                "failed": sum(1 for s in req_statuses.values() if s == "failed"),
            }

            t0 = time.perf_counter()
            db.execute(text("SELECT 1"))
            db_latency_ms = max(1, round((time.perf_counter() - t0) * 1000))
            uid = os.geteuid() if hasattr(os, "geteuid") else None
            runtime_info = {
                "db_engine": "PostgreSQL" if engine.dialect.name == "postgresql" else "SQLite",
                "db_latency_ms": db_latency_ms,
                "uid_label": f"UID {uid}" if uid == 65532 else "Local",
                "is_non_root": uid != 0 if uid is not None else True,
                "python_version": platform.python_version(),
                "auth_label": "Active" if auth_enabled else "Local",
            }

            permission = "run_tests" if page == "runs" else f"manage_{page}"
            return render_template(
                "index.html",
                editing_roles=[r for r in ("pm", "ba", "qa") if can_perform(r, permission)],
                pages=pages,
                page=page,
                workspace_url=workspace_url,
                projects=projects,
                all_epics=all_epics,
                filtered_reqs=filtered_reqs,
                project_reqs=project_reqs,
                sprint_req_ids=sprint_req_ids,
                sprint_summaries=sprint_summaries,
                workspace_stats=workspace_stats,
                featured_sprint=featured_sprint,
                runtime_info=runtime_info,
                test_statuses=test_statuses,
                req_statuses=req_statuses,
                show_archived=show_archived,
                q=q,
                priority_filter=priority_filter,
                epic_filter=epic_filter,
                auth_enabled=auth_enabled,
                current_user=session.get("user_email") or "local@okan.edu.tr",
                current_role=get_effective_role(),
                can_switch_role=user_can_switch_role(),
                perms=current_permissions(),
            )

    # FR-01: Create Project
    @flask_app.post("/projects")
    def create_project():
        denied = validate_record("manage_projects")
        if denied:
            return denied
        name = (request.form.get("name") or "").strip()
        description = (request.form.get("description") or "").strip()
        if name:
            with Session(engine) as db:
                project = Project(name=name, description=description)
                db.add(project)
                db.commit()
                project_id = project.id
            flash("Project created.")
            return redirect(url_for("home", _anchor=f"project-{project_id}"))
        return redirect(url_for("home"))

    # FR-02: Edit Project
    @flask_app.post("/projects/<int:project_id>/edit")
    def edit_project(project_id: int):
        denied = validate_record("manage_projects")
        if denied:
            return denied
        name = (request.form.get("name") or "").strip()
        description = (request.form.get("description") or "").strip()
        if name:
            with Session(engine) as db:
                project = db.get(Project, project_id)
                if project is not None:
                    project.name = name
                    project.description = description
                    db.commit()
                    flash("Project updated.")
        return redirect(workspace_url("projects", f"project-{project_id}"))

    # FR-03: Archive / Restore Project
    @flask_app.post("/projects/<int:project_id>/archive")
    def archive_project(project_id: int):
        denied = require_permission("manage_projects")
        if denied:
            return denied
        with Session(engine) as db:
            project = db.get(Project, project_id)
            if project is not None:
                project.archived = not project.archived
                db.commit()
                flash("Project archived." if project.archived else "Project restored.")
        show_archived = request.form.get("show_archived", "0")
        return redirect(url_for("home", show_archived=show_archived))

    @flask_app.post("/projects/<int:project_id>/delete")
    def delete_project(project_id: int):
        denied = require_permission("manage_projects")
        if denied:
            return denied
        with Session(engine) as db:
            project = db.get(Project, project_id)
            if project is not None:
                db.delete(project)
                db.commit()
                flash("Project deleted.")
        show_archived = request.form.get("show_archived", "0")
        return redirect(url_for("home", show_archived=show_archived))

    # FR-04: Prioritized Epics (Create / Edit / Delete)
    @flask_app.post("/projects/<int:project_id>/epics")
    def create_epic(project_id: int):
        denied = validate_record("manage_epics")
        if denied:
            return denied
        title = (request.form.get("title") or "").strip()
        description = (request.form.get("description") or "").strip()
        priority = normalize_priority(request.form.get("priority"))
        if title:
            with Session(engine) as db:
                project = db.get(Project, project_id)
                if project is not None:
                    raw_rank = (request.form.get("priority_rank") or "").strip()
                    rank = int(raw_rank) if raw_rank else min(len(project.epics) + 1, MAX_EPIC_RANK)
                    epic = Epic(
                        project_id=project_id,
                        title=title,
                        description=description,
                        priority=priority,
                        priority_rank=rank,
                    )
                    db.add(epic)
                    db.commit()
                    flash("Epic created.")
                    return redirect(workspace_url("epics", f"epic-{epic.id}"))
        return redirect(workspace_url("epics"))

    @flask_app.post("/epics/<int:epic_id>/edit")
    def edit_epic(epic_id: int):
        denied = validate_record("manage_epics")
        if denied:
            return denied
        title = (request.form.get("title") or "").strip()
        if title:
            with Session(engine) as db:
                epic = db.get(Epic, epic_id)
                if epic is not None:
                    epic.title = title
                    epic.description = (request.form.get("description") or "").strip()
                    epic.priority = normalize_priority(request.form.get("priority"))
                    raw_rank = (request.form.get("priority_rank") or "").strip()
                    if raw_rank.isdigit():
                        epic.priority_rank = int(raw_rank)
                    db.commit()
                    flash("Epic updated.")
        return record_redirect(workspace_url("epics", f"epic-{epic_id}"))

    @flask_app.post("/epics/<int:epic_id>/delete")
    def delete_epic(epic_id: int):
        denied = require_permission("manage_epics")
        if denied:
            return denied
        with Session(engine) as db:
            epic = db.get(Epic, epic_id)
            if epic is not None:
                db.delete(epic)
                db.commit()
                flash("Epic deleted.")
        return record_redirect(workspace_url("epics"))

    @flask_app.post("/epics/<int:epic_id>/requirements")
    def create_requirement(epic_id: int):
        denied = validate_record("manage_requirements")
        if denied:
            return denied
        title = (request.form.get("title") or "").strip()
        if title:
            with Session(engine) as db:
                epic = db.get(Epic, epic_id)
                if epic is not None:
                    code = (request.form.get("code") or "").strip().upper()
                    if not code:
                        existing = list(
                            db.scalars(
                                select(Requirement.code)
                                .join(Epic, Requirement.epic_id == Epic.id)
                                .where(Epic.project_id == epic.project_id)
                            ).all()
                        )
                        code = next_code("REQ", existing)
                    req = Requirement(
                        epic_id=epic.id,
                        code=code,
                        title=title,
                        description=(request.form.get("description") or "").strip(),
                        acceptance_criteria=(
                            request.form.get("acceptance_criteria") or ""
                        ).strip(),
                        priority=normalize_priority(request.form.get("priority")),
                    )
                    db.add(req)
                    db.commit()
                    flash(f"Requirement {code} added.")
                    return redirect(workspace_url("requirements", f"req-{req.id}"))
        return redirect(workspace_url("requirements"))

    @flask_app.post("/requirements/<int:req_id>/edit")
    def edit_requirement(req_id: int):
        denied = validate_record("manage_requirements")
        if denied:
            return denied
        title = (request.form.get("title") or "").strip()
        if title:
            with Session(engine) as db:
                req = db.get(Requirement, req_id)
                if req is not None:
                    req.title = title
                    code = (request.form.get("code") or "").strip().upper()
                    if code:
                        req.code = code
                    req.description = (request.form.get("description") or "").strip()
                    req.acceptance_criteria = (
                        request.form.get("acceptance_criteria") or ""
                    ).strip()
                    req.priority = normalize_priority(request.form.get("priority"))
                    new_epic_id = (request.form.get("epic_id") or "").strip()
                    if new_epic_id.isdigit():
                        target_epic = db.get(Epic, int(new_epic_id))
                        if target_epic is not None and target_epic.project_id == req.epic.project_id:
                            req.epic_id = target_epic.id
                    db.commit()
                    flash("Requirement updated.")
        return record_redirect(workspace_url("requirements", f"req-{req_id}"))

    @flask_app.post("/requirements/<int:req_id>/delete")
    def delete_requirement(req_id: int):
        denied = require_permission("manage_requirements")
        if denied:
            return denied
        with Session(engine) as db:
            req = db.get(Requirement, req_id)
            if req is not None:
                db.delete(req)
                db.commit()
                flash("Requirement deleted.")
        return record_redirect(workspace_url("requirements"))

    @flask_app.post("/requirements/<int:req_id>/tests")
    def create_test_case(req_id: int):
        denied = validate_record("manage_tests")
        if denied:
            return denied
        title = (request.form.get("title") or "").strip()
        if title:
            with Session(engine) as db:
                req = db.get(Requirement, req_id)
                if req is not None:
                    code = (request.form.get("code") or "").strip().upper()
                    if not code:
                        existing = list(
                            db.scalars(
                                select(TestCase.code)
                                .join(Requirement, TestCase.requirement_id == Requirement.id)
                                .join(Epic, Requirement.epic_id == Epic.id)
                                .where(Epic.project_id == req.epic.project_id)
                            ).all()
                        )
                        code = next_code("TC", existing)
                    tc = TestCase(
                        requirement_id=req.id,
                        code=code,
                        title=title,
                        description=(request.form.get("description") or "").strip(),
                        preconditions=(request.form.get("preconditions") or "").strip(),
                    )
                    db.add(tc)
                    db.flush()
                    raw_steps = request.form.get("steps") or ""
                    for idx, line in enumerate(
                        [ln.strip() for ln in raw_steps.splitlines() if ln.strip()], start=1
                    ):
                        parts = [p.strip() for p in line.split("|", 1)]
                        for field, value in zip(("action", "expected_result"), parts):
                            if len(value) > TEXT_LIMITS[field]:
                                return jsonify(error="Text too long", field=field,
                                               limit=TEXT_LIMITS[field], step=idx), 400
                        db.add(
                            TestStep(
                                test_case_id=tc.id,
                                step_order=idx,
                                action=parts[0],
                                expected_result=parts[1] if len(parts) > 1 else "",
                            )
                        )
                    db.commit()
                    flash(f"Test case {code} added.")
                    return redirect(workspace_url("tests", f"tc-{tc.id}"))
        return redirect(workspace_url("tests"))

    @flask_app.post("/tests/<int:test_id>/edit")
    def edit_test_case(test_id: int):
        denied = validate_record("manage_tests")
        if denied:
            return denied
        title = (request.form.get("title") or "").strip()
        if title:
            with Session(engine) as db:
                tc = db.get(TestCase, test_id)
                if tc is not None:
                    tc.title = title
                    code = (request.form.get("code") or "").strip().upper()
                    if code:
                        tc.code = code
                    tc.description = (request.form.get("description") or "").strip()
                    tc.preconditions = (request.form.get("preconditions") or "").strip()
                    db.commit()
                    flash("Test case updated.")
        return record_redirect(workspace_url("tests", f"tc-{test_id}"))

    @flask_app.post("/tests/<int:test_id>/delete")
    def delete_test_case(test_id: int):
        denied = require_permission("manage_tests")
        if denied:
            return denied
        with Session(engine) as db:
            tc = db.get(TestCase, test_id)
            if tc is not None:
                db.delete(tc)
                db.commit()
                flash("Test case deleted.")
        return record_redirect(workspace_url("tests"))

    @flask_app.post("/tests/<int:test_id>/copy")
    def copy_test_case(test_id: int):
        denied = require_permission("manage_tests")
        if denied:
            return denied
        with Session(engine) as db:
            source = db.get(TestCase, test_id)
            if source is not None:
                project_id = source.requirement.epic.project_id
                existing = list(
                    db.scalars(
                        select(TestCase.code)
                        .join(Requirement, TestCase.requirement_id == Requirement.id)
                        .join(Epic, Requirement.epic_id == Epic.id)
                        .where(Epic.project_id == project_id)
                    ).all()
                )
                clone_code = next_code("TC", existing)
                suffix = " (Copy)"
                if len(source.description.replace("\r\n", "\n")) > TEXT_LIMITS["description"]:
                    flash("Shorten the description before copying this test case.")
                    return redirect(workspace_url("tests", f"tc-{test_id}"))
                if len(source.preconditions.replace("\r\n", "\n")) > TEXT_LIMITS["preconditions"]:
                    flash("Shorten the preconditions before copying this test case.")
                    return redirect(workspace_url("tests", f"tc-{test_id}"))
                if any(
                    len(getattr(step, field).replace("\r\n", "\n")) > TEXT_LIMITS[field]
                    for step in source.steps for field in ("action", "expected_result")
                ):
                    flash("Shorten the steps before copying this test case.")
                    return redirect(workspace_url("tests", f"tc-{test_id}"))
                clone = TestCase(
                    requirement_id=source.requirement_id,
                    code=clone_code,
                    title=source.title[:TEXT_LIMITS["title"] - len(suffix)].rstrip() + suffix,
                    description=source.description,
                    preconditions=source.preconditions,
                )
                db.add(clone)
                db.flush()
                for idx, step in enumerate(source.steps, start=1):
                    db.add(
                        TestStep(
                            test_case_id=clone.id,
                            step_order=idx,
                            action=step.action,
                            expected_result=step.expected_result,
                        )
                    )
                db.commit()
                flash(f"Copied test case as {clone_code}.")
                return redirect(workspace_url("tests", f"tc-{clone.id}"))
        return redirect(workspace_url("tests"))

    @flask_app.post("/tests/<int:test_id>/steps")
    def add_test_step(test_id: int):
        denied = validate_record("manage_tests")
        if denied:
            return denied
        action = (request.form.get("action") or "").strip()
        if action:
            with Session(engine) as db:
                tc = db.get(TestCase, test_id)
                if tc is not None:
                    db.add(
                        TestStep(
                            test_case_id=tc.id,
                            step_order=len(tc.steps) + 1,
                            action=action,
                            expected_result=(request.form.get("expected_result") or "").strip(),
                        )
                    )
                    db.commit()
                    flash("Test step added.")
        return redirect(workspace_url("tests", f"tc-{test_id}"))

    @flask_app.post("/steps/<int:step_id>/edit")
    def edit_test_step(step_id: int):
        denied = validate_record("manage_tests")
        if denied:
            return denied
        action = (request.form.get("action") or "").strip()
        tc_id = None
        if action:
            with Session(engine) as db:
                step = db.get(TestStep, step_id)
                if step is not None:
                    tc_id = step.test_case_id
                    step.action = action
                    step.expected_result = (request.form.get("expected_result") or "").strip()
                    db.commit()
                    flash("Test step updated.")
        return redirect(workspace_url("tests", f"tc-{tc_id}" if tc_id else None))

    @flask_app.post("/steps/<int:step_id>/move")
    def move_test_step(step_id: int):
        denied = require_permission("manage_tests")
        if denied:
            return denied
        direction = (request.form.get("direction") or "").strip().lower()
        tc_id = None
        with Session(engine) as db:
            step = db.get(TestStep, step_id)
            if step is not None:
                tc_id = step.test_case_id
                steps = list(
                    db.scalars(
                        select(TestStep)
                        .where(TestStep.test_case_id == step.test_case_id)
                        .order_by(TestStep.step_order, TestStep.id)
                    ).all()
                )
                idx = next((i for i, s in enumerate(steps) if s.id == step.id), -1)
                swap_idx = idx - 1 if direction == "up" else idx + 1
                if 0 <= idx < len(steps) and 0 <= swap_idx < len(steps):
                    steps[idx], steps[swap_idx] = steps[swap_idx], steps[idx]
                    for order, s in enumerate(steps, start=1):
                        s.step_order = order
                    db.commit()
                    flash("Step order updated.")
        return redirect(workspace_url("tests", f"tc-{tc_id}" if tc_id else None))

    @flask_app.post("/steps/<int:step_id>/delete")
    def delete_test_step(step_id: int):
        denied = require_permission("manage_tests")
        if denied:
            return denied
        tc_id = None
        with Session(engine) as db:
            step = db.get(TestStep, step_id)
            if step is not None:
                tc_id = step.test_case_id
                db.delete(step)
                db.flush()
                remaining = db.scalars(
                    select(TestStep)
                    .where(TestStep.test_case_id == tc_id)
                    .order_by(TestStep.step_order, TestStep.id)
                ).all()
                for order, s in enumerate(remaining, start=1):
                    s.step_order = order
                db.commit()
                flash("Test step deleted.")
        return redirect(workspace_url("tests", f"tc-{tc_id}" if tc_id else None))

    @flask_app.post("/projects/<int:project_id>/sprints")
    def create_sprint(project_id: int):
        denied = validate_record("manage_sprints")
        if denied:
            return denied
        name = (request.form.get("name") or "").strip()
        if name:
            with Session(engine) as db:
                project = db.get(Project, project_id)
                if project is not None:
                    sprint = Sprint(
                        project_id=project.id,
                        name=name,
                        goal=(request.form.get("goal") or "").strip(),
                        start_date=(request.form.get("start_date") or "").strip()[:20],
                        end_date=(request.form.get("end_date") or "").strip()[:20],
                        state="planned",
                    )
                    db.add(sprint)
                    db.commit()
                    flash("Sprint created.")
                    return redirect(workspace_url("sprints", f"sprint-{sprint.id}"))
        return redirect(workspace_url("sprints", f"project-{project_id}"))

    @flask_app.post("/sprints/<int:sprint_id>/edit")
    def edit_sprint(sprint_id: int):
        denied = validate_record("manage_sprints")
        if denied:
            return denied
        name = (request.form.get("name") or "").strip()
        if name:
            with Session(engine) as db:
                sprint = db.get(Sprint, sprint_id)
                if sprint is not None:
                    sprint.name = name
                    sprint.goal = (request.form.get("goal") or "").strip()
                    sprint.start_date = (request.form.get("start_date") or "").strip()[:20]
                    sprint.end_date = (request.form.get("end_date") or "").strip()[:20]
                    db.commit()
                    flash("Sprint updated.")
        return redirect(workspace_url("sprints", f"sprint-{sprint_id}"))

    @flask_app.post("/sprints/<int:sprint_id>/delete")
    def delete_sprint(sprint_id: int):
        denied = require_permission("manage_sprints")
        if denied:
            return denied
        project_id = None
        with Session(engine) as db:
            sprint = db.get(Sprint, sprint_id)
            if sprint is not None:
                project_id = sprint.project_id
                db.delete(sprint)
                db.commit()
                flash("Sprint deleted.")
        return redirect(workspace_url("sprints", f"project-{project_id}" if project_id else None))

    @flask_app.post("/sprints/<int:sprint_id>/requirements")
    def add_requirement_to_sprint(sprint_id: int):
        denied = require_permission("manage_sprints")
        if denied:
            return denied
        req_id_raw = (request.form.get("requirement_id") or "").strip()
        if req_id_raw.isdigit():
            req_id = int(req_id_raw)
            with Session(engine) as db:
                sprint = db.get(Sprint, sprint_id)
                req = db.get(Requirement, req_id)
                if (
                    sprint is not None
                    and req is not None
                    and req.epic.project_id == sprint.project_id
                ):
                    exists = db.scalar(
                        select(SprintRequirement).where(
                            SprintRequirement.sprint_id == sprint.id,
                            SprintRequirement.requirement_id == req.id,
                        )
                    )
                    if exists is None:
                        db.add(SprintRequirement(sprint_id=sprint.id, requirement_id=req.id))
                        db.commit()
                        flash(f"{req.code} added to {sprint.name}.")
        return redirect(workspace_url("sprints", f"sprint-{sprint_id}"))

    @flask_app.post("/sprints/<int:sprint_id>/requirements/<int:req_id>/remove")
    def remove_requirement_from_sprint(sprint_id: int, req_id: int):
        denied = require_permission("manage_sprints")
        if denied:
            return denied
        with Session(engine) as db:
            link = db.scalar(
                select(SprintRequirement).where(
                    SprintRequirement.sprint_id == sprint_id,
                    SprintRequirement.requirement_id == req_id,
                )
            )
            if link is not None:
                req_code = link.requirement.code
                sprint_name = link.sprint.name
                db.delete(link)
                db.commit()
                flash(f"{req_code} removed from {sprint_name}.")
        return redirect(workspace_url("sprints", f"sprint-{sprint_id}"))

    @flask_app.post("/sprints/<int:sprint_id>/state")
    def transition_sprint_state(sprint_id: int):
        denied = require_permission("manage_sprints")
        if denied:
            return denied
        target = (request.form.get("state") or "").strip().lower()
        with Session(engine) as db:
            sprint = db.get(Sprint, sprint_id)
            if sprint is None:
                return redirect(workspace_url("sprints"))
            if not can_transition_sprint(sprint.state, target):
                return (
                    f"Invalid sprint state transition: {sprint.state} -> {target}",
                    400,
                )
            sprint.state = target
            db.commit()
            flash(f"{sprint.name} moved to {target.upper()}.")
        return redirect(workspace_url("sprints", f"sprint-{sprint_id}"))

    @flask_app.get("/sprints/<int:sprint_id>/board")
    def sprint_board(sprint_id: int):
        with Session(engine) as db:
            sprint = db.get(Sprint, sprint_id)
            if sprint is None:
                return redirect(url_for("home"))
            project = sprint.project
            columns: dict[str, list[Requirement]] = {
                "waiting_for_tests": [],
                "failed": [],
                "verified": [],
            }
            latest_runs: dict[int, Optional[TestRun]] = {}
            test_statuses: dict[int, str] = {}
            req_statuses: dict[int, str] = {}

            for link in sprint.sprint_requirements:
                req = link.requirement
                _ = req.epic
                tc_statuses: list[str] = []
                for tc in req.tests:
                    _ = list(tc.steps)
                    for run in tc.runs:
                        _ = list(run.step_results)
                    latest = tc.runs[0] if tc.runs else None
                    tc_status = (
                        derive_test_status([sr.status for sr in latest.step_results])
                        if latest is not None
                        else "not_run"
                    )
                    latest_runs[tc.id] = latest
                    test_statuses[tc.id] = tc_status
                    tc_statuses.append(tc_status)
                status = derive_requirement_status(tc_statuses)
                req_statuses[req.id] = status
                columns[status].append(req)

            summary = derive_sprint_summary(list(req_statuses.values()))
            return render_template(
                "board.html",
                project=project,
                sprint=sprint,
                columns=columns,
                summary=summary,
                latest_runs=latest_runs,
                test_statuses=test_statuses,
                req_statuses=req_statuses,
                auth_enabled=auth_enabled,
                current_user=session.get("user_email") or "local@okan.edu.tr",
                current_role=get_effective_role(),
                can_switch_role=user_can_switch_role(),
                perms=current_permissions(),
            )

    @flask_app.post("/tests/<int:test_id>/runs")
    def start_test_run(test_id: int):
        denied = validate_record("run_tests")
        if denied:
            return denied
        with Session(engine) as db:
            tc = db.get(TestCase, test_id)
            if tc is not None:
                run = TestRun(
                    test_case_id=tc.id,
                    executed_by=session.get("user_email") or "qa-member",
                    started_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                    status="not_run",
                    notes=(request.form.get("notes") or "").strip(),
                )
                db.add(run)
                db.flush()
                for idx, step in enumerate(tc.steps, start=1):
                    db.add(
                        StepResult(
                            test_run_id=run.id,
                            test_step_id=step.id,
                            step_order=idx,
                            action=step.action,
                            expected_result=step.expected_result,
                            status="not_run",
                        )
                    )
                fill_demo_notes(run)
                db.commit()
                flash(f"Started run #{run.id} for {tc.code}.")
        fallback = workspace_url("runs", f"tc-{test_id}")
        return redirect(safe_redirect_target(request.form.get("next"), fallback))

    @flask_app.post("/runs/<int:run_id>/edit")
    def edit_run(run_id: int):
        denied = validate_record("run_tests")
        if denied:
            return denied
        with Session(engine) as db:
            run = db.get(TestRun, run_id)
            if run is not None:
                run.notes = request.form.get("notes", "").strip()
                db.commit()
                flash("Run notes saved.")
        return redirect(workspace_url("runs", f"run-{run_id}"))

    @flask_app.post("/runs/<int:run_id>/delete")
    def delete_run(run_id: int):
        denied = require_permission("run_tests")
        if denied:
            return denied
        anchor = None
        with Session(engine) as db:
            run = db.get(TestRun, run_id)
            if run is not None:
                anchor = f"tc-{run.test_case_id}"
                db.delete(run)
                db.commit()
                flash("Test run deleted.")
        return redirect(workspace_url("runs", anchor))

    @flask_app.post("/step-results/<int:result_id>")
    def update_step_result(result_id: int):
        denied = validate_record("run_tests")
        if denied:
            return denied
        new_status = normalize_step_status(request.form.get("status"))
        actual_result = (request.form.get("actual_result") or "").strip()
        anchor = None
        with Session(engine) as db:
            sr = db.get(StepResult, result_id)
            if sr is not None:
                run = sr.test_run
                anchor = f"run-{run.id}"
                if request.form.get("note_only") == "1":
                    sr.actual_result = actual_result
                    db.commit()
                    flash("Step note saved.")
                else:
                    if "actual_result" not in request.form:
                        actual_result = sr.actual_result
                    samples = DEMO_NOTES.get(sr.action)
                    if (samples and run.test_case.code in DEMO_RUN_NOTES
                            and run.test_case.requirement.epic.project.name == DEMO_NAME
                            and actual_result == samples[sr.status]):
                        actual_result = samples[new_status]
                    sr.status = new_status
                    sr.actual_result = actual_result
                    run.status = derive_test_status([item.status for item in run.step_results])
                    db.commit()
                    if new_status == "not_run":
                        flash("Step reset. Choose Pass or Fail again.")
                    else:
                        flash(
                            f"Step {sr.step_order} marked {new_status.upper()} — test is {run.status.upper()}."
                        )
        fallback = workspace_url("runs", anchor)
        return redirect(safe_redirect_target(request.form.get("next"), fallback))

    @flask_app.post("/demo/seed")
    def seed_demo_data():
        denied = require_permission("manage_demo")
        if denied:
            return denied
        with Session(engine) as db:
            existing = db.scalar(select(Project).where(Project.name == DEMO_NAME))
            if existing is not None:
                # Loading child collections can otherwise flush earlier title edits.
                with db.no_autoflush:
                    refresh_demo_data(existing)
                changed = [item for item in db.dirty if db.is_modified(item)]
                if changed:
                    db.commit()
                    if any(isinstance(item, (Epic, Requirement, TestCase)) for item in changed):
                        flash("Demo titles updated. Test history preserved.")
                    else:
                        flash("Demo notes updated. Test history preserved.")
                else:
                    flash("Demo project is already loaded.")
                return redirect(url_for("home", _anchor=f"project-{existing.id}"))

            project = Project(**DEMO_FIELDS["project"])
            db.add(project)
            db.flush()

            ep_auth = Epic(
                project_id=project.id,
                priority="critical",
                **DEMO_FIELDS["epic"],
            )
            ep_course = Epic(
                project_id=project.id,
                title=DEMO_TITLES["Course Registration"],
                description="Students can check the number of available seats before they try to enroll in a course.",
                priority="high",
                priority_rank=2,
            )
            db.add_all([ep_auth, ep_course])
            db.flush()

            req1 = Requirement(
                epic_id=ep_auth.id,
                priority="critical",
                **DEMO_FIELDS["requirement"],
            )
            req2 = Requirement(
                epic_id=ep_auth.id,
                code="REQ-02",
                title=DEMO_TITLES["Reset forgotten password"],
                description="Old password reset links should stop working after 15 minutes.",
                acceptance_criteria="- The portal displays an expiration message after 15 minutes.\n- Saving a new password with the expired link leaves the current password unchanged.",
                priority="high",
            )
            req3 = Requirement(
                epic_id=ep_course.id,
                code="REQ-03",
                title=DEMO_TITLES["Stop signup when class is full"],
                description="Students cannot join a course if there are no free seats left.",
                acceptance_criteria="- The portal displays a course-full warning.\n- The student remains unenrolled and the seat count stays at zero.",
                priority="medium",
            )
            db.add_all([req1, req2, req3])
            db.flush()

            tc1 = TestCase(
                requirement_id=req1.id,
                **DEMO_FIELDS["test"],
            )
            tc2 = TestCase(
                requirement_id=req2.id,
                code="TC-02",
                title=DEMO_TITLES["Old password reset link"],
                preconditions="Reset link is older than 15 minutes",
                description="Check that the portal explains why the link expired and keeps the current password unchanged.",
            )
            tc3 = TestCase(
                requirement_id=req3.id,
                code="TC-03",
                title=DEMO_TITLES["Try to join a full course"],
                preconditions="Class has 0 free seats",
                description="Check the seat count before enrollment, then confirm that the course stays off the student’s schedule.",
            )
            db.add_all([tc1, tc2, tc3])
            db.flush()

            s1a = TestStep(
                test_case_id=tc1.id,
                step_order=1,
                **DEMO_FIELDS["step"],
            )
            s1b = TestStep(
                test_case_id=tc1.id,
                step_order=2,
                **DEMO_FIELDS["second_step"],
            )
            s2a = TestStep(
                test_case_id=tc2.id,
                step_order=1,
                action="Open the old reset link",
                expected_result="Page shows link expired message",
            )
            s2b = TestStep(
                test_case_id=tc2.id,
                step_order=2,
                action="Enter a new password and click Save",
                expected_result="The portal rejects the request and keeps the current password unchanged.",
            )
            s3a = TestStep(
                test_case_id=tc3.id,
                step_order=1,
                action="Select the full course",
                expected_result="Shows 0 seats left",
            )
            s3b = TestStep(
                test_case_id=tc3.id,
                step_order=2,
                action="Click the Join Course button",
                expected_result="The portal explains that the course is full and leaves the student’s schedule unchanged.",
            )
            db.add_all([s1a, s1b, s2a, s2b, s3a, s3b])
            db.flush()

            now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            executor = session.get("user_email") or "qa@okan.edu.tr"

            run_pass = TestRun(
                test_case_id=tc1.id,
                executed_by=executor,
                started_at=now_str,
                status="passed",
            )
            run_fail = TestRun(
                test_case_id=tc2.id,
                executed_by=executor,
                started_at=now_str,
                status="failed",
            )
            db.add_all([run_pass, run_fail])
            db.flush()

            db.add_all(
                [
                    StepResult(
                        test_run_id=run_pass.id,
                        test_step_id=s1a.id,
                        step_order=1,
                        action=s1a.action,
                        expected_result=s1a.expected_result,
                        status="passed",
                    ),
                    StepResult(
                        test_run_id=run_pass.id,
                        test_step_id=s1b.id,
                        step_order=2,
                        action=s1b.action,
                        expected_result=s1b.expected_result,
                        status="passed",
                    ),
                    StepResult(
                        test_run_id=run_fail.id,
                        test_step_id=s2a.id,
                        step_order=1,
                        action=s2a.action,
                        expected_result=s2a.expected_result,
                        status="passed",
                    ),
                    StepResult(
                        test_run_id=run_fail.id,
                        test_step_id=s2b.id,
                        step_order=2,
                        action=s2b.action,
                        expected_result=s2b.expected_result,
                        status="failed",
                    ),
                ]
            )

            fill_demo_notes(run_pass)
            fill_demo_notes(run_fail)
            sprint = Sprint(
                project_id=project.id,
                state="active",
                **DEMO_FIELDS["sprint"],
            )
            db.add(sprint)
            db.flush()
            db.add_all(
                [
                    SprintRequirement(sprint_id=sprint.id, requirement_id=req1.id),
                    SprintRequirement(sprint_id=sprint.id, requirement_id=req2.id),
                    SprintRequirement(sprint_id=sprint.id, requirement_id=req3.id),
                ]
            )
            db.commit()
            project_id = project.id
            flash("Sample demo project loaded with active sprint and live test runs.")
        return redirect(url_for("home", _anchor=f"project-{project_id}"))

    @flask_app.post("/demo/reset")
    def reset_workspace():
        denied = require_permission("manage_demo")
        if denied:
            return denied
        with Session(engine) as db:
            for project in db.scalars(select(Project)).all():
                db.delete(project)
            db.commit()
        flash("All workspace data cleared.")
        return redirect(url_for("home"))

    return flask_app


app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    app.run(host="127.0.0.1", port=port)
