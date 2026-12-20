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


def test_shared_score_edits_require_approval_before_publication(client: TestClient) -> None:
    owner = _headers(client, "collab-owner@example.com")
    collaborator = _headers(client, "collab-editor@example.com")
    outsider = _headers(client, "collab-outsider@example.com")
    song = client.post("/api/v1/compositions", json={"title": "Akwaaba", "song": SONG}, headers=owner).json()
    shared = client.post(
        f"/api/v1/projects/{song['id']}/share", json={"has_permission": True}, headers=owner
    ).json()
    score_url = f"/api/v1/library/{shared['id']}"

    assert client.get(f"{score_url}/collaboration", headers=collaborator).json()["status"] == "none"
    assert client.post(f"{score_url}/workspace", headers=outsider).status_code == 403
    requested = client.post(f"{score_url}/edit-requests", headers=collaborator)
    assert requested.status_code == 202 and requested.json()["status"] == "pending"
    inbox = client.get("/api/v1/collaboration/inbox", headers=owner).json()
    edit_request = inbox["requests"][0]
    assert edit_request["status"] == "pending" and edit_request["requester"] == "collab-editor@example.com"

    decision_url = f"{score_url}/edit-requests/{edit_request['id']}/decision"
    approved = client.post(decision_url, json={"decision": "approve"}, headers=owner)
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    workspace = client.post(f"{score_url}/workspace", headers=collaborator).json()["project_id"]
    assert workspace not in [item["id"] for item in client.get("/api/v1/projects", headers=owner).json()["items"]]
    revision = client.get(f"/api/v1/projects/{workspace}/solfa", headers=collaborator).json()
    assert revision["collaboration"]["can_submit"] is True
    assert client.get(f"/api/v1/projects/{workspace}/solfa", headers=outsider).status_code == 404

    edited = client.post(
        f"/api/v1/projects/{workspace}/edits",
        json={"edits": [{"op": "set_details", "composer": "Collaborator edit"}]},
        headers=collaborator,
    )
    assert edited.status_code == 201
    assert client.get(score_url, headers=outsider).json()["composer"] is None

    submitted = client.post(f"/api/v1/projects/{workspace}/collaboration-submissions", headers=collaborator)
    assert submitted.status_code == 201 and submitted.json()["status"] == "pending"
    blocked_edit = client.post(
        f"/api/v1/projects/{workspace}/edits",
        json={"edits": [{"op": "set_details", "composer": "Unreviewed edit"}]},
        headers=collaborator,
    )
    assert blocked_edit.status_code == 409
    inbox = client.get("/api/v1/collaboration/inbox", headers=owner).json()
    proposed = inbox["versions"][0]
    assert proposed["status"] == "pending" and proposed["preview_svg"].startswith("<svg")
    approved_version = client.post(
        f"{score_url}/versions/{proposed['id']}/decision", json={"decision": "approve"}, headers=owner
    )
    assert approved_version.status_code == 200 and approved_version.json()["status"] == "published"
    public = client.get(score_url, headers=outsider).json()
    assert public["composer"] == "Collaborator edit" and public["version"] == 2
    workspace_revision = client.get(f"/api/v1/projects/{workspace}/solfa", headers=collaborator).json()
    assert workspace_revision["collaboration"]["base_version"] == 2

    revoked = client.post(decision_url, json={"decision": "revoke"}, headers=owner)
    assert revoked.status_code == 200 and revoked.json()["status"] == "revoked"
    assert client.get(f"/api/v1/projects/{workspace}/solfa", headers=collaborator).status_code == 404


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
    assert opened["pictures"] == [{"upload_id": upload, "pages": 1, "read": False, "notation": "staff"}]
    # Edited in the composer, it is still an uploaded score in the list; one begun there is not.
    client.post("/api/v1/compositions", json={"title": "Begun here", "song": SONG}, headers=headers)
    listed = {item["name"]: item for item in client.get("/api/v1/projects", headers=headers).json()["items"]}
    assert listed["Joy"]["kind"] == "composition" and listed["Joy"]["uploaded"] is True
    assert listed["Begun here"]["uploaded"] is False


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


def test_checks_are_sorted_into_kinds() -> None:
    from app.plain import finding_category

    kinds = {
        "R_SCAN_UNSURE": "print", "E_MEASURE_OVERFULL": "beats", "R_TONIC_BAR_LENGTH": "beats",
        "R_TONIC_OCTAVE_MARK": "notes", "R_VOICE_RANGE": "notes", "R_VOICE_REGISTER_ASSIGNMENT": "voices",
        "R_TONIC_HOLD_FILLED": "held", "W_TIE_UNCLOSED": "held", "R_TONIC_LYRICS_UNPLACED": "words",
        "R_KEY_INFERRED": "key", "R_TONIC_TIME_INFERRED": "key", "R_SOLFA_SOURCE_REVIEW": "general", "": "general",
    }
    assert {code: finding_category(code) for code in kinds} == kinds


def test_bars_a_scan_was_unsure_of_are_named_by_place() -> None:
    import json

    from app.compositions import _unsure_bars
    from music_engine.models.score import Measure, NormalizedScore

    score = NormalizedScore(
        parts=[], measures=[Measure(measure_id=f"m{n}", number=n, start_offset="0") for n in (1, 2, 3)]
    )
    found = [
        {"code": "R_SCAN_UNSURE", "message": "Bar 3 (alto): hard to read.", "affected": ["m3"]},
        {"code": "R_SOLFA_SOURCE_REVIEW", "message": "Check it.", "affected": ["upload:1"]},
    ]
    notes = _unsure_bars(score, json.dumps(found))
    assert [(note["bar"], note["category"], note["message"]) for note in notes] == [
        (2, "print", "This bar (alto): hard to read.")
    ]


def test_a_sheet_is_looked_at_and_a_phone_photo_is_taken(client: TestClient) -> None:
    from PIL import Image, ImageDraw

    from app.limits import look_rate_limit

    app.dependency_overrides[look_rate_limit] = lambda: None
    page = Image.new("RGB", (1200, 1600), "white")
    draw = ImageDraw.Draw(page)
    for system in range(5):
        for line in range(5):
            draw.line([(100, 200 + 250 * system + 12 * line), (1100, 200 + 250 * system + 12 * line)], "black", 2)
    out = io.BytesIO()
    page.save(out, "WEBP", lossless=True)
    sheet = {"file": ("photo.webp", out.getvalue(), "image/webp")}
    url = "/api/v1/sheets/notation"
    assert client.post(url, files=sheet).status_code == 401
    headers = _headers(client, "phone@example.com")
    assert client.post(url, files=sheet, headers=headers).json()["notation"] == "staff"
    assert client.post(url, files={"file": ("a.docx", b"PK", "x/y")}, headers=headers).status_code == 415
    assert client.post(url, files={"file": ("a.png", b"none", "image/png")}, headers=headers).status_code == 422

    project = client.post("/api/v1/projects", json={"name": "Photo"}, headers=headers).json()["id"]
    sent = client.post(f"/api/v1/projects/{project}/uploads", files=sheet, headers=headers)
    assert sent.status_code == 201, sent.text
    assert (sent.json()["filename"], sent.json()["content_type"]) == ("photo.jpg", "image/jpeg")
