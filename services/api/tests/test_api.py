"""API ownership and processing idempotency integration checks."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.limits import upload_rate_limit
from app.main import app

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


@pytest.fixture
def client() -> Iterator[TestClient]:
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


def test_correction_verification_and_exports(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from workers.tasks import process_musicxml

    monkeypatch.setattr(process_musicxml, "apply_async", lambda *args, **kwargs: None)
    token, _ = register(client, "corrections@example.com")
    auth = {"Authorization": f"Bearer {token}"}
    project = client.post("/api/v1/projects", json={"name": "Correct me"}, headers=auth).json()
    fixture = Path(__file__).resolve().parents[3] / "golden" / "musicxml" / "g01_c_major_scale_satb.musicxml"
    with fixture.open("rb") as stream:
        uploaded = client.post(
            f"/api/v1/projects/{project['id']}/uploads",
            headers=auth,
            files={"file": (fixture.name, stream, "application/xml")},
        )
    job = client.post(
        f"/api/v1/projects/{project['id']}/process",
        headers=auth,
        json={"file_id": uploaded.json()["id"], "tonic": "C", "mode": "major"},
    ).json()
    process_musicxml.apply(
        args=[
            job["job_id"],
            {"file_id": uploaded.json()["id"], "tonic": "C", "mode": "major", "solfa_profile": "curwen_la_minor_v1"},
        ],
        throw=True,
    )
    revision = client.get(f"/api/v1/projects/{project['id']}/revisions/1", headers=auth).json()
    first_event = next(
        event for measure in revision["score"]["measures"] for event in measure["events"] if event["kind"] == "note"
    )
    corrected = client.post(
        f"/api/v1/projects/{project['id']}/corrections",
        headers=auth,
        json={
            "corrections": [
                {"event_id": first_event["event_id"], "step": "D", "alter": 0, "octave": first_event["pitch"]["octave"]}
            ]
        },
    )
    assert corrected.status_code == 201, corrected.text
    assert corrected.json()["number"] == 2 and corrected.json()["parent_revision"] == 1
    repeated = client.post(
        f"/api/v1/projects/{project['id']}/corrections",
        headers=auth,
        json={
            "corrections": [
                {"event_id": first_event["event_id"], "step": "D", "alter": 0, "octave": first_event["pitch"]["octave"]}
            ]
        },
    )
    assert repeated.json()["duplicate"] is True and repeated.json()["number"] == 2
    verified = client.post(f"/api/v1/projects/{project['id']}/verify", headers=auth)
    assert verified.status_code == 200 and "recompute" in verified.json()["checks"]
    for export_format, content_type in (("json", "application/json"), ("csv", "text/csv"), ("html", "text/html")):
        response = client.post(
            f"/api/v1/projects/{project['id']}/exports", headers=auth, json={"format": export_format}
        )
        assert response.status_code == 200 and response.headers["content-type"].startswith(content_type)
    assert (
        client.post(f"/api/v1/projects/{project['id']}/exports", headers=auth, json={"format": "pdf"}).status_code
        == 501
    )


def test_retention_cleanup_removes_old_project_and_storage(client: TestClient) -> None:
    from datetime import UTC, datetime, timedelta

    from workers.tasks import cleanup_expired_projects

    from app.config import settings
    from app.db import SessionLocal
    from app.models import Project, Upload, User
    from app.storage import storage

    token, _ = register(client, "retention@example.com")
    auth = {"Authorization": f"Bearer {token}"}
    project_response = client.post("/api/v1/projects", json={"name": "Old"}, headers=auth).json()
    with SessionLocal() as db:
        project = db.get(Project, project_response["id"])
        assert project is not None
        project.last_accessed_at = datetime.now(UTC) - timedelta(days=31)
        user_id = project.owner_id
        db.commit()
        key = storage.put(project.id, "old.xml", b"test")
        db.add(
            Upload(
                project_id=project.id,
                filename="old.xml",
                storage_key=key,
                sha256="0" * 64,
                content_type="application/xml",
                size_bytes=4,
            )
        )
        db.commit()
    result = cleanup_expired_projects.apply().get()
    assert result["deleted_projects"] == 1
    with SessionLocal() as db:
        assert db.get(Project, project_response["id"]) is None
        assert db.get(User, user_id) is not None
    assert not (Path(settings.storage_root).resolve() / key).exists()
