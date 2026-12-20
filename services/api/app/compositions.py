"""Songs written in the composer: create, open and save.

A song is one draft, saved in place as it is typed. Each save names the version
it changes, so a second open tab cannot silently overwrite newer work.
"""

# FastAPI uses Depends() markers as route dependency defaults.
# ruff: noqa: B008

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from solfa_omr.compose import BuiltSong, Song, SongBar, build_song
from solfa_omr.sheet import render_sheet_svg, render_staff_svg
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth import current_user
from app.db import get_db
from app.models import Composition, Project, Revision, SharedScore, Upload, User, now_utc
from app.plain import finding_category, finding_message

if TYPE_CHECKING:
    from music_engine.models.score import NormalizedScore

router = APIRouter(prefix="/api/v1/compositions", tags=["compositions"])


class SongRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    song: Song
    # Credits. Leave ``composer`` out (None) to credit the account's own name;
    # send "" to credit nobody. The others are free text.
    composer: str | None = Field(default=None, max_length=200)
    subtitle: str | None = Field(default=None, max_length=300)
    year: str | None = Field(default=None, max_length=20)
    dedication: str | None = Field(default=None, max_length=2000)

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("give the song a title")
        return value.strip()

    @field_validator("composer", "subtitle", "year", "dedication")
    @classmethod
    def _tidy(cls, value: str | None) -> str | None:
        return None if value is None else " ".join(value.split())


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


def composer_shown(composition: Composition, owner: User) -> str | None:
    """The composer credited on the score: the song's own name, else the owner's account name.

    ``None`` on the song means "follow the account", so a later change to the
    account name reaches the song too, unless the writer typed a name of their own.
    An empty string means no composer is printed.
    """
    if composition.composer is None:
        name = (owner.display_name or "").strip()
        return name or None
    return composition.composer or None


def _credits(body: SongRequest | SongSave) -> dict[str, str | None]:
    return {"composer": body.composer, "subtitle": body.subtitle, "year": body.year, "dedication": body.dedication}


def _view(built: BuiltSong, composition: Composition, owner: User) -> dict[str, Any]:
    """What the page shows beside the grid: the staff, what to play, what could not be read."""
    return {
        "score": built.score.model_dump(mode="json"),
        "staff_svg": render_staff_svg(built.score),
        "problems": [problem.model_dump() for problem in built.problems],
        "credits": {
            "composer": composition.composer,
            "composer_shown": composer_shown(composition, owner),
            "subtitle": composition.subtitle,
            "year": composition.year,
            "dedication": composition.dedication,
        },
    }


def song_as_revision(project: Project, song: Composition, owner: User) -> Revision:
    """A written song in the shape exports read; never stored.

    The credits go into the score, so printed sheets, MusicXML and shared copies all carry them.
    """
    from music_engine.solfa.convert import convert_score

    built = build_song(Song.model_validate_json(song.song_json), project.name)
    # As choir sheets print them: who wrote it and when at the right, what it is for and
    # whom it is for under the title.
    built.score.composer = "\n".join(filter(None, [composer_shown(song, owner), song.year])) or None
    built.score.subtitle = "\n".join(filter(None, [song.subtitle, song.dedication])) or None
    conversion = convert_score(built.score, built.context)
    return Revision(
        number=song.version, tonic=built.context.tonic, mode=built.context.mode, profile_id=conversion.profile_id,
        score_json=built.score.model_dump_json(), conversion_json=conversion.model_dump_json(), findings_json="[]",
    )


@router.post("", status_code=201)
def create_composition(
    body: SongRequest, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    project = Project(owner_id=user.id, name=body.title, kind="composition")
    db.add(project)
    db.flush()
    composition = Composition(
        project_id=project.id, version=1, song_json=body.song.model_dump_json(), **_credits(body)
    )
    db.add(composition)
    db.commit()
    return {"id": project.id, "version": 1, "composer_shown": composer_shown(composition, user)}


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


@router.post("/from-project/{project_id}", status_code=201)
def write_out_a_reading(
    project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """A score that was read becomes a song in the composer, beside its sheet. The versions
    read stay with the project; what the grid could not hold exactly is named in ``notes``."""
    from solfa_omr.from_score import song_from_score

    from music_engine.models.score import KeyContext, NormalizedScore

    project = db.scalar(select(Project).where(Project.id == project_id, Project.owner_id == user.id))
    if project is None:
        raise HTTPException(404, "Score not found")
    composition = db.get(Composition, project.id)
    if composition is not None:
        return {"id": project.id, "version": composition.version, "notes": []}
    revision = db.scalar(
        select(Revision).where(Revision.project_id == project.id).order_by(Revision.number.desc()).limit(1)
    )
    if revision is None:
        raise HTTPException(409, "This score has not been read yet")
    score = NormalizedScore.model_validate_json(revision.score_json)
    mode = revision.mode if revision.mode in ("major", "minor") else "major"
    try:
        made = song_from_score(score, KeyContext(tonic=revision.tonic, mode=mode, source="user"), revision.profile_id)
    except ValueError as exc:
        raise HTTPException(422, f"This score cannot be opened in the composer: {exc}") from exc
    project.kind = "composition"
    composition = Composition(
        project_id=project.id, version=1, song_json=made.song.model_dump_json(),
        composer=(made.composer or None), subtitle=(made.subtitle or None),
    )
    db.add(composition)
    db.commit()
    notes = [{**problem.model_dump(), "category": "grid"} for problem in made.problems]
    return {"id": project.id, "version": 1, "notes": _unsure_bars(score, revision.findings_json) + notes}


# Checks made while reading a sheet that point at one bar.
_READING_TROUBLE = {"R_TONIC_BAR_LENGTH", "R_TONIC_SYMBOL", "R_TONIC_OCTAVE_MARK"}


def _unsure_bars(score: NormalizedScore, findings_json: str) -> list[dict[str, Any]]:
    """The bars a scan was hard to read in, to be looked at first."""
    places = {measure.measure_id: index for index, measure in enumerate(score.measures)}
    return [
        {"bar": places.get(finding["affected"][0], 0), "voice": None,
         # The composer shows the bar's name itself.
         "message": re.sub(r"^Bar \d+", "This bar", finding_message(finding)),
         "category": finding_category(finding["code"])}
        for finding in json.loads(findings_json)
        if str(finding.get("code", "")).startswith("R_SCAN_") or finding.get("code") in _READING_TROUBLE
        if finding.get("affected")
    ]


_PICTURES = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")


def opened(db: Session, project: Project, composition: Composition, user: User) -> dict[str, Any]:
    """All that the composer shows of a song."""
    song = Song.model_validate_json(composition.song_json)
    uploads = [
        upload
        for upload in db.scalars(select(Upload).where(Upload.project_id == project.id).order_by(Upload.created_at))
        if upload.filename.lower().endswith(_PICTURES)
    ]
    # The sheet the bars' places are on.
    read = db.scalar(
        select(Revision.upload_id).where(Revision.project_id == project.id, Revision.upload_id.is_not(None))
        .order_by(Revision.number.desc()).limit(1)
    )
    return {
        "id": project.id, "title": project.name, "version": composition.version,
        "updated_at": composition.updated_at, "song": song.model_dump(),
        "shared_id": db.scalar(select(SharedScore.id).where(SharedScore.project_id == project.id)),
        # The sheet being typed in, when the song started from one.
        "pictures": [
            {"upload_id": upload.id, "pages": upload.page_count or 1, "read": upload.id == read,
             "notation": upload.notation} for upload in uploads
        ],
        **_view(build_song(song, project.name), composition, user),
    }


@router.get("/{project_id}")
def open_composition(
    project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    project, composition = owned_composition(db, project_id, user)
    answer = opened(db, project, composition, user)
    project.last_accessed_at = now_utc()
    db.commit()
    return answer


@router.get("/{project_id}/piece")
def complete_piece(
    project_id: str, notation: Literal["solfa", "staff"], user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """The whole song as a finished sheet for the screen, in one notation, with its title and credits."""
    from music_engine.models.score import NormalizedScore
    from music_engine.models.solfa import ConversionResult
    from music_engine.solfa.profiles import ProfileRegistry

    project, composition = owned_composition(db, project_id, user)
    made = song_as_revision(project, composition, user)
    return {"notation": notation, "svg": render_sheet_svg(
        NormalizedScore.model_validate_json(made.score_json),
        ConversionResult.model_validate_json(made.conversion_json),
        ProfileRegistry().get(made.profile_id), notation, title=project.name,
    )}


@router.put("/{project_id}")
def save_composition(
    project_id: str, body: SongSave, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    project, composition = owned_composition(db, project_id, user)
    # Credits are saved only with the song, so a stale tab cannot overwrite them either.
    values = {"composer": body.composer, "subtitle": body.subtitle, "year": body.year, "dedication": body.dedication}
    saved = db.execute(
        update(Composition)
        .where(Composition.project_id == project_id, Composition.version == body.version)
        .values(
            version=body.version + 1, song_json=body.song.model_dump_json(), updated_at=now_utc(), **values
        )
        .execution_options(synchronize_session=False)
    )
    if saved.rowcount != 1:  # type: ignore[attr-defined]
        db.rollback()
        raise HTTPException(409, "This song was changed in another tab or on another device")
    project.name = body.title
    project.last_accessed_at = now_utc()
    db.commit()
    db.refresh(composition)
    built = _view(build_song(body.song, body.title), composition, user)
    return {"version": body.version + 1, **built}
