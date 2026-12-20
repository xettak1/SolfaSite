"""Named versions of a song ("Choir version"): kept as they were, to compare with and go back to.

A version is a copy of the whole song, its title and its credits. Going back to one first keeps the
song as it is now, unless a version holds just that already, so nothing written is lost by it.
"""

# FastAPI uses Depends() markers as route dependency defaults.
# ruff: noqa: B008

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from solfa_omr.compose import Song
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import current_user
from app.compositions import opened, owned_composition
from app.db import get_db
from app.models import Composition, CompositionVersion, Project, User, now_utc

router = APIRouter(prefix="/api/v1/compositions/{project_id}/versions", tags=["compositions"])
MAX_VERSIONS = 100
_CREDITS = ("composer", "subtitle", "year", "dedication")


class VersionName(BaseModel):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def _tidy(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("give the version a name")
        return " ".join(value.split())


class Restore(BaseModel):
    version: int = Field(ge=1)  # the save the page shows, so that a stale tab cannot replace newer work


def _summary(kept: CompositionVersion) -> dict[str, Any]:
    song = Song.model_validate_json(kept.song_json)
    return {
        "id": kept.id, "name": kept.name, "title": kept.title, "created_at": kept.created_at,
        "bars": len(song.bars), "doh": song.doh, "time": f"{song.beats}/{song.beat_type}", "voices": song.voices,
    }


def _owned_version(db: Session, project_id: str, version_id: str, user: User) -> CompositionVersion:
    owned_composition(db, project_id, user)
    kept = db.scalar(select(CompositionVersion).where(
        CompositionVersion.id == version_id, CompositionVersion.project_id == project_id
    ))
    if kept is None:
        raise HTTPException(404, "This version is no longer there")
    return kept


def _taken(db: Session, project_id: str, name: str, but: str | None = None) -> bool:
    names = db.execute(
        select(CompositionVersion.id, CompositionVersion.name).where(CompositionVersion.project_id == project_id)
    )
    return any(other.casefold() == name.casefold() and found != but for found, other in names)


def _keep(db: Session, project: Project, composition: Composition, name: str) -> CompositionVersion:
    kept = CompositionVersion(
        project_id=project.id, name=name, title=project.name, song_json=composition.song_json,
        **{field: getattr(composition, field) for field in _CREDITS},
    )
    db.add(kept)
    return kept


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:  # the same name given twice at one moment
        db.rollback()
        raise HTTPException(409, "There is a version with this name already") from exc


@router.get("")
def list_versions(
    project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    owned_composition(db, project_id, user)
    found = db.scalars(select(CompositionVersion).where(CompositionVersion.project_id == project_id)
                       .order_by(CompositionVersion.created_at.desc()))
    return {"items": [_summary(kept) for kept in found]}


@router.post("", status_code=201)
def keep_version(
    project_id: str, body: VersionName, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Keep the song as last saved under a name."""
    project, composition = owned_composition(db, project_id, user)
    if _taken(db, project_id, body.name):
        raise HTTPException(409, "There is a version with this name already")
    count = db.scalar(select(func.count(CompositionVersion.id)).where(CompositionVersion.project_id == project_id)) or 0
    if count >= MAX_VERSIONS:
        raise HTTPException(409, f"A song can have {MAX_VERSIONS} versions. Delete one you no longer need first.")
    kept = _keep(db, project, composition, body.name)
    _commit(db)
    return _summary(kept)


@router.get("/{version_id}")
def open_version(
    project_id: str, version_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    kept = _owned_version(db, project_id, version_id, user)
    return {
        **_summary(kept), "song": Song.model_validate_json(kept.song_json).model_dump(),
        "credits": {field: getattr(kept, field) for field in _CREDITS},
    }


@router.patch("/{version_id}")
def rename_version(
    project_id: str, version_id: str, body: VersionName,
    user: User = Depends(current_user), db: Session = Depends(get_db),
) -> dict[str, Any]:
    kept = _owned_version(db, project_id, version_id, user)
    if _taken(db, project_id, body.name, but=kept.id):
        raise HTTPException(409, "There is a version with this name already")
    kept.name = body.name
    _commit(db)
    return _summary(kept)


@router.delete("/{version_id}", status_code=204)
def delete_version(
    project_id: str, version_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> None:
    db.delete(_owned_version(db, project_id, version_id, user))
    db.commit()


def _same(kept: CompositionVersion, project: Project, composition: Composition, song: Song) -> bool:
    return (
        kept.title == project.name
        and all(getattr(kept, field) == getattr(composition, field) for field in _CREDITS)
        # Whether it was being compared or was finished is no difference in the music.
        and Song.model_validate_json(kept.song_json).model_copy(update={"finished": song.finished}) == song
    )


@router.post("/{version_id}/restore")
def restore_version(
    project_id: str, version_id: str, body: Restore,
    user: User = Depends(current_user), db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Make the song what it was in a version. The song as it is now is kept as a version first."""
    kept = _owned_version(db, project_id, version_id, user)
    project, composition = owned_composition(db, project_id, user)
    now = Song.model_validate_json(composition.song_json)
    others = db.scalars(select(CompositionVersion).where(CompositionVersion.project_id == project_id)).all()
    before: CompositionVersion | None = None
    if not any(_same(other, project, composition, now) for other in others):
        name = base = f"Before {kept.name}"[:90]
        number = 2
        while _taken(db, project_id, name):
            name, number = f"{base} ({number})", number + 1
        before = _keep(db, project, composition, name)
    saved = db.execute(
        update(Composition)
        .where(Composition.project_id == project_id, Composition.version == body.version)
        .values(version=body.version + 1, song_json=kept.song_json, updated_at=now_utc(),
                **{field: getattr(kept, field) for field in _CREDITS})
        .execution_options(synchronize_session=False)
    )
    if saved.rowcount != 1:  # type: ignore[attr-defined]
        db.rollback()
        raise HTTPException(409, "This song was changed in another tab or on another device")
    project.name = kept.title
    _commit(db)
    db.refresh(composition)
    return {**opened(db, project, composition, user), "kept_as": before.name if before else None}
