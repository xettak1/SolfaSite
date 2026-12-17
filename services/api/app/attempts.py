"""Limits on guessing: how often a password, an account or a reset link may be tried.

Each try is a row that counts for a while. The email address and the network
address are stored only as keyed hashes. A try is counted before the password
is looked at, so many at once can't slip past the limit, and a correct sign-in
takes its own tries back.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.auth import _secret, _utc
from app.config import settings
from app.models import AuthAttempt

WINDOWS = {
    "signin": timedelta(minutes=15),
    "register": timedelta(hours=1),
    "forgot": timedelta(hours=1),
    "mfa": timedelta(minutes=15),
    "mfa_code": timedelta(minutes=15),
}


def _hash(value: str) -> str:
    return hmac.new(_secret(), value.encode(), hashlib.sha256).hexdigest()


def client_ip(request: Request) -> str:
    """The caller's address. Behind the web server, uvicorn has already put the
    real one here (``FORWARDED_ALLOW_IPS``); a header is never trusted directly."""
    return request.client.host if request.client else "unknown"


def _wait(db: Session, kind: str, limit: int, *where: object) -> int:
    """Seconds until another try is allowed; 0 when it is allowed now."""
    now = datetime.now(UTC)
    times = db.scalars(
        select(AuthAttempt.at)
        .where(AuthAttempt.kind == kind, AuthAttempt.at > now - WINDOWS[kind], *where)  # type: ignore[arg-type]
        .order_by(AuthAttempt.at.desc())
        .limit(limit + 1)
    ).all()
    if len(times) <= limit:
        return 0
    # Allowed again once the oldest of the tries before this one no longer counts.
    return max(1, int((_utc(times[limit]) + WINDOWS[kind] - now).total_seconds()))


def _refuse(seconds: int, advice: str = "") -> HTTPException:
    minutes = max(1, -(-seconds // 60))
    text = f"Too many tries. Please wait {minutes} minute{'' if minutes == 1 else 's'} and try again{advice}."
    return HTTPException(429, text, headers={"Retry-After": str(seconds)})


def _add(db: Session, kind: str, email: str, ip: str) -> AuthAttempt:
    attempt = AuthAttempt(kind=kind, email_hash=_hash(email.lower()), ip_hash=_hash(ip))
    db.add(attempt)
    db.commit()
    return attempt


def _drop(db: Session, attempt: AuthAttempt) -> None:
    """A refused try doesn't count, so waiting as long as asked is enough."""
    db.delete(attempt)
    db.commit()


def check_signin(db: Session, email: str, ip: str) -> None:
    """Count a sign-in as failed until ``signin_succeeded`` says otherwise."""
    attempt = _add(db, "signin", email, ip)
    same_email = AuthAttempt.email_hash == attempt.email_hash
    same_ip = AuthAttempt.ip_hash == attempt.ip_hash
    wait = max(
        _wait(db, "signin", settings.signin_tries, same_email, same_ip),
        # Guessing one account from many places, and many accounts from one place.
        _wait(db, "signin", settings.signin_tries_per_account, same_email),
        _wait(db, "signin", settings.signin_tries_per_address, same_ip),
    )
    if wait:
        _drop(db, attempt)
        raise _refuse(wait, ", or reset your password")


def signin_succeeded(db: Session, email: str, ip: str | None = None) -> None:
    """Forget the failed tries on this account: from one address, or from all."""
    where = [AuthAttempt.kind == "signin", AuthAttempt.email_hash == _hash(email.lower())]
    if ip is not None:
        where.append(AuthAttempt.ip_hash == _hash(ip))
    db.execute(delete(AuthAttempt).where(*where).execution_options(synchronize_session=False))
    db.commit()


def check_register(db: Session, email: str, ip: str) -> None:
    attempt = _add(db, "register", email, ip)
    wait = _wait(db, "register", settings.accounts_per_address_per_hour, AuthAttempt.ip_hash == attempt.ip_hash)
    if wait:
        _drop(db, attempt)
        raise _refuse(wait)


def check_forgot(db: Session, email: str, ip: str) -> bool:
    """Whether to send another link. Too many for one account is not told to the
    caller, who would learn from it; too many from one address is."""
    attempt = _add(db, "forgot", email, ip)
    wait = _wait(db, "forgot", settings.resets_per_address_per_hour, AuthAttempt.ip_hash == attempt.ip_hash)
    if wait:
        _drop(db, attempt)
        raise _refuse(wait)
    if _wait(db, "forgot", settings.resets_per_account_per_hour, AuthAttempt.email_hash == attempt.email_hash):
        _drop(db, attempt)
        return False
    return True


def check_mfa_email(db: Session, email: str, ip: str) -> None:
    """Limit MFA enrollment emails per account and caller address."""
    attempt = _add(db, "mfa", email, ip)
    same_email = AuthAttempt.email_hash == attempt.email_hash
    same_ip = AuthAttempt.ip_hash == attempt.ip_hash
    wait = max(
        _wait(db, "mfa", 3, same_email),
        _wait(db, "mfa", 10, same_ip),
    )
    if wait:
        _drop(db, attempt)
        raise _refuse(wait)


def check_mfa_code(db: Session, email: str, ip: str) -> None:
    """Limit MFA enrollment code guesses per account and caller address."""
    attempt = _add(db, "mfa_code", email, ip)
    same_email = AuthAttempt.email_hash == attempt.email_hash
    same_ip = AuthAttempt.ip_hash == attempt.ip_hash
    wait = max(
        _wait(db, "mfa_code", settings.signin_tries, same_email, same_ip),
        _wait(db, "mfa_code", settings.signin_tries_per_account, same_email),
        _wait(db, "mfa_code", settings.signin_tries_per_address, same_ip),
    )
    if wait:
        _drop(db, attempt)
        raise _refuse(wait)


def mfa_code_succeeded(db: Session, email: str, ip: str) -> None:
    db.execute(
        delete(AuthAttempt)
        .where(
            AuthAttempt.kind == "mfa_code",
            AuthAttempt.email_hash == _hash(email.lower()),
            AuthAttempt.ip_hash == _hash(ip),
        )
        .execution_options(synchronize_session=False)
    )
    db.commit()


def forget_old_attempts(db: Session) -> None:
    db.execute(
        delete(AuthAttempt)
        .where(AuthAttempt.at < datetime.now(UTC) - max(WINDOWS.values()))
        .execution_options(synchronize_session=False)
    )
    db.commit()
