"""Password hashing and signed bearer tokens using the Python standard library."""

# FastAPI uses Depends() markers as route dependency defaults.
# ruff: noqa: B008

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import CursorResult, delete, or_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import User, UserSession

bearer = HTTPBearer(auto_error=False)
_local_secret = os.urandom(32)
_SEEN_EVERY_SECONDS = 15  # how often activity is written to the database


def _secret() -> bytes:
    return settings.secret_key.encode() if settings.secret_key else _local_secret


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return f"{salt.hex()}:{digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        salt_hex, digest_hex = encoded.split(":", 1)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 310_000)
        return hmac.compare_digest(digest.hex(), digest_hex)
    except ValueError:
        return False


def issue_token(db: Session, user: User) -> str:
    """Start a session for the user and return the token that names it."""
    now = datetime.now(UTC)
    session = UserSession(
        user_id=user.id, last_seen_at=now, expires_at=now + timedelta(seconds=settings.token_ttl_seconds)
    )
    db.add(session)
    db.commit()
    token_payload = {"sub": user.id, "sid": session.id, "exp": int(time.time()) + settings.token_ttl_seconds}
    payload = base64.urlsafe_b64encode(json.dumps(token_payload).encode()).rstrip(b"=")
    signature = hmac.new(_secret(), payload, hashlib.sha256).digest()
    return payload.decode() + "." + base64.urlsafe_b64encode(signature).rstrip(b"=").decode()


def signed_in(db: Session, user: User) -> dict[str, Any]:
    return {
        "access_token": issue_token(db, user),
        "token_type": "bearer",
        "expires_in": settings.token_ttl_seconds,
        "idle_timeout_seconds": settings.session_idle_minutes * 60,
    }


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)  # SQLite drops the zone


def idle_cutoff(now: datetime) -> datetime:
    """Sessions last active before this have been idle too long."""
    return now - timedelta(minutes=settings.session_idle_minutes)


def end_dead_sessions(db: Session) -> int:
    """Remove every session that is idle or past its longest life; returns how many."""
    now = datetime.now(UTC)
    dead = delete(UserSession).where(
        or_(UserSession.last_seen_at < idle_cutoff(now), UserSession.expires_at < now)
    ).execution_options(synchronize_session=False)
    count = cast("CursorResult[Any]", db.execute(dead)).rowcount
    db.commit()
    return count


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def current_session(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> UserSession:
    """The live session a request belongs to.

    Any request counts as activity, except the ones a page makes by itself
    (``X-Background: 1``, such as progress polling), so a page left open does
    not keep its own session alive.
    """
    unauthorized = _unauthorized("Valid bearer token required")
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized
    try:
        payload_part, signature_part = credentials.credentials.split(".", 1)
        expected = hmac.new(_secret(), payload_part.encode(), hashlib.sha256).digest()
        supplied = base64.urlsafe_b64decode(signature_part + "=" * (-len(signature_part) % 4))
        if not hmac.compare_digest(expected, supplied):
            raise ValueError("signature")
        payload = json.loads(base64.urlsafe_b64decode(payload_part + "=" * (-len(payload_part) % 4)))
        if int(payload["exp"]) < int(time.time()):
            raise ValueError("expired")
        session = db.scalar(
            select(UserSession).where(UserSession.id == payload["sid"], UserSession.user_id == payload["sub"])
        )
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise unauthorized from None
    if session is None:
        raise unauthorized
    now = datetime.now(UTC)
    seen = _utc(session.last_seen_at)
    if seen < idle_cutoff(now) or _utc(session.expires_at) < now:
        db.execute(delete(UserSession).where(UserSession.id == session.id))
        db.commit()
        raise _unauthorized("You were signed out because the page was not in use")
    if request.headers.get("x-background") != "1" and (now - seen).total_seconds() >= _SEEN_EVERY_SECONDS:
        session.last_seen_at = now
        db.commit()
    return session


def current_user(session: UserSession = Depends(current_session), db: Session = Depends(get_db)) -> User:
    user = db.get(User, session.user_id)
    if user is None:
        raise _unauthorized("Valid bearer token required")
    return user
