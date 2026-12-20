"""Redis-backed per-user upload/processing rate limit."""

# FastAPI uses Depends() markers as route dependency defaults.
# ruff: noqa: B008

from __future__ import annotations

from typing import cast

from fastapi import Depends, HTTPException
from redis import Redis

from app.auth import current_user
from app.config import settings
from app.models import User

_LOOKS_PER_UPLOAD = 3  # choosing another file before one is sent


def upload_rate_limit(user: User = Depends(current_user)) -> None:
    _count(user, "upload", settings.rate_limit_uploads_per_hour)


def look_rate_limit(user: User = Depends(current_user)) -> None:
    _count(user, "look", _LOOKS_PER_UPLOAD * settings.rate_limit_uploads_per_hour)


def _count(user: User, what: str, most: int) -> None:
    client = Redis.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=1)
    try:
        key = f"solfa:rate:{what}:{user.id}"
        count = cast(int, client.incr(key))
        if count == 1:
            client.expire(key, 3600)
        if count > most:
            raise HTTPException(429, "Upload and processing limit reached; try again later")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "Rate limit service is unavailable") from None
    finally:
        client.close()
