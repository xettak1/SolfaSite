"""Limits on guessing, and getting back in after forgetting a password."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

from app import emails, passwords
from app.config import settings
from app.db import SessionLocal
from app.main import app
from app.models import AuthAttempt, PasswordReset, User

OLD, NEW = "correct-horse-battery", "a-better-horse-battery"


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        with SessionLocal() as db:
            db.execute(delete(AuthAttempt))
            db.commit()
        yield test_client


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str]]:
    mails: list[tuple[str, str, str]] = []
    monkeypatch.setattr(passwords, "mail_ready", lambda: True)

    def send(message: EmailMessage) -> bool:
        text = message.get_body(("plain",))
        assert text is not None
        mails.append((message["To"], message["Subject"], text.get_content()))
        return True

    monkeypatch.setattr(emails, "deliver", send)
    return mails


def _register(client: TestClient, email: str) -> str:
    answer = client.post("/api/v1/auth/register", json={"email": email, "password": OLD})
    assert answer.status_code == 201
    return str(answer.json()["access_token"])


def _sign_in(client: TestClient, email: str, password: str) -> int:
    return client.post("/api/v1/auth/token", json={"email": email, "password": password}).status_code


def _link(mail: tuple[str, str, str]) -> str:
    found = re.search(r"/reset\.html#token=(\S+)", mail[2])
    assert found
    return found.group(1)


def test_guessing_stops_even_with_the_right_password(client: TestClient) -> None:
    _register(client, "guessed@example.com")
    assert [_sign_in(client, "guessed@example.com", "wrong-password-here") for _ in range(5)] == [401] * 5
    refused = client.post("/api/v1/auth/token", json={"email": "Guessed@example.com", "password": OLD})
    assert refused.status_code == 429 and 0 < int(refused.headers["retry-after"]) <= 900
    assert "reset your password" in refused.json()["error"]["message"]
    # Waiting is enough, and trying while refused doesn't make the wait longer.
    with SessionLocal() as db:
        assert len(db.scalars(select(AuthAttempt).where(AuthAttempt.kind == "signin")).all()) == 5
        db.execute(update(AuthAttempt).values(at=datetime.now(UTC) - timedelta(minutes=16)))
        db.commit()
    assert _sign_in(client, "guessed@example.com", OLD) == 200


def test_a_right_password_clears_the_count(client: TestClient) -> None:
    _register(client, "typo@example.com")
    for _ in range(3):
        for _ in range(4):
            assert _sign_in(client, "typo@example.com", "wrong-password-here") == 401
        assert _sign_in(client, "typo@example.com", OLD) == 200


def test_one_address_cannot_try_many_accounts(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(settings.__dict__, "signin_tries_per_address", 6)
    codes = [_sign_in(client, f"nobody{n}@example.com", "wrong-password-here") for n in range(8)]
    assert codes == [401] * 6 + [429] * 2


def test_a_claimed_address_is_not_believed(client: TestClient) -> None:
    body = {"email": "header@example.com", "password": "wrong-password-here"}
    codes = [
        client.post("/api/v1/auth/token", json=body, headers={"X-Forwarded-For": f"10.0.0.{n}"}).status_code
        for n in range(6)
    ]
    assert codes[-1] == 429


def test_new_accounts_are_limited(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(settings.__dict__, "accounts_per_address_per_hour", 2)
    codes = [
        client.post("/api/v1/auth/register", json={"email": f"many{n}@example.com", "password": OLD}).status_code
        for n in range(3)
    ]
    assert codes == [201, 201, 429]


def test_a_forgotten_password_is_replaced_once(client: TestClient, sent: list[tuple[str, str, str]]) -> None:
    token = _register(client, "forgetful@example.com")
    for _ in range(6):
        _sign_in(client, "forgetful@example.com", "wrong-password-here")
    assert _sign_in(client, "forgetful@example.com", OLD) == 429
    known = client.post("/api/v1/auth/forgot", json={"email": "Forgetful@example.com"})
    assert known.status_code == 202 and [mail[0] for mail in sent] == ["forgetful@example.com"]
    secret = _link(sent[0])
    with SessionLocal() as db:
        assert secret not in [row.token_hash for row in db.scalars(select(PasswordReset))]

    short = client.post("/api/v1/auth/reset", json={"token": secret, "password": "short"})
    assert short.status_code == 422
    assert client.post("/api/v1/auth/reset", json={"token": secret, "password": NEW}).status_code == 204
    # Every sign-in has ended, the old password is gone, and the account is open again.
    assert client.get("/api/v1/projects", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert _sign_in(client, "forgetful@example.com", OLD) == 401
    assert _sign_in(client, "forgetful@example.com", NEW) == 200
    assert "was changed" in sent[1][1]
    again = client.post("/api/v1/auth/reset", json={"token": secret, "password": "yet-another-password"})
    assert again.status_code == 410


def test_the_answer_does_not_tell_who_has_an_account(client: TestClient, sent: list[tuple[str, str, str]]) -> None:
    _register(client, "member@example.com")
    member = client.post("/api/v1/auth/forgot", json={"email": "member@example.com"})
    stranger = client.post("/api/v1/auth/forgot", json={"email": "stranger@example.com"})
    assert member.status_code == stranger.status_code == 202
    assert member.json()["message"].replace("member", "") == stranger.json()["message"].replace("stranger", "")
    assert len(sent) == 1
    for _ in range(5):  # more requests look the same, but send no more than three emails an hour
        assert client.post("/api/v1/auth/forgot", json={"email": "member@example.com"}).status_code == 202
    assert len(sent) == 3


def test_only_the_newest_link_works_and_not_for_long(client: TestClient, sent: list[tuple[str, str, str]]) -> None:
    _register(client, "twice@example.com")
    for _ in range(2):
        client.post("/api/v1/auth/forgot", json={"email": "twice@example.com"})
    first, second = _link(sent[0]), _link(sent[1])
    assert client.post("/api/v1/auth/reset", json={"token": first, "password": NEW}).status_code == 410
    with SessionLocal() as db:
        db.execute(update(PasswordReset).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        db.commit()
    assert client.post("/api/v1/auth/reset", json={"token": second, "password": NEW}).status_code == 410
    assert _sign_in(client, "twice@example.com", OLD) == 200


def test_without_email_production_says_so(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(settings.__dict__, "app_env", "production")
    assert client.post("/api/v1/auth/forgot", json={"email": "a@example.com"}).status_code == 503


def test_cleaning_up_keeps_accounts(client: TestClient, sent: list[tuple[str, str, str]]) -> None:
    from workers.tasks import cleanup_idle_sessions

    _register(client, "tidy@example.com")
    _sign_in(client, "tidy@example.com", "wrong-password-here")
    client.post("/api/v1/auth/forgot", json={"email": "tidy@example.com"})
    with SessionLocal() as db:
        old = datetime.now(UTC) - timedelta(days=2)
        db.execute(update(AuthAttempt).values(at=old))
        db.execute(update(PasswordReset).values(expires_at=old))
        db.commit()
    cleanup_idle_sessions()
    with SessionLocal() as db:
        assert not db.scalars(select(AuthAttempt)).all() and not db.scalars(select(PasswordReset)).all()
        assert db.scalar(select(User).where(User.email == "tidy@example.com")) is not None
