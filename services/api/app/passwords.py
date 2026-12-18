"""Getting back in after forgetting a password: a link by email, used once."""

# FastAPI uses Depends() markers as route dependency defaults.
# ruff: noqa: B008

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import CursorResult, delete, select, update
from sqlalchemy.orm import Session

from app.attempts import check_forgot, client_ip, signin_succeeded
from app.auth import hash_password
from app.config import settings
from app.db import SessionLocal, get_db
from app.emails import Email, send
from app.mail import mail_ready
from app.models import PasswordReset, User, UserSession

logger = logging.getLogger("solfasite.passwords")
router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

LINK_MINUTES = 30


class ForgotRequest(BaseModel):
    email: EmailStr


class ResetRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=12, max_length=256)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def reset_email(link: str) -> Email:
    return Email(
        subject="Reset your SolfaSite password",
        heading="Choose a new password",
        lines=["Someone asked to reset the password of your SolfaSite account. If it was you, choose a new one."],
        button=("Choose a new password", link),
        note=f"The link works once, for {LINK_MINUTES} minutes. If you didn't ask for it, ignore this email: "
        "your password stays as it is.",
    )


def changed_email() -> Email:
    return Email(
        subject="Your SolfaSite password was changed",
        heading="Your password was changed",
        lines=["The password of your SolfaSite account was just changed, and every device was signed out."],
        button=("Reset it again", f"{settings.public_url.rstrip('/')}/index.html?forgot=1"),
        note="If this wasn't you, reset your password again now.",
    )


def send_reset_link(email: str) -> None:
    """Runs after the reply is sent, so the reply takes as long for an address
    that has no account as for one that has."""
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            return
        token = secrets.token_urlsafe(32)
        db.execute(delete(PasswordReset).where(PasswordReset.user_id == user.id))  # only the newest link works
        db.add(PasswordReset(
            user_id=user.id, token_hash=_hash(token), expires_at=datetime.now(UTC) + timedelta(minutes=LINK_MINUTES)
        ))
        db.commit()
    # After "#", so the link's secret part is never sent to, or logged by, a server.
    link = f"{settings.public_url.rstrip('/')}/reset.html#token={token}"
    if not mail_ready():
        # Only on a developer's own computer: ``forgot`` refuses in production.
        logger.warning("Email is not set up. Password reset link: %s", link)
        return
    send(email, reset_email(link))


@router.post("/forgot", status_code=202)
def forgot(
    body: ForgotRequest, request: Request, later: BackgroundTasks, db: Session = Depends(get_db)
) -> dict[str, str]:
    """The same answer whether or not the address has an account."""
    if not mail_ready() and settings.app_env == "production":
        raise HTTPException(503, "Passwords can't be reset by email at the moment. Please try again later.")
    email = body.email.lower()
    if check_forgot(db, email, client_ip(request)):
        later.add_task(send_reset_link, email)
    if not mail_ready():
        return {"message": "Email isn't set up on this computer yet. The link is in the app's log instead."}
    return {
        "message": f"If {email} has an account, a link is on its way. It works for {LINK_MINUTES} minutes. "
        "Look in the spam folder too."
    }


@router.post("/reset", status_code=204)
def reset(body: ResetRequest, later: BackgroundTasks, db: Session = Depends(get_db)) -> None:
    """Set the new password, use up the link and end every sign-in."""
    spent = cast("CursorResult[Any]", db.execute(
        update(PasswordReset)
        .where(
            PasswordReset.token_hash == _hash(body.token), PasswordReset.used_at.is_(None),
            PasswordReset.expires_at > datetime.now(UTC),
        )
        .values(used_at=datetime.now(UTC))
        .execution_options(synchronize_session=False)
    ))
    if spent.rowcount != 1:
        db.rollback()
        raise HTTPException(410, "This link has been used or is too old. Ask for a new one.")
    user = db.scalar(
        select(User).join(PasswordReset, PasswordReset.user_id == User.id)
        .where(PasswordReset.token_hash == _hash(body.token))
    )
    assert user is not None  # links go with their account
    user.password_hash = hash_password(body.password)
    db.execute(
        delete(UserSession).where(UserSession.user_id == user.id).execution_options(synchronize_session=False)
    )
    db.commit()
    signin_succeeded(db, user.email)  # a locked account opens again
    if mail_ready():
        later.add_task(send, user.email, changed_email())
