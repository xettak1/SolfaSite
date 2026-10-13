from __future__ import annotations

from fractions import Fraction

import pytest
from pydantic import ValidationError

from music_engine.models.score import (
    KeyContext,
    MusicEvent,
    TimeSignature,
    WrittenPitch,
    format_fraction,
    parse_fraction,
)
from music_engine.models.solfa import SolfaResult


def test_fraction_round_trip():
    for f in [Fraction(0), Fraction(1), Fraction(3, 4), Fraction(-6, 8), Fraction(1000, 7)]:
        assert parse_fraction(format_fraction(f)) == f


def test_fraction_parsing_rejects_garbage():
    with pytest.raises(ValueError):
        parse_fraction("not-a-fraction")
    with pytest.raises(ValueError):
        parse_fraction("1/0")
    assert parse_fraction("3/2") == Fraction(3, 2)
    assert parse_fraction("42") == Fraction(42)


def test_written_pitch_midi_and_sounding_shift():
    c4 = WrittenPitch(step="C", octave=4, alter=0)
    assert c4.midi == 60 and c4.sounding_midi == 60
    tenor = WrittenPitch(step="E", octave=4, alter=0, sounding_octave_shift=-1)
    assert tenor.sounding_midi == 52
    g2 = WrittenPitch(step="G", octave=2, alter=0)
    assert g2.midi == 43
    f_sharp5 = WrittenPitch(step="F", alter=1, octave=5)
    assert f_sharp5.midi == 78


def test_event_kinds_validation():
    with pytest.raises(ValidationError):
        MusicEvent(  # kind 'note' without a pitch
            event_id="e1", part_id="P1", measure_id="m1",
            onset="0", duration="1", kind="note",
        )
    with pytest.raises(ValidationError):
        MusicEvent(  # rest cannot carry a pitch
            event_id="e2", part_id="P1", measure_id="m1",
            onset="0", duration="1", kind="rest",
            pitch=WrittenPitch(step="C", octave=4),
        )
    with pytest.raises(ValidationError):
        MusicEvent(  # negative duration
            event_id="e3", part_id="P1", measure_id="m1",
            onset="0", duration="-1", kind="rest",
        )


def test_key_context_mode_is_literal():
    with pytest.raises(ValidationError):
        KeyContext(tonic="C", mode="dorian", source="inferred")  # type: ignore[arg-type]


def test_solfa_result_round_trips_through_json():
    result = SolfaResult(
        event_id="e1", tonic="C", mode="major", syllable="do", letter="d",
        octave_marker="1", octave_direction="above", profile_id="curwen_la_minor_v1",
        profile_version=1, trace="ok",
    )
    data = result.model_dump_json()
    rebuilt = SolfaResult.model_validate_json(data)
    assert rebuilt == result
