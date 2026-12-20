"""Canonical score model.

Rules enforced here:
- Every onset/duration is an exact rational, serialized as ``"p/q"`` (or ``"n"``
  when the value is an integer). Never floats.
- Spelling is preserved: step + alter + octave. Notes are never collapsed to
  MIDI numbers in the model.
- Every top-level model carries ``schema_version``.
"""

from __future__ import annotations

from fractions import Fraction
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

STEP_TO_SEMITONE: dict[str, int] = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
STEPS: tuple[str, ...] = ("C", "D", "E", "F", "G", "A", "B")
SCHEMA_VERSION = "1.0.0"


@lru_cache(maxsize=4096)
def parse_fraction(value: str) -> Fraction:
    """Parse an exact rational from its canonical string form ("p/q" or "n").

    Accepts the formats produced by :func:`format_fraction` and also plain
    integers and "p/q" strings with an optional unit denominator (e.g. "3/1").
    Raises :class:`ValueError` on anything it cannot parse losslessly.
    """
    text = value.strip()
    if not text:
        raise ValueError("empty fraction string")
    try:
        f = Fraction(text)
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError(f"not an exact rational: {value!r}") from exc
    return f


def format_fraction(f: Fraction) -> str:
    """Serialize a Fraction exactly: "n" for integers, else "p/q" (q > 1, reduced)."""
    if f.denominator == 1:
        return str(f.numerator)
    return f"{f.numerator}/{f.denominator}"


class TimeSignature(BaseModel):
    schema_version: str = SCHEMA_VERSION
    numerator: int = Field(gt=0)
    denominator: int = Field(gt=0)


class KeySignature(BaseModel):
    schema_version: str = SCHEMA_VERSION
    fifths: int = Field(ge=-7, le=7)
    mode: str | None = None  # "major" | "minor" | None (unknown)

    model_config = {"frozen": True}


class WrittenPitch(BaseModel):
    """A *written* pitch with exact spelling preserved."""

    schema_version: str = SCHEMA_VERSION
    step: Literal["C", "D", "E", "F", "G", "A", "B"]
    alter: int = Field(default=0, ge=-2, le=2)
    octave: int  # written octave, scientific pitch notation (middle C = C4)
    sounding_octave_shift: int = 0  # from clef, e.g. tenor treble clef = -1

    @property
    def midi(self) -> int:
        """Written MIDI number (C4 = 60)."""
        return (self.octave + 1) * 12 + STEP_TO_SEMITONE[self.step] + self.alter

    @property
    def sounding_midi(self) -> int:
        """Sounding MIDI number, after any clef octave transposition."""
        return self.midi + 12 * self.sounding_octave_shift


class Provenance(BaseModel):
    schema_version: str = SCHEMA_VERSION
    source_file_id: str | None = None
    page: int | None = None
    bbox: tuple[float, float, float, float] | None = None
    measure_label: str | None = None
    part_id: str | None = None
    importer: str  # e.g. "musicxml@0.1.0"


class SheetPlace(BaseModel):
    """Where a bar stands on the sheet it was read from: the page, and the box as shares of it."""

    page: int = Field(ge=1, le=1000)
    left: float = Field(ge=0, le=1)
    top: float = Field(ge=0, le=1)  # from the top of the page
    right: float = Field(ge=0, le=1)
    bottom: float = Field(ge=0, le=1)

    @classmethod
    def of(cls, page: int, left: float, top: float, right: float, bottom: float) -> SheetPlace | None:
        """The part of the box that is on the page; nothing when none of it is."""
        left, top, right, bottom = (round(min(max(side, 0.0), 1.0), 4) for side in (left, top, right, bottom))
        return cls(page=page, left=left, top=top, right=right, bottom=bottom) if left < right and top < bottom else None


class LyricVerse(BaseModel):
    """A further line of words on a note (verse 2 and on; verse 1 is ``MusicEvent.lyric``)."""

    verse: int = Field(ge=2)
    text: str
    syllabic: Literal["single", "begin", "middle", "end"] | None = None
    extend: bool = False


class MusicEvent(BaseModel):
    schema_version: str = SCHEMA_VERSION
    event_id: str
    part_id: str
    measure_id: str
    onset: str  # exact rational, absolute from the start of the score (quarters)
    duration: str  # exact rational, positive
    kind: Literal["note", "rest", "other"]
    pitch: WrittenPitch | None = None
    tie: Literal["none", "start", "stop", "continue"] = "none"
    slur: Literal["none", "start", "stop", "continue"] = "none"  # notes sung legato, on one syllable
    lyric: str | None = None
    lyric_syllabic: Literal["single", "begin", "middle", "end"] | None = None
    lyric_extend: bool = False  # <extend/>: melisma continues over this note
    more_lyrics: list[LyricVerse] = Field(default_factory=list)  # verses 2+, in verse order
    voice_id: str | None = None  # MusicXML voice within the part
    confidence: float | None = Field(default=None, ge=0, le=1)
    provenance: Provenance | None = None
    source_staff: int | None = None  # MusicXML staff index (1-based), when present

    @model_validator(mode="after")
    def _check_pitch_presence(self) -> MusicEvent:
        if self.kind == "note" and self.pitch is None:
            raise ValueError(f"event {self.event_id!r}: kind 'note' requires a pitch")
        if self.kind == "rest" and self.pitch is not None:
            raise ValueError(f"event {self.event_id!r}: kind 'rest' cannot carry a pitch")
        return self

    @field_validator("duration")
    @classmethod
    def _check_duration(cls, v: str) -> str:
        f = parse_fraction(v)
        if f <= 0:
            raise ValueError(f"duration must be positive, got {f}")
        return format_fraction(f)

    @field_validator("onset")
    @classmethod
    def _check_onset(cls, v: str) -> str:
        return format_fraction(parse_fraction(v))

    def lyric_for(self, verse: int) -> tuple[str, str | None, bool] | None:
        """(text, syllabic, extend) of one verse's words on this note, if any."""
        if verse == 1:
            return (self.lyric, self.lyric_syllabic, self.lyric_extend) if self.lyric else None
        for line in self.more_lyrics:
            if line.verse == verse:
                return line.text, line.syllabic, line.extend
        return None

    @property
    def verse_count(self) -> int:
        return max([1 if self.lyric else 0] + [line.verse for line in self.more_lyrics])

    @property
    def onset_f(self) -> Fraction:
        return parse_fraction(self.onset)

    @property
    def duration_f(self) -> Fraction:
        return parse_fraction(self.duration)


class Part(BaseModel):
    schema_version: str = SCHEMA_VERSION
    part_id: str
    label: str
    voice_role: Literal["S", "A", "T", "B", "unknown"] = "unknown"
    voice_role_source: Literal["explicit", "inferred", "user"] = "inferred"
    clef: str = ""  # human-readable, e.g. "G-2", "F-4", "G-2(oct -1)"
    staff_index: int = 1
    transposition: int = 0  # chromatic semitones (transposing parts: flagged, not applied inline)


MarkingKind = Literal["dynamic", "wedge", "words", "fermata", "segno", "coda", "jump"]


class Marking(BaseModel):
    """A performance marking printed in a bar: dynamics, hairpins, words, fermatas,
    and the signs that steer playback (segno, coda, D.C./D.S./Fine/To Coda).

    ``value`` by kind: dynamic -> "p", "mf", "sfz" ...; wedge -> "crescendo",
    "diminuendo" or "stop"; words -> the text ("cresc.", "rit.", "dolce");
    fermata -> "fermata"; segno/coda -> the sign; jump -> "dacapo", "dalsegno",
    "fine" or "tocoda". ``text`` is what is printed when it differs from ``value``.
    """

    kind: MarkingKind
    value: str = Field(min_length=1, max_length=120)
    text: str | None = Field(default=None, max_length=200)
    offset: str = "0"  # exact rational, quarters from the start of the bar
    part_id: str | None = None  # None: the whole score

    @field_validator("offset")
    @classmethod
    def _check_offset(cls, v: str) -> str:
        f = parse_fraction(v)
        if f < 0:
            raise ValueError(f"marking offset must not be negative, got {f}")
        return format_fraction(f)

    @property
    def offset_f(self) -> Fraction:
        return parse_fraction(self.offset)


class Measure(BaseModel):
    """A *global* measure line containing the ordered events of all parts."""

    schema_version: str = SCHEMA_VERSION
    measure_id: str
    number: int | None = None
    label: str | None = None
    time_signature: TimeSignature | None = None
    key_signature: KeySignature | None = None
    is_pickup: bool = False
    repeat_start: bool = False
    repeat_end: bool = False
    repeat_ending: int | None = None  # ending number for first/second time bars
    start_offset: str  # exact rational onset of the measure (abs from score start)
    events: list[MusicEvent] = Field(default_factory=list)
    markings: list[Marking] = Field(default_factory=list)
    provenance: Provenance | None = None
    sheet: list[SheetPlace] = Field(default_factory=list)  # two when the bar runs on to the next line

    @field_validator("start_offset")
    @classmethod
    def _check_offset(cls, v: str) -> str:
        return format_fraction(parse_fraction(v))

    @property
    def start_offset_f(self) -> Fraction:
        return parse_fraction(self.start_offset)

    @property
    def total_length_f(self) -> Fraction | None:
        """The declared time-signature length of this measure (in quarters), if any."""
        if self.time_signature is None:
            return None
        num = self.time_signature.numerator
        den = self.time_signature.denominator
        return Fraction(4 * num, den)


VoiceRole = Literal["S", "A", "T", "B"]


class KeyContext(BaseModel):
    schema_version: str = SCHEMA_VERSION
    tonic: str  # e.g. "C", "A" (letter with optional "#" flats/sharps suffix later)
    mode: Literal["major", "minor"]
    source: Literal["explicit", "user", "inferred"]
    candidates: list[dict[str, str]] = Field(default_factory=list)

    @field_validator("tonic")
    @classmethod
    def _check_tonic(cls, v: str) -> str:
        if len(v) < 1 or v[0] not in STEPS:
            raise ValueError(f"tonic must start with a natural letter name: {v!r}")
        return v


class NormalizedScore(BaseModel):
    schema_version: str = SCHEMA_VERSION
    movement_title: str | None = None
    composer: str | None = None  # who wrote it, as printed; may hold several lines
    subtitle: str | None = None  # description or dedication under the title
    parts: list[Part] = Field(default_factory=list)
    measures: list[Measure] = Field(default_factory=list)
