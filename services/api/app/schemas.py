"""Validated request and response shapes."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, EmailStr, Field


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


_METER_PATTERN = r"^([1-9]|1[0-2])/(2|4|8|16)$"


class ProcessRequest(BaseModel):
    file_id: str
    tonic: str | None = Field(default=None, pattern="^[A-G](?:b|#)?$")
    mode: str | None = Field(default=None, pattern="^(major|minor)$")
    solfa_profile: str = "curwen_la_minor_v1"
    # Optional meter override: every bar is judged and laid out against it.
    time_signature: str | None = Field(default=None, pattern=_METER_PATTERN)
    # What a PDF or picture shows. The user says it, and it alone decides which
    # reader is used; nothing is guessed. May be left out when the file was read
    # before (the earlier answer stands) and for MusicXML.
    source_notation: Literal["staff", "solfa", "both"] | None = None
    # Read the file again with the current reader even when it was read before;
    # the result is saved as a new version.
    rerun: bool = False


class InterpretationRequest(BaseModel):
    tonic: str = Field(pattern="^[A-G](?:b|#)?$")
    mode: str = Field(pattern="^(major|minor)$")
    solfa_profile: str = "curwen_la_minor_v1"
    # Keep the current meter when omitted; override every bar when given.
    time_signature: str | None = Field(default=None, pattern=_METER_PATTERN)


class PitchCorrection(BaseModel):
    event_id: str = Field(min_length=1, max_length=200)
    step: str = Field(pattern="^[A-G]$")
    alter: int = Field(ge=-2, le=2)
    octave: int = Field(ge=-2, le=10)


class CorrectionRequest(BaseModel):
    corrections: list[PitchCorrection] = Field(min_length=1, max_length=500)


class FindingAckRequest(BaseModel):
    keys: list[str] = Field(min_length=1, max_length=500)


class ExportRequest(BaseModel):
    format: str = Field(pattern="^(json|csv|html|musicxml|solfa-pdf|pdf|combined-pdf)$")


class SolfaToStaffRequest(BaseModel):
    text: str = Field(min_length=1)
    tonic: str | None = Field(default=None, pattern="^[A-G](?:b|#)?$")
    mode: Literal["major", "minor"] | None = Field(default=None, pattern="^(major|minor)$")
    profile: str = "curwen_la_minor_v1"
    source_name: str | None = None


class ProfileUpdate(BaseModel):
    """The account's name. Blank clears it, so songs credit no composer by default."""

    display_name: str = Field(default="", max_length=200)
