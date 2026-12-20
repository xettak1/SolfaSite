"""Named versions of a song: kept, listed, renamed, gone back to, and private."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import app

Headers = dict[str, str]


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def _song(note: str) -> dict[str, Any]:
    return {"doh": "F", "voices": ["S"], "bars": [{"cells": {"S": [note, "r", "m", "-"]}}]}


def _headers(client: TestClient, email: str) -> Headers:
    answer = client.post("/api/v1/auth/register", json={"email": email, "password": "correct-horse-battery"})
    return {"Authorization": f"Bearer {answer.json()['access_token']}"}


def _start(client: TestClient, email: str) -> tuple[Headers, str]:
    headers = _headers(client, email)
    made = client.post("/api/v1/compositions", json={"title": "Glory", "song": _song("d")}, headers=headers)
    return headers, f"/api/v1/compositions/{made.json()['id']}"


def _save(client: TestClient, headers: Headers, url: str, version: int, note: str, **more: str) -> None:
    body = {"title": "Glory", "version": version, "song": _song(note), **more}
    assert client.put(url, json=body, headers=headers).status_code == 200


def _names(client: TestClient, headers: Headers, url: str) -> list[str]:
    return [item["name"] for item in client.get(f"{url}/versions", headers=headers).json()["items"]]


def test_a_version_stays_as_it_was_and_can_be_gone_back_to(client: TestClient) -> None:
    headers, url = _start(client, "versions@example.com")
    _save(client, headers, url, 1, "d", composer="Ama")
    kept = client.post(f"{url}/versions", json={"name": "  Choir   version "}, headers=headers)
    assert kept.status_code == 201, kept.text
    assert (kept.json()["name"], kept.json()["bars"], kept.json()["doh"]) == ("Choir version", 1, "F")
    _save(client, headers, url, 2, "s", composer="Kofi")

    version = f"{url}/versions/{kept.json()['id']}"
    seen = client.get(version, headers=headers).json()
    assert seen["song"]["bars"][0]["cells"]["S"][0] == "d" and seen["credits"]["composer"] == "Ama"

    back = client.post(f"{version}/restore", json={"version": 3}, headers=headers)
    assert back.status_code == 200, back.text
    assert back.json()["version"] == 4 and back.json()["kept_as"] == "Before Choir version"
    assert back.json()["song"]["bars"][0]["cells"]["S"][0] == "d" and back.json()["credits"]["composer"] == "Ama"
    assert client.get(url, headers=headers).json()["version"] == 4
    assert _names(client, headers, url) == ["Before Choir version", "Choir version"]

    # The song now is what "Choir version" holds, so going elsewhere needs no new copy.
    before = client.get(f"{url}/versions", headers=headers).json()["items"][0]
    again = client.post(f"{url}/versions/{before['id']}/restore", json={"version": 4}, headers=headers).json()
    assert again["kept_as"] is None and again["song"]["bars"][0]["cells"]["S"][0] == "s"
    assert len(_names(client, headers, url)) == 2


def test_a_stale_tab_cannot_go_back_over_newer_work(client: TestClient) -> None:
    headers, url = _start(client, "versions-stale@example.com")
    kept = client.post(f"{url}/versions", json={"name": "First"}, headers=headers).json()
    _save(client, headers, url, 1, "s")
    assert client.post(f"{url}/versions/{kept['id']}/restore", json={"version": 1}, headers=headers).status_code == 409
    assert client.get(url, headers=headers).json()["song"]["bars"][0]["cells"]["S"][0] == "s"
    assert _names(client, headers, url) == ["First"]


def test_names_are_single_and_can_change(client: TestClient) -> None:
    headers, url = _start(client, "versions-names@example.com")
    first = client.post(f"{url}/versions", json={"name": "Revised"}, headers=headers).json()
    second = client.post(f"{url}/versions", json={"name": "Choir"}, headers=headers).json()
    assert client.post(f"{url}/versions", json={"name": "revised"}, headers=headers).status_code == 409
    assert client.post(f"{url}/versions", json={"name": "  "}, headers=headers).status_code == 422
    path = f"{url}/versions/{second['id']}"
    assert client.patch(path, json={"name": "Revised"}, headers=headers).status_code == 409
    assert client.patch(path, json={"name": "CHOIR"}, headers=headers).json()["name"] == "CHOIR"
    assert client.delete(f"{url}/versions/{first['id']}", headers=headers).status_code == 204
    assert _names(client, headers, url) == ["CHOIR"]


def test_versions_are_private_and_go_with_their_song(client: TestClient) -> None:
    from app.db import SessionLocal
    from app.models import CompositionVersion

    headers, url = _start(client, "versions-mine@example.com")
    kept = client.post(f"{url}/versions", json={"name": "Mine"}, headers=headers).json()
    path = f"{url}/versions/{kept['id']}"
    other, other_url = _start(client, "versions-other@example.com")
    for answer in (
        client.get(f"{url}/versions", headers=other), client.get(path, headers=other),
        client.post(f"{url}/versions", json={"name": "x"}, headers=other),
        client.patch(path, json={"name": "x"}, headers=other), client.delete(path, headers=other),
        client.post(f"{path}/restore", json={"version": 1}, headers=other),
        # Nor through a song of one's own.
        client.get(f"{other_url}/versions/{kept['id']}", headers=other),
        client.post(f"{other_url}/versions/{kept['id']}/restore", json={"version": 1}, headers=other),
    ):
        assert answer.status_code == 404
    assert client.delete(f"/api/v1/projects/{url.rsplit('/', 1)[1]}", headers=headers).status_code == 204
    with SessionLocal() as db:
        assert db.get(CompositionVersion, kept["id"]) is None
