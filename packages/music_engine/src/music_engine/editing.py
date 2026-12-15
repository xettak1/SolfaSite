"""Deterministic score editing: meter override and structural edit operations.

The API's interpretation/correction/edit routes (and the companion CLI) apply
these operations to a stored ``NormalizedScore`` and then re-run conversion
plus every verification check, so an edit can never bypass the audit.

Operations:
- :func:`apply_time_signature` replaces the declared meter on **every**
  measure. Bar checks and rendering then judge/group against the chosen
  meter (e.g. ``6/8`` gives each bar room for six eighth-notes).
- :func:`apply_edits` runs an ordered batch of note/measure operations:
  add, update (edit/replace) and delete notes; insert and delete measures.
  Note onsets are expressed *relative to the named measure*; the module
  converts them to the score's absolute time base, keeps each measure's
  events ordered, and keeps measures contiguous when the timeline changes.

Both functions work on a deep copy and return the new score; the input is
never mutated. Failures raise :class:`EditError` naming the operation and the
offending id, and the finished score is re-validated against the model rules
before it is returned.
"""

from __future__ import annotations

import re
from collections import Counter
from fractions import Fraction
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, ValidationError, model_validator

from music_engine.exceptions import EditError
from music_engine.models.score import (
    LyricVerse,
    Measure,
    MusicEvent,
    NormalizedScore,
    TimeSignature,
    WrittenPitch,
    format_fraction,
    parse_fraction,
)

_TIME_RE = re.compile(r"([1-9]|1[0-2])/(2|4|8|16)")

StepName = Literal["C", "D", "E", "F", "G", "A", "B"]


def parse_time_signature(text: str) -> TimeSignature:
    """Parse ``"6/8"`` style meter text; raise :class:`EditError` otherwise."""
    match = _TIME_RE.fullmatch(text.strip())
    if match is None:
        raise EditError(f"invalid time signature {text!r}; expected e.g. '6/8' or '4/4'")
    return TimeSignature(numerator=int(match.group(1)), denominator=int(match.group(2)))


class AddNoteOp(BaseModel):
    """Create a note or rest inside a measure.

    ``onset`` is relative to the measure start, in quarters. ``duration`` is
    in quarters (``"1/2"`` = eighth note). A ``kind="note"`` needs ``step``
    and ``octave``; a rest must not carry them.
    """

    op: Literal["add_note"] = "add_note"
    measure_id: str = Field(min_length=1, max_length=200)
    part_id: str = Field(min_length=1, max_length=200)
    voice_id: str | None = Field(default=None, max_length=50)
    onset: str = Field(min_length=1, max_length=20)
    duration: str = Field(min_length=1, max_length=20)
    kind: Literal["note", "rest"] = "note"
    step: StepName | None = None
    alter: int = Field(default=0, ge=-2, le=2)
    octave: int | None = Field(default=None, ge=-2, le=10)

    @model_validator(mode="after")
    def _check_pitch(self) -> AddNoteOp:
        if self.kind == "note" and (self.step is None or self.octave is None):
            raise ValueError("add_note with kind='note' requires step and octave")
        return self


class UpdateNoteOp(BaseModel):
    """Edit or replace one event: change its onset, duration, pitch, or kind.

    Only the supplied fields change. Turning a rest into a note requires
    ``step`` and ``octave`` (a rest has no pitch to inherit from).
    """

    op: Literal["update_note"] = "update_note"
    event_id: str = Field(min_length=1, max_length=200)
    onset: str | None = Field(default=None, min_length=1, max_length=20)
    duration: str | None = Field(default=None, min_length=1, max_length=20)
    kind: Literal["note", "rest"] | None = None
    step: StepName | None = None
    alter: int | None = Field(default=None, ge=-2, le=2)
    octave: int | None = Field(default=None, ge=-2, le=10)


class DeleteNoteOp(BaseModel):
    """Remove one event from its measure."""

    op: Literal["delete_note"] = "delete_note"
    event_id: str = Field(min_length=1, max_length=200)


class InsertMeasureOp(BaseModel):
    """Insert an empty measure after ``after_measure_id`` (or at the start
    when it is ``None``). The new bar's meter comes from ``time_signature``
    when given, otherwise it inherits the anchor's meter."""

    op: Literal["insert_measure"] = "insert_measure"
    after_measure_id: str | None = Field(default=None, min_length=1, max_length=200)
    time_signature: str | None = Field(default=None, min_length=1, max_length=10)


class DeleteMeasureOp(BaseModel):
    """Delete a measure; later measures shift left so the timeline stays
    contiguous. The last remaining measure cannot be deleted."""

    op: Literal["delete_measure"] = "delete_measure"
    measure_id: str = Field(min_length=1, max_length=200)


class SetWordsOp(BaseModel):
    """Set the words sung on one note in one verse; empty ``text`` removes them.

    A trailing hyphen ("Nya-") joins the syllable to the next one.
    """

    op: Literal["set_words"] = "set_words"
    event_id: str = Field(min_length=1, max_length=200)
    verse: int = Field(default=1, ge=1, le=20)
    text: str = Field(max_length=120)


class SetDetailsOp(BaseModel):
    """Change what is printed above the music. Omitted fields stay; empty ones are cleared."""

    op: Literal["set_details"] = "set_details"
    title: str | None = Field(default=None, max_length=200)
    composer: str | None = Field(default=None, max_length=500)
    subtitle: str | None = Field(default=None, max_length=1000)


class MoveToPartOp(BaseModel):
    """Give notes to another voice, e.g. a tenor line the reader put in the bass.

    In each bar, the chosen notes go to ``to_part`` and replace what it has from the first
    of them to the end of the last. With ``swap`` that music goes the other way instead of
    being dropped. The voice the notes leave keeps rests in their place. Notes keep their
    sounding pitch and their words.
    """

    op: Literal["move_to_part"] = "move_to_part"
    event_ids: list[str] = Field(min_length=1, max_length=500)
    to_part: str = Field(min_length=1, max_length=200)
    swap: bool = False


ScoreEdit = Annotated[
    AddNoteOp | UpdateNoteOp | DeleteNoteOp | InsertMeasureOp | DeleteMeasureOp | SetWordsOp | SetDetailsOp
    | MoveToPartOp,
    Field(discriminator="op"),
]


class ScoreEditBatch(BaseModel):
    """An ordered batch of edit operations (applied front to back)."""

    edits: list[ScoreEdit] = Field(min_length=1, max_length=500)


def apply_time_signature(score: NormalizedScore, time_signature: TimeSignature) -> NormalizedScore:
    """Return a copy of ``score`` where every measure declares ``time_signature``."""
    updated = score.model_copy(deep=True)
    for measure in updated.measures:
        measure.time_signature = time_signature.model_copy()
    return updated


def apply_edits(score: NormalizedScore, edits: list[ScoreEdit]) -> NormalizedScore:
    """Apply ``edits`` in order to a copy of ``score`` and return the result.

    The input score is untouched. Any failure raises :class:`EditError`
    before the copy escapes, so callers only ever receive a fully valid
    score.
    """
    working = score.model_copy(deep=True)
    measure_ops = False
    for edit in edits:
        try:
            if isinstance(edit, AddNoteOp):
                _add_note(working, edit)
            elif isinstance(edit, UpdateNoteOp):
                _update_note(working, edit)
            elif isinstance(edit, DeleteNoteOp):
                _delete_note(working, edit)
            elif isinstance(edit, InsertMeasureOp):
                _insert_measure(working, edit)
                measure_ops = True
            elif isinstance(edit, DeleteMeasureOp):
                _delete_measure(working, edit)
                measure_ops = True
            elif isinstance(edit, SetWordsOp):
                _set_words(working, edit)
            elif isinstance(edit, SetDetailsOp):
                _set_details(working, edit)
            elif isinstance(edit, MoveToPartOp):
                _move_to_part(working, edit)
            else:  # pragma: no cover - discriminated union covers all cases
                raise EditError(f"unknown edit operation {edit!r}")
        except (ValidationError, ValueError) as exc:
            raise EditError(f"invalid edit {edit.op}: {exc}") from exc
    if measure_ops:
        _renumber(working)
    try:
        NormalizedScore.model_validate(working.model_dump())
    except ValidationError as exc:
        detail = str(exc)[:500]
        raise EditError(f"edits produced an invalid score: {detail}") from exc
    return working


# --- helpers ---------------------------------------------------------------


def _find_measure(score: NormalizedScore, measure_id: str) -> Measure:
    for measure in score.measures:
        if measure.measure_id == measure_id:
            return measure
    raise EditError(f"unknown measure_id {measure_id!r}")


def _find_event(score: NormalizedScore, event_id: str) -> tuple[Measure, MusicEvent]:
    for measure in score.measures:
        for event in measure.events:
            if event.event_id == event_id:
                return measure, event
    raise EditError(f"unknown event_id {event_id!r}")


def _parse_positive(text: str, what: str, op_name: str) -> Fraction:
    try:
        value = parse_fraction(text)
    except ValueError as exc:
        raise EditError(f"{op_name}: {what} {text!r} is not an exact rational") from exc
    if value <= 0:
        raise EditError(f"{op_name}: {what} must be positive, got {value}")
    return value


def _parse_onset(text: str, op_name: str) -> Fraction:
    try:
        value = parse_fraction(text)
    except ValueError as exc:
        raise EditError(f"{op_name}: onset {text!r} is not an exact rational") from exc
    if value < 0:
        raise EditError(f"{op_name}: onset must not be negative, got {value}")
    return value


def _check_within_bar(measure: Measure, rel: Fraction, dur: Fraction | None, op_name: str) -> None:
    """A note must start (and, with its duration, end) inside a declared bar."""
    bar = measure.total_length_f
    if bar is None:
        return
    if rel >= bar:
        raise EditError(f"{op_name}: onset {rel} quarters is beyond the bar ({bar} quarters)")
    if dur is not None and rel + dur > bar:
        raise EditError(
            f"{op_name}: {rel} + {dur} quarters extends past the bar ({bar} quarters)"
        )


def _default_voice(score: NormalizedScore, part_id: str) -> str | None:
    """The part's most common voice, so new notes join the stream the bar
    checks already judge."""
    voices: Counter[str | None] = Counter(
        event.voice_id for measure in score.measures for event in measure.events if event.part_id == part_id
    )
    return voices.most_common(1)[0][0] if voices else None


def _inherit_shift(score: NormalizedScore, part_id: str) -> int:
    """Clef transposition of the part's existing events (0 when unknown)."""
    for measure in score.measures:
        for event in measure.events:
            if event.part_id == part_id and event.pitch is not None:
                return event.pitch.sounding_octave_shift
    return 0


def _sort_events(measure: Measure) -> None:
    measure.events.sort(key=lambda event: event.onset_f)


def _make_room(measure: Measure, part_id: str, start: Fraction, end: Fraction) -> None:
    """Cut the part's rests back to what is left of them beside ``start``..``end``."""
    kept: list[MusicEvent] = []
    for event in measure.events:
        stop = event.onset_f + event.duration_f
        if event.part_id != part_id or event.kind != "rest" or stop <= start or event.onset_f >= end:
            kept.append(event)
            continue
        if event.onset_f < start:
            before = event.model_copy(deep=True)
            before.duration = format_fraction(start - event.onset_f)
            kept.append(before)
        if stop > end:
            after = event.model_copy(deep=True)
            if event.onset_f < start:
                after.event_id = f"edit-{uuid4().hex[:10]}"
            after.onset = format_fraction(end)
            after.duration = format_fraction(stop - end)
            kept.append(after)
    measure.events[:] = kept
    _sort_events(measure)


_JOINS_NEXT = ("begin", "middle")


def _write_words(event: MusicEvent, verse: int, text: str, syllabic: str | None) -> None:
    value = LyricVerse.model_validate({"verse": max(verse, 2), "text": text or "-", "syllabic": syllabic})
    if verse == 1:
        event.lyric = text or None
        event.lyric_syllabic = value.syllabic if text else None
        event.lyric_extend = False
        return
    event.more_lyrics = sorted(
        [line for line in event.more_lyrics if line.verse != verse] + ([value] if text else []),
        key=lambda line: line.verse,
    )


def _set_words(score: NormalizedScore, op: SetWordsOp) -> None:
    _, event = _find_event(score, op.event_id)
    if event.kind != "note":
        raise EditError(f"set_words: event {op.event_id!r} is a rest; words go on notes")
    text = " ".join(op.text.split())
    joins = len(text) > 1 and text.endswith("-")
    text = text.strip("-").strip()
    sung = [
        other for measure in score.measures for other in measure.events
        if other.part_id == event.part_id and other.kind == "note"
    ]
    at = next(index for index, other in enumerate(sung) if other.event_id == event.event_id)

    def neighbour(others: list[MusicEvent]) -> tuple[MusicEvent, str, str | None] | None:
        for other in others:
            words = other.lyric_for(op.verse)
            if words:
                return other, words[0], words[1]
        return None

    before, after = neighbour(sung[:at][::-1]), neighbour(sung[at + 1 :])
    if not text:
        _write_words(event, op.verse, "", None)
        joined = bool(before and before[2] in _JOINS_NEXT)
    else:
        follows = bool(before and before[2] in _JOINS_NEXT)
        syllabic = ("middle" if joins else "end") if follows else ("begin" if joins else "single")
        _write_words(event, op.verse, text, syllabic)
        joined = joins
    if after:  # the next syllable now starts a word, or carries this one on
        goes_on = after[2] in _JOINS_NEXT
        syllabic = ("middle" if goes_on else "end") if joined else ("begin" if goes_on else "single")
        if syllabic != (after[2] or "single"):
            _write_words(after[0], op.verse, after[1], syllabic)


def _set_details(score: NormalizedScore, op: SetDetailsOp) -> None:
    def clean(value: str) -> str | None:
        lines = [" ".join(line.split()) for line in value.splitlines()]
        return "\n".join(line for line in lines if line) or None

    if op.title is not None:
        score.movement_title = clean(op.title)
    if op.composer is not None:
        score.composer = clean(op.composer)
    if op.subtitle is not None:
        score.subtitle = clean(op.subtitle)


def _add_note(score: NormalizedScore, op: AddNoteOp) -> None:
    measure = _find_measure(score, op.measure_id)
    if op.part_id not in {part.part_id for part in score.parts}:
        raise EditError(f"add_note: unknown part_id {op.part_id!r}")
    rel = _parse_onset(op.onset, "add_note")
    dur = _parse_positive(op.duration, "duration", "add_note")
    _check_within_bar(measure, rel, dur, "add_note")
    pitch = None
    if op.kind == "note":
        # step/octave are guaranteed by the model validator for kind="note".
        assert op.step is not None and op.octave is not None
        pitch = WrittenPitch(
            step=op.step,
            alter=op.alter,
            octave=op.octave,
            sounding_octave_shift=_inherit_shift(score, op.part_id),
        )
    _make_room(measure, op.part_id, measure.start_offset_f + rel, measure.start_offset_f + rel + dur)
    event_id = f"edit-{uuid4().hex[:10]}"
    event = MusicEvent(
        event_id=event_id,
        part_id=op.part_id,
        measure_id=measure.measure_id,
        onset=format_fraction(measure.start_offset_f + rel),
        duration=format_fraction(dur),
        kind=op.kind,
        pitch=pitch,
        voice_id=op.voice_id if op.voice_id is not None else _default_voice(score, op.part_id),
    )
    insert_at = len(measure.events)
    for index, existing in enumerate(measure.events):
        if existing.onset_f > event.onset_f:
            insert_at = index
            break
    measure.events.insert(insert_at, event)


def _update_note(score: NormalizedScore, op: UpdateNoteOp) -> None:
    measure, event = _find_event(score, op.event_id)
    dur = event.duration_f
    if op.duration is not None:
        dur = _parse_positive(op.duration, "duration", "update_note")
    target_kind = op.kind or event.kind
    pitch_supplied = op.step is not None or op.alter is not None or op.octave is not None

    if target_kind == "rest":
        if pitch_supplied and op.kind is None:
            raise EditError(
                f"update_note: event {op.event_id!r} is a rest; "
                "set kind='note' with step and octave to give it a pitch"
            )
        event.kind = "rest"
        event.pitch = None
        event.tie = "none"
    else:
        current = event.pitch
        if current is None and (op.step is None or op.octave is None):
            raise EditError(
                f"update_note: event {op.event_id!r} is a rest; "
                "step and octave are required to make it a note"
            )
        step = op.step or (current.step if current else None)
        octave = op.octave if op.octave is not None else (current.octave if current else None)
        alter = op.alter if op.alter is not None else (current.alter if current else 0)
        assert step is not None and octave is not None
        event.kind = "note"
        event.pitch = WrittenPitch(
            step=step,
            alter=alter,
            octave=octave,
            sounding_octave_shift=(
                current.sounding_octave_shift if current else _inherit_shift(score, event.part_id)
            ),
        )

    # A longer note must still fit in its bar, whether or not it also moves.
    rel = event.onset_f - measure.start_offset_f
    if op.onset is not None:
        rel = _parse_onset(op.onset, "update_note")
    if op.onset is not None or op.duration is not None:
        _check_within_bar(measure, rel, dur, "update_note")
    if op.duration is not None:
        event.duration = format_fraction(dur)
    if op.onset is not None:
        event.onset = format_fraction(measure.start_offset_f + rel)
        _sort_events(measure)


def _delete_note(score: NormalizedScore, op: DeleteNoteOp) -> None:
    measure, event = _find_event(score, op.event_id)
    measure.events.remove(event)


def _resolve_new_meter(score: NormalizedScore, op: InsertMeasureOp, anchor: Measure | None) -> TimeSignature:
    if op.time_signature:
        return parse_time_signature(op.time_signature)
    if anchor is not None and anchor.time_signature is not None:
        return anchor.time_signature.model_copy()
    for measure in score.measures:
        if measure.time_signature is not None:
            return measure.time_signature.model_copy()
    raise EditError(
        "insert_measure: no meter to inherit; pass time_signature (e.g. '6/8')"
    )


def _insert_measure(score: NormalizedScore, op: InsertMeasureOp) -> None:
    if op.after_measure_id is None:
        position = 0
        anchor: Measure | None = None
    else:
        anchor = _find_measure(score, op.after_measure_id)
        position = score.measures.index(anchor) + 1
    meter = _resolve_new_meter(score, op, anchor)
    span = Fraction(4 * meter.numerator, meter.denominator)
    if position < len(score.measures):
        # Take the slot where the following bar begins now. (A pickup's
        # declared meter length is longer than the pickup, so anchor start +
        # bar length would overlap the bar after it.)
        start = score.measures[position].start_offset_f
    elif anchor is not None:
        anchor_extent = anchor.total_length_f if anchor.total_length_f is not None else span
        start = anchor.start_offset_f + anchor_extent
    else:
        start = Fraction(0)
    key_signature = None
    if anchor is not None and anchor.key_signature is not None:
        key_signature = anchor.key_signature.model_copy()
    elif score.measures and score.measures[0].key_signature is not None:
        key_signature = score.measures[0].key_signature.model_copy()
    new_measure = Measure(
        measure_id=f"m-edit-{uuid4().hex[:8]}",
        number=None,
        time_signature=meter,
        key_signature=key_signature,
        is_pickup=False,
        start_offset=format_fraction(start),
        events=[],
    )
    # Shift everything at/after the insertion point right by one bar.
    for measure in score.measures[position:]:
        measure.start_offset = format_fraction(measure.start_offset_f + span)
        for event in measure.events:
            event.onset = format_fraction(event.onset_f + span)
    score.measures.insert(position, new_measure)


def _delete_measure(score: NormalizedScore, op: DeleteMeasureOp) -> None:
    measure = _find_measure(score, op.measure_id)
    if len(score.measures) == 1:
        raise EditError("delete_measure: cannot delete the only measure")
    index = score.measures.index(measure)
    delta = Fraction(0)
    if index < len(score.measures) - 1:
        following = score.measures[index + 1]
        gap = following.start_offset_f - measure.start_offset_f
        if gap > 0:
            delta = gap
        elif measure.total_length_f:
            delta = measure.total_length_f
    del score.measures[index]
    if delta:
        for later in score.measures[index:]:
            later.start_offset = format_fraction(later.start_offset_f - delta)
            for event in later.events:
                event.onset = format_fraction(event.onset_f - delta)


def _move_to_part(score: NormalizedScore, op: MoveToPartOp) -> None:
    if op.to_part not in {part.part_id for part in score.parts}:
        raise EditError(f"move_to_part: unknown part_id {op.to_part!r}")
    chosen = [_find_event(score, event_id) for event_id in dict.fromkeys(op.event_ids)]
    groups: dict[tuple[str, str], list[MusicEvent]] = {}
    for measure, event in chosen:
        if event.part_id != op.to_part:
            groups.setdefault((measure.measure_id, event.part_id), []).append(event)
    if not groups:
        raise EditError("move_to_part: the notes are already in that voice")
    voice = _default_voice(score, op.to_part)
    staff = Counter(
        e.source_staff for m in score.measures for e in m.events if e.part_id == op.to_part
    ).most_common(1)
    shift = _inherit_shift(score, op.to_part)
    for (measure_id, from_part), moving in groups.items():
        measure = _find_measure(score, measure_id)
        start = min(event.onset_f for event in moving)
        end = max(event.onset_f + event.duration_f for event in moving)
        _split_at(measure, op.to_part, start)
        _split_at(measure, op.to_part, end)
        there = [e for e in measure.events if e.part_id == op.to_part and start <= e.onset_f < end]
        for event in there:
            measure.events.remove(event)
        from_staff, from_voice, from_shift = (
            moving[0].source_staff, _default_voice(score, from_part), _inherit_shift(score, from_part)
        )
        _carry(moving, op.to_part, voice, staff[0][0] if staff else None, shift)
        if op.swap:
            back = [e for e in there if e.kind != "rest"]
            _carry(back, from_part, from_voice, from_staff, from_shift)
            measure.events.extend(back)
        for part_id in (from_part, op.to_part):
            _fill_rests(measure, part_id, start, end)
        _sort_events(measure)


def _carry(events: list[MusicEvent], part_id: str, voice: str | None, staff: int | None, shift: int) -> None:
    """Hand events to another part, keeping the pitch they sound at."""
    for event in events:
        if event.pitch is not None:
            sounding = event.pitch.octave + event.pitch.sounding_octave_shift
            event.pitch = event.pitch.model_copy(update={"octave": sounding - shift, "sounding_octave_shift": shift})
        event.part_id, event.voice_id, event.source_staff = part_id, voice, staff


def _split_at(measure: Measure, part_id: str, at: Fraction) -> None:
    """Cut the part's event that crosses ``at`` in two (a note becomes two tied notes)."""
    for event in list(measure.events):
        stop = event.onset_f + event.duration_f
        if event.part_id != part_id or not event.onset_f < at < stop:
            continue
        after = event.model_copy(deep=True)
        after.event_id = f"edit-{uuid4().hex[:10]}"
        after.onset, after.duration = format_fraction(at), format_fraction(stop - at)
        after.lyric, after.lyric_syllabic, after.more_lyrics = None, None, []
        event.duration = format_fraction(at - event.onset_f)
        if event.kind == "note":
            after.tie = "stop" if event.tie in ("none", "stop") else "continue"
            event.tie = "start" if event.tie in ("none", "start") else "continue"
        measure.events.append(after)


def _fill_rests(measure: Measure, part_id: str, start: Fraction, end: Fraction) -> None:
    """Rests wherever the part has nothing between ``start`` and ``end``."""
    covered = sorted(
        (e.onset_f, e.onset_f + e.duration_f) for e in measure.events
        if e.part_id == part_id and e.onset_f < end and e.onset_f + e.duration_f > start
    )
    voice = next((e.voice_id for e in measure.events if e.part_id == part_id), None)
    at = start
    for begin, stop in [*covered, (end, end)]:
        if begin > at:
            measure.events.append(MusicEvent(
                event_id=f"edit-{uuid4().hex[:10]}", part_id=part_id, measure_id=measure.measure_id,
                onset=format_fraction(at), duration=format_fraction(begin - at), kind="rest", voice_id=voice,
            ))
        at = max(at, stop)


def _renumber(score: NormalizedScore) -> None:
    for position, measure in enumerate(score.measures, start=1):
        measure.number = position
