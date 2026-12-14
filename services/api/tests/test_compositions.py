"""Writing a song: ownership, saving in place, exports and keeping."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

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


def test_a_large_reply_arrives_whole(client: TestClient) -> None:
    """Long replies are compressed; the scores in them must still be readable."""
    headers = {**_headers(client, "large@example.com"), "Accept-Encoding": "gzip"}
    for number in range(60):
        client.post("/api/v1/projects", json={"name": f"Song number {number}"}, headers=headers)
    reply = client.get("/api/v1/projects?limit=60", headers=headers)
    assert reply.headers["content-encoding"] == "gzip"
    assert len(reply.json()["items"]) == 60
