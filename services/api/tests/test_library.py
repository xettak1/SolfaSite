"""The shared library, and the one fixed route each kind of sheet takes."""

from __future__ import annotations

import io
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from workers.tasks import process_musicxml

from app.limits import upload_rate_limit
from app.main import app

SONG: dict[str, Any] = {
    "doh": "F", "beats": 4, "beat_type": 4, "voices": ["S", "A", "T", "B"],
    "bars": [{"cells": {"S": ["d", "r", "m", "-"]}} for _ in range(12)],
}


@pytest.fixture
def client() -> Iterator[TestClient]:
    app.dependency_overrides[upload_rate_limit] = lambda: None
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[list[Any]]:
    jobs: list[list[Any]] = []
    monkeypatch.setattr(process_musicxml, "apply_async", lambda args, **_kwargs: jobs.append(args))
    return jobs


def _headers(client: TestClient, email: str) -> dict[str, str]:
    answer = client.post("/api/v1/auth/register", json={"email": email, "password": "correct-horse-battery"})
    return {"Authorization": f"Bearer {answer.json()['access_token']}"}


def _picture() -> bytes:
    from PIL import Image

    stream = io.BytesIO()
    Image.new("RGB", (400, 300), "white").save(stream, "PNG")
    return stream.getvalue()


def test_a_shared_score_is_found_previewed_and_downloaded_by_others(client: TestClient) -> None:
    owner, singer = _headers(client, "sharer@example.com"), _headers(client, "singer@example.com")
    song = client.post("/api/v1/compositions", json={"title": "Akwaaba", "song": SONG}, headers=owner).json()
    url = f"/api/v1/projects/{song['id']}/share"
    assert client.post(url, json={"has_permission": False}, headers=owner).status_code == 422
    assert client.post(url, json={"has_permission": True}, headers=singer).status_code == 404
    shared = client.post(url, json={"has_permission": True}, headers=owner).json()
    again = client.post(url, json={"has_permission": True}, headers=owner).json()
    assert shared["id"] == again["id"]  # sharing again brings the copy up to date
    assert client.get(f"/api/v1/compositions/{song['id']}", headers=owner).json()["shared_id"] == shared["id"]

    found = client.get("/api/v1/library?q=akwaa", headers=singer).json()
    assert found["total"] == 1 and not found["items"][0]["mine"] and found["items"][0]["project_id"] is None
    card = f"/api/v1/library/{shared['id']}"
    seen = client.get(card, headers=singer).json()  # whoever may download it sees and hears all of it
    assert seen["bars"] == 12 and seen["preview_bars"] == 12 and seen["preview_svg"].startswith("<svg")
    assert seen["solfa_svg"].startswith("<svg") and len(seen["score"]["measures"]) == 12
    assert "score_json" not in seen
    with patch("app.library.may_download", return_value=False):  # not paid for: the first bars only
        preview = client.get(card, headers=singer).json()
    assert preview["preview_bars"] == 8 and "score" not in preview and "solfa_svg" not in preview
    assert client.get(card, headers=singer).json()["downloads"] == 0  # looking is not downloading
    sheet = client.post(f"{card}/export", json={"format": "combined-pdf"}, headers=singer)
    assert sheet.content.startswith(b"%PDF")
    assert client.get(card, headers=singer).json()["downloads"] == 1

    assert client.delete(card, headers=singer).status_code == 404
    # The copy outlives the project it came from.
    assert client.delete(f"/api/v1/projects/{song['id']}", headers=owner).status_code == 204
    assert client.get(card, headers=singer).status_code == 200
    assert client.delete(card, headers=owner).status_code == 204
    assert client.get("/api/v1/library", headers=singer).json()["total"] == 0
    assert client.get("/api/v1/library").status_code == 401


def test_a_picture_of_sol_fa_never_goes_to_the_staff_reader(
    client: TestClient, queued: list[list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    from solfa_omr import source

    def staff_reader(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a sol-fa sheet must not be read as staff notation")

    monkeypatch.setattr(source, "run_audiveris_outputs", staff_reader)
    headers = _headers(client, "handwriting@example.com")
    project = client.post("/api/v1/projects", json={"name": "Joy"}, headers=headers).json()["id"]
    upload = client.post(
        f"/api/v1/projects/{project}/uploads", files={"file": ("joy.png", _picture(), "image/png")}, headers=headers
    ).json()["id"]
    url = f"/api/v1/projects/{project}/process"
    unsaid = client.post(url, json={"file_id": upload}, headers=headers)
    assert unsaid.status_code == 422 and "staff notation or tonic sol-fa" in unsaid.json()["error"]["message"]

    job = client.post(url, json={"file_id": upload, "source_notation": "solfa"}, headers=headers).json()["job_id"]
    process_musicxml.apply(args=queued.pop(), throw=True)
    status = client.get(f"/api/v1/jobs/{job}", headers=headers).json()
    assert status["error_code"] == "E_SOLFA_PICTURE" and status["notation"] == "solfa"
    assert "type it in yourself" in status["message"]

    # Saying the other kind is a new request, not the old answer again.
    other = client.post(url, json={"file_id": upload, "source_notation": "staff"}, headers=headers).json()["job_id"]
    assert other != job

    typed = client.post(f"/api/v1/compositions/from-upload/{status['upload_id']}", headers=headers)
    assert typed.status_code == 201 and typed.json()["id"] == project
    opened = client.get(f"/api/v1/compositions/{project}", headers=headers).json()
    assert opened["pictures"] == [{"upload_id": upload, "pages": 1}]


def test_no_message_names_ids_or_programs() -> None:
    from app.plain import JOB_MESSAGES, edit_message, finding_message, job_message

    said = [*JOB_MESSAGES.values(), str(job_message("E_PROCESSING_FAILED")), edit_message("update_note: event 'P1-e2'")]
    said += [
        finding_message({"code": code, "message": "event 'P1-e2': converter gave X"})
        for code in ("E_RECOMPUTE_MISMATCH", "R_VOICE_RANGE", "W_TIE_UNCLOSED", "R_NEW")
    ]
    for text in said:
        assert not any(word in text for word in ("P1-e2", "E_", "Audiveris", "MusicXML", "converter", "event"))
    assert finding_message({"code": "R_TONIC_SYMBOL", "message": "Bar 2: check this."}) == "Bar 2: check this."
