"""Sol-fa conversion output models (spec Part 5, SolfaResult)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from music_engine.models.findings import VerificationFinding
from music_engine.models.score import SCHEMA_VERSION

SCHEMA_VERSION_SOLFA = SCHEMA_VERSION


class SolfaResult(BaseModel):
    schema_version: str = SCHEMA_VERSION_SOLFA
    event_id: str
    tonic: str  # the active tonic (letter + optional accidental suffix), e.g. "C", "A"
    mode: str  # "major" | "minor" (profile-aware names resolved by the converter)
    diatonic_degree: str | None = None  # e.g. "5th" or the spelled step offset "G->G +0"
    chromatic_alteration: int = 0  # -2..2 relative to the diatonic expectation
    syllable: str | None = None  # full syllable, e.g. "do", None for rests
    letter: str | None = None  # letter abbreviation, e.g. "d"; chromatic letters keep full name
    octave_marker: str = ""  # "" (unmarked) or "1"/"2"/"3" count with direction applied in render
    octave_direction: str = ""  # "", "below", "above"
    display_rhythm: str = ""  # filled by the renderer ("cell text in the beat grid")
    profile_id: str = ""
    profile_version: int = 0
    trace: str = ""  # human-readable explanation of the conversion decision


class ConversionResult(BaseModel):
    """Output of :func:`music_engine.solfa.convert.convert_score`."""

    schema_version: str = SCHEMA_VERSION_SOLFA
    profile_id: str
    profile_version: int
    key_context_id: str = ""
    results: list[SolfaResult] = Field(default_factory=list)
    findings: list[VerificationFinding] = Field(default_factory=list)
    key_changes: list[dict[str, str]] = Field(default_factory=list)
    # key_changes entries: {"measure_id": ..., "marker": "d = s", "old_doh": "C", "new_doh": "G"}

    _index: dict[str, SolfaResult] | None = None

    def by_event(self) -> dict[str, SolfaResult]:
        return {r.event_id: r for r in self.results}
