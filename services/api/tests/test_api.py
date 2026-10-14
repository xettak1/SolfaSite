"""API ownership and processing idempotency integration checks."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.limits import upload_rate_limit
from app.main import app

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


@pytest.fixture
def client():
    app.dependency_overrides[upload_rate_limit] = lambda: None
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def register(client: TestClient, email: str) -> tuple[str, str]:
    response = client.post("/api/v1/auth/register", json={"email": email, "password": "correct-horse-battery"})
    assert response.status_code == 201, response.text
    assert response.json()["request_id"]
    return response.json()["access_token"], response.headers["x-request-id"]


def test_project_ownership_and_request_id(client: TestClient) -> None:
    owner_token, _ = register(client, "owner@example.com")
    other_token, _ = register(client, "other@example.com")
    project = client.post(
        "/api/v1/projects", json={"name": "My score"}, headers={"Authorization": f"Bearer {owner_token}"}
    )
    assert project.status_code == 201
    project_id = project.json()["id"]
    denied = client.get(f"/api/v1/projects/{project_id}", headers={"Authorization": f"Bearer {other_token}"})
    assert denied.status_code == 404
    assert denied.json()["error"]["request_id"] == denied.headers["x-request-id"]


def test_musicxml_process_is_idempotent_and_creates_one_revision(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workers.tasks import process_musicxml

    monkeypatch.setattr(process_musicxml, "apply_async", lambda *args, **kwargs: None)
    token, _ = register(client, "music@example.com")
    auth = {"Authorization": f"Bearer {token}"}
    project = client.post("/api/v1/projects", json={"name": "Scale"}, headers=auth).json()
    fixture = Path(__file__).resolve().parents[3] / "golden" / "musicxml" / "g01_c_major_scale_satb.musicxml"
    with fixture.open("rb") as stream:
        uploaded = client.post(
            f"/api/v1/projects/{project['id']}/uploads",
            headers=auth,
            files={"file": (fixture.name, stream, "application/xml")},
        )
    assert uploaded.status_code == 201
    request = {"file_id": uploaded.json()["id"], "tonic": "C", "mode": "major"}
    first = client.post(f"/api/v1/projects/{project['id']}/process", json=request, headers=auth)
    second = client.post(f"/api/v1/projects/{project['id']}/process", json=request, headers=auth)
    assert first.status_code == second.status_code == 202
    assert first.json()["job_id"] == second.json()["job_id"]

    job_id = first.json()["job_id"]
    options = {**request, "solfa_profile": "curwen_la_minor_v1"}
    process_musicxml.apply(args=[job_id, options], throw=True)
    process_musicxml.apply(args=[job_id, options], throw=True)

    result = client.get(f"/api/v1/projects/{project['id']}/revisions/1", headers=auth)
    assert result.status_code == 200
    assert result.json()["tonic"] == "C"
    assert client.get(f"/api/v1/projects/{project['id']}", headers=auth).json()["revisions"] == 1
