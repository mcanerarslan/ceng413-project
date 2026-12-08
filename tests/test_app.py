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
