from __future__ import annotations

import re
from collections.abc import Iterator
from email.message import EmailMessage

import pytest
from fastapi.testclient import TestClient

from app import emails, mfa
from app.config import settings
from app.main import app

PASSWORD = "correct-horse-battery"


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str, str | None]]:
    messages: list[tuple[str, str, str, str | None]] = []

    def send(message: EmailMessage) -> bool:
        text, html = message.get_body(("plain",)), message.get_body(("html",))
        assert text is not None and html is not None
        messages.append((message["To"], message["Subject"], text.get_content(), html.get_content()))
        return True

    monkeypatch.setattr(mfa, "mail_ready", lambda: True)
    monkeypatch.setattr(emails, "deliver", send)
    return messages


def register(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def code_from(message: tuple[str, str, str, str | None]) -> str:
    match = re.search(r"code is (\d{6})", message[2])
    assert match
    return match.group(1)


def test_email_mfa_issues_a_zero_padded_six_digit_code(
    client: TestClient, sent: list[tuple[str, str, str, str | None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = register(client, "mfa-six-digits@example.com")
    monkeypatch.setattr(mfa.secrets, "randbelow", lambda upper: 7)

    started = client.post("/api/v1/auth/mfa/enable", headers=headers)

    assert started.status_code == 202
    assert code_from(sent[-1]) == "000007"
    assert sent[-1][3] is not None
    assert "Activity details" in sent[-1][2]
    assert "IP address:" in sent[-1][2] and "Device:" in sent[-1][2]
    assert "<h1" in sent[-1][3]
    assert "000007" in sent[-1][3]
    challenge = started.json()["challenge_id"]
    too_long = client.post(
        "/api/v1/auth/mfa/enable/confirm",
        headers=headers,
        json={"challenge_id": challenge, "code": "00000007"},
    )
    assert too_long.status_code == 422
    confirmed = client.post(
        "/api/v1/auth/mfa/enable/confirm",
        headers=headers,
        json={"challenge_id": challenge, "code": "000007"},
    )
    assert confirmed.status_code == 200


def test_email_mfa_requires_verified_email_then_gates_each_new_signin(
    client: TestClient, sent: list[tuple[str, str, str, str | None]]
) -> None:
    headers = register(client, "mfa@example.com")
    status = client.get("/api/v1/auth/mfa", headers=headers).json()
    assert status["enabled"] is False and status["email_verified"] is False

    started = client.post("/api/v1/auth/mfa/enable", headers=headers)
    assert started.status_code == 202
    challenge = started.json()["challenge_id"]
    enabled = client.post(
        "/api/v1/auth/mfa/enable/confirm",
        headers=headers,
        json={"challenge_id": challenge, "code": code_from(sent[-1])},
    )
    assert enabled.status_code == 200
    assert enabled.json()["enabled"] is True and enabled.json()["email_verified"] is True

    password_step = client.post("/api/v1/auth/token", json={"email": "mfa@example.com", "password": PASSWORD})
    assert password_step.status_code == 200
    pending = password_step.json()
    assert pending["mfa_required"] and "access_token" not in pending
    otp = code_from(sent[-1])
    wrong = "000000" if otp != "000000" else "000001"
    assert (
        client.post("/api/v1/auth/token/mfa", json={"challenge_id": pending["challenge_id"], "code": wrong}).status_code
        == 401
    )

    completed = client.post("/api/v1/auth/token/mfa", json={"challenge_id": pending["challenge_id"], "code": otp})
    assert completed.status_code == 200 and completed.json()["access_token"]
    assert (
        client.post("/api/v1/auth/token/mfa", json={"challenge_id": pending["challenge_id"], "code": otp}).status_code
        == 410
    )


def test_disabling_email_mfa_requires_the_password(
    client: TestClient, sent: list[tuple[str, str, str, str | None]]
) -> None:
    headers = register(client, "disable@example.com")
    pending = client.post("/api/v1/auth/mfa/enable", headers=headers).json()
    client.post(
        "/api/v1/auth/mfa/enable/confirm",
        headers=headers,
        json={"challenge_id": pending["challenge_id"], "code": code_from(sent[-1])},
    )

    wrong = client.post("/api/v1/auth/mfa/disable", headers=headers, json={"password": "wrong-password-here"})
    assert wrong.status_code == 401
    disabled = client.post("/api/v1/auth/mfa/disable", headers=headers, json={"password": PASSWORD})
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False and disabled.json()["email_verified"] is True
    assert client.post("/api/v1/auth/token", json={"email": "disable@example.com", "password": PASSWORD}).json()[
        "access_token"
    ]


def test_mfa_cannot_be_enabled_without_email_delivery(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    headers = register(client, "no-mail@example.com")
    monkeypatch.setattr(mfa, "mail_ready", lambda: False)

    result = client.post("/api/v1/auth/mfa/enable", headers=headers)

    assert result.status_code == 503
    assert client.get("/api/v1/auth/mfa", headers=headers).json()["enabled"] is False


def test_mfa_enrollment_code_guesses_are_rate_limited(
    client: TestClient, sent: list[tuple[str, str, str, str | None]]
) -> None:
    headers = register(client, "limited-mfa@example.com")
    pending = client.post("/api/v1/auth/mfa/enable", headers=headers).json()
    correct_code = code_from(sent[-1])
    wrong_code = "000000" if correct_code != "000000" else "000001"

    for _ in range(settings.signin_tries):
        response = client.post(
            "/api/v1/auth/mfa/enable/confirm",
            headers=headers,
            json={"challenge_id": pending["challenge_id"], "code": wrong_code},
        )
        assert response.status_code == 401

    blocked = client.post(
        "/api/v1/auth/mfa/enable/confirm",
        headers=headers,
        json={"challenge_id": pending["challenge_id"], "code": correct_code},
    )
    assert blocked.status_code == 429
