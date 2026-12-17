"""Optional email one-time-code sign-in verification."""

# FastAPI uses Depends() markers as route dependency defaults.
# ruff: noqa: B008

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from html import escape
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
    code: str = Field(pattern=r"^\d{6}$")


class DisableRequest(BaseModel):
    password: str = Field(min_length=12, max_length=256)


def _code_hash(challenge_id: str, code: str) -> str:
    message = f"{challenge_id}:{code}".encode()
    return hmac.new(_secret(), message, hashlib.sha256).hexdigest()


def _issue_code(db: Session, user: User, purpose: str, request: Request) -> EmailMfaChallenge:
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
    code = f"{secrets.randbelow(1_000_000):06d}"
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
    action = "sign-in" if purpose == "signin" else "email MFA setup"
    action_title = "Sign-in" if purpose == "signin" else "Email MFA setup"
    timestamp = now.strftime("%Y-%m-%d %H:%M UTC")
    ip_address = client_ip(request)
    device = request.headers.get("user-agent", "Unavailable").replace("\r", " ").replace("\n", " ")[:160]
    subject = "Your SolfaSite verification code"
    text = (
        "SOLFASITE ACCOUNT SECURITY\n\n"
        f"Verification code for {action_title}\n\n"
        "Hi,\n\n"
        f"Use this code to complete your {action} request:\n\n"
        f"Your SolfaSite verification code is {code}.\n\n"
        f"This code is valid for {CODE_MINUTES} minutes and can be used once. Never share it.\n\n"
        "Activity details\n"
        f"Account: {user.email}\n"
        f"Action: {action_title}\n"
        f"Time: {timestamp}\n"
        f"IP address: {ip_address}\n"
        f"Device: {device}\n\n"
        "If you did not initiate this request, ignore this email and consider changing your password.\n"
    )
    html = f"""<!doctype html>
<html lang="en">
<body style="margin:0;background:#f3f5f8;color:#182230;font-family:Arial,sans-serif">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="padding:32px 12px">
    <tr><td align="center">
      <table role="presentation" width="560" cellspacing="0" cellpadding="0"
        style="max-width:560px;background:#fff;border:1px solid #e3e8ef;border-radius:12px">
        <tr><td style="padding:32px">
          <p style="margin:0 0 24px;color:#4254a5;font-size:13px;font-weight:bold;letter-spacing:1px">
            SOLFASITE ACCOUNT SECURITY
          </p>
          <h1 style="margin:0 0 12px;font-size:24px">Verification code</h1>
          <p style="margin:0 0 24px;color:#475467">
            Use this code to complete your {escape(action)} request.
          </p>
          <div style="padding:20px;text-align:center;background:#f3f5f8;border-radius:8px">
            <span style="font-size:32px;font-weight:bold;letter-spacing:9px;color:#182230">{escape(code)}</span>
          </div>
          <p style="margin:16px 0 28px;color:#475467;font-size:14px">
            Valid for {CODE_MINUTES} minutes and can be used once. Never share this code.
          </p>
          <h2 style="margin:0 0 12px;font-size:16px">Activity details</h2>
          <table role="presentation" cellspacing="0" cellpadding="5" style="font-size:14px">
            <tr><td style="color:#667085">Account</td><td>{escape(user.email)}</td></tr>
            <tr><td style="color:#667085">Action</td><td>{escape(action_title)}</td></tr>
            <tr><td style="color:#667085">Time</td><td>{escape(timestamp)}</td></tr>
            <tr><td style="color:#667085">IP address</td><td>{escape(ip_address)}</td></tr>
            <tr><td style="color:#667085">Device</td><td>{escape(device)}</td></tr>
          </table>
          <p style="margin:28px 0 0;color:#475467;font-size:14px">
            If you did not initiate this request, ignore this email and consider changing your password.
          </p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body>
</html>"""
    if not send_mail(
        user.email,
        subject,
        text,
        html,
    ):
        db.delete(challenge)
        db.commit()
        raise HTTPException(503, "We couldn't send the verification email. Please try again later.")
    return challenge


def issue_login_code(db: Session, user: User, request: Request) -> EmailMfaChallenge:
    return _issue_code(db, user, "signin", request)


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
    challenge = _issue_code(db, user, "enable", request)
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
