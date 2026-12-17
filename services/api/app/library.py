"""The shared library: corrected scores that their owners let others download.

A shared score is a copy. It stays as it was shared while its owner goes on
editing, and it outlives the project it came from, so the work of correcting
a song is done once.
"""

# FastAPI uses Depends() markers as route dependency defaults.
# ruff: noqa: B008

from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.auth import current_user
from app.db import get_db
from app.models import Project, SharedScore, SharedScoreVersion, User, now_utc

router = APIRouter(prefix="/api/v1/library", tags=["library"])

PREVIEW_BARS = 8
_SHARED_FIELDS = (
    "title", "composer", "subtitle", "doh", "meter", "bars", "profile_id", "score_json", "conversion_json"
)


class ShareRequest(BaseModel):
    # The person sharing says they may: they wrote it, or the composer agreed.
    has_permission: bool


class LibraryExport(BaseModel):
    format: Literal["solfa-pdf", "pdf", "combined-pdf", "musicxml"]


def may_download(user: User, score: SharedScore) -> bool:
    """Whether this user may take the whole score.

    Everyone with an account may, for now. Payment belongs here: every way of
    downloading a shared score asks this one question.
    """
    return bool(user.id and score.id)


def _card(score: SharedScore, user: User) -> dict[str, Any]:
    return {
        "id": score.id, "title": score.title, "composer": score.composer, "subtitle": score.subtitle,
        "doh": score.doh, "meter": score.meter, "bars": score.bars, "downloads": score.downloads,
        "version": score.current_version, "shared_at": score.created_at, "updated_at": score.updated_at,
        "mine": score.owner_id == user.id, "project_id": score.project_id if score.owner_id == user.id else None,
    }


def _shared(db: Session, score_id: str) -> SharedScore:
    score = db.get(SharedScore, score_id)
    if score is None:
        raise HTTPException(404, "This score is no longer in the library")
    return score


@router.get("")
def list_shared(
    q: str | None = None,
    limit: int = 24,
    offset: int = 0,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not 1 <= limit <= 100 or offset < 0:
        raise HTTPException(422, "limit must be 1-100 and offset non-negative")
    conditions = []
    for word in (q or "").split()[:8]:
        like = f"%{word.replace('%', '').replace('_', '')}%"
        conditions.append(or_(SharedScore.title.ilike(like), SharedScore.composer.ilike(like)))
    total = db.scalar(select(func.count(SharedScore.id)).where(*conditions)) or 0
    rows = db.scalars(
        select(SharedScore).where(*conditions).order_by(SharedScore.title, SharedScore.id).offset(offset).limit(limit)
    ).all()
    return {"items": [_card(row, user) for row in rows], "total": total, "limit": limit, "offset": offset}


@router.get("/{score_id}")
def preview_shared(
    score_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """The details and the music. Whoever may download the score sees all of it, in staff and in
    sol-fa, with its notes to play; anyone else sees the first bars."""
    from solfa_omr.sheet import render_sheet_svg, render_staff_svg

    from music_engine.models.score import NormalizedScore
    from music_engine.models.solfa import ConversionResult
    from music_engine.solfa.profiles import ProfileRegistry

    shared = _shared(db, score_id)
    score = NormalizedScore.model_validate_json(shared.score_json)
    project = db.get(Project, shared.project_id) if shared.project_id and shared.owner_id == user.id else None
    found: dict[str, Any] = {
        **_card(shared, user), "written_here": project is not None and project.kind == "composition",
    }
    if not may_download(user, shared):
        score.measures = score.measures[:PREVIEW_BARS]
        return {**found, "preview_bars": len(score.measures), "preview_svg": render_staff_svg(score)}
    solfa_svg = None
    try:
        solfa_svg = render_sheet_svg(
            score, ConversionResult.model_validate_json(shared.conversion_json),
            ProfileRegistry().get(shared.profile_id), "solfa",
        )
    except Exception:  # noqa: BLE001 - the staff still shows; the sol-fa download reports its own trouble
        solfa_svg = None
    return {
        **found, "preview_bars": len(score.measures), "preview_svg": render_staff_svg(score),
        "solfa_svg": solfa_svg, "score": score.model_dump(mode="json"),
    }


@router.post("/{score_id}/export")
def download_shared(
    score_id: str, body: LibraryExport, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> Response:
    from app.exports import export_file

    shared = _shared(db, score_id)
    if not may_download(user, shared):
        raise HTTPException(403, "This score has to be paid for before it can be downloaded")
    data, media_type, ending = export_file(
        shared.score_json, shared.conversion_json, shared.profile_id, body.format, shared.title
    )
    if shared.owner_id != user.id:
        db.execute(
            update(SharedScore).where(SharedScore.id == shared.id).values(downloads=SharedScore.downloads + 1)
        )
        db.commit()
    return Response(
        data, media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="solfasite-{shared.id}.{ending}"'},
    )


@router.delete("/{score_id}", status_code=204)
def stop_sharing(score_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> None:
    shared = _shared(db, score_id)
    if shared.owner_id != user.id:
        raise HTTPException(404, "This score is no longer in the library")
    db.delete(shared)
    db.commit()


def solfa_key_label(score_json: str, conversion_json: str, profile_id: str) -> str | None:
    """The sol-fa key line for the first bar, e.g. "Doh = F" or "Doh = C (A minor)"."""
    from music_engine.models.score import NormalizedScore
    from music_engine.models.solfa import ConversionResult
    from music_engine.render.text import doh_by_measure, doh_label
    from music_engine.solfa.profiles import ProfileRegistry

    score = NormalizedScore.model_validate_json(score_json)
    conversion = ConversionResult.model_validate_json(conversion_json)
    profile = ProfileRegistry().get(profile_id)
    if not score.measures or not conversion.results:
        return None
    doh = doh_by_measure(score, conversion, profile).get(score.measures[0].measure_id)
    return doh_label(doh, conversion.results[0].mode, profile) if doh else None


def score_snapshot(name: str, score_json: str, conversion_json: str, profile_id: str) -> dict[str, Any]:
    """Return all metadata stored with a published or pending library version."""
    score = json.loads(score_json)
    measures = score.get("measures") or []
    if not measures:
        raise HTTPException(422, "This score has no measures")
    times = [measure["time_signature"] for measure in measures if measure.get("time_signature")]
    conversion = json.loads(conversion_json)
    context = next(
        (result for result in conversion.get("results", []) if result.get("tonic") and result.get("mode")),
        None,
    )
    return {
        "title": (score.get("movement_title") or name)[:200],
        "composer": score.get("composer"),
        "subtitle": score.get("subtitle"),
        "doh": solfa_key_label(score_json, conversion_json, profile_id),
        "meter": f"{times[0]['numerator']}/{times[0]['denominator']}" if times else None,
        "bars": len(measures),
        "tonic": context["tonic"] if context else "C",
        "mode": context["mode"] if context else "major",
        "profile_id": profile_id,
        "score_json": score_json,
        "conversion_json": conversion_json,
    }


def _version(
    shared_score_id: str,
    snapshot: dict[str, Any],
    version_number: int,
    base_version: int,
    status: str,
    submitted_by: str | None,
    request_id: str | None = None,
) -> SharedScoreVersion:
    return SharedScoreVersion(
        shared_score_id=shared_score_id,
        version_number=version_number,
        base_version=base_version,
        status=status,
        submitted_by=submitted_by,
        request_id=request_id,
        **snapshot,
    )


def shared_snapshot(score: SharedScore) -> dict[str, Any]:
    snapshot = score_snapshot(score.title, score.score_json, score.conversion_json, score.profile_id)
    for field in (
        "title", "composer", "subtitle", "doh", "meter", "bars", "profile_id", "score_json", "conversion_json"
    ):
        snapshot[field] = getattr(score, field)
    return snapshot


def share(
    db: Session, user: User, project_id: str, name: str, score_json: str, conversion_json: str, profile_id: str,
    doh: str | None,
) -> dict[str, Any]:
    """Put a score in the library, or bring its copy there up to date."""
    snapshot = score_snapshot(name, score_json, conversion_json, profile_id)
    snapshot["doh"] = doh or snapshot["doh"]
    measures = json.loads(score_json).get("measures") or []
    if not any(event["kind"] == "note" for measure in measures for event in measure["events"]):
        raise HTTPException(422, "This score has no notes yet")
    shared = db.scalar(select(SharedScore).where(SharedScore.project_id == project_id))
    if shared is None:
        shared = SharedScore(
            owner_id=user.id,
            project_id=project_id,
            current_version=1,
            **{field: snapshot[field] for field in _SHARED_FIELDS},
        )
        db.add(shared)
        db.flush()
        db.add(_version(shared.id, snapshot, 1, 0, "published", user.id))
    else:
        changed = any(getattr(shared, field) != snapshot[field] for field in _SHARED_FIELDS)
        if changed:
            current = db.scalar(
                select(SharedScoreVersion.id).where(
                    SharedScoreVersion.shared_score_id == shared.id,
                    SharedScoreVersion.version_number == shared.current_version,
                )
            )
            if current is None:
                db.add(_version(shared.id, shared_snapshot(shared), shared.current_version, 0, "published", user.id))
            db.execute(
                update(SharedScoreVersion)
                .where(SharedScoreVersion.shared_score_id == shared.id, SharedScoreVersion.status == "pending")
                .values(status="stale", decided_at=now_utc())
                .execution_options(synchronize_session=False)
            )
            next_version = shared.current_version + 1
            db.add(_version(shared.id, snapshot, next_version, shared.current_version, "published", user.id))
            for field in _SHARED_FIELDS:
                setattr(shared, field, snapshot[field])
            shared.current_version = next_version
        shared.updated_at = now_utc()
    db.commit()
    return _card(shared, user)
