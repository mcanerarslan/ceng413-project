# Requirements, Sprints & Tests Tracker

Okan University **CENG413 Term Project** — **Group 34**

- **Team Members:**
  - Mahmut Caner Arslan (`230212060`) — `maharslan@stu.okan.edu.tr`
  - Yaren Yilmaz (`220212028`) — `yyilmaz8@stu.okan.edu.tr`
- **Live VibeHub URL:** https://ceng413-230212060-220212028.okan-uni.atptech.services/
- **Stack:** Python 3.12 · Flask 3.1.3 · SQLAlchemy 2 · PostgreSQL 16 (psycopg3) · Gunicorn · Jinja2

---

## Overview & Architecture

A stateless, server-rendered web application connecting **Projects → Epics → Functional Requirements → Test Cases & Ordered Steps → Sprints → Test Runs → Live Sprint Board**.

| File | Purpose |
| --- | --- |
| `app.py` | Flask application factory, SQLAlchemy 2 ORM models, team login guard, health probes (`/healthz`, `/readyz`), and all CRUD / execution / board routes. |
| `logic.py` | Pure business logic module for derived statuses (`derive_test_status`, `derive_requirement_status`, `derive_sprint_summary`) and sprint lifecycle rules (`can_transition_sprint`). |
| `templates/index.html` | Main workspace view: projects, prioritized epics, filterable requirements, linked test cases, ordered steps, inline test runs, sprint management, and execution history. |
| `templates/board.html` | 3-column **Live Sprint Board** (`Waiting for tests` · `Failed` · `Verified`) with live KPI summary and direct step-by-step execution. |
| `templates/login.html` | Minimalist team sign-in screen when `APP_USERS` is configured. |
| `tests/test_logic.py` | Unit tests covering all 5 mandatory status derivation rules and sprint transition validation. |
| `tests/test_app.py` | End-to-end integration tests covering all 24 features, auth guard, multi-worker session consistency, and the full demo workflow. |
| `Dockerfile` | Multi-stage build (`python:3.12-slim-bookworm`), patched OS packages, non-root `USER 65532`, `EXPOSE 8080`, `/healthz` `HEALTHCHECK`, Gunicorn `--preload` with 20s graceful shutdown. |
| `pipeline.sh` & `.github/workflows/ci.yml` | Automated lint (`ruff`), tests (`pytest`), SAST (`bandit`), SCA (`pip-audit`), and Dockerfile/secret policy checks. |

---

## Implemented Features (24 / 24)

1. **Project & Epic (`FR-01` – `FR-04`):** Create, edit, archive/restore projects; create, edit, prioritize (rank + severity), and delete epics.
2. **Requirements (`FR-05` – `FR-08`):** Create/edit/delete functional requirements with codes, descriptions, and acceptance criteria; filter by search query, epic, and priority; view linked test counts.
3. **Test Cases (`FR-09` – `FR-13`):** Create/edit/delete test cases linked to requirements; add/edit/delete ordered test steps; reorder steps (`↑`/`↓`); clone test cases with all ordered steps.
4. **Sprints (`FR-14` – `FR-17`):** Create/edit/delete sprints with goals and dates; assign and remove requirements without deleting backlog items; enforce lifecycle transitions (`planned → active → completed → archived`).
5. **Execution & Live Status (`FR-18` – `FR-24`):** Start test runs, record step results (`passed`, `failed`, `not_run`) with notes; automatically derive test, requirement, and sprint statuses; 3-column Live Sprint Board; full per-test execution history.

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
pip install pytest ruff
```

Run locally with SQLite (zero config required):

```bash
PORT=8080 .venv/bin/gunicorn --preload --bind 127.0.0.1:8080 --workers 2 --threads 2 --graceful-timeout 20 app:app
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
| `APP_USERS` | Optional | Comma-separated team accounts (`email:password:role,...`). When omitted locally, login is skipped for frictionless development. |
| `SECRET_KEY` | Recommended | Flask session signing secret (configured as a Secret in VibeHub). Falls back to a deterministic worker-consistent key if unset. |
| `PORT` | Optional | HTTP listen port (default `8080`). |

---

## VibeHub Deployment & DevSecOps

1. Push commits to `main` on GitHub.
2. Trigger a VibeHub build for `app-230212060-web`: runs `clone`, `secret-scan`, `sast`, `sca`, `build`, `image-push`, `image-scan`, `sbom`, and `build-gate`.
3. Confirm `gate.passed == true` with **0 Critical / 0 High / 0 Medium** findings.
4. Deploy the built image to VibeHub and verify `/healthz`, `/readyz`, and `1/1 running` status.

---

## Live Demo Walkthrough

1. Sign in with a team account and create a new **Project** (e.g., `Campus Portal`).
2. Add a prioritized **Epic** (e.g., `User Authentication`, Priority `Critical`, Rank `1`).
3. Add a **Requirement** (`REQ-01`) with acceptance criteria and a linked **Test Case** (`TC-01`) containing 2 ordered steps.
4. Create **Sprint 1**, assign `REQ-01` to the sprint, click **Start Sprint** (`PLANNED → ACTIVE`), and open **Live Board**.
5. Confirm `REQ-01` starts in **Waiting for tests**. Click **▶ Run** on `TC-01` and pass both steps → card moves immediately to **Verified** (`100%`).
6. Start a second run and click **✗ Fail** on one step → card immediately moves to **Failed** (`0%`), and **Execution History** preserves both runs with timestamps and notes.

---

## AI Use Log

| Tool | Task | What We Changed / Reviewed | Mistakes Caught & Fixed |
| --- | --- | --- | --- |
| Antigravity AI Assistant | Initial architecture simplification & incremental Flask + SQLAlchemy implementation | Rejected an overly complex single-page JS prototype and rebuilt a minimal, server-rendered Flask + Jinja2 app (`app.py`, `logic.py`, 3 templates) so every line can be explained in the demo. | Early SQLite runs hit missing-column errors after schema updates; we cleaned local DB state and switched to additive tables plus `pg_advisory_lock` on PostgreSQL boot. |
| Antigravity AI Assistant | Container hardening & DevSecOps scans | Reviewed VibeHub `sca` and `image-scan` findings after builds and verified every package version and Dockerfile instruction. | Initial `python:3.12-slim-bookworm` image had 6 High / 15 Medium OS & `pip` CVEs, and `Flask==3.1.0` flagged 2 SCA CVEs; fixed by upgrading base OS packages, removing `pip` from runtime, and pinning `Flask==3.1.3` (0 findings). |
| Antigravity AI Assistant | Production debugging on VibeHub | Investigated live random logouts and pod restart (`exit_code: 3`) reported during live testing. | Discovered `secrets.token_hex(32)` ran per Gunicorn worker when `SECRET_KEY` was unset, causing cross-worker session invalidation and concurrent `create_all` races; fixed via deterministic fallback `resolve_secret_key`, Gunicorn `--preload`, and PostgreSQL advisory locking. |
| Antigravity AI Assistant | Core derivation engine & unit/integration test suite | Reviewed all 5 core derivation rules in `logic.py` and verified edge cases (empty tests, partial runs, invalid sprint transitions, full demo board flow). | Caught a flash-message test regression where an unread flash leaked an old project name and fixed an ASCII bytes literal issue in `tests/test_app.py`. |
