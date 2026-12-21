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
    page = client.get("/converter.html")
    script = client.get("/shell.js")
    styles = client.get("/tailwind.config.js")
    assert page.status_code == script.status_code == styles.status_code == 200
    assert 'id="file-input"' in page.text
    assert 'accept="' in page.text and ".pdf" in page.text and ".musicxml" in page.text
    assert 'id="upload-error"' in page.text
    assert '"/api/v1"' in script.text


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


def test_browsers_check_for_new_pages_and_scripts(client: TestClient) -> None:
    for path in ("/composer.html", "/player.js", "/singer.js"):
        got = client.get(path)
        assert got.status_code == 200 and got.headers["cache-control"] == "no-cache"
        again = client.get(path, headers={"If-None-Match": got.headers["etag"]})
        assert again.status_code == 304


def test_score_library_controls_are_served(client: TestClient) -> None:
    page = client.get("/library.html")
    script = client.get("/shell.js")
    assert page.status_code == script.status_code == 200
    for control_id in ("filter-input", "sort-select", "pagination-bar", "stat-total"):
        assert f'id="{control_id}"' in page.text
    assert 'value="created"' in page.text and 'value="name"' in page.text
    assert "downloadExport" in script.text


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


def test_rerun_reads_the_file_again_as_a_new_version(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from workers.tasks import process_musicxml

    monkeypatch.setattr(process_musicxml, "apply_async", lambda *args, **kwargs: None)
    token, _ = register(client, "rerun@example.com")
    auth = {"Authorization": f"Bearer {token}"}
    project = client.post("/api/v1/projects", json={"name": "Again"}, headers=auth).json()
    fixture = Path(__file__).resolve().parents[3] / "golden" / "musicxml" / "g01_c_major_scale_satb.musicxml"
    with fixture.open("rb") as stream:
        uploaded = client.post(
            f"/api/v1/projects/{project['id']}/uploads",
            headers=auth,
            files={"file": (fixture.name, stream, "application/xml")},
        )
    request = {"file_id": uploaded.json()["id"]}
    first = client.post(f"/api/v1/projects/{project['id']}/process", json=request, headers=auth).json()
    process_musicxml.apply(args=[first["job_id"], request], throw=True)
    again = client.post(f"/api/v1/projects/{project['id']}/process", json={**request, "rerun": True}, headers=auth)
    assert again.status_code == 202 and again.json()["job_id"] != first["job_id"]
    process_musicxml.apply(args=[again.json()["job_id"], {**request, "rerun": True}], throw=True)
    assert client.get(f"/api/v1/projects/{project['id']}", headers=auth).json()["revisions"] == 2


def test_solfa_route_and_revision_route_share_one_response_contract(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``/solfa`` and ``/revisions/{n}`` must expose the same revision shape.

    Regression test for the duplicated ``/solfa`` route definitions: FastAPI
    resolves the first registered route, so the second (differently shaped)
    handler was silently unreachable.
    """
    from workers.tasks import process_musicxml

    monkeypatch.setattr(process_musicxml, "apply_async", lambda *args, **kwargs: None)
    token, _ = register(client, "contract@example.com")
    auth = {"Authorization": f"Bearer {token}"}
    project = client.post("/api/v1/projects", json={"name": "Contract"}, headers=auth).json()
    fixture = Path(__file__).resolve().parents[3] / "golden" / "musicxml" / "g01_c_major_scale_satb.musicxml"
    with fixture.open("rb") as stream:
        uploaded = client.post(
            f"/api/v1/projects/{project['id']}/uploads",
            headers=auth,
            files={"file": (fixture.name, stream, "application/xml")},
        )
    assert uploaded.status_code == 201
    job = client.post(
        f"/api/v1/projects/{project['id']}/process",
        headers=auth,
        json={
            "file_id": uploaded.json()["id"],
            "tonic": "C",
            "mode": "major",
            "solfa_profile": "curwen_la_minor_v1",
        },
    )
    assert job.status_code == 202
    process_musicxml.apply(
        args=[
            job.json()["job_id"],
            {
                "file_id": uploaded.json()["id"],
                "tonic": "C",
                "mode": "major",
                "solfa_profile": "curwen_la_minor_v1",
            },
        ],
        throw=True,
    )

    solfa = client.get(f"/api/v1/projects/{project['id']}/solfa", headers=auth)
    revision = client.get(f"/api/v1/projects/{project['id']}/revisions/1", headers=auth)
    assert solfa.status_code == revision.status_code == 200
    solfa_body = {k: v for k, v in solfa.json().items() if k != "request_id"}
    revision_body = {k: v for k, v in revision.json().items() if k != "request_id"}
    assert solfa_body == revision_body

    payload = solfa.json()
    # The review UI reads exactly these fields.
    for field in (
        "id",
        "number",
        "project_id",
        "project_name",
        "parent_revision",
        "upload_id",
        "tonic",
        "mode",
        "profile_id",
        "score",
        "conversion",
        "findings",
    ):
        assert field in payload, field
    assert payload["number"] == 1
    assert payload["project_name"] == "Contract"
    assert payload["profile_id"] == "curwen_la_minor_v1"
    assert payload["tonic"] == "C" and payload["mode"] == "major"
    assert payload["doh_label"] == "Doh = C"
    assert payload["parent_revision"] is None
    assert payload["score"]["measures"]
    assert payload["conversion"]["results"]
    assert isinstance(payload["findings"], list)


def test_only_one_solfa_route_is_registered() -> None:
    """The API must expose exactly one ``/projects/{id}/solfa`` endpoint."""
    from app.main import app

    paths = [
        path
        for route in app.routes
        if (path := getattr(route, "path", None)) == "/api/v1/projects/{project_id}/solfa"
    ]
    assert len(paths) == 1, paths


def test_solfa_route_is_owner_scoped(client: TestClient) -> None:
    owner_token, _ = register(client, "solfa-owner@example.com")
    other_token, _ = register(client, "solfa-other@example.com")
    owner_auth = {"Authorization": f"Bearer {owner_token}"}
    other_auth = {"Authorization": f"Bearer {other_token}"}
    project = client.post("/api/v1/projects", json={"name": "Owned"}, headers=owner_auth).json()
    denied = client.get(f"/api/v1/projects/{project['id']}/solfa", headers=other_auth)
    assert denied.status_code == 404
    assert denied.json()["error"]["request_id"] == denied.headers["x-request-id"]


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
    request = {"file_id": upload.json()["id"], "source_notation": "staff", "tonic": "C", "mode": "major"}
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
        json={"file_id": uploaded.json()["id"], "source_notation": "staff"},
    ).json()
    process_musicxml.apply(args=queued.pop(), throw=True)
    status = client.get(f"/api/v1/jobs/{job['job_id']}", headers=auth).json()
    assert status["status"] == "failed"
    assert status["error_code"] == "E_OMR_MULTIPLE_SCORES"
    assert "more than one piece" in status["message"]
    assert "error_detail" not in status and "Audiveris" not in status["message"]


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
    for export_format, content_type in (
        ("json", "application/json"),
        ("csv", "text/csv"),
        ("html", "text/html"),
        ("pdf", "application/pdf"),
        ("combined-pdf", "application/pdf"),
        ("solfa-pdf", "application/pdf"),
    ):
        response = client.post(
            f"/api/v1/projects/{project['id']}/exports", headers=auth, json={"format": export_format}
        )
        assert response.status_code == 200 and response.headers["content-type"].startswith(content_type)


def test_no_scheduled_job_deletes_scores() -> None:
    """Scores stay until their owner deletes them, however long they go unopened."""
    import workers.tasks  # noqa: F401

    from app.queue import celery_app

    assert {entry["task"] for entry in celery_app.conf.beat_schedule.values()} == {"solfasite.cleanup_idle_sessions"}
    assert "solfasite.cleanup_expired_projects" not in celery_app.tasks


def _upload_g01(client: TestClient, auth: dict[str, str], project_id: str) -> str:
    fixture = Path(__file__).resolve().parents[3] / "golden" / "musicxml" / "g01_c_major_scale_satb.musicxml"
    with fixture.open("rb") as stream:
        uploaded = client.post(
            f"/api/v1/projects/{project_id}/uploads",
            headers=auth,
            files={"file": (fixture.name, stream, "application/xml")},
        )
    assert uploaded.status_code == 201, uploaded.text
    return uploaded.json()["id"]


def test_time_signature_validation_and_meter_override(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workers.tasks import process_musicxml

    monkeypatch.setattr(process_musicxml, "apply_async", lambda *args, **kwargs: None)
    token, _ = register(client, "meter@example.com")
    auth = {"Authorization": f"Bearer {token}"}
    project = client.post("/api/v1/projects", json={"name": "Meter"}, headers=auth).json()
    file_id = _upload_g01(client, auth, project["id"])

    bad = client.post(
        f"/api/v1/projects/{project['id']}/process",
        headers=auth,
        json={"file_id": file_id, "tonic": "C", "mode": "major", "time_signature": "6/3"},
    )
    assert bad.status_code == 422, bad.text

    with_meter = {"file_id": file_id, "tonic": "C", "mode": "major", "time_signature": "6/8"}
    first = client.post(f"/api/v1/projects/{project['id']}/process", headers=auth, json=with_meter)
    second = client.post(f"/api/v1/projects/{project['id']}/process", headers=auth, json=with_meter)
    plain = client.post(
        f"/api/v1/projects/{project['id']}/process",
        headers=auth,
        json={"file_id": file_id, "tonic": "C", "mode": "major"},
    )
    assert first.status_code == second.status_code == plain.status_code == 202
    assert first.json()["job_id"] == second.json()["job_id"]  # identical requests share one job
    assert plain.json()["job_id"] != first.json()["job_id"]  # a different meter is a new job

    process_musicxml.apply(
        args=[
            first.json()["job_id"],
            {**with_meter, "solfa_profile": "curwen_la_minor_v1"},
        ],
        throw=True,
    )
    revision = client.get(f"/api/v1/projects/{project['id']}/revisions/1", headers=auth).json()
    assert revision["time_signature"] == "6/8"
    measures = revision["score"]["measures"]
    assert measures
    assert all(m["time_signature"]["numerator"] == 6 for m in measures)
    assert all(m["time_signature"]["denominator"] == 8 for m in measures)

    process_musicxml.apply(
        args=[
            plain.json()["job_id"],
            {"file_id": file_id, "tonic": "C", "mode": "major", "solfa_profile": "curwen_la_minor_v1"},
        ],
        throw=True,
    )
    second_revision = client.get(f"/api/v1/projects/{project['id']}/revisions/2", headers=auth).json()
    assert second_revision["time_signature"] is None
    assert second_revision["score"]["measures"][0]["time_signature"]["numerator"] == 4

    # Interpretation can set or change the meter without re-running OMR.
    interp = client.post(
        f"/api/v1/projects/{project['id']}/interpretation",
        headers=auth,
        json={"tonic": "C", "mode": "major", "time_signature": "2/2"},
    )
    assert interp.status_code == 201, interp.text
    process_musicxml.apply(
        args=[
            interp.json()["job_id"],
            {
                "tonic": "C",
                "mode": "major",
                "solfa_profile": "curwen_la_minor_v1",
                "time_signature": "2/2",
                "_source_revision_id": second_revision["id"],
            },
        ],
        throw=True,
    )
    third = client.get(f"/api/v1/projects/{project['id']}/revisions/3", headers=auth).json()
    assert third["time_signature"] == "2/2"
    assert all(m["time_signature"]["numerator"] == 2 for m in third["score"]["measures"])
    latest = client.get(f"/api/v1/projects/{project['id']}/solfa", headers=auth).json()
    assert latest["time_signature"] == "2/2"


def test_structural_edits_create_child_revisions(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workers.tasks import process_musicxml

    monkeypatch.setattr(process_musicxml, "apply_async", lambda *args, **kwargs: None)
    token, _ = register(client, "edits@example.com")
    auth = {"Authorization": f"Bearer {token}"}
    project = client.post("/api/v1/projects", json={"name": "Editable"}, headers=auth).json()
    file_id = _upload_g01(client, auth, project["id"])
    job = client.post(
        f"/api/v1/projects/{project['id']}/process",
        headers=auth,
        json={"file_id": file_id, "tonic": "C", "mode": "major"},
    ).json()
    process_musicxml.apply(
        args=[
            job["job_id"],
            {"file_id": file_id, "tonic": "C", "mode": "major", "solfa_profile": "curwen_la_minor_v1"},
        ],
        throw=True,
    )
    rev1 = client.get(f"/api/v1/projects/{project['id']}/revisions/1", headers=auth).json()
    part_id = rev1["score"]["parts"][0]["part_id"]
    measure_ids = [m["measure_id"] for m in rev1["score"]["measures"]]
    target_measure = rev1["score"]["measures"][1]
    victim = target_measure["events"][0]

    # Delete a note -> child revision; identical replay deduplicates.
    delete_op = {"edits": [{"op": "delete_note", "event_id": victim["event_id"]}]}
    deleted = client.post(f"/api/v1/projects/{project['id']}/edits", headers=auth, json=delete_op)
    assert deleted.status_code == 201, deleted.text
    assert deleted.json()["number"] == 2 and deleted.json()["parent_revision"] == 1
    replay = client.post(f"/api/v1/projects/{project['id']}/edits", headers=auth, json=delete_op)
    assert replay.json()["duplicate"] is True and replay.json()["number"] == 2

    # Add a rest into that bar.
    add_op = {
        "edits": [
            {
                "op": "add_note",
                "measure_id": target_measure["measure_id"],
                "part_id": part_id,
                "onset": "3",
                "duration": "1",
                "kind": "rest",
            }
        ]
    }
    added = client.post(f"/api/v1/projects/{project['id']}/edits", headers=auth, json=add_op)
    assert added.status_code == 201, added.text
    assert added.json()["number"] == 3
    rev3 = client.get(f"/api/v1/projects/{project['id']}/revisions/3", headers=auth).json()
    ids = [e["event_id"] for m in rev3["score"]["measures"] for e in m["events"]]
    assert victim["event_id"] not in ids
    assert any(i.startswith("edit-") for i in ids)

    # Insert a bar and delete it again: numbering stays sequential.
    inserted = client.post(
        f"/api/v1/projects/{project['id']}/edits",
        headers=auth,
        json={"edits": [{"op": "insert_measure", "after_measure_id": target_measure["measure_id"]}]},
    )
    assert inserted.status_code == 201, inserted.text
    rev4 = client.get(f"/api/v1/projects/{project['id']}/revisions/4", headers=auth).json()
    assert len(rev4["score"]["measures"]) == len(measure_ids) + 1
    assert [m["number"] for m in rev4["score"]["measures"]] == list(
        range(1, len(rev4["score"]["measures"]) + 1)
    )
    created_measure = next(
        m for m in rev4["score"]["measures"] if m["measure_id"] not in measure_ids
    )
    removed = client.post(
        f"/api/v1/projects/{project['id']}/edits",
        headers=auth,
        json={"edits": [{"op": "delete_measure", "measure_id": created_measure["measure_id"]}]},
    )
    assert removed.status_code == 201 and removed.json()["number"] == 5

    # The title belongs to the sheet, the list and the printed pages alike.
    named = client.post(
        f"/api/v1/projects/{project['id']}/edits",
        json={"edits": [{"op": "set_details", "title": "Mida Akpe", "composer": "Kenneth Kafui"}]}, headers=auth,
    )
    assert named.status_code == 201
    shown = client.get(f"/api/v1/projects/{project['id']}/solfa", headers=auth).json()
    assert shown["project_name"] == "Mida Akpe" and shown["score"]["composer"] == "Kenneth Kafui"

    # Unknown references are refused in plain words, without ids.
    bad = client.post(
        f"/api/v1/projects/{project['id']}/edits",
        headers=auth,
        json={"edits": [{"op": "delete_note", "event_id": "nope"}]},
    )
    assert bad.status_code == 422 and "nope" not in bad.json()["error"]["message"]

    # Owner scoping: another account cannot edit this project.
    other_token, _ = register(client, "edits-other@example.com")
    denied = client.post(
        f"/api/v1/projects/{project['id']}/edits",
        headers={"Authorization": f"Bearer {other_token}"},
        json=delete_op,
    )
    assert denied.status_code == 404


def test_finding_acknowledgement_flow(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workers.tasks import process_musicxml

    monkeypatch.setattr(process_musicxml, "apply_async", lambda *args, **kwargs: None)
    token, _ = register(client, "acks@example.com")
    auth = {"Authorization": f"Bearer {token}"}
    project = client.post("/api/v1/projects", json={"name": "Flags"}, headers=auth).json()
    file_id = _upload_g01(client, auth, project["id"])
    job = client.post(
        f"/api/v1/projects/{project['id']}/process",
        headers=auth,
        json={"file_id": file_id, "tonic": "C", "mode": "major"},
    ).json()
    process_musicxml.apply(
        args=[
            job["job_id"],
            {"file_id": file_id, "tonic": "C", "mode": "major", "solfa_profile": "curwen_la_minor_v1"},
        ],
        throw=True,
    )

    # Any deterministic finding can be acknowledged; use the first one on the revision.
    solfa = client.get(f"/api/v1/projects/{project['id']}/solfa", headers=auth).json()
    assert solfa["findings"], "golden conversion should surface at least one review finding"
    target = solfa["findings"][0]
    key = target["ack_key"]
    assert len(key) == 64 and target["human_reviewed"] is False

    acked = client.post(
        f"/api/v1/projects/{project['id']}/findings/acks", headers=auth, json={"keys": [key]}
    )
    assert acked.status_code == 200 and acked.json()["acked"] == 1
    repeat = client.post(
        f"/api/v1/projects/{project['id']}/findings/acks", headers=auth, json={"keys": [key]}
    )
    assert repeat.json()["acked"] == 0  # idempotent

    after = client.get(f"/api/v1/projects/{project['id']}/solfa", headers=auth).json()
    resolved = [f for f in after["findings"] if f["ack_key"] == key]
    assert resolved and resolved[0]["human_reviewed"] is True
    assert resolved[0]["reviewed_by"] == "acks@example.com"

    verified = client.post(f"/api/v1/projects/{project['id']}/verify", headers=auth).json()
    assert any(f["ack_key"] == key and f["human_reviewed"] for f in verified["findings"])

    invalid = client.post(
        f"/api/v1/projects/{project['id']}/findings/acks", headers=auth, json={"keys": ["nope"]}
    )
    assert invalid.status_code == 422

    undone = client.delete(
        f"/api/v1/projects/{project['id']}/findings/acks/{key}", headers=auth
    )
    assert undone.status_code == 204
    reverted = client.get(f"/api/v1/projects/{project['id']}/solfa", headers=auth).json()
    still_there = [f for f in reverted["findings"] if f["ack_key"] == key]
    assert still_there and not still_there[0]["human_reviewed"]


def _processed_g01(client: TestClient, monkeypatch: pytest.MonkeyPatch, email: str) -> tuple[dict[str, str], str]:
    from workers.tasks import process_musicxml

    monkeypatch.setattr(process_musicxml, "apply_async", lambda *args, **kwargs: None)
    token, _ = register(client, email)
    auth = {"Authorization": f"Bearer {token}"}
    project_id = client.post("/api/v1/projects", json={"name": "Revisions"}, headers=auth).json()["id"]
    upload_id = _upload_g01(client, auth, project_id)
    job = client.post(
        f"/api/v1/projects/{project_id}/process",
        headers=auth,
        json={"file_id": upload_id, "tonic": "C", "mode": "major"},
    ).json()
    process_musicxml.apply(
        args=[
            job["job_id"],
            {"file_id": upload_id, "tonic": "C", "mode": "major", "solfa_profile": "curwen_la_minor_v1"},
        ],
        throw=True,
    )
    return auth, project_id


def test_reverting_a_correction_is_a_new_revision_not_a_duplicate(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    auth, project_id = _processed_g01(client, monkeypatch, "revert@example.com")
    revision = client.get(f"/api/v1/projects/{project_id}/revisions/1", headers=auth).json()
    event = next(e for m in revision["score"]["measures"] for e in m["events"] if e["kind"] == "note")

    def correct(step: str) -> dict:
        body = {"corrections": [{"event_id": event["event_id"], "step": step, "alter": 0, "octave": 5}]}
        response = client.post(f"/api/v1/projects/{project_id}/corrections", headers=auth, json=body)
        assert response.status_code == 201, response.text
        return response.json()

    assert correct("D")["number"] == 2
    assert correct("D")["duplicate"] is True  # a retry is still idempotent
    assert correct("E")["number"] == 3
    back = correct("D")  # same patch as revision 2, but a new change on top of 3
    assert back["duplicate"] is False and back["number"] == 4
    latest = client.get(f"/api/v1/projects/{project_id}/solfa", headers=auth).json()
    pitch = next(e for m in latest["score"]["measures"] for e in m["events"] if e["event_id"] == event["event_id"])
    assert pitch["pitch"]["step"] == "D"


def test_revision_delete_protects_revisions_built_on_it(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    auth, project_id = _processed_g01(client, monkeypatch, "revdelete@example.com")
    revision = client.get(f"/api/v1/projects/{project_id}/revisions/1", headers=auth).json()
    event = next(e for m in revision["score"]["measures"] for e in m["events"] if e["kind"] == "note")
    body = {"corrections": [{"event_id": event["event_id"], "step": "D", "alter": 0, "octave": 5}]}
    assert client.post(f"/api/v1/projects/{project_id}/corrections", headers=auth, json=body).status_code == 201

    blocked = client.delete(f"/api/v1/projects/{project_id}/revisions/1", headers=auth)
    assert blocked.status_code == 409 and "Revision 2" in blocked.json()["error"]["message"]
    assert client.delete(f"/api/v1/projects/{project_id}/revisions/2", headers=auth).status_code == 204
    assert client.delete(f"/api/v1/projects/{project_id}/revisions/1", headers=auth).status_code == 204
    listing = client.get(f"/api/v1/projects/{project_id}/revisions", headers=auth).json()
    assert listing["items"] == []


def test_solfa_to_staff_returns_musicxml_and_pdf_and_rejects_bad_text(client: TestClient) -> None:
    import base64

    from music_engine.importers.musicxml import musicxml_to_score

    token, _ = register(client, "reverse@example.com")
    auth = {"Authorization": f"Bearer {token}"}
    project = client.post("/api/v1/projects", json={"name": "Reverse"}, headers=auth).json()
    url = f"/api/v1/projects/{project['id']}/solfa-to-staff"
    # Bass marks count from the bass-staff doh, C3.
    text = "metre: 4/4\nS: d\u00b2:t':l':s' | f':m':r':d'\nB: d\u2081:s\u2081:d:- | d:-:-:-\n"

    response = client.post(url, json={"text": text, "tonic": "C", "mode": "major"}, headers=auth)
    assert response.status_code == 200, response.text
    body = response.json()
    assert base64.b64decode(body["staff_pdf"]).startswith(b"%PDF")
    score, _ = musicxml_to_score(base64.b64decode(body["musicxml"]), origin="reverse.musicxml")
    first = [f"{e.pitch.step}{e.pitch.octave}" for e in score.measures[0].events if e.pitch and e.onset == "0"]
    assert sorted(first) == ["C2", "C6"]

    missing_key = client.post(url, json={"text": text}, headers=auth)
    assert missing_key.status_code == 400
    assert "key" in missing_key.json()["error"]["message"]

    other, _ = register(client, "reverse-other@example.com")
    denied = client.post(url, json={"text": text, "tonic": "C", "mode": "major"},
                         headers={"Authorization": f"Bearer {other}"})
    assert denied.status_code == 404


def _age_sessions(minutes: int) -> None:
    from datetime import timedelta

    from app.db import SessionLocal
    from app.models import UserSession

    with SessionLocal() as db:
        for session in db.query(UserSession).all():
            session.last_seen_at = session.last_seen_at - timedelta(minutes=minutes)
        db.commit()


def test_idle_session_is_refused_and_removed(client: TestClient) -> None:
    from app.config import settings

    token, _ = register(client, "idle@example.com")
    auth = {"Authorization": f"Bearer {token}"}
    idle = settings.session_idle_minutes
    _age_sessions(idle - 1)
    assert client.get("/api/v1/projects", headers=auth).status_code == 200  # in time: the clock restarts
    _age_sessions(idle - 1)
    # A page polling by itself is answered, but that does not count as use.
    assert client.get("/api/v1/projects", headers={**auth, "X-Background": "1"}).status_code == 200
    _age_sessions(2)
    refused = client.get("/api/v1/projects", headers=auth)
    assert refused.status_code == 401 and "not in use" in refused.text
    assert "bearer token required" in client.get("/api/v1/projects", headers=auth).text


def test_sign_out_ends_only_that_session(client: TestClient) -> None:
    first, _ = register(client, "leaver@example.com")
    body = client.post(
        "/api/v1/auth/token", json={"email": "leaver@example.com", "password": "correct-horse-battery"}
    ).json()
    assert body["idle_timeout_seconds"] > 0
    one, two = ({"Authorization": f"Bearer {token}"} for token in (first, body["access_token"]))
    assert client.post("/api/v1/auth/logout", headers=one).status_code == 204
    assert client.post("/api/v1/auth/active", headers=one).status_code == 401
    assert client.post("/api/v1/auth/active", headers=two).status_code == 200


def test_idle_sessions_are_cleaned_up_on_schedule(client: TestClient) -> None:
    from workers.tasks import cleanup_idle_sessions

    from app.config import settings
    from app.db import SessionLocal
    from app.models import UserSession

    register(client, "dormant@example.com")
    _age_sessions(settings.session_idle_minutes + 1)
    token, _ = register(client, "awake@example.com")
    assert cleanup_idle_sessions()["ended_sessions"] >= 1
    with SessionLocal() as db:
        assert db.query(UserSession).count() == 1
    assert client.get("/api/v1/projects", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_every_answer_carries_the_security_headers(client: TestClient) -> None:
    for path in ("/", "/composer.html", "/ui.css", "/health", "/api/v1/projects", "/no-such-page"):
        headers = client.get(path).headers
        assert headers["x-frame-options"] == "DENY" and headers["x-content-type-options"] == "nosniff"
        assert headers["strict-transport-security"].startswith("max-age=31536000")
        policy = headers["content-security-policy"]
        assert "frame-ancestors 'none'" in policy and "object-src 'none'" in policy and "default-src 'self'" in policy
