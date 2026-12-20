"""Writing a song: ownership, saving in place, exports and keeping."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pypdfium2 as pdfium
import pytest
from fastapi.testclient import TestClient

from app.main import app

SONG: dict[str, Any] = {
    "doh": "F", "beats": 4, "beat_type": 4, "voices": ["S", "A", "T", "B"],
    "bars": [{"cells": {"S": ["d", "r", "m", "-"], "B": ["d,", "-", "-", "-"]}, "words": ["Glo-ry be"]}],
}


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def _headers(client: TestClient, email: str) -> dict[str, str]:
    answer = client.post("/api/v1/auth/register", json={"email": email, "password": "correct-horse-battery"})
    return {"Authorization": f"Bearer {answer.json()['access_token']}"}


def _create(client: TestClient, headers: dict[str, str]) -> str:
    made = client.post("/api/v1/compositions", json={"title": "Glory", "song": SONG}, headers=headers)
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


def test_a_song_is_created_opened_saved_and_listed(client: TestClient) -> None:
    headers = _headers(client, "writer@example.com")
    song_id = _create(client, headers)
    url = f"/api/v1/compositions/{song_id}"
    opened = client.get(url, headers=headers).json()
    assert opened["title"] == "Glory" and opened["version"] == 1
    assert opened["song"]["bars"][0]["cells"]["S"] == ["d", "r", "m", "-"]
    assert opened["staff_svg"].startswith("<svg") and not opened["problems"]

    changed = {**SONG, "bars": [{"cells": {"S": ["d", "zz", "m", "-"]}}]}
    saved = client.put(url, json={"title": "Glory be", "version": 1, "song": changed}, headers=headers)
    assert saved.status_code == 200, saved.text
    assert saved.json()["version"] == 2
    assert saved.json()["problems"][0]["pulse"] == 1
    again = client.get(url, headers=headers).json()
    assert again["title"] == "Glory be"
    assert again["song"]["bars"][0]["cells"]["S"][1] == "zz"  # kept as typed, even when unreadable
    items = client.get("/api/v1/projects", headers=headers).json()["items"]
    assert [(i["kind"], i["name"]) for i in items] == [("composition", "Glory be")]


def test_an_older_tab_cannot_overwrite_a_newer_save(client: TestClient) -> None:
    headers = _headers(client, "tabs@example.com")
    url = f"/api/v1/compositions/{_create(client, headers)}"
    assert client.put(url, json={"title": "New", "version": 1, "song": SONG}, headers=headers).status_code == 200
    assert client.put(url, json={"title": "Old", "version": 1, "song": SONG}, headers=headers).status_code == 409
    assert client.get(url, headers=headers).json()["title"] == "New"


def test_songs_are_private(client: TestClient) -> None:
    url = f"/api/v1/compositions/{_create(client, _headers(client, 'mine@example.com'))}"
    other = _headers(client, "theirs@example.com")
    assert client.get(url, headers=other).status_code == 404
    assert client.put(url, json={"title": "x", "version": 1, "song": SONG}, headers=other).status_code == 404
    assert client.get(url).status_code == 401


@pytest.mark.parametrize("format_", ["solfa-pdf", "pdf", "combined-pdf", "musicxml", "json", "csv", "html"])
def test_a_song_exports_like_a_converted_score(client: TestClient, format_: str) -> None:
    headers = _headers(client, f"export-{format_}@example.com")
    song_id = _create(client, headers)
    answer = client.post(f"/api/v1/projects/{song_id}/exports", json={"format": format_}, headers=headers)
    assert answer.status_code == 200, answer.text
    assert len(answer.content) > 100
    if format_ == "musicxml":
        assert b"<score-partwise" in answer.content and b"Glo" in answer.content


def test_deleting_a_song_removes_it(client: TestClient) -> None:
    from app.db import SessionLocal
    from app.models import Composition

    headers = _headers(client, "keeper@example.com")
    song_id = _create(client, headers)
    assert client.delete(f"/api/v1/projects/{song_id}", headers=headers).status_code == 204
    with SessionLocal() as db:
        assert db.get(Composition, song_id) is None


def test_composer_follows_the_account_name_until_the_writer_names_someone(client: TestClient) -> None:
    headers = _headers(client, "credit@example.com")
    profile = client.put("/api/v1/auth/profile", json={"display_name": "Kofi  Mensah"}, headers=headers).json()
    assert profile["display_name"] == "Kofi Mensah"
    url = f"/api/v1/compositions/{_create(client, headers)}"
    opened = client.get(url, headers=headers).json()
    assert opened["credits"]["composer"] is None and opened["credits"]["composer_shown"] == "Kofi Mensah"

    # A later change to the account name reaches songs that follow it.
    client.put("/api/v1/auth/profile", json={"display_name": "Kofi M."}, headers=headers)
    assert client.get(url, headers=headers).json()["credits"]["composer_shown"] == "Kofi M."

    # Naming someone deliberately overrides the account; "" credits nobody.
    named = {"title": "Glory", "version": 1, "song": SONG, "composer": "Ama Asante", "year": "2026"}
    saved = client.put(url, json=named, headers=headers).json()
    assert saved["credits"]["composer_shown"] == "Ama Asante" and saved["credits"]["year"] == "2026"
    nobody = {**named, "version": 2, "composer": "", "dedication": "For the choir"}
    saved = client.put(url, json=nobody, headers=headers).json()
    assert saved["credits"]["composer_shown"] is None and saved["credits"]["dedication"] == "For the choir"


def test_credits_reach_the_printed_and_musicxml_copies(client: TestClient) -> None:
    headers = _headers(client, "printed@example.com")
    client.put("/api/v1/auth/profile", json={"display_name": "Esi Boateng"}, headers=headers)
    song_id = _create(client, headers)
    musicxml = client.post(f"/api/v1/projects/{song_id}/exports", json={"format": "musicxml"}, headers=headers)
    assert b"Esi Boateng" in musicxml.content

    # The year and the dedication print too, with the description.
    credits = {
        "composer": "Ama Asante", "year": "2026", "subtitle": "For Easter", "dedication": "Dedicated to the choir",
    }
    client.put(f"/api/v1/compositions/{song_id}", json={"title": "Glory", "version": 1, "song": SONG, **credits},
               headers=headers)
    pdf = client.post(f"/api/v1/projects/{song_id}/exports", json={"format": "solfa-pdf"}, headers=headers)
    document = pdfium.PdfDocument(pdf.content)
    text = "\n".join(page.get_textpage().get_text_range() for page in document)
    document.close()
    for value in credits.values():
        assert value in text


def test_another_account_cannot_read_save_export_share_or_delete_a_song(client: TestClient) -> None:
    owner = _headers(client, "owner-songs@example.com")
    thief = _headers(client, "thief-songs@example.com")
    song_id = _create(client, owner)
    url = f"/api/v1/compositions/{song_id}"
    saving = {"title": "Stolen", "version": 1, "song": SONG, "composer": "Someone Else"}

    assert client.get(url, headers=thief).status_code == 404
    assert client.put(url, json=saving, headers=thief).status_code == 404
    assert client.post(f"/api/v1/projects/{song_id}/exports", json={"format": "json"}, headers=thief).status_code == 404
    shared = client.post(f"/api/v1/projects/{song_id}/share", json={"has_permission": True}, headers=thief)
    assert shared.status_code == 404
    assert client.delete(f"/api/v1/projects/{song_id}", headers=thief).status_code == 404

    # The owner's song is untouched by the attempts above.
    still = client.get(url, headers=owner).json()
    assert still["title"] == "Glory" and still["version"] == 1 and still["credits"]["composer"] is None


def test_a_shared_copy_keeps_the_owners_credit_and_only_the_owner_can_remove_it(client: TestClient) -> None:
    owner = _headers(client, "sharer-credit@example.com")
    reader = _headers(client, "reader-credit@example.com")
    client.put("/api/v1/auth/profile", json={"display_name": "Owner Name"}, headers=owner)
    song_id = _create(client, owner)
    shared = client.post(f"/api/v1/projects/{song_id}/share", json={"has_permission": True}, headers=owner).json()
    exported = client.post(
        f"/api/v1/library/{shared['id']}/export", json={"format": "musicxml"}, headers=reader
    )
    assert exported.status_code == 200 and b"Owner Name" in exported.content
    # Changing the owner's name later does not rewrite a copy that was already shared.
    client.put("/api/v1/auth/profile", json={"display_name": "Changed"}, headers=owner)
    assert client.delete(f"/api/v1/library/{shared['id']}", headers=reader).status_code == 404
    assert client.delete(f"/api/v1/library/{shared['id']}", headers=owner).status_code == 204


def test_a_large_reply_arrives_whole(client: TestClient) -> None:
    """Long replies are compressed; the scores in them must still be readable."""
    headers = {**_headers(client, "large@example.com"), "Accept-Encoding": "gzip"}
    for number in range(60):
        client.post("/api/v1/projects", json={"name": f"Song number {number}"}, headers=headers)
    reply = client.get("/api/v1/projects?limit=60", headers=headers)
    assert reply.headers["content-encoding"] == "gzip"
    assert len(reply.json()["items"]) == 60


def test_the_complete_piece_is_shown_in_either_notation_and_stays_finished(client: TestClient) -> None:
    headers = _headers(client, "finished@example.com")
    song_id = _create(client, headers)
    url = f"/api/v1/compositions/{song_id}"
    place = {"page": 1, "left": 0.1, "top": 0.2, "right": 0.3, "bottom": 0.4}
    song = {**SONG, "finished": "solfa", "bars": [{**SONG["bars"][0], "sheet": [place]}]}
    assert client.put(url, json={"title": "Glory", "version": 1, "song": song}, headers=headers).status_code == 200
    kept = client.get(url, headers=headers).json()["song"]
    assert kept["finished"] == "solfa" and kept["bars"][0]["sheet"] == [place]
    solfa = client.get(f"{url}/piece?notation=solfa", headers=headers).json()["svg"]
    staff = client.get(f"{url}/piece?notation=staff", headers=headers).json()["svg"]
    assert "Glory" in solfa and "Doh" in solfa and "Glory" in staff and "Doh" not in staff
    assert 'data-bar="0"' in solfa and 'data-bar="0"' in staff
    assert client.get(f"{url}/piece?notation=both", headers=headers).status_code == 422
    other = _headers(client, "finished-other@example.com")
    assert client.get(f"{url}/piece?notation=staff", headers=other).status_code == 404
