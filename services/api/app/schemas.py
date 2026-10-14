"""Validated request and response shapes."""

from __future__ import annotations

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


class ProcessRequest(BaseModel):
    file_id: str
    tonic: str | None = Field(default=None, pattern="^[A-G](?:b|#)?$")
    mode: str | None = Field(default=None, pattern="^(major|minor)$")
    solfa_profile: str = "curwen_la_minor_v1"


class InterpretationRequest(BaseModel):
    tonic: str = Field(pattern="^[A-G](?:b|#)?$")
    mode: str = Field(pattern="^(major|minor)$")
    solfa_profile: str = "curwen_la_minor_v1"
