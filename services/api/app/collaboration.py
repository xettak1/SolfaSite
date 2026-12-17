"""Permission requests and owner-reviewed versions for shared library scores."""

# FastAPI uses Depends() markers as route dependency defaults.
# ruff: noqa: B008

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth import current_user
from app.db import get_db
from app.exports import export_file
from app.library import _version, score_snapshot, shared_snapshot
from app.models import (
    Project,
    Revision,
    SharedScore,
    SharedScoreEditRequest,
    SharedScoreVersion,
    SharedScoreWorkspace,
    Upload,
    User,
    now_utc,
)
from app.storage import storage

router = APIRouter(prefix="/api/v1", tags=["collaboration"])


class RequestDecision(BaseModel):
    decision: Literal["approve", "decline", "revoke"]


class VersionDecision(BaseModel):
    decision: Literal["approve", "decline"]


def _shared(db: Session, score_id: str) -> SharedScore:
    shared = db.get(SharedScore, score_id)
    if shared is None:
        raise HTTPException(404, "This score is no longer in the library")
    return shared


def _workspace(db: Session, score_id: str) -> SharedScoreWorkspace | None:
    return db.get(SharedScoreWorkspace, score_id)


def _approved_request(db: Session, score_id: str, user_id: str) -> SharedScoreEditRequest | None:
    return db.scalar(
        select(SharedScoreEditRequest).where(
            SharedScoreEditRequest.shared_score_id == score_id,
            SharedScoreEditRequest.requester_id == user_id,
            SharedScoreEditRequest.status == "approved",
        )
    )


def _render_staff(score_json: str) -> str:
    from solfa_omr.sheet import render_staff_svg

    from music_engine.models.score import NormalizedScore

    return render_staff_svg(NormalizedScore.model_validate_json(score_json))


def _ensure_base_version(db: Session, shared: SharedScore) -> None:
    found = db.scalar(
        select(SharedScoreVersion.id).where(
            SharedScoreVersion.shared_score_id == shared.id,
            SharedScoreVersion.version_number == shared.current_version,
        )
    )
    if found is None:
        db.add(
            _version(
                shared.id,
                shared_snapshot(shared),
                shared.current_version,
                max(0, shared.current_version - 1),
                "published",
                shared.owner_id,
            )
        )


def _append_workspace_revision(db: Session, shared: SharedScore, workspace: SharedScoreWorkspace) -> str:
    project = db.get(Project, workspace.project_id)
    if project is None:
        raise HTTPException(409, "The collaboration workspace is no longer available")
    snapshot = shared_snapshot(shared)
    from music_engine.models.score import NormalizedScore
    from music_engine.models.solfa import ConversionResult

    score = NormalizedScore.model_validate_json(snapshot["score_json"])
    conversion = ConversionResult.model_validate_json(snapshot["conversion_json"])
    data, content_type, extension = export_file(
        snapshot["score_json"], snapshot["conversion_json"], snapshot["profile_id"], "musicxml", snapshot["title"]
    )
    key = storage.put(project.id, f"shared-score.{extension}", data)
    try:
        upload = Upload(
            project_id=project.id,
            filename=f"shared-score.{extension}",
            storage_key=key,
            sha256=hashlib.sha256(data).hexdigest(),
            content_type=content_type,
            size_bytes=len(data),
            notation="staff",
        )
        db.add(upload)
        db.flush()
        latest = db.scalar(
            select(Revision).where(Revision.project_id == project.id).order_by(Revision.number.desc()).limit(1)
        )
        number = (db.scalar(select(func.max(Revision.number)).where(Revision.project_id == project.id)) or 0) + 1
        times = next((measure.time_signature for measure in score.measures if measure.time_signature), None)
        revision = Revision(
            project_id=project.id,
            number=number,
            upload_id=upload.id,
            tonic=snapshot["tonic"],
            mode=snapshot["mode"],
            profile_id=snapshot["profile_id"],
            time_signature=f"{times.numerator}/{times.denominator}" if times else None,
            score_json=snapshot["score_json"],
            conversion_json=snapshot["conversion_json"],
            findings_json=json.dumps([finding.model_dump(mode="json") for finding in conversion.findings]),
            parent_revision_id=latest.id if latest else None,
            verified=not any(finding.severity in ("error", "review") for finding in conversion.findings),
        )
        db.add(revision)
        project.name = snapshot["title"]
        workspace.base_version = shared.current_version
        db.flush()
        return key
    except SQLAlchemyError:
        db.rollback()
        storage.delete(key)
        raise


def _create_workspace(db: Session, shared: SharedScore) -> SharedScoreWorkspace:
    project = Project(owner_id=shared.owner_id, name=shared.title, kind="collaboration")
    db.add(project)
    db.flush()
    workspace = SharedScoreWorkspace(
        shared_score_id=shared.id, project_id=project.id, base_version=shared.current_version
    )
    db.add(workspace)
    _ensure_base_version(db, shared)
    key = _append_workspace_revision(db, shared, workspace)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        storage.delete(key)
        raise
    return workspace


@router.get("/library/{score_id}/collaboration")
def collaboration_state(
    score_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    shared = _shared(db, score_id)
    workspace = _workspace(db, shared.id)
    if shared.owner_id == user.id:
        return {
            "owner": True,
            "status": "owner",
            "current_version": shared.current_version,
            "workspace_project_id": workspace.project_id if workspace else None,
        }
    request = db.scalar(
        select(SharedScoreEditRequest).where(
            SharedScoreEditRequest.shared_score_id == shared.id,
            SharedScoreEditRequest.requester_id == user.id,
        )
    )
    status = request.status if request else "none"
    return {
        "owner": False,
        "status": status,
        "current_version": shared.current_version,
        "workspace_project_id": workspace.project_id if workspace and status == "approved" else None,
        "outdated": bool(workspace and workspace.base_version != shared.current_version),
    }


@router.post("/library/{score_id}/edit-requests", status_code=202)
def request_edit_access(
    score_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, str]:
    shared = _shared(db, score_id)
    if shared.owner_id == user.id:
        raise HTTPException(409, "You already own this shared score")
    request = db.scalar(
        select(SharedScoreEditRequest).where(
            SharedScoreEditRequest.shared_score_id == shared.id,
            SharedScoreEditRequest.requester_id == user.id,
        )
    )
    if request is None:
        request = SharedScoreEditRequest(shared_score_id=shared.id, requester_id=user.id, status="pending")
        db.add(request)
    elif request.status in ("denied", "revoked"):
        request.status = "pending"
        request.updated_at = now_utc()
    db.commit()
    return {"status": request.status, "message": "Your request was sent to the song owner."}


@router.post("/library/{score_id}/edit-requests/{request_id}/decision")
def decide_edit_request(
    score_id: str,
    request_id: str,
    body: RequestDecision,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    shared = _shared(db, score_id)
    if shared.owner_id != user.id:
        raise HTTPException(404, "Edit request not found")
    request = db.scalar(
        select(SharedScoreEditRequest).where(
            SharedScoreEditRequest.id == request_id, SharedScoreEditRequest.shared_score_id == shared.id
        )
    )
    if request is None:
        raise HTTPException(404, "Edit request not found")
    if body.decision in ("approve", "decline") and request.status != "pending":
        raise HTTPException(409, "This request has already been decided")
    if body.decision == "revoke" and request.status != "approved":
        raise HTTPException(409, "Only an approved collaborator can be revoked")
    request.status = {"approve": "approved", "decline": "denied", "revoke": "revoked"}[body.decision]
    request.updated_at = now_utc()
    if body.decision == "approve":
        existing = _workspace(db, shared.id)
        if existing is None:
            _create_workspace(db, shared)
        elif existing.base_version != shared.current_version:
            key = _append_workspace_revision(db, shared, existing)
            try:
                db.commit()
            except SQLAlchemyError:
                db.rollback()
                storage.delete(key)
                raise
        else:
            db.commit()
    else:
        db.commit()
    return {"status": request.status}


@router.post("/library/{score_id}/workspace")
def open_collaboration_workspace(
    score_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, str]:
    shared = _shared(db, score_id)
    if shared.owner_id != user.id and _approved_request(db, shared.id, user.id) is None:
        raise HTTPException(403, "The owner must approve your request before you can edit this score")
    workspace = _workspace(db, shared.id)
    if workspace is None:
        workspace = _create_workspace(db, shared)
    elif workspace.base_version != shared.current_version:
        key = _append_workspace_revision(db, shared, workspace)
        try:
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            storage.delete(key)
            raise
    return {"project_id": workspace.project_id}


@router.post("/projects/{project_id}/collaboration-submissions", status_code=201)
def submit_collaboration_version(
    project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    workspace = db.scalar(select(SharedScoreWorkspace).where(SharedScoreWorkspace.project_id == project_id))
    if workspace is None:
        raise HTTPException(404, "This project is not a shared collaboration workspace")
    request = _approved_request(db, workspace.shared_score_id, user.id)
    if request is None:
        raise HTTPException(404, "You no longer have permission to submit changes")
    shared = _shared(db, workspace.shared_score_id)
    if workspace.base_version != shared.current_version:
        raise HTTPException(409, "The shared score changed. Reopen the workspace to start from its latest version.")
    if db.scalar(
        select(SharedScoreVersion.id).where(
            SharedScoreVersion.shared_score_id == shared.id, SharedScoreVersion.status == "pending"
        )
    ):
        raise HTTPException(409, "A version is already waiting for the owner to review it")
    revision = db.scalar(
        select(Revision).where(Revision.project_id == project_id).order_by(Revision.number.desc()).limit(1)
    )
    if revision is None:
        raise HTTPException(409, "There is no editable version to submit")
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(409, "The collaboration workspace is no longer available")
    snapshot = score_snapshot(
        project.name, revision.score_json, revision.conversion_json, revision.profile_id
    )
    if snapshot["score_json"] == shared.score_json and snapshot["conversion_json"] == shared.conversion_json:
        raise HTTPException(409, "There are no new changes to submit")
    latest_number = db.scalar(
        select(func.max(SharedScoreVersion.version_number)).where(SharedScoreVersion.shared_score_id == shared.id)
    ) or shared.current_version
    version_number = latest_number + 1
    version = _version(
        shared.id,
        snapshot,
        version_number,
        shared.current_version,
        "pending",
        user.id,
        request.id,
    )
    db.add(version)
    db.commit()
    return {
        "id": version.id,
        "version": version.version_number,
        "status": version.status,
        "message": f"Version {version.version_number} was sent to the owner for approval.",
    }


@router.get("/collaboration/inbox")
def collaboration_inbox(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    request_rows = db.execute(
        select(SharedScoreEditRequest, SharedScore.title, User.email)
        .join(SharedScore, SharedScore.id == SharedScoreEditRequest.shared_score_id)
        .join(User, User.id == SharedScoreEditRequest.requester_id)
        .where(
            SharedScore.owner_id == user.id,
            SharedScoreEditRequest.status.in_(("pending", "approved")),
        )
        .order_by(SharedScoreEditRequest.created_at.desc())
    ).all()
    request_items = [
        {
            "id": request.id,
            "score_id": request.shared_score_id,
            "title": title,
            "requester": email,
            "status": request.status,
            "created_at": request.created_at,
        }
        for request, title, email in request_rows
    ]
    version_rows = db.execute(
        select(SharedScoreVersion, User.email)
        .join(SharedScore, SharedScore.id == SharedScoreVersion.shared_score_id)
        .outerjoin(User, User.id == SharedScoreVersion.submitted_by)
        .where(SharedScore.owner_id == user.id, SharedScoreVersion.status.in_(("pending", "stale")))
        .order_by(SharedScoreVersion.created_at.desc())
    ).all()
    version_items = [
        {
            "id": version.id,
            "score_id": version.shared_score_id,
            "title": version.title,
            "number": version.version_number,
            "base_version": version.base_version,
            "status": version.status,
            "submitted_by": email or "Former user",
            "created_at": version.created_at,
            "preview_svg": _render_staff(version.score_json),
        }
        for version, email in version_rows
    ]
    return {"requests": request_items, "versions": version_items}


@router.post("/library/{score_id}/versions/{version_id}/decision")
def decide_shared_version(
    score_id: str,
    version_id: str,
    body: VersionDecision,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    shared = _shared(db, score_id)
    if shared.owner_id != user.id:
        raise HTTPException(404, "Version not found")
    version = db.scalar(
        select(SharedScoreVersion).where(
            SharedScoreVersion.id == version_id,
            SharedScoreVersion.shared_score_id == shared.id,
        )
    )
    if version is None or version.status != "pending":
        raise HTTPException(404, "Pending version not found")
    if version.base_version != shared.current_version:
        version.status = "stale"
        version.decided_at = now_utc()
        db.commit()
        raise HTTPException(409, "This version is based on an older shared score")
    if body.decision == "decline":
        version.status = "rejected"
        version.decided_at = now_utc()
        db.commit()
        return {"status": version.status, "version": version.version_number}
    for field in (
        "title", "composer", "subtitle", "doh", "meter", "bars", "profile_id", "score_json", "conversion_json"
    ):
        setattr(shared, field, getattr(version, field))
    shared.current_version = version.version_number
    shared.updated_at = now_utc()
    version.status = "published"
    version.decided_at = now_utc()
    workspace = _workspace(db, shared.id)
    if workspace is not None:
        workspace.base_version = shared.current_version
        latest = db.scalar(
            select(Revision).where(Revision.project_id == workspace.project_id)
            .order_by(Revision.number.desc()).limit(1)
        )
        if latest is None or latest.score_json != shared.score_json or latest.conversion_json != shared.conversion_json:
            key = _append_workspace_revision(db, shared, workspace)
            try:
                db.commit()
            except SQLAlchemyError:
                db.rollback()
                storage.delete(key)
                raise
        else:
            db.commit()
    else:
        db.commit()
    return {"status": version.status, "version": version.version_number}
