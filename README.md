# Requirements, Sprints & Tests Tracker

Okan University **CENG413 Term Project** — **Group 34**

- **Team Members:**
  - Yaren Yilmaz (`220212028`) — `yyilmaz8@stu.okan.edu.tr`
  - Mahmut Caner Arslan (`230212060`) — `maharslan@stu.okan.edu.tr`
- **Live VibeHub URL:** https://ceng413-230212060-220212028.okan-uni.atptech.services/
- **Stack:** Python 3.12 · Flask 3.1.3 · SQLAlchemy 2 · PostgreSQL 16 (psycopg3) · Gunicorn · Jinja2

---

## Overview & Architecture

A stateless, server-rendered web application connecting **Projects → Prioritized Epics → Functional Requirements → Test Cases & Ordered Steps → Sprints → Test Runs → Live Sprint Board**, secured with Role-Based Access Control (`PM`, `BA`, `QA`) and automated DevSecOps gates.

| File | Purpose |
| --- | --- |
| `app.py` | Flask application factory, SQLAlchemy 2 ORM models, team login guard, RBAC (`403 Forbidden`) enforcement, health probes (`/healthz`, `/readyz`), demo seed/reset endpoints, and all CRUD / execution / board routes. |
| `logic.py` | Pure business logic module for derived statuses (`derive_test_status`, `derive_requirement_status`, `derive_sprint_summary`), sprint lifecycle rules (`can_transition_sprint`), and RBAC permissions (`can_perform`). |
| `templates/index.html` | Shared navigation for Projects, Epics, Requirements, Test Cases, Sprints and Test Runs. Open each section with `/?page=projects`, `epics`, `requirements`, `tests`, `sprints` or `runs` as the page parameter. |
| `templates/board.html` | 3-column **Live Sprint Board** (`Waiting for tests` · `Failed` · `Verified`) with live KPI summary and direct step-by-step QA execution. |
| `templates/login.html` | Team sign-in screen enforced whenever `APP_USERS` is configured. |
| `templates/_icons.html` | Shared inline SVG icon macro (zero external CDN dependencies). |
| `templates/_widget.html` | Floating utility widget (Dark/Light theme, EN/TR language switch, demo data seed/reset), styled confirmation modals, role permissions (`?`) modal, and stacked auto-dismiss toast notifications. |
| `tests/test_logic.py` | Unit tests covering all 5 mandatory status derivation rules, sprint transition validation, and the RBAC permission matrix. |
| `tests/test_app.py` | End-to-end integration tests covering all 24 functional requirements, login guard, HTTP `403` RBAC checks, multi-worker session consistency, demo seed/reset, and the full Live Sprint Board flow. |
| `Dockerfile` | Multi-stage build (`python:3.12-slim-bookworm`), patched OS packages, non-root `USER 65532`, `EXPOSE 8080`, `/healthz` `HEALTHCHECK`, Gunicorn `--preload` with 20s graceful shutdown. |
| `pipeline.sh` & `.github/workflows/ci.yml` | Automated lint (`ruff`), tests (`pytest --cov`), SAST (`bandit`), SCA (`pip-audit`), and Dockerfile/secret policy checks. |

---

## Implemented Features (24 / 24 + RBAC Bonus)

1. **Project & Epic (`FR-01` – `FR-04`):** Create, edit, archive/restore, and delete projects; create, edit, prioritize (rank + severity), and delete epics.
2. **Requirements (`FR-05` – `FR-08`):** Create/edit/delete functional requirements with auto-incrementing codes, descriptions, and acceptance criteria; filter by search query, epic, and priority; view linked test counts.
3. **Test Cases (`FR-09` – `FR-13`):** Create/edit/delete test cases linked to requirements; add/edit/delete ordered test steps; reorder steps (`↑`/`↓`); clone test cases with all ordered steps.
4. **Sprints (`FR-14` – `FR-17`):** Create/edit/delete sprints with goals and dates; assign and remove requirements without deleting backlog items; enforce lifecycle transitions (`planned → active → completed → archived`).
5. **Execution & Live Status (`FR-18` – `FR-24`):** Start test runs, record step results (`passed`, `failed`, `not_run`) with notes; automatically derive test, requirement, and sprint statuses; 3-column Live Sprint Board; full per-test execution history. PM and QA can edit run notes and historical step results or delete a run with confirmation. The latest remaining run determines board status.
6. **Role-Based Access Control (Bonus):** Enforces 3 project roles (`PM`, `BA`, `QA`) both in the UI and at the backend route level with HTTP `403 Forbidden`:
   - **PM:** Full project, epic, requirement, test, sprint, and workspace management.
   - **BA:** Manages epics and functional requirements; restricted from project/sprint deletion and test execution (`403`).
   - **QA:** Manages test cases/steps and executes test runs; restricted from editing/deleting projects, epics, requirements, or sprints (`403`).
   - **Authorized Role Switcher:** Users listed in `ROLE_SWITCH_USERS` (or configured with `:admin` in `APP_USERS`) can switch between `PM`, `BA`, and `QA` live from the Active Session panel while non-authorized users receive `403 Forbidden`.

### Core Derivation Rules (`logic.py`)

| Condition | Derived Status |
| --- | --- |
| Any step of a test failed | Test: **Failed** |
| All steps of a test passed | Test: **Passed** |
| All linked tests of a requirement passed | Requirement: **Verified** |
| Any linked test of a requirement failed | Requirement: **Failed** |
| No tests or some tests not run yet | Requirement: **Waiting for tests** |

---

## Local Setup & Run

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install pytest ruff bandit pip-audit
```

Run locally with SQLite (zero config required):

```bash
PORT=8080 .venv/bin/python app.py
```

Or with Gunicorn (Linux / container runtime):

```bash
PORT=8080 .venv/bin/gunicorn --preload --bind 0.0.0.0:8080 --workers 2 --threads 2 --graceful-timeout 20 app:app
```

Open `http://127.0.0.1:8080`. Health endpoints:
- `GET /healthz` → `200 {"status": "ok"}`
- `GET /readyz` → `200 {"database": "ok", "status": "ready"}`

Run all checks locally:

```bash
./pipeline.sh
```

---

## Environment Variables

All configuration is injected via environment variables — no secrets are stored in code or the container image.

| Variable | Required | Description |
| --- | --- | --- |
| `DATABASE_URL` | Optional | PostgreSQL connection URL (provided automatically by VibeHub's linked PostgreSQL component). Falls back to local `sqlite:///./app.db`. |
| `APP_USERS` | Optional | Comma-separated team accounts (`email:password:role,...` where `role` is `pm`, `ba`, `qa`, or `admin`). When omitted locally, login is skipped for local development. |
| `ROLE_SWITCH_USERS` | Optional | Comma-separated emails authorized to switch between `PM`, `BA`, and `QA` roles from the Active Session card without signing out. |
| `SECRET_KEY` | Recommended | Flask session signing secret (configured as a Secret in VibeHub). Falls back to a deterministic worker-consistent key if unset. |
| `PORT` | Optional | HTTP listen port (default `8080`). |

---

## VibeHub Deployment & DevSecOps

1. Push commits to `main` on GitHub — GitHub Actions (`CI & DevSecOps Checks`) runs `ruff`, `pytest --cov` (37/37), `bandit`, `pip-audit`, and Dockerfile policy checks.
2. Trigger a VibeHub build for `app-230212060-web`: runs `clone`, `secret-scan`, `sast`, `sca`, `build`, `image-push`, `image-scan`, `sbom`, and `build-gate`.
3. Confirm `gate.passed == true` with **0 Critical / 0 High / 0 Medium** findings.
4. Deploy the built image to VibeHub and verify `/healthz`, `/readyz`, non-root `UID 65532`, PostgreSQL connectivity, and `1/1 running` status.

---

## Live Demo Walkthrough

1. Sign in with a team account and inspect the left **System Services / Runtime & Security** panel (`/healthz`, `/readyz`, PostgreSQL, `UID 65532`, GitHub CI).
2. Create a new **Project**, add a prioritized **Epic**, add a **Requirement** (`REQ-01`) with acceptance criteria, and add a linked **Test Case** (`TC-01`) with 2 ordered steps.
3. Create **Sprint 1**, assign `REQ-01`, click **Start Sprint** (`PLANNED → ACTIVE`), and open **Live Board**.
4. Confirm `REQ-01` starts in **Waiting for tests**. Click **▶ Run** on `TC-01` and pass both steps → card moves immediately to **Verified** (`100%`).
5. Start a second run and click **✗ Fail** on one step → card immediately moves to **Failed** (`0%`), and **Execution History** preserves both runs with timestamps and notes.
6. Switch the active role to **`QA`** (or sign in as a `QA` account) and open the **`?`** permissions dialog to demonstrate RBAC (`QA` can execute tests, while requirement/project deletion is restricted with HTTP `403 Forbidden`).

---

## AI Use Log

| Tool | Task | What We Changed / Reviewed | Mistakes Caught & Fixed |
| --- | --- | --- | --- |
| Antigravity AI Assistant | Architecture design & incremental Flask + SQLAlchemy 2 implementation | Selected a stateless, server-rendered Flask + Jinja2 architecture (`app.py`, `logic.py`, modular templates) with clean separation between business logic and HTTP routes; reviewed every route, model, and template before each commit. | Early local SQLite runs encountered missing-column errors after model updates; resolved by adopting additive tables and PostgreSQL `pg_advisory_lock` initialization on startup. |
| Antigravity AI Assistant | Container hardening & DevSecOps pipeline setup | Reviewed VibeHub `sca`, `sast`, and `image-scan` outputs alongside GitHub Actions (`ruff`, `bandit`, `pip-audit`) after each build. | Base `python:3.12-slim-bookworm` reported 6 High / 15 Medium OS & `pip` CVEs, `Flask==3.1.0` flagged 2 SCA CVEs, and `Bandit 1.9.3` flagged `pass_rate` as a `B105` false positive; resolved by patching runtime OS packages, removing `pip` from the runtime image, pinning `Flask==3.1.3`, and renaming the metric to `verification_rate` (0 findings across all scanners). |
| Antigravity AI Assistant | Production session & concurrency debugging on VibeHub | Investigated intermittent session drops and a startup pod restart (`exit_code: 3`) during live multi-worker testing. | Identified that Gunicorn workers generated separate random session keys when `SECRET_KEY` was unset and raced on `Base.metadata.create_all`; fixed via worker-consistent key derivation (`resolve_secret_key`), Gunicorn `--preload`, and PostgreSQL advisory locking. |
| Antigravity AI Assistant | Core derivation engine, RBAC, and automated test suite | Verified all 5 status derivation rules, sprint transition constraints, and `PM`/`BA`/`QA` HTTP `403` enforcement across 37 unit and integration tests. | Caught an unread flash-message regression in `test_fr02_edit_project`, a Python 3.12 `ruff UP017` target mismatch in CI, and a literal-substring overlap in `test_delete_project_cascades_cleanly`; all fixed and verified green in CI. |
