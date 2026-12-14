"""Filling empty beats, changing the words, and the details above the music."""

from __future__ import annotations

from fractions import Fraction

import pytest

from music_engine.editing import ScoreEditBatch, apply_edits
from music_engine.exceptions import EditError
from music_engine.exporters.musicxml import score_to_musicxml
from music_engine.importers.musicxml import musicxml_to_score
from music_engine.models.score import Measure, MusicEvent, NormalizedScore, Part, TimeSignature, WrittenPitch


def _score(*events: tuple[str, str, str]) -> NormalizedScore:
    """One 4/4 bar of one voice: (onset, length, step), "r" for a rest."""
    return NormalizedScore(
        parts=[Part(part_id="S", label="Soprano", voice_role="S")],
        measures=[Measure(
            measure_id="m1", number=1, start_offset="0", time_signature=TimeSignature(numerator=4, denominator=4),
            events=[MusicEvent(
                event_id=f"e{i}", part_id="S", measure_id="m1", onset=onset, duration=length,
                kind="rest" if step == "r" else "note",
                pitch=None if step == "r" else WrittenPitch(step=step, alter=0, octave=4),  # type: ignore[arg-type]
            ) for i, (onset, length, step) in enumerate(events)],
        )],
    )


def _edit(score: NormalizedScore, *edits: dict[str, object]) -> NormalizedScore:
    return apply_edits(score, list(ScoreEditBatch.model_validate({"edits": list(edits)}).edits))


def _line(score: NormalizedScore) -> list[tuple[str, str, str]]:
    return [(e.onset, e.duration, e.pitch.step if e.pitch else "r") for e in score.measures[0].events]


def test_a_note_takes_only_its_own_time_from_a_rest() -> None:
    place = {"measure_id": "m1", "part_id": "S", "onset": "2", "duration": "1"}
    note = {"op": "add_note", **place, "step": "A", "octave": 4}
    after = _edit(_score(("0", "1", "C"), ("1", "3", "r")), note)
    assert _line(after) == [("0", "1", "C"), ("1", "1", "r"), ("2", "1", "A"), ("3", "1", "r")]
    assert len({e.event_id for e in after.measures[0].events}) == 4
    assert sum(Fraction(length) for _o, length, _s in _line(after)) == 4


def test_words_join_and_part_with_their_hyphens() -> None:
    score = _score(("0", "1", "C"), ("1", "1", "D"), ("2", "1", "E"), ("3", "1", "r"))
    score = _edit(score, {"op": "set_words", "event_id": "e0", "text": "Nya-"},
                  {"op": "set_words", "event_id": "e1", "text": "me"},
                  {"op": "set_words", "event_id": "e2", "text": "ye"})
    words = [(e.lyric, e.lyric_syllabic) for e in score.measures[0].events[:3]]
    assert words == [("Nya", "begin"), ("me", "end"), ("ye", "single")]
    score = _edit(score, {"op": "set_words", "event_id": "e0", "text": ""},
                  {"op": "set_words", "event_id": "e2", "verse": 2, "text": "da"})
    events = score.measures[0].events
    assert events[0].lyric is None and events[1].lyric_syllabic == "single"
    assert events[2].more_lyrics[0].text == "da" and events[2].more_lyrics[0].verse == 2
    with pytest.raises(EditError):
        _edit(score, {"op": "set_words", "event_id": "e3", "text": "x"})


def test_details_change_and_travel_with_the_file() -> None:
    score = _edit(_score(("0", "4", "C")), {
        "op": "set_details", "title": " Mida  Akpe ", "composer": "Kenneth Kafui\n\nAccra", "subtitle": "Thanks",
    })
    back, _findings = musicxml_to_score(score_to_musicxml(score))
    for one in (score, back):
        assert (one.movement_title, one.composer, one.subtitle) == ("Mida Akpe", "Kenneth Kafui\nAccra", "Thanks")
    assert _edit(score, {"op": "set_details", "composer": ""}).composer is None


def test_a_gap_is_reported_once_and_a_shared_rest_is_not_a_gap() -> None:
    from music_engine.verification.bars import check_measure_sums

    score = _score(("0", "1", "C"), ("1", "1", "D"))
    score.measures.append(score.measures[0].model_copy(update={"measure_id": "m2", "number": 2, "start_offset": "4"}))
    events = score.measures[0].events
    events[1].voice_id = "2"  # the same part, written as two voices taking turns
    assert [f.code for f in check_measure_sums(score) if "m1" in f.affected] == ["W_MEASURE_UNDERFULL"]

    for event in events:
        event.part_id = "P1-staff1-a"
    events.append(MusicEvent(
        event_id="r", part_id="P1-staff1-s", measure_id="m1", onset="2", duration="2", kind="rest",
    ))
    short = [f.affected[1] for f in check_measure_sums(score) if "m1" in f.affected]
    assert short == ["P1-staff1-s"]  # it has only the rest; the alto shares it
