"""Verification/finding model (spec Part 5, VerificationFinding)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SCHEMA_VERSION = "1.0.0"


class VerificationFinding(BaseModel):
    schema_version: str = SCHEMA_VERSION
    code: str  # stable code, e.g. "E_MISSING_PITCH", "W_MEASURE_UNDERFULL"
    severity: Literal["error", "warning", "review"]
    message: str
    affected: list[str] = Field(default_factory=list)  # event/measure/part references
    evidence: str = ""
    source_coordinates: str | None = None
    human_reviewed: bool = False
    reviewed_by: str | None = None
    origin: Literal["deterministic", "ai"] = "deterministic"
