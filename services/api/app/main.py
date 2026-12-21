"""FastAPI application for authenticated score-to-solfa conversion."""

# FastAPI uses Depends() markers as route dependency defaults.
# ruff: noqa: B008

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import logging
import os
import re
import time
import uuid
from collections.abc import Mapping
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any, Literal, cast

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.attempts import check_register, check_signin, client_ip, signin_succeeded
from app.auth import current_session, current_user, hash_password, signed_in, verify_password
from app.collaboration import router as collaboration_router
from app.compositions import router as compositions_router
from app.compositions import song_as_revision
from app.config import settings
from app.db import Base, engine, get_db
from app.jobs import end_if_stopped
from app.library import ShareRequest, share, solfa_key_label
from app.library import router as library_router
from app.limits import look_rate_limit, upload_rate_limit
from app.mfa import issue_login_code
from app.mfa import router as mfa_router
from app.models import (
    Composition,
    FindingAck,
    Job,
    Project,
    Revision,
    SharedScore,
    SharedScoreEditRequest,
    SharedScoreVersion,
    SharedScoreWorkspace,
    Upload,
    User,
    UserSession,
    now_utc,
)
from app.passwords import router as passwords_router
from app.plain import edit_message, finding_category, finding_message, job_message, upload_message
from app.queue import celery_app
from app.schemas import (
    CorrectionRequest,
    Credentials,
    ExportRequest,
    FindingAckRequest,
    InterpretationRequest,
    ProcessRequest,
    ProfileUpdate,
    ProjectCreate,
    SolfaToStaffRequest,
)
from app.storage import storage
from app.versions import router as versions_router
from music_engine.editing import ScoreEditBatch

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("solfasite.api")


@asynccontextmanager
async def lifespan(_: FastAPI) -> Any:
    if settings.database_url.startswith("sqlite"):
        Base.metadata.create_all(engine)
    yield


_PRODUCTION = os.getenv("APP_ENV", "development") == "production"
# The API's own pages (/docs, /redoc) map every route for anyone; they stay on the developer's computer.
app = FastAPI(
    title="SolfaSite API", version="1.0.0", lifespan=lifespan,
    docs_url=None if _PRODUCTION else "/docs", redoc_url=None if _PRODUCTION else "/redoc",
    openapi_url=None if _PRODUCTION else "/openapi.json",
)
if _PRODUCTION and len(settings.secret_key) < 32:
    raise RuntimeError("SECRET_KEY must contain at least 32 characters in production")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip() for origin in os.getenv("ALLOWED_ORIGINS", "http://localhost:3000").split(",") if origin.strip()
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
)


# Sent with every answer. The pages load only from here, from Google's fonts and from the Tailwind
# script; their own scripts are inline, so 'unsafe-inline' stays until they move into files.
_CONTENT = "; ".join((
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline' https://cdn.tailwindcss.com",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' https://fonts.gstatic.com",
    "img-src 'self' data: blob:",  # the sheet beside the composer is shown from a blob
    "media-src 'self' blob:",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",  # no other site may show these pages inside its own
))
SECURITY_HEADERS = {
    "Content-Security-Policy": _CONTENT,
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    # Browsers heed it only over HTTPS: a year of HTTPS only, for the site and its www.
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}


@app.middleware("http")
async def request_id_middleware(request: Request, call_next: Any) -> Response:
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    if not re.fullmatch(r"[A-Za-z0-9._:-]{1,100}", request_id):
        request_id = str(uuid.uuid4())
    request.state.request_id = request_id
    started = time.monotonic()
    response: Any = await call_next(request)
    if response.headers.get("content-type", "").startswith("application/json"):
        body = b"".join([chunk async for chunk in response.body_iterator])
        # The body is read now, so whatever happens below it has to be sent again.
        plain_headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
        response = Response(body, response.status_code, plain_headers, background=response.background)
        try:
            payload = json.loads(body)
            if isinstance(payload, dict):
                payload.setdefault("request_id", request_id)
                response_headers = dict(response.headers)
                response_headers.pop("content-length", None)
                response = JSONResponse(
                    payload, status_code=response.status_code, headers=response_headers, background=response.background
                )
        except (json.JSONDecodeError, UnicodeDecodeError):
            pass
    response.headers["X-Request-ID"] = request_id
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    logger.info(
        "request_id=%s method=%s path=%s status=%d duration_ms=%d",
        request_id,
        request.method,
        request.url.path,
        response.status_code,
        int((time.monotonic() - started) * 1000),
    )
    return cast(Response, response)


# Added last so that it runs last: the step above reads each JSON reply and must
# see it before it is compressed. Scores and drawings shrink about tenfold.
app.add_middleware(GZipMiddleware, minimum_size=2000)


def error_response(
    request: Request,
    status: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details or {},
                "request_id": getattr(request.state, "request_id", "unknown"),
            }
        },
        headers=headers,
    )


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    code = {
        401: "unauthorized",
        403: "forbidden",
        404: "not_found",
        409: "conflict",
        413: "upload_too_large",
        429: "rate_limited",
    }.get(exc.status_code, "request_error")
    message = exc.detail if isinstance(exc.detail, str) else "Request failed"
    return error_response(
        request,
        exc.status_code,
        code,
        message,
        exc.detail if isinstance(exc.detail, dict) else {},
        exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    return error_response(
        request, 422, "validation_error", "Something in that request wasn't filled in correctly",
        {"errors": jsonable_encoder(exc.errors())},
    )


@app.exception_handler(Exception)
async def internal_error(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("request_id=%s unhandled API error", getattr(request.state, "request_id", "unknown"))
    return error_response(request, 500, "internal_error", "Something went wrong on our side. Please try again.")

app.include_router(compositions_router)
app.include_router(versions_router)
app.include_router(library_router)
app.include_router(passwords_router)
app.include_router(mfa_router)
app.include_router(collaboration_router)


def owned_project(db: Session, project_id: str, user: User) -> Project:
    project = db.scalar(select(Project).where(Project.id == project_id, Project.owner_id == user.id))
    if project is None:
        raise HTTPException(404, "Project not found")
    project.last_accessed_at = now_utc()
    db.commit()
    return project


def accessible_project(db: Session, project_id: str, user: User) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(404, "Project not found")
    if project.owner_id != user.id:
        workspace = db.scalar(select(SharedScoreWorkspace).where(SharedScoreWorkspace.project_id == project.id))
        if workspace is None:
            raise HTTPException(404, "Project not found")
        request = db.scalar(
            select(SharedScoreEditRequest).where(
                SharedScoreEditRequest.shared_score_id == workspace.shared_score_id,
                SharedScoreEditRequest.requester_id == user.id,
                SharedScoreEditRequest.status == "approved",
            )
        )
        if request is None:
            raise HTTPException(404, "Project not found")
    project.last_accessed_at = now_utc()
    db.commit()
    return project
def finding_ack_key(finding: Mapping[str, Any]) -> str:
    """Stable identity of a finding: code + message + affected references.

    The client echoes this back to acknowledge (resolve) a finding. The key
    changes automatically when the finding's wording or target changes, so an
    acknowledgement never sticks to a different finding after re-verification.
    """
    payload = {
        "code": str(finding.get("code") or ""),
        "message": str(finding.get("message") or ""),
        "affected": sorted(str(item) for item in finding.get("affected") or []),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def merge_acks(db: Session, project_id: str, findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Attach ``ack_key`` to every finding; mark acknowledged ones reviewed."""
    keys = [finding_ack_key(finding) for finding in findings]
    rows: list[FindingAck] = []
    if keys:
        rows = list(
            db.scalars(
                select(FindingAck).where(
                    FindingAck.project_id == project_id,
                    FindingAck.finding_key.in_(set(keys)),
                )
            ).all()
        )
    emails: dict[str, str] = {}
    if rows:
        for reviewer in db.scalars(select(User).where(User.id.in_({row.created_by for row in rows}))).all():
            emails[reviewer.id] = reviewer.email
    by_key = {row.finding_key: row for row in rows}
    for finding, key in zip(findings, keys, strict=False):
        finding["ack_key"] = key
        finding["plain"] = finding_message(finding)
        finding["category"] = finding_category(str(finding.get("code") or ""))
        row = by_key.get(key)
        if row is not None:
            finding["human_reviewed"] = True
            finding["reviewed_by"] = emails.get(row.created_by)
    return findings


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
def ready(db: Session = Depends(get_db)) -> JSONResponse:
    checks = {"database": False, "queue": False, "storage": False}
    try:
        db.execute(select(1))
        checks["database"] = True
    except Exception:
        pass
    with suppress(Exception):
        checks["storage"] = storage.check()
    try:
        celery_app.connection_for_read().ensure_connection(max_retries=0, timeout=1)
        checks["queue"] = True
    except Exception:
        pass
    status = 200 if all(checks.values()) else 503
    return JSONResponse(
        status_code=status, content={"status": "ready" if status == 200 else "not_ready", "checks": checks}
    )


NO_PASSWORD = hash_password(uuid.uuid4().hex)


@app.post("/api/v1/auth/register", status_code=201)
def register(body: Credentials, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    email = body.email.lower()
    check_register(db, email, client_ip(request))
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "This email already has an account. Sign in, or reset the password.")
    user = User(email=email, password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return signed_in(db, user)


@app.post("/api/v1/auth/token")
def login(body: Credentials, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    email, ip = body.email.lower(), client_ip(request)
    check_signin(db, email, ip)
    user = db.scalar(select(User).where(User.email == email))
    # An address without an account takes as long to refuse as a wrong password.
    right = verify_password(body.password, user.password_hash if user else NO_PASSWORD)
    if user is None or not right:
        raise HTTPException(401, "That email and password don't match")
    if user.email_mfa_enabled:
        challenge = issue_login_code(db, user, request)
        return {"mfa_required": True, "challenge_id": challenge.id}
    signin_succeeded(db, email, ip)
    return signed_in(db, user)


@app.post("/api/v1/auth/active")
def stay_signed_in(_: UserSession = Depends(current_session)) -> dict[str, int]:
    """Called by a page that is in use but has had nothing to ask the API for."""
    return {"idle_timeout_seconds": settings.session_idle_minutes * 60}


@app.put("/api/v1/auth/profile")
def update_profile(
    body: ProfileUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, str | None]:
    """Set the account name. Songs that have no composer of their own credit this name."""
    name = " ".join(body.display_name.split())
    user.display_name = name or None
    db.commit()
    return {"display_name": user.display_name}


@app.post("/api/v1/auth/logout", status_code=204)
def logout(session: UserSession = Depends(current_session), db: Session = Depends(get_db)) -> None:
    """End this sign-in; its token stops working at once."""
    db.delete(session)
    db.commit()


@app.post("/api/v1/projects", status_code=201)
def create_project(
    body: ProjectCreate, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    project = Project(owner_id=user.id, name=body.name.strip())
    db.add(project)
    db.commit()
    db.refresh(project)
    return {"id": project.id, "name": project.name, "created_at": project.created_at}


@app.get("/api/v1/projects")
def list_projects(
    limit: int = 50,
    offset: int = 0,
    q: str | None = None,
    has_revision: bool | None = None,
    sort: Literal["created", "name"] = "created",
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if limit < 1 or limit > 100 or offset < 0:
        raise HTTPException(422, "limit must be 1-100 and offset non-negative")
    conditions = [Project.owner_id == user.id, ~Project.id.in_(select(SharedScoreWorkspace.project_id))]
    query = (q or "").strip()
    if query:
        conditions.append(Project.name.ilike(f"%{query}%"))
    if has_revision is True:
        conditions.append(Project.revisions.any())
    elif has_revision is False:
        conditions.append(~Project.revisions.any())
    total = db.scalar(select(func.count(Project.id)).where(*conditions)) or 0
    ordering = (Project.name.asc(), Project.created_at.desc()) if sort == "name" else (Project.created_at.desc(),)
    items = db.scalars(
        select(Project).where(*conditions).order_by(*ordering).offset(offset).limit(limit)
    ).all()
    revision_counts: dict[str, int] = {}
    uploaded: set[str] = set()
    if items:
        uploaded = set(db.scalars(select(Upload.project_id).where(Upload.project_id.in_([p.id for p in items]))))
        revision_counts = dict(
            db.execute(
                select(Revision.project_id, func.count(Revision.id))
                .where(Revision.project_id.in_([project.id for project in items]))
                .group_by(Revision.project_id)
            ).all()
        )
    return {
        "items": [
            {
                "id": project.id,
                "name": project.name,
                "kind": project.kind,
                "created_at": project.created_at,
                "revision_count": revision_counts.get(project.id, 0),
                # Read from a file: it stays an uploaded score when it is edited in the composer.
                "uploaded": project.id in uploaded,
            }
            for project in items
        ],
        "limit": limit,
        "offset": offset,
        "total": total,
    }


@app.get("/api/v1/projects/{project_id}")
def get_project(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    project = owned_project(db, project_id, user)
    return {
        "id": project.id,
        "name": project.name,
        "created_at": project.created_at,
        "revisions": db.scalar(select(func.count(Revision.id)).where(Revision.project_id == project.id)) or 0,
    }


@app.delete("/api/v1/projects/{project_id}", status_code=204)
def delete_project(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> None:
    project = owned_project(db, project_id, user)
    keys = db.scalars(select(Upload.storage_key).where(Upload.project_id == project_id)).all()
    for key in keys:
        storage.delete(key)
    db.delete(project)
    db.commit()
    return None


_CAN_BE_READ = {".xml", ".musicxml", ".mxl", ".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp",
                ".heic", ".heif", ".webp"}


async def _sent_file(file: UploadFile) -> tuple[bytes, str]:
    """The bytes and the bare name of a file sent by the browser."""
    filename = (file.filename or "upload").replace("\\", "/").split("/")[-1]
    if Path(filename).suffix.lower() not in _CAN_BE_READ:
        raise HTTPException(415, "This kind of file can't be read. Use a PDF, a picture or MusicXML.")
    data = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"This file is too large. The limit is {settings.max_upload_mb} MB.")
    return data, filename


@app.post("/api/v1/sheets/notation")
async def look_at_sheet(
    file: UploadFile = File(...), user: User = Depends(current_user), _: None = Depends(look_rate_limit)
) -> dict[str, str | None]:
    """Whether a file shows staff notation, sol-fa or both, to choose it on the upload page.

    Nothing is kept. ``null`` when it is not clear: the user says it then.
    """
    from solfa_omr.accept import ready_to_read
    from solfa_omr.detect import detect_notation
    from solfa_omr.source import SourceValidationError, validate_source

    data, filename = await _sent_file(file)

    def look() -> str | None:
        ready, name = ready_to_read(data, filename)
        kind = validate_source(ready, name).kind
        return None if kind == "musicxml" else detect_notation(ready, is_pdf=kind == "pdf")

    try:
        return {"notation": await run_in_threadpool(look)}
    except SourceValidationError as exc:
        raise HTTPException(422, upload_message(str(exc))) from exc
    except Exception:
        logger.exception("the kind of sheet could not be told")
        return {"notation": None}


@app.post("/api/v1/projects/{project_id}/uploads", status_code=201)
async def upload_file(
    project_id: str,
    file: UploadFile = File(...),
    user: User = Depends(current_user),
    _: None = Depends(upload_rate_limit),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = owned_project(db, project_id, user)
    data, filename = await _sent_file(file)
    try:
        from solfa_omr.accept import ready_to_read
        from solfa_omr.source import SourceValidationError, validate_source

        data, filename = await run_in_threadpool(ready_to_read, data, filename)
        source_info = validate_source(
            data, filename, max_bytes=settings.max_upload_mb * 1024 * 1024
        )
        if source_info.kind == "musicxml":
            from music_engine.importers.musicxml import musicxml_to_score

            musicxml_to_score(data, origin=filename)
    except SourceValidationError as exc:
        logger.info("upload refused: %s", exc)
        raise HTTPException(422, upload_message(str(exc))) from exc
    except Exception as exc:
        logger.info("MusicXML refused: %s", exc)
        raise HTTPException(422, "This MusicXML file couldn't be opened. Export it again and retry.") from exc
    sha = hashlib.sha256(data).hexdigest()
    key = storage.put(project.id, filename, data)
    record = Upload(
        project_id=project.id,
        filename=filename,
        storage_key=key,
        sha256=sha,
        content_type=source_info.content_type,
        size_bytes=len(data),
        page_count=source_info.page_count,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return {
        "id": record.id,
        "filename": record.filename,
        "sha256": record.sha256,
        "size_bytes": record.size_bytes,
        "content_type": record.content_type,
        "page_count": record.page_count,
    }


@app.get("/api/v1/projects/{project_id}/uploads/{upload_id}")
def get_upload(
    project_id: str,
    upload_id: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = owned_project(db, project_id, user)
    upload = db.scalar(select(Upload).where(Upload.id == upload_id, Upload.project_id == project.id))
    if upload is None:
        raise HTTPException(404, "Upload not found")
    return {
        "id": upload.id,
        "filename": upload.filename,
        "content_type": upload.content_type,
        "size_bytes": upload.size_bytes,
        "page_count": upload.page_count,
    }


@app.get("/api/v1/projects/{project_id}/uploads/{upload_id}/source")
def get_upload_source(
    project_id: str,
    upload_id: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> Response:
    project = owned_project(db, project_id, user)
    upload = db.scalar(select(Upload).where(Upload.id == upload_id, Upload.project_id == project.id))
    if upload is None:
        raise HTTPException(404, "Upload not found")
    safe_name = upload.filename.replace('"', "")
    return Response(
        content=storage.get(upload.storage_key),
        media_type=upload.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.get("/api/v1/projects/{project_id}/uploads")
def list_uploads(
    project_id: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    owned_project(db, project_id, user)
    uploads = db.scalars(
        select(Upload).where(Upload.project_id == project_id).order_by(Upload.created_at.desc())
    ).all()
    return {
        "items": [
            {
                "id": u.id,
                "filename": u.filename,
                "content_type": u.content_type,
                "size_bytes": u.size_bytes,
                "page_count": u.page_count,
                "created_at": u.created_at,
            }
            for u in uploads
        ]
    }


@app.delete("/api/v1/projects/{project_id}/uploads/{upload_id}", status_code=204)
def delete_upload(
    project_id: str,
    upload_id: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> None:
    project = owned_project(db, project_id, user)
    upload = db.scalar(select(Upload).where(Upload.id == upload_id, Upload.project_id == project.id))
    if upload is None:
        raise HTTPException(404, "Upload not found")
    storage_key = upload.storage_key
    db.delete(upload)
    db.commit()
    # Only drop the stored file once the database no longer references it.
    storage.delete(storage_key)


@app.get("/api/v1/projects/{project_id}/revisions")
def list_revisions(
    project_id: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    accessible_project(db, project_id, user)
    revisions = db.scalars(
        select(Revision).where(Revision.project_id == project_id).order_by(Revision.number.desc())
    ).all()
    return {
        "items": [
            {
                "id": r.id,
                "number": r.number,
                "upload_id": r.upload_id,
                "tonic": r.tonic,
                "mode": r.mode,
                "profile_id": r.profile_id,
                "parent_revision": r.parent_revision_id,
                "verified": r.verified,
                "created_at": r.created_at,
            }
            for r in revisions
        ]
    }


@app.delete("/api/v1/projects/{project_id}/revisions/{revision_number}", status_code=204)
def delete_revision(
    project_id: str,
    revision_number: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> None:
    project = owned_project(db, project_id, user)
    revision = db.scalar(
        select(Revision)
        .where(Revision.project_id == project.id, Revision.number == revision_number)
    )
    if revision is None:
        raise HTTPException(404, "Revision not found")
    child = db.scalar(select(Revision.number).where(Revision.parent_revision_id == revision.id).limit(1))
    if child is not None:
        raise HTTPException(409, f"Revision {child} is derived from this revision; delete it first")
    db.delete(revision)
    db.commit()


def find_duplicate_patch(db: Session, latest: Revision, patch_json: str) -> Revision | None:
    """The revision an identical patch already produced *from this point*.

    A retried request finds either the latest revision itself (it was the
    result) or a sibling made from the same parent. A patch equal to an older,
    superseded one (e.g. D -> E -> back to D) is a new change, not a duplicate.
    """
    if latest.patch_json == patch_json:
        return latest
    return db.scalar(
        select(Revision)
        .where(
            Revision.project_id == latest.project_id,
            Revision.parent_revision_id == latest.id,
            Revision.patch_json == patch_json,
        )
        .order_by(Revision.number.desc())
        .limit(1)
    )


def revision_payload(db: Session, project: Project, revision: Revision, user: User) -> dict[str, Any]:
    """The canonical revision/sol-fa response shape.

    Shared by ``GET /projects/{id}/revisions/{n}`` and ``GET /projects/{id}/solfa``
    so both routes expose exactly the same contract.
    """
    parent_number: int | None = None
    if revision.parent_revision_id is not None:
        parent = db.get(Revision, revision.parent_revision_id)
        parent_number = parent.number if parent is not None else None
    workspace = db.scalar(select(SharedScoreWorkspace).where(SharedScoreWorkspace.project_id == project.id))
    collaboration = None
    shared_id = db.scalar(select(SharedScore.id).where(SharedScore.project_id == project.id))
    if workspace is not None:
        shared_id = workspace.shared_score_id
        approved = project.owner_id != user.id and db.scalar(
            select(SharedScoreEditRequest.id).where(
                SharedScoreEditRequest.shared_score_id == workspace.shared_score_id,
                SharedScoreEditRequest.requester_id == user.id,
                SharedScoreEditRequest.status == "approved",
            )
        ) is not None
        pending = db.scalar(
            select(SharedScoreVersion.id).where(
                SharedScoreVersion.shared_score_id == workspace.shared_score_id,
                SharedScoreVersion.status == "pending",
            )
        ) is not None
        shared = db.get(SharedScore, workspace.shared_score_id)
        collaboration = {
            "shared_id": workspace.shared_score_id,
            "base_version": workspace.base_version,
            "can_submit": approved and not pending and shared is not None
            and workspace.base_version == shared.current_version,
            "pending": pending,
            "outdated": shared is None or workspace.base_version != shared.current_version,
        }
    return {
        "id": revision.id,
        "number": revision.number,
        "project_id": project.id,
        "project_name": project.name,
        "parent_revision": parent_number,
        "parent_revision_id": revision.parent_revision_id,
        "upload_id": revision.upload_id,
        "notation": db.scalar(select(Upload.notation).where(Upload.id == revision.upload_id)),
        "shared_id": shared_id,
        "collaboration": collaboration,
        "tonic": revision.tonic,
        "mode": revision.mode,
        "profile_id": revision.profile_id,
        "profile": revision.profile_id,
        "time_signature": revision.time_signature,
        "doh_label": solfa_key_label(revision.score_json, revision.conversion_json, revision.profile_id),
        "verified": revision.verified,
        "score": json.loads(revision.score_json),
        "conversion": json.loads(revision.conversion_json),
        "findings": merge_acks(db, project.id, json.loads(revision.findings_json)),
    }


@app.get("/api/v1/projects/{project_id}/solfa")
def latest_solfa(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """The most recent revision of a project, with its sol-fa conversion."""
    project = accessible_project(db, project_id, user)
    revision = db.scalar(
        select(Revision)
        .where(Revision.project_id == project.id)
        .order_by(Revision.number.desc())
        .limit(1)
    )
    if revision is None:
        raise HTTPException(404, "No revision found for this project")
    return revision_payload(db, project, revision, user)


@app.get("/api/v1/projects/{project_id}/uploads/{upload_id}/preview")
def get_upload_preview(
    project_id: str,
    upload_id: str,
    page: int = 1,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> Response:
    project = owned_project(db, project_id, user)
    upload = db.scalar(select(Upload).where(Upload.id == upload_id, Upload.project_id == project.id))
    if upload is None:
        raise HTTPException(404, "Upload not found")
    try:
        from solfa_omr.source import SourceValidationError, render_source_preview

        preview = render_source_preview(
            storage.get(upload.storage_key),
            upload.filename,
            page,
            max_bytes=settings.max_upload_mb * 1024 * 1024,
        )
    except SourceValidationError as exc:
        raise HTTPException(422, upload_message(str(exc))) from exc
    return Response(
        content=preview,
        media_type="image/png",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


def queue_job(db: Session, job: Job, options: dict[str, Any]) -> None:
    """Hand a job to the workers, or say at once that it can't be done."""
    if job.status == "failed":
        job.status, job.stage, job.progress, job.error_code = "queued", "queued", 0, None
        job.error_detail = None
        db.commit()
    try:
        from workers.tasks import process_musicxml

        process_musicxml.apply_async(args=[job.id, options])
    except Exception:
        logger.exception("Failed to enqueue processing job %s", job.id)
        job.status, job.stage, job.error_code = "failed", "enqueue", "E_QUEUE_UNAVAILABLE"
        db.commit()
        raise HTTPException(503, job_message("E_QUEUE_UNAVAILABLE")) from None


@app.post("/api/v1/projects/{project_id}/process", status_code=202)
def process_project(
    project_id: str,
    body: ProcessRequest,
    user: User = Depends(current_user),
    _: None = Depends(upload_rate_limit),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    project = owned_project(db, project_id, user)
    upload = db.scalar(select(Upload).where(Upload.id == body.file_id, Upload.project_id == project.id))
    if upload is None:
        raise HTTPException(404, "Upload not found")
    notation = None
    if Path(upload.filename).suffix.lower() not in (".xml", ".musicxml", ".mxl"):
        notation = body.source_notation or upload.notation
        if notation is None:
            raise HTTPException(422, "Choose what the file shows: staff notation or tonic sol-fa")
        upload.notation = notation
    options = {**body.model_dump(), "source_notation": notation}
    key = hashlib.sha256(
        f"{upload.sha256}|{notation}|{body.tonic}|{body.mode}|{body.solfa_profile}|{body.time_signature}".encode()
    ).hexdigest()
    if body.rerun:
        key = hashlib.sha256(f"{key}|rerun|{uuid.uuid4()}".encode()).hexdigest()
    job = db.scalar(select(Job).where(Job.project_id == project.id, Job.idempotency_key == key))
    if job is None:
        job = Job(project_id=project.id, upload_id=upload.id, idempotency_key=key)
        db.add(job)
        db.commit()
        db.refresh(job)
    end_if_stopped(db, job)
    if job.status in ("failed", "queued"):
        queue_job(db, job, options)
    return {"job_id": job.id, "status": job.status}


@app.get("/api/v1/jobs/{job_id}")
def job_status(job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    job = db.scalar(select(Job).join(Project).where(Job.id == job_id, Project.owner_id == user.id))
    if job is None:
        raise HTTPException(404, "Job not found")
    end_if_stopped(db, job)
    return {
        "id": job.id,
        "status": job.status,
        "stage": job.stage,
        "progress": job.progress,
        "error_code": job.error_code,
        "message": job_message(job.error_code),
        "upload_id": job.upload_id,
        "notation": db.scalar(select(Upload.notation).where(Upload.id == job.upload_id)),
    }


@app.get("/api/v1/projects/{project_id}/revisions/{revision_number}")
def get_revision(
    project_id: str, revision_number: int, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    project = accessible_project(db, project_id, user)
    revision = db.scalar(select(Revision).where(Revision.project_id == project.id, Revision.number == revision_number))
    if revision is None:
        raise HTTPException(404, "Revision not found")
    return revision_payload(db, project, revision, user)


@app.post("/api/v1/projects/{project_id}/interpretation", status_code=201)
def interpretation(
    project_id: str,
    body: InterpretationRequest,
    user: User = Depends(current_user),
    _: None = Depends(upload_rate_limit),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Re-convert the immutable source upload under confirmed key/profile; no OMR rerun."""
    project = owned_project(db, project_id, user)
    previous = db.scalar(
        select(Revision).where(Revision.project_id == project.id).order_by(Revision.number.desc()).limit(1)
    )
    if previous is None:
        raise HTTPException(409, "This score has not been converted yet")
    job = Job(
        project_id=project.id,
        upload_id=previous.upload_id,
        idempotency_key=hashlib.sha256(
            f"interpret|{previous.id}|{body.tonic}|{body.mode}|{body.solfa_profile}|{body.time_signature}".encode()
        ).hexdigest(),
    )
    duplicate = db.scalar(select(Job).where(Job.project_id == project.id, Job.idempotency_key == job.idempotency_key))
    job_options: dict[str, str | None] = {**body.model_dump(), "_source_revision_id": previous.id}
    if duplicate:
        end_if_stopped(db, duplicate)
        if duplicate.status == "failed":
            queue_job(db, duplicate, job_options)
        return {"job_id": duplicate.id, "status": duplicate.status}
    db.add(job)
    db.commit()
    db.refresh(job)
    queue_job(db, job, job_options)
    return {"job_id": job.id, "status": job.status}


@app.post("/api/v1/projects/{project_id}/verify")
def verify_project(
    project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Independently re-run structure, round-trip, and recomputation checks."""
    project = owned_project(db, project_id, user)
    revision = db.scalar(
        select(Revision).where(Revision.project_id == project.id).order_by(Revision.number.desc()).limit(1)
    )
    if revision is None:
        raise HTTPException(409, "This score has not been converted yet")
    from music_engine.models.score import KeyContext, NormalizedScore
    from music_engine.solfa.convert import convert_score
    from music_engine.verification.recompute import recompute_check
    from music_engine.verification.roundtrip import roundtrip_check
    from music_engine.verification.rules import run_all_checks

    score = NormalizedScore.model_validate_json(revision.score_json)
    context = KeyContext(tonic=revision.tonic, mode=cast(Literal["major", "minor"], revision.mode), source="user")
    conversion = convert_score(score, context, profile_id=revision.profile_id)
    fifths = score.measures[0].key_signature.fifths if score.measures and score.measures[0].key_signature else 0
    findings = conversion.findings + run_all_checks(score)
    findings += roundtrip_check(score, conversion, fifths, revision.mode, revision.profile_id)
    findings += recompute_check(score, conversion, fifths, revision.mode, revision.profile_id)
    revision.conversion_json = conversion.model_dump_json()
    revision.findings_json = json.dumps([f.model_dump(mode="json") for f in findings], sort_keys=True)
    revision.verified = not any(f.severity in ("error", "review") for f in findings)
    db.commit()
    return {
        "revision": revision.number,
        "verified": revision.verified,
        "checks": {"structure": True, "roundtrip": True, "recompute": True},
        "findings": merge_acks(db, project.id, json.loads(revision.findings_json)),
    }


@app.post("/api/v1/projects/{project_id}/corrections", status_code=201)
def correct_project(
    project_id: str, body: CorrectionRequest, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Store pitch corrections as a new revision linked to the previous one."""
    project = owned_project(db, project_id, user)
    parent = db.scalar(
        select(Revision).where(Revision.project_id == project.id).order_by(Revision.number.desc()).limit(1)
    )
    if parent is None:
        raise HTTPException(409, "This score has not been converted yet")
    from music_engine.models.score import KeyContext, NormalizedScore, WrittenPitch
    from music_engine.solfa.convert import convert_score
    from music_engine.verification.recompute import recompute_check
    from music_engine.verification.roundtrip import roundtrip_check
    from music_engine.verification.rules import run_all_checks

    corrections = {item.event_id: item for item in body.corrections}
    if len(corrections) != len(body.corrections):
        raise HTTPException(422, "Each note may be changed only once at a time")
    patch_json = json.dumps([item.model_dump() for item in body.corrections], sort_keys=True, separators=(",", ":"))
    duplicate = find_duplicate_patch(db, parent, patch_json)
    if duplicate:
        return {"number": duplicate.number, "parent_revision": parent.number, "duplicate": True}
    score = NormalizedScore.model_validate_json(parent.score_json)
    found: set[str] = set()
    for measure in score.measures:
        for event in measure.events:
            correction = corrections.get(event.event_id)
            if correction is None:
                continue
            if event.kind != "note" or event.pitch is None:
                raise HTTPException(422, "Only notes can be changed this way, not rests")
            event.pitch = WrittenPitch(
                step=cast(Literal["C", "D", "E", "F", "G", "A", "B"], correction.step),
                alter=correction.alter,
                octave=correction.octave,
                sounding_octave_shift=event.pitch.sounding_octave_shift,
            )
            found.add(event.event_id)
    if found != set(corrections):
        raise HTTPException(422, edit_message("unknown event_id"))
    conversion = convert_score(
        score,
        KeyContext(tonic=parent.tonic, mode=cast(Literal["major", "minor"], parent.mode), source="user"),
        profile_id=parent.profile_id,
    )
    fifths = score.measures[0].key_signature.fifths if score.measures and score.measures[0].key_signature else 0
    findings = conversion.findings + run_all_checks(score)
    findings += roundtrip_check(score, conversion, fifths, parent.mode, parent.profile_id)
    findings += recompute_check(score, conversion, fifths, parent.mode, parent.profile_id)
    number = (db.scalar(select(func.max(Revision.number)).where(Revision.project_id == project.id)) or 0) + 1
    revision = Revision(
        project_id=project.id,
        number=number,
        upload_id=parent.upload_id,
        tonic=parent.tonic,
        mode=parent.mode,
        profile_id=parent.profile_id,
        time_signature=parent.time_signature,
        score_json=score.model_dump_json(),
        conversion_json=conversion.model_dump_json(),
        findings_json=json.dumps([f.model_dump(mode="json") for f in findings], sort_keys=True),
        parent_revision_id=parent.id,
        patch_json=patch_json,
        verified=not any(f.severity in ("error", "review") for f in findings),
    )
    db.add(revision)
    db.commit()
    return {
        "number": number,
        "parent_revision": parent.number,
        "duplicate": False,
        "conversion": json.loads(revision.conversion_json),
        "findings": merge_acks(db, project.id, json.loads(revision.findings_json)),
    }


@app.post("/api/v1/projects/{project_id}/edits", status_code=201)
def edit_project(
    project_id: str,
    body: ScoreEditBatch,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Apply structural score edits (notes and measures) as a child revision.

    The batch applies atomically to a copy of the parent score, then the full
    conversion and verification suite re-runs, so an edit can never bypass the
    audit trail. Repeating an identical batch returns the existing revision.
    """
    project = accessible_project(db, project_id, user)
    workspace = db.scalar(select(SharedScoreWorkspace).where(SharedScoreWorkspace.project_id == project.id))
    if workspace is not None and project.owner_id != user.id:
        shared = db.get(SharedScore, workspace.shared_score_id)
        if shared is None or workspace.base_version != shared.current_version:
            raise HTTPException(409, "The shared score changed. Reopen the workspace to start from its latest version.")
        pending = db.scalar(
            select(SharedScoreVersion.id).where(
                SharedScoreVersion.shared_score_id == workspace.shared_score_id,
                SharedScoreVersion.status == "pending",
            )
        )
        if pending is not None:
            raise HTTPException(409, "Your version is waiting for the owner. Further edits are paused until review.")
    parent = db.scalar(
        select(Revision).where(Revision.project_id == project.id).order_by(Revision.number.desc()).limit(1)
    )
    if parent is None:
        raise HTTPException(409, "This score has not been converted yet")
    patch_json = json.dumps(body.model_dump(), sort_keys=True, separators=(",", ":"))
    # The score goes by one title: on the sheet, in the list and on the printed pages.
    for title in (edit.title for edit in body.edits if edit.op == "set_details"):
        if title and title.strip():
            project.name = " ".join(title.split())
    duplicate = find_duplicate_patch(db, parent, patch_json)
    if duplicate:
        db.commit()
        return {"number": duplicate.number, "parent_revision": parent.number, "duplicate": True}
    from music_engine.editing import apply_edits
    from music_engine.exceptions import EditError
    from music_engine.models.score import KeyContext, NormalizedScore
    from music_engine.solfa.convert import convert_score
    from music_engine.verification.recompute import recompute_check
    from music_engine.verification.roundtrip import roundtrip_check
    from music_engine.verification.rules import run_all_checks

    score = NormalizedScore.model_validate_json(parent.score_json)
    try:
        score = apply_edits(score, list(body.edits))
    except EditError as exc:
        logger.info("edit refused: %s", exc)
        raise HTTPException(422, edit_message(str(exc))) from exc
    conversion = convert_score(
        score,
        KeyContext(tonic=parent.tonic, mode=cast(Literal["major", "minor"], parent.mode), source="user"),
        profile_id=parent.profile_id,
    )
    fifths = score.measures[0].key_signature.fifths if score.measures and score.measures[0].key_signature else 0
    findings = conversion.findings + run_all_checks(score)
    findings += roundtrip_check(score, conversion, fifths, parent.mode, parent.profile_id)
    findings += recompute_check(score, conversion, fifths, parent.mode, parent.profile_id)
    number = (db.scalar(select(func.max(Revision.number)).where(Revision.project_id == project.id)) or 0) + 1
    revision = Revision(
        project_id=project.id,
        number=number,
        upload_id=parent.upload_id,
        tonic=parent.tonic,
        mode=parent.mode,
        profile_id=parent.profile_id,
        time_signature=parent.time_signature,
        score_json=score.model_dump_json(),
        conversion_json=conversion.model_dump_json(),
        findings_json=json.dumps([f.model_dump(mode="json") for f in findings], sort_keys=True),
        parent_revision_id=parent.id,
        patch_json=patch_json,
        verified=not any(f.severity in ("error", "review") for f in findings),
    )
    db.add(revision)
    db.commit()
    return {
        "number": number,
        "parent_revision": parent.number,
        "duplicate": False,
        "conversion": json.loads(revision.conversion_json),
        "findings": merge_acks(db, project.id, json.loads(revision.findings_json)),
    }


@app.post("/api/v1/projects/{project_id}/findings/acks")
def acknowledge_findings(
    project_id: str,
    body: FindingAckRequest,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Mark findings as reviewed/accepted (they stay visible, now resolved)."""
    project = owned_project(db, project_id, user)
    wanted = list(dict.fromkeys(body.keys))
    for key in wanted:
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            raise HTTPException(422, f"invalid finding key {key!r}")
    added = 0
    for key in wanted:
        existing = db.scalar(
            select(FindingAck).where(FindingAck.project_id == project.id, FindingAck.finding_key == key)
        )
        if existing is None:
            db.add(FindingAck(project_id=project.id, finding_key=key, created_by=user.id))
            added += 1
    db.commit()
    return {"acked": added, "keys": wanted}


@app.delete("/api/v1/projects/{project_id}/findings/acks/{ack_key}", status_code=204)
def remove_finding_ack(
    project_id: str,
    ack_key: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> None:
    """Undo an acknowledgement."""
    project = owned_project(db, project_id, user)
    if not re.fullmatch(r"[0-9a-f]{64}", ack_key):
        raise HTTPException(422, f"invalid finding key {ack_key!r}")
    rows = db.scalars(
        select(FindingAck).where(FindingAck.project_id == project.id, FindingAck.finding_key == ack_key)
    ).all()
    for row in rows:
        db.delete(row)
    db.commit()
    return None


@app.post("/api/v1/projects/{project_id}/share")
def share_project(
    project_id: str, body: ShareRequest, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Put this score in the shared library, or bring its copy there up to date."""
    project = owned_project(db, project_id, user)
    if not body.has_permission:
        raise HTTPException(422, "Share a score only if you wrote it or have permission to share it")
    song = db.get(Composition, project.id)
    revision = song_as_revision(project, song, user) if song is not None else db.scalar(
        select(Revision).where(Revision.project_id == project.id).order_by(Revision.number.desc()).limit(1)
    )
    if revision is None:
        raise HTTPException(409, "This score has not been converted yet")
    return share(
        db, user, project.id, project.name, revision.score_json, revision.conversion_json, revision.profile_id,
        solfa_key_label(revision.score_json, revision.conversion_json, revision.profile_id),
    )


@app.post("/api/v1/projects/{project_id}/exports")
def export_project(
    project_id: str, body: ExportRequest, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> Response:
    project = owned_project(db, project_id, user)
    revision = db.scalar(
        select(Revision).where(Revision.project_id == project.id).order_by(Revision.number.desc()).limit(1)
    )
    song = db.get(Composition, project.id)
    if song is not None:
        revision = song_as_revision(project, song, user)
    if revision is None:
        raise HTTPException(409, "This score has not been converted yet")
    if body.format in ("solfa-pdf", "pdf", "combined-pdf", "musicxml"):
        from app.exports import export_file

        try:
            data, media_type, ending = export_file(
                revision.score_json, revision.conversion_json, revision.profile_id, body.format, project.name
            )
        except ValueError as exc:
            logger.info("export refused: %s", exc)
            raise HTTPException(422, "This score can't be printed yet. Check that it has notes in it.") from exc
        name = f"solfasite-{project.id}" + (f"-{body.format.removesuffix('-pdf')}" if ending == "pdf" else "")
        return Response(
            data, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{name}.{ending}"'}
        )
    conversion = json.loads(revision.conversion_json)
    headers = {"Content-Disposition": f'attachment; filename="solfasite-{project.id}.{body.format}"'}
    if body.format == "json":
        payload = {
            "project_id": project.id,
            "revision": revision.number,
            "tonic": revision.tonic,
            "mode": revision.mode,
            "profile": revision.profile_id,
            "score": json.loads(revision.score_json),
            "conversion": conversion,
            "findings": json.loads(revision.findings_json),
        }
        return Response(json.dumps(payload, ensure_ascii=False), media_type="application/json", headers=headers)
    if body.format == "csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["event_id", "tonic", "mode", "degree", "syllable", "octave_marker"])
        for result in conversion.get("results", []):
            writer.writerow(
                [
                    result.get("event_id"),
                    result.get("tonic"),
                    result.get("mode"),
                    result.get("diatonic_degree"),
                    result.get("syllable"),
                    result.get("octave_marker"),
                ]
            )
        return Response(output.getvalue(), media_type="text/csv; charset=utf-8", headers=headers)
    from music_engine.models.score import NormalizedScore
    from music_engine.models.solfa import ConversionResult
    from music_engine.render.html import render_score_html
    from music_engine.solfa.profiles import ProfileRegistry

    html_text, _ = render_score_html(
        NormalizedScore.model_validate_json(revision.score_json),
        ConversionResult.model_validate_json(revision.conversion_json),
        ProfileRegistry().get(revision.profile_id),
    )
    return Response(html_text, media_type="text/html; charset=utf-8", headers=headers)


@app.post("/api/v1/projects/{project_id}/solfa-to-staff")
def solfa_to_staff(
    project_id: str,
    body: SolfaToStaffRequest,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Parse tonic-sol-fa text and return staff notation (MusicXML + staff PDF).

    Reverse conversion: solfa text -> NormalizedScore -> MusicXML + vector staff PDF.
    """
    _ = owned_project(db, project_id, user)
    try:
        from solfa_omr.sheet import render_sheet_pdf
        from solfa_omr.solfa_pdf import parse_solfa_text

        from music_engine.exporters.musicxml import score_to_musicxml

        parsed = parse_solfa_text(
            body.text,
            tonic_override=body.tonic,
            mode_override=body.mode,
            profile_override=body.profile,
            source_name=body.source_name or "solfa-upload",
        )
        musicxml_bytes = score_to_musicxml(parsed.score)
        pdf_bytes = render_sheet_pdf(parsed.score, None, None, "staff", title=body.source_name)

        return JSONResponse(
            {
                "project_id": project_id,
                "source_name": body.source_name,
                "profile": parsed.profile_id,
                "tonic": parsed.context.tonic,
                "mode": parsed.context.mode,
                "musicxml": base64.b64encode(musicxml_bytes).decode("ascii"),
                "staff_pdf": base64.b64encode(pdf_bytes).decode("ascii"),
                "score": parsed.score.model_dump(mode="json"),
                "findings": [
                    {**found, "plain": finding_message(found)}
                    for found in (f.model_dump(mode="json") for f in parsed.findings)
                ],
            }
        )
    except ValueError as exc:  # SolfaPDFError and invalid score data: the text is at fault
        logger.info("typed sol-fa refused: %s", exc)
        raise HTTPException(400, f"The sol-fa couldn't be read. {exc}") from exc


class _WebFiles(StaticFiles):
    """The pages and scripts, which browsers must check again each time (a cheap
    "not modified" when unchanged): otherwise a browser may keep an old script
    for hours after the app is updated, and old and new pages mix."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


web_directory = Path(__file__).resolve().parents[3] / "apps" / "web"
if web_directory.is_dir():
    app.mount("/", _WebFiles(directory=web_directory, html=True), name="web")
