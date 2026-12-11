"""M6 tests: meter override and structural edit operations (notes/measures)."""

from __future__ import annotations

from fractions import Fraction

import pytest
from conftest import measure, note, rests, score_xml

from music_engine.editing import (
    AddNoteOp,
    DeleteMeasureOp,
    DeleteNoteOp,
    InsertMeasureOp,
    ScoreEditBatch,
    UpdateNoteOp,
    apply_edits,
    apply_time_signature,
    parse_time_signature,
)
from music_engine.exceptions import EditError
from music_engine.models.score import NormalizedScore
from music_engine.verification.rules import run_all_checks


def _import(imports, xml: str):
    score, import_findings = imports(xml)
    assert not import_findings
    return score


def _meter_mismatch_score(imports):
    """Three bars of 6/8-worth of content (six eighths) declared as 4/4."""
    eighths = [note(step, 4, 1) for step in ("C", "D", "E", "F", "G", "A")]
    xml = score_xml(
        "Meter",
        [{"name": "Soprano", "measures": [measure(eighths), measure(eighths), measure(eighths)]}],
        time=(4, 4),
        divisions=2,
    )
    return _import(imports, xml)


def _underfull_mid_score(imports, with_rest: bool = False):
    """4/4: full bar, short middle bar (3 quarters, containing a rest), full bar."""
    full = [note(step, 4, 1) for step in ("C", "D", "E", "F")]
    middle = (
        [note("C", 4, 1), rests(1), note("E", 4, 1)]
        if with_rest
        else [note("C", 4, 1), note("D", 4, 1), note("E", 4, 1)]
    )
    xml = score_xml(
        "Underfull",
        [{"name": "Soprano", "measures": [measure(full), measure(middle), measure(full)]}],
    )
    return _import(imports, xml)


def _full_score(imports, bars: int = 3):
    full = [note(step, 4, 1) for step in ("C", "D", "E", "F")]
    xml = score_xml(
        "Full",
        [{"name": "Soprano", "measures": [measure(list(full)) for _ in range(bars)]}],
    )
    return _import(imports, xml)


def test_parse_time_signature():
    ts = parse_time_signature("6/8")
    assert (ts.numerator, ts.denominator) == (6, 8)
    assert (parse_time_signature("12/16").numerator, parse_time_signature("1/4").denominator) == (12, 4)
    for bad in ("6/3", "0/4", "13/8", "abc", "", "4"):
        with pytest.raises(EditError):
            parse_time_signature(bad)


def test_time_signature_override_judges_every_bar(imports):
    score = _meter_mismatch_score(imports)
    meter_codes = ("W_MEASURE_UNDERFULL", "W_FINAL_BAR_SHORT", "E_MEASURE_OVERFULL")
    before = [f for f in run_all_checks(score) if f.code in meter_codes]
    # Bar 1 is inferred as a pickup; bar 2 reads under-full and bar 3 is the
    # short final bar - all judged against the wrongly declared 4/4.
    assert sorted(f.code for f in before) == ["W_FINAL_BAR_SHORT", "W_MEASURE_UNDERFULL"]

    overridden = apply_time_signature(score, parse_time_signature("6/8"))
    after = [f for f in run_all_checks(overridden) if f.code in meter_codes]
    assert after == []
    assert all(m.time_signature is not None for m in overridden.measures)
    assert all((m.time_signature.numerator, m.time_signature.denominator) == (6, 8) for m in overridden.measures)
    # Input untouched.
    assert (score.measures[0].time_signature.numerator, score.measures[0].time_signature.denominator) == (4, 4)


def test_add_note_fills_underfull_bar(imports):
    score = _underfull_mid_score(imports)
    mid = score.measures[1]
    before = [f for f in run_all_checks(score) if f.code == "W_MEASURE_UNDERFULL"]
    assert len(before) == 1 and mid.measure_id in before[0].affected
    numbers_before = [m.number for m in score.measures]

    updated = apply_edits(
        score,
        [
            AddNoteOp(
                measure_id=mid.measure_id,
                part_id=score.parts[0].part_id,
                onset="3",
                duration="1",
                step="G",
                octave=4,
            )
        ],
    )
    assert not [f for f in run_all_checks(updated) if f.code == "W_MEASURE_UNDERFULL"]
    new_events = [e for e in updated.measures[1].events if e.event_id.startswith("edit-")]
    assert len(new_events) == 1
    created = new_events[0]
    assert created.onset == "7"  # measure 2 starts at quarter 4, onset 3 inside it
    assert created.duration == "1"
    assert created.voice_id == "1"  # inherits the part's voice stream
    assert created.pitch.step == "G" and created.pitch.octave == 4
    # Measure numbering untouched by note-level edits.
    assert [m.number for m in updated.measures] == numbers_before
    # Input untouched.
    assert len(score.measures[1].events) == 3


def test_add_note_rejects_events_past_the_bar(imports):
    score = _underfull_mid_score(imports)
    mid = score.measures[1]
    with pytest.raises(EditError, match="beyond the bar"):
        apply_edits(
            score,
            [
                AddNoteOp(
                    measure_id=mid.measure_id,
                    part_id=score.parts[0].part_id,
                    onset="4",
                    duration="1",
                    step="G",
                    octave=4,
                )
            ],
        )
    with pytest.raises(EditError, match="extends past the bar"):
        apply_edits(
            score,
            [
                AddNoteOp(
                    measure_id=mid.measure_id,
                    part_id=score.parts[0].part_id,
                    onset="3",
                    duration="2",
                    step="G",
                    octave=4,
                )
            ],
        )
    with pytest.raises(EditError, match="unknown part_id"):
        apply_edits(
            score,
            [AddNoteOp(measure_id=mid.measure_id, part_id="PX", onset="3", duration="1", kind="rest")],
        )


def test_update_note_pitch_duration_onset_and_kind(imports):
    score = _underfull_mid_score(imports, with_rest=True)
    mid = score.measures[1]
    rest_event = next(e for e in mid.events if e.kind == "rest")
    first = score.measures[0].events[0]

    updated = apply_edits(
        score,
        [
            # Pitch change on a note.
            UpdateNoteOp(event_id=first.event_id, step="D"),
            # Rest -> note.
            UpdateNoteOp(event_id=rest_event.event_id, kind="note", step="G", octave=4),
            # Move the last note of the short bar to the fourth beat.
            UpdateNoteOp(event_id=mid.events[2].event_id, onset="3"),
        ],
    )
    assert updated.measures[0].events[0].pitch.step == "D"
    assert updated.measures[0].events[0].pitch.octave == 4  # partial update keeps octave
    turned = next(e for e in updated.measures[1].events if e.event_id == rest_event.event_id)
    assert turned.kind == "note" and turned.pitch.step == "G"
    moved = updated.measures[1].events[-1]
    assert moved.onset == "7" and moved.onset_f == updated.measures[1].start_offset_f + 3

    # Note -> rest clears pitch and tie.
    score2 = _full_score(imports)
    victim = score2.measures[0].events[1]
    victim.tie = "start"
    rested = apply_edits(score2, [UpdateNoteOp(event_id=victim.event_id, kind="rest")])
    gone = rested.measures[0].events[1]
    assert gone.kind == "rest" and gone.pitch is None and gone.tie == "none"

    # Duration edit.
    dur_changed = apply_edits(score2, [UpdateNoteOp(event_id=victim.event_id, duration="2")])
    assert dur_changed.measures[0].events[1].duration == "2"


def test_update_note_errors(imports):
    score = _underfull_mid_score(imports, with_rest=True)
    mid = score.measures[1]
    rest_event = next(e for e in mid.events if e.kind == "rest")
    with pytest.raises(EditError, match="step and octave are required"):
        apply_edits(score, [UpdateNoteOp(event_id=rest_event.event_id, kind="note")])
    with pytest.raises(EditError, match="is a rest"):
        apply_edits(score, [UpdateNoteOp(event_id=rest_event.event_id, step="G")])
    with pytest.raises(EditError, match="unknown event_id"):
        apply_edits(score, [UpdateNoteOp(event_id="nope", duration="1")])
    last = mid.events[-1]
    with pytest.raises(EditError, match="beyond the bar"):
        apply_edits(score, [UpdateNoteOp(event_id=last.event_id, onset="4")])


def test_delete_note(imports):
    score = _underfull_mid_score(imports, with_rest=True)
    mid = score.measures[1]
    victim = mid.events[1]
    updated = apply_edits(score, [DeleteNoteOp(event_id=victim.event_id)])
    assert [e.event_id for e in updated.measures[1].events] == [
        e.event_id for e in mid.events if e.event_id != victim.event_id
    ]
    with pytest.raises(EditError, match="unknown event_id"):
        apply_edits(score, [DeleteNoteOp(event_id="nope")])


def test_insert_measure_shifts_timeline_and_renumbers(imports):
    score = _full_score(imports)
    anchor = score.measures[0]
    original_m2_start = score.measures[1].start_offset_f
    original_m2_onsets = [e.onset_f for e in score.measures[1].events]

    updated = apply_edits(score, [InsertMeasureOp(after_measure_id=anchor.measure_id)])
    assert len(updated.measures) == 4
    inserted = updated.measures[1]
    assert inserted.events == []
    assert inserted.number == 2
    assert (inserted.time_signature.numerator, inserted.time_signature.denominator) == (4, 4)
    assert inserted.start_offset_f == anchor.start_offset_f + 4
    # Timeline stayed contiguous: old measure 2 shifted by exactly one 4/4 bar.
    assert updated.measures[2].start_offset_f == original_m2_start + 4
    assert [e.onset_f for e in updated.measures[2].events] == [o + 4 for o in original_m2_onsets]
    assert [m.number for m in updated.measures] == [1, 2, 3, 4]
    assert [m.measure_id for m in updated.measures[3:]] == [score.measures[2].measure_id]
    assert len(score.measures) == 3  # input untouched


def test_insert_measure_at_head_and_with_explicit_meter(imports):
    score = _full_score(imports)
    first_id = score.measures[0].measure_id
    updated = apply_edits(score, [InsertMeasureOp(after_measure_id=None, time_signature="6/8")])
    assert len(updated.measures) == 4
    head = updated.measures[0]
    assert head.measure_id != first_id
    assert (head.time_signature.numerator, head.time_signature.denominator) == (6, 8)
    assert head.start_offset_f == 0
    # Old first measure shifted by the new bar's 6/8 length (3 quarters).
    assert updated.measures[1].start_offset_f == 3


def test_insert_measure_errors(imports):
    score = _full_score(imports)
    with pytest.raises(EditError, match="unknown measure_id"):
        apply_edits(score, [InsertMeasureOp(after_measure_id="nope")])
    # No meter anywhere: an empty score cannot inherit one.
    empty = NormalizedScore()
    with pytest.raises(EditError, match="no meter to inherit"):
        apply_edits(empty, [InsertMeasureOp(after_measure_id=None)])
    # With an explicit meter the first bar can be created from nothing.
    created = apply_edits(empty, [InsertMeasureOp(after_measure_id=None, time_signature="4/4")])
    assert len(created.measures) == 1
    assert created.measures[0].start_offset == "0"


def test_delete_measure_keeps_timeline_contiguous(imports):
    score = _full_score(imports)
    middle = score.measures[1]
    updated = apply_edits(score, [DeleteMeasureOp(measure_id=middle.measure_id)])
    assert len(updated.measures) == 2
    assert updated.measures[1].start_offset_f == 4  # old measure 3 slid into the gap
    assert updated.measures[1].number == 2
    original_third_onsets = [e.onset_f for e in score.measures[2].events]
    assert [e.onset_f for e in updated.measures[1].events] == [o - 4 for o in original_third_onsets]
    assert all(
        e.onset_f >= updated.measures[1].start_offset_f for e in updated.measures[1].events
    )


def test_delete_measure_rejects_last_measure(imports):
    score = _full_score(imports, bars=1)
    with pytest.raises(EditError, match="only measure"):
        apply_edits(score, [DeleteMeasureOp(measure_id=score.measures[0].measure_id)])


def test_failed_batch_leaves_input_untouched(imports):
    score = _underfull_mid_score(imports)
    snapshot = score.model_dump()
    batch = ScoreEditBatch(
        edits=[
            AddNoteOp(
                measure_id=score.measures[1].measure_id,
                part_id=score.parts[0].part_id,
                onset="3",
                duration="1",
                kind="rest",
            ),
            DeleteNoteOp(event_id="nope"),
        ]
    )
    with pytest.raises(EditError, match="unknown event_id"):
        apply_edits(score, list(batch.edits))
    assert score.model_dump() == snapshot


def test_update_note_duration_alone_must_fit_the_bar(imports):
    score = _full_score(imports)
    last = score.measures[0].events[-1]  # beat 4 of a full 4/4 bar
    with pytest.raises(EditError, match="extends past the bar"):
        apply_edits(score, [UpdateNoteOp(event_id=last.event_id, duration="2")])
    first = score.measures[0].events[0]
    updated = apply_edits(score, [UpdateNoteOp(event_id=first.event_id, duration="1/2")])
    assert updated.measures[0].events[0].duration_f == Fraction(1, 2)


def test_insert_measure_after_pickup_keeps_timeline_contiguous(imports):
    pickup = [note("G", 4, 1)]
    full = [note(step, 4, 1) for step in ("C", "D", "E", "F")]
    xml = score_xml("Pickup", [{"name": "Soprano", "measures": [measure(pickup), measure(full)]}])
    score, _ = imports(xml)
    after_pickup = score.measures[1].start_offset_f
    updated = apply_edits(score, [InsertMeasureOp(after_measure_id=score.measures[0].measure_id)])
    inserted, shifted = updated.measures[1], updated.measures[2]
    assert inserted.start_offset_f == after_pickup
    assert shifted.start_offset_f == inserted.start_offset_f + 4
    assert shifted.events[0].onset_f == shifted.start_offset_f
