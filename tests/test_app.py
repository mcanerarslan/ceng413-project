"""Tests for CENG413 Requirements, Sprints & Tests Tracker."""
from __future__ import annotations

import pytest

from app import create_app


@pytest.fixture()
def client():
    test_app = create_app("sqlite:///:memory:")
    test_app.config["TESTING"] = True
    yield test_app.test_client()
    test_app.extensions["engine"].dispose()


def test_health_and_ready_probes(client):
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200
    assert client.get("/").status_code == 200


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
