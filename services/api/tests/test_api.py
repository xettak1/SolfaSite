"""API ownership and processing idempotency integration checks."""

from __future__ import annotations

import io
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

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


def test_browser_upload_client_is_served_by_api(client: TestClient) -> None:
    page = client.get("/")
    script = client.get("/app.js")
    styles = client.get("/styles.css")
    assert page.status_code == script.status_code == styles.status_code == 200
    assert 'id="upload-form"' in page.text
    assert ".pdf" in page.text and "Human review required." in page.text
    assert "process-error" in script.text


def make_pdf(page_count: int = 1) -> bytes:
    pages = [Image.new("RGB", (500, 700), "white") for _ in range(page_count)]
    stream = io.BytesIO()
    pages[0].save(stream, format="PDF", save_all=True, append_images=pages[1:])
    return stream.getvalue()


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


def test_project_library_search_sort_revision_filter_and_counts(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workers.tasks import process_musicxml

    monkeypatch.setattr(process_musicxml, "apply_async", lambda *args, **kwargs: None)
    token, _ = register(client, "library@example.com")
    auth = {"Authorization": f"Bearer {token}"}
    alpha = client.post("/api/v1/projects", json={"name": "Alpha hymn"}, headers=auth).json()
    client.post("/api/v1/projects", json={"name": "Choir practice"}, headers=auth)
    client.post("/api/v1/projects", json={"name": "Evening hymn"}, headers=auth)

    fixture = Path(__file__).resolve().parents[3] / "golden" / "musicxml" / "g01_c_major_scale_satb.musicxml"
    with fixture.open("rb") as stream:
        uploaded = client.post(
            f"/api/v1/projects/{alpha['id']}/uploads",
            headers=auth,
            files={"file": (fixture.name, stream, "application/xml")},
        )
    job = client.post(
        f"/api/v1/projects/{alpha['id']}/process",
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

    all_projects = client.get("/api/v1/projects?limit=10&sort=name", headers=auth).json()
    assert all_projects["total"] == 3
    assert [item["name"] for item in all_projects["items"]] == ["Alpha hymn", "Choir practice", "Evening hymn"]
    assert all_projects["items"][0]["revision_count"] == 1

    matching = client.get("/api/v1/projects?q=Hymn&sort=name", headers=auth).json()
    assert matching["total"] == 2
    assert {item["name"] for item in matching["items"]} == {"Alpha hymn", "Evening hymn"}
    converted = client.get("/api/v1/projects?has_revision=true", headers=auth).json()
    assert converted["total"] == 1 and converted["items"][0]["id"] == alpha["id"]
    unconverted = client.get("/api/v1/projects?has_revision=false", headers=auth).json()
    assert unconverted["total"] == 2
    assert all(item["revision_count"] == 0 for item in unconverted["items"])


def test_score_library_controls_are_served(client: TestClient) -> None:
    page = client.get("/")
    script = client.get("/app.js")
    assert page.status_code == script.status_code == 200
    for control_id in ("project-search", "project-sort", "project-pagination", "project-total-label"):
        assert f'id="{control_id}"' in page.text
    assert 'data-project-filter="converted"' in page.text
    assert "has_revision" in script.text and "revision_count" in script.text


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


def test_pdf_and_image_upload_preview_and_source_are_owner_scoped(client: TestClient) -> None:
    owner_token, _ = register(client, "omr-owner@example.com")
    other_token, _ = register(client, "omr-other@example.com")
    owner_auth = {"Authorization": f"Bearer {owner_token}"}
    other_auth = {"Authorization": f"Bearer {other_token}"}
    project = client.post("/api/v1/projects", json={"name": "PDF score"}, headers=owner_auth).json()
    pdf = make_pdf(2)
    uploaded = client.post(
        f"/api/v1/projects/{project['id']}/uploads",
        headers=owner_auth,
        files={"file": ("two-page.pdf", pdf, "application/octet-stream")},
    )
    assert uploaded.status_code == 201, uploaded.text
    upload = uploaded.json()
    assert upload["content_type"] == "application/pdf" and upload["page_count"] == 2

    metadata = client.get(
        f"/api/v1/projects/{project['id']}/uploads/{upload['id']}", headers=owner_auth
    )
    assert metadata.status_code == 200 and metadata.json()["page_count"] == 2
    source_response = client.get(
        f"/api/v1/projects/{project['id']}/uploads/{upload['id']}/source", headers=owner_auth
    )
    assert source_response.content == pdf and source_response.headers["content-type"] == "application/pdf"
    preview = client.get(
        f"/api/v1/projects/{project['id']}/uploads/{upload['id']}/preview?page=2", headers=owner_auth
    )
    assert preview.status_code == 200 and preview.headers["content-type"] == "image/png"

    for route in ("source", "preview"):
        denied = client.get(
            f"/api/v1/projects/{project['id']}/uploads/{upload['id']}/{route}", headers=other_auth
        )
        assert denied.status_code == 404

    image_stream = io.BytesIO()
    Image.new("RGB", (40, 60), "white").save(image_stream, format="PNG")
    image_upload = client.post(
        f"/api/v1/projects/{project['id']}/uploads",
        headers=owner_auth,
        files={"file": ("score.png", image_stream.getvalue(), "application/octet-stream")},
    )
    assert image_upload.status_code == 201
    assert image_upload.json()["content_type"] == "image/png"
    assert image_upload.json()["page_count"] == 1

    forged = client.post(
        f"/api/v1/projects/{project['id']}/uploads",
        headers=owner_auth,
        files={"file": ("fake.pdf", b"not pdf bytes", "application/pdf")},
    )
    assert forged.status_code == 422


def test_pdf_job_processes_whole_book_and_interpretation_reuses_score(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from solfa_omr import source as omr_source
    from workers.tasks import process_musicxml

    queued: list[tuple[str, dict[str, str | None]]] = []
    monkeypatch.setattr(process_musicxml, "apply_async", lambda args, **_kwargs: queued.append(args))
    recognition_calls: list[bytes] = []
    score_path = Path(__file__).resolve().parents[3] / "golden" / "musicxml" / "g01_c_major_scale_satb.musicxml"
    score_xml = score_path.read_bytes()

    def fake_audiveris(pdf_path: Path, output: Path, *, timeout: int) -> list[Path]:
        assert timeout == 900
        recognition_calls.append(pdf_path.read_bytes())
        output.mkdir(parents=True)
        score = output / "whole-book.musicxml"
        score.write_bytes(score_xml)
        return [score]

    monkeypatch.setattr(omr_source, "run_audiveris_outputs", fake_audiveris)
    token, _ = register(client, "omr-worker@example.com")
    auth = {"Authorization": f"Bearer {token}"}
    project = client.post("/api/v1/projects", json={"name": "Choir pages"}, headers=auth).json()
    pdf = make_pdf(2)
    upload = client.post(
        f"/api/v1/projects/{project['id']}/uploads",
        headers=auth,
        files={"file": ("choir.pdf", pdf, "application/pdf")},
    )
    assert upload.status_code == 201 and upload.json()["page_count"] == 2
    request = {"file_id": upload.json()["id"], "tonic": "C", "mode": "major"}
    queued.clear()
    process = client.post(f"/api/v1/projects/{project['id']}/process", json=request, headers=auth)
    assert process.status_code == 202 and len(queued) == 1
    process_musicxml.apply(args=queued.pop(), throw=True)
    revision = client.get(f"/api/v1/projects/{project['id']}/revisions/1", headers=auth).json()
    assert revision["upload_id"] == upload.json()["id"]
    assert any(finding["code"] == "R_OMR_REVIEW" for finding in revision["findings"])
    assert len(recognition_calls) == 1 and recognition_calls[0] == pdf

    queued.clear()
    changed = client.post(
        f"/api/v1/projects/{project['id']}/interpretation",
        headers=auth,
        json={"tonic": "D", "mode": "major", "solfa_profile": "curwen_la_minor_v1"},
    )
    assert changed.status_code == 201 and len(queued) == 1

    def should_not_rerun_omr(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("interpretation should reuse the stored normalized score")

    monkeypatch.setattr(omr_source, "run_audiveris_outputs", should_not_rerun_omr)
    process_musicxml.apply(args=queued.pop(), throw=True)
    revision_two = client.get(f"/api/v1/projects/{project['id']}/revisions/2", headers=auth).json()
    assert revision_two["tonic"] == "D"
    assert len(recognition_calls) == 1


def test_multiple_scores_return_actionable_job_error(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from solfa_omr import source as omr_source
    from workers.tasks import process_musicxml

    queued: list[tuple[str, dict[str, str | None]]] = []
    monkeypatch.setattr(process_musicxml, "apply_async", lambda args, **_kwargs: queued.append(args))

    def multiple_scores(_source: Path, output: Path, *, timeout: int) -> list[Path]:
        output.mkdir(parents=True)
        paths = [output / "first.mxl", output / "second.mxl"]
        for path in paths:
            path.write_bytes(b"score")
        return paths

    monkeypatch.setattr(omr_source, "run_audiveris_outputs", multiple_scores)
    token, _ = register(client, "multiple-score@example.com")
    auth = {"Authorization": f"Bearer {token}"}
    project = client.post("/api/v1/projects", json={"name": "Separate scores"}, headers=auth).json()
    uploaded = client.post(
        f"/api/v1/projects/{project['id']}/uploads",
        headers=auth,
        files={"file": ("collection.pdf", make_pdf(2), "application/pdf")},
    )
    queued.clear()
    job = client.post(
        f"/api/v1/projects/{project['id']}/process",
        headers=auth,
        json={"file_id": uploaded.json()["id"]},
    ).json()
    process_musicxml.apply(args=queued.pop(), throw=True)
    status = client.get(f"/api/v1/jobs/{job['job_id']}", headers=auth).json()
    assert status["status"] == "failed"
    assert status["error_code"] == "E_OMR_MULTIPLE_SCORES"
    assert "split the document" in status["error_detail"]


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
