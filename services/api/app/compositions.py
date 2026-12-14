"""Songs written in the composer: create, open and save.

A song is one draft, saved in place as it is typed. Each save names the version
it changes, so a second open tab cannot silently overwrite newer work.
"""

# FastAPI uses Depends() markers as route dependency defaults.
# ruff: noqa: B008

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from solfa_omr.compose import BuiltSong, Song, SongBar, build_song
from solfa_omr.sheet import render_staff_svg
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth import current_user
from app.db import get_db
from app.models import Composition, Project, Revision, SharedScore, Upload, User, now_utc

router = APIRouter(prefix="/api/v1/compositions", tags=["compositions"])


class SongRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    song: Song

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("give the song a title")
        return value.strip()


class SongSave(SongRequest):
    version: int = Field(ge=1)


def owned_composition(db: Session, project_id: str, user: User) -> tuple[Project, Composition]:
    row = db.execute(
        select(Project, Composition)
        .join(Composition, Composition.project_id == Project.id)
        .where(Project.id == project_id, Project.owner_id == user.id)
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "Song not found")
    return row[0], row[1]


def _view(built: BuiltSong) -> dict[str, Any]:
    """What the page shows beside the grid: the staff, what to play, what could not be read."""
    return {
        "score": built.score.model_dump(mode="json"),
        "staff_svg": render_staff_svg(built.score),
        "problems": [problem.model_dump() for problem in built.problems],
    }


@router.post("", status_code=201)
def create_composition(
    body: SongRequest, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    project = Project(owner_id=user.id, name=body.title, kind="composition")
    db.add(project)
    db.flush()
    db.add(Composition(project_id=project.id, version=1, song_json=body.song.model_dump_json()))
    db.commit()
    return {"id": project.id, "version": 1}


@router.post("/from-upload/{upload_id}", status_code=201)
def type_in_an_upload(
    upload_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Make an unread sheet (handwriting, a photo) into an empty song, to be typed in beside its picture."""
    project = db.scalar(
        select(Project).join(Upload, Upload.project_id == Project.id)
        .where(Upload.id == upload_id, Project.owner_id == user.id)
    )
    if project is None:
        raise HTTPException(404, "The uploaded file is no longer stored")
    if db.scalar(select(Revision.id).where(Revision.project_id == project.id).limit(1)):
        raise HTTPException(409, "This score has already been read. Open it from your scores.")
    composition = db.get(Composition, project.id)
    if composition is None:
        project.kind = "composition"
        composition = Composition(
            project_id=project.id, version=1, song_json=Song(bars=[SongBar() for _ in range(8)]).model_dump_json()
        )
        db.add(composition)
        db.commit()
    return {"id": project.id, "version": composition.version}


@router.get("/{project_id}")
def open_composition(
    project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    project, composition = owned_composition(db, project_id, user)
    song = Song.model_validate_json(composition.song_json)
    answer = {
        "id": project.id, "title": project.name, "version": composition.version,
        "updated_at": composition.updated_at, "song": song.model_dump(),
        "shared_id": db.scalar(select(SharedScore.id).where(SharedScore.project_id == project.id)),
        # The sheet being typed in, when the song started from one.
        "pictures": [
            {"upload_id": upload.id, "pages": upload.page_count or 1}
            for upload in db.scalars(select(Upload).where(Upload.project_id == project.id).order_by(Upload.created_at))
        ],
        **_view(build_song(song, project.name)),
    }
    project.last_accessed_at = now_utc()
    db.commit()
    return answer


@router.put("/{project_id}")
def save_composition(
    project_id: str, body: SongSave, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    project, _ = owned_composition(db, project_id, user)
    built = _view(build_song(body.song, body.title))
    saved = db.execute(
        update(Composition)
        .where(Composition.project_id == project_id, Composition.version == body.version)
        .values(version=body.version + 1, song_json=body.song.model_dump_json(), updated_at=now_utc())
    )
    if saved.rowcount != 1:  # type: ignore[attr-defined]
        db.rollback()
        raise HTTPException(409, "This song was changed in another tab or on another device")
    project.name = body.title
    project.last_accessed_at = now_utc()
    db.commit()
    return {"version": body.version + 1, **built}
