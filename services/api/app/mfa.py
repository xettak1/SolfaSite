"""Optional email one-time-code sign-in verification."""

# FastAPI uses Depends() markers as route dependency defaults.
# ruff: noqa: B008

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import CursorResult, delete, select
from sqlalchemy.orm import Session

from app.attempts import check_mfa_code, check_mfa_email, check_signin, client_ip, mfa_code_succeeded, signin_succeeded
from app.auth import _secret, _utc, current_user, signed_in, verify_password
from app.db import get_db
from app.mail import mail_ready, send_mail
from app.models import EmailMfaChallenge, User

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
CODE_MINUTES = 10


class CodeRequest(BaseModel):
    challenge_id: str = Field(min_length=36, max_length=36)
    code: str = Field(pattern=r"^\d{8}$")


class DisableRequest(BaseModel):
    password: str = Field(min_length=12, max_length=256)


def _code_hash(challenge_id: str, code: str) -> str:
    message = f"{challenge_id}:{code}".encode()
    return hmac.new(_secret(), message, hashlib.sha256).hexdigest()


def _issue_code(db: Session, user: User, purpose: str) -> EmailMfaChallenge:
    if not mail_ready():
        raise HTTPException(503, "Email verification is unavailable. Please try again later.")
    now = datetime.now(UTC)
    db.execute(
        delete(EmailMfaChallenge).where(
            (EmailMfaChallenge.expires_at <= now)
            | ((EmailMfaChallenge.user_id == user.id) & (EmailMfaChallenge.purpose == purpose))
        )
    )
    challenge_id = str(uuid4())
    code = f"{secrets.randbelow(100_000_000):08d}"
    challenge = EmailMfaChallenge(
        id=challenge_id,
        user_id=user.id,
        purpose=purpose,
        code_hash=_code_hash(challenge_id, code),
        created_at=now,
        expires_at=now + timedelta(minutes=CODE_MINUTES),
    )
    db.add(challenge)
    db.commit()
    label = "sign-in" if purpose == "signin" else "MFA setup"
    if not send_mail(
        user.email,
        f"Your SolfaSite {label} code",
        f"Your SolfaSite {label} code is {code}.\n\n"
        f"It works once and expires in {CODE_MINUTES} minutes. If you did not request it, ignore this email.\n",
    ):
        db.delete(challenge)
        db.commit()
        raise HTTPException(503, "We couldn't send the verification email. Please try again later.")
    return challenge


def issue_login_code(db: Session, user: User) -> EmailMfaChallenge:
    return _issue_code(db, user, "signin")


def _consume_code(db: Session, challenge: EmailMfaChallenge, code: str) -> bool:
    now = datetime.now(UTC)
    result = cast(
        "CursorResult[Any]",
        db.execute(
            delete(EmailMfaChallenge)
            .where(
                EmailMfaChallenge.id == challenge.id,
                EmailMfaChallenge.expires_at > now,
                EmailMfaChallenge.code_hash == _code_hash(challenge.id, code),
            )
            .execution_options(synchronize_session=False)
        ),
    )
    return result.rowcount == 1


@router.get("/mfa")
def mfa_status(user: User = Depends(current_user)) -> dict[str, bool]:
    return {"enabled": user.email_mfa_enabled, "email_verified": user.email_verified}


@router.post("/mfa/enable", status_code=202)
def begin_mfa_enable(
    request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, str]:
    if user.email_mfa_enabled:
        raise HTTPException(409, "Email verification is already enabled.")
    check_mfa_email(db, user.email, client_ip(request))
    challenge = _issue_code(db, user, "enable")
    return {"challenge_id": challenge.id, "message": f"Enter the code emailed to you within {CODE_MINUTES} minutes."}


@router.post("/mfa/enable/confirm")
def confirm_mfa_enable(
    body: CodeRequest, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, bool]:
    ip = client_ip(request)
    check_mfa_code(db, user.email, ip)
    challenge = db.scalar(
        select(EmailMfaChallenge).where(
            EmailMfaChallenge.id == body.challenge_id,
            EmailMfaChallenge.user_id == user.id,
            EmailMfaChallenge.purpose == "enable",
        )
    )
    if challenge is None or _utc(challenge.expires_at) <= datetime.now(UTC):
        raise HTTPException(410, "That verification code expired. Start setup again.")
    if not _consume_code(db, challenge, body.code):
        db.rollback()
        raise HTTPException(401, "That verification code is incorrect or has already been used.")
    user.email_verified = True
    user.email_mfa_enabled = True
    db.commit()
    mfa_code_succeeded(db, user.email, ip)
    return {"enabled": True, "email_verified": True}


@router.post("/mfa/disable")
def disable_mfa(
    body: DisableRequest, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, bool]:
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "The password doesn't match.")
    user.email_mfa_enabled = False
    db.execute(
        delete(EmailMfaChallenge)
        .where(EmailMfaChallenge.user_id == user.id)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return {"enabled": False, "email_verified": user.email_verified}


@router.post("/token/mfa")
def finish_mfa_login(body: CodeRequest, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    challenge = db.scalar(
        select(EmailMfaChallenge).where(
            EmailMfaChallenge.id == body.challenge_id,
            EmailMfaChallenge.purpose == "signin",
        )
    )
    if challenge is None or _utc(challenge.expires_at) <= datetime.now(UTC):
        raise HTTPException(410, "That sign-in code expired. Sign in again to get a new one.")
    user = db.get(User, challenge.user_id)
    if user is None or not user.email_mfa_enabled:
        raise HTTPException(410, "That sign-in request is no longer valid. Sign in again.")
    ip = client_ip(request)
    check_signin(db, user.email, ip)
    if not _consume_code(db, challenge, body.code):
        db.rollback()
        raise HTTPException(401, "That verification code is incorrect or has already been used.")
    db.commit()
    signin_succeeded(db, user.email, ip)
    return signed_in(db, user)
