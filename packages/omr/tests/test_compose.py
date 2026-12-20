"""Songs typed into the composer grid."""

from __future__ import annotations

from xml.etree import ElementTree as ET

import pytest
from pydantic import ValidationError
from solfa_omr.compose import Song, SongBar, build_song
from solfa_omr.sheet import render_sheet_pdf, render_staff_svg
from solfa_omr.sheet.bars import build_bars, word_rows
from solfa_omr.tonic_layout import parse_tonic_pdf

from music_engine.models.score import MusicEvent
from music_engine.solfa.convert import convert_score
from music_engine.solfa.profiles import ProfileRegistry


def _song(*bars: dict[str, str], **options: object) -> Song:
    """Bars as {"S": "d :r :m :-", "words": "..."}."""
    made = []
    for bar in bars:
        cells = {voice: text.split(":") for voice, text in bar.items() if voice in "SATB"}
        made.append(SongBar(cells=cells, words=[bar["words"]] if "words" in bar else []))  # type: ignore[arg-type]
    voices = [voice for voice in "SATB" if any(voice in bar for bar in bars)]
    return Song(bars=made, voices=voices, **options)  # type: ignore[arg-type]


def _line(events: list[MusicEvent], voice: str = "S") -> list[str]:
    return [
        f"{e.pitch.step}{ {0: '', 1: '#', -1: 'b'}[e.pitch.alter]}{e.pitch.octave}/{e.duration}" if e.pitch
        else f"r/{e.duration}" for e in events if e.part_id == voice
    ]


def test_typed_notes_holds_and_rests_become_a_bar() -> None:
    built = build_song(_song({"S": "d :- :r .m :", "B": "d, :- :- :-"}, doh="F"), "Song")
    assert not built.problems
    events = built.score.measures[0].events
    assert _line(events) == ["F4/2", "G4/1/2", "A4/1/2", "r/1"]
    assert _line(events, "B") == ["F2/4"]
    assert built.score.measures[0].key_signature.fifths == -1  # type: ignore[union-attr]


def test_a_hold_over_the_barline_is_a_tie_and_takes_no_syllable() -> None:
    song = _song({"S": "d :r :m :m", "words": "Praise the Lord, O"}, {"S": "- :- :r :d", "words": "my soul"})
    built = build_song(song, "x")
    assert not built.problems
    first, second = (measure.events for measure in built.score.measures)
    assert (first[-1].tie, second[0].tie) == ("start", "stop")
    assert [e.lyric for e in first + second] == ["Praise", "the", "Lord,", "O", None, "my", "soul"]


def test_hyphens_join_syllables_also_over_a_barline() -> None:
    song = _song({"S": "d :r :m :f", "words": "Hal-le-lu-jah"}, {"S": "d :r :m :f", "words": "A- _ men"})
    built = build_song(song, "x")
    words = [(e.lyric, e.lyric_syllabic) for m in built.score.measures for e in m.events]
    assert words[:4] == [("Hal", "begin"), ("le", "middle"), ("lu", "middle"), ("jah", "end")]
    assert words[4:7] == [("A", "begin"), (None, None), ("men", "end")]


def test_what_cannot_be_read_is_reported_and_the_rest_still_sounds() -> None:
    built = build_song(_song({"S": "- :x :d :d''''''", "words": "one two three"}), "x")
    assert [(p.bar, p.voice, p.pulse) for p in built.problems[:3]] == [(0, "S", 0), (0, "S", 1), (0, "S", 3)]
    assert built.problems[3].verse == 1 and "3 syllables but notes in only 1 place" in built.problems[3].message
    assert _line(built.score.measures[0].events) == ["r/1", "r/1", "C4/1", "r/1"]


def test_pickup_compound_time_and_triplets() -> None:
    built = build_song(_song({"S": "s,"}, {"S": "d :- :r :m :- :-"}, beats=6, beat_type=8, pickup=1), "x")
    assert not built.problems
    pickup, bar = built.score.measures
    assert pickup.is_pickup and pickup.number == 0 and bar.start_offset == "1/2"
    assert _line(bar.events) == ["C4/1", "D4/1/2", "E4/3/2"]
    thirds = build_song(_song({"S": "d.r.m :d :d :d"}), "x").score.measures[0].events
    assert [e.duration for e in thirds[:3]] == ["1/3"] * 3


def test_bad_settings_are_refused() -> None:
    for options in ({"doh": "H"}, {"doh": "G#"}, {"pickup": 4}, {"tempo": 5}, {"voices": ["S", "S"]}):
        with pytest.raises(ValidationError):
            Song(**{"bars": [SongBar()], **options})  # type: ignore[arg-type]


def test_the_printed_sol_fa_says_what_was_typed() -> None:
    song = _song(
        {"S": "d :r .m :f :s", "A": "d :d :d :t,", "T": "m :s :l :s", "B": "d :m, :f, :s,"},
        {"S": "s :fe :s :-", "A": "d :d :t, :-", "T": "m :r :r :-", "B": "d :l, :s, :-"}, doh="Bb",
    )
    built = build_song(song, "Round trip")
    conversion = convert_score(built.score, built.context)
    pdf = render_sheet_pdf(built.score, conversion, ProfileRegistry().get("curwen_la_minor_v1"), "solfa")
    read, context, _ = parse_tonic_pdf(pdf, source_name="x")
    assert context.tonic == "Bb"
    for voice in "SATB":
        assert [_line(m.events, voice) for m in read.measures] == [_line(m.events, voice) for m in built.score.measures]


def test_the_live_staff_is_one_svg_with_an_area_per_bar() -> None:
    built = build_song(_song({"S": "d :r :m :f", "words": "ɔbɛ & <ba> dɔ"}, *[{"S": "d :- :- :-"}] * 9), "x")
    root = ET.fromstring(render_staff_svg(built.score))
    areas = [e.get("data-bar") for e in root.iter() if e.get("class") == "bar-area"]
    assert areas == [str(n) for n in range(10)]
    assert "ɔbɛ" in "".join(root.itertext()) and "<ba>" in "".join(root.itertext())


def test_fewer_syllables_than_notes_go_one_to_a_pulse() -> None:
    # "r.d" is sung on one syllable, as written under a sol-fa sheet.
    song = _song({"S": "s :f :m :- .f", "words": "me nkwa me anka"}, {"S": "-.m :r.d :t, :d", "words": "me sɛ mfa ta"},
                 {"S": "m :-,f :-.m :r", "words": "a wo nwa de"})
    built = build_song(song, "x")
    assert not built.problems
    first, second = (
        [e.lyric for e in m.events if e.kind == "note" and e.tie != "stop"] for m in built.score.measures[1:]
    )
    assert first == ["me", "sɛ", None, "mfa", "ta"]
    assert second == ["a", "wo", "nwa", "de"]


def test_a_syllable_for_every_note_still_goes_one_to_a_note() -> None:
    built = build_song(_song({"S": "d :r.m :f :s", "words": "Ye-su a-dɔ nyɛ"}), "x")
    assert [e.lyric for e in built.score.measures[0].events] == ["Ye", "su", "a", "dɔ", "nyɛ"]
    # One syllable more than the pulses: the second note of the pulse takes it.
    built = build_song(_song({"S": "d :r.m .f :s :l", "words": "a b c d e"}), "x")
    assert [e.lyric for e in built.score.measures[0].events] == ["a", "b", "c", None, "d", "e"]


def test_the_live_staff_marks_each_word_and_note_for_dragging() -> None:
    song = _song({"S": "d :r.m :f :s", "words": "Ye-su ɔ-dɔ"}, {"S": "d :- :- :-"})
    root = ET.fromstring(render_staff_svg(build_song(song, "x").score))
    words = [
        (e.get("data-bar"), e.get("data-at"), e.get("data-verse")) for e in root.iter() if e.get("class") == "word-spot"
    ]
    notes = {(e.get("data-bar"), e.get("data-at")) for e in root.iter() if e.get("class") == "note-spot"}
    assert words == [("0", "0", "1"), ("0", "1", "1"), ("0", "2", "1"), ("0", "3", "1")]
    assert {("0", "0"), ("0", "1"), ("0", "3/2"), ("0", "2"), ("0", "3"), ("1", "0")} <= notes
    assert all(e.get("fill") == "transparent" for e in root.iter() if e.get("class") in ("word-spot", "note-spot"))


def test_a_voice_with_words_of_its_own_sings_them_and_the_sheet_prints_them() -> None:
    song = _song({"S": "d :r :m :f", "B": "d :- :s, :-", "words": "Glo-ry to God"})
    song.own_words = ["B"]
    song.bars[0].part_words = {"B": ["A-men"]}
    built = build_song(song, "Song")
    sung = {
        voice: [e.lyric for e in built.score.measures[0].events if e.part_id == voice and e.lyric]
        for voice in ("S", "B")
    }
    assert sung == {"S": ["Glo", "ry", "to", "God"], "B": ["A", "men"]}
    assert not built.problems
    # Too many syllables for the bass is reported on the bass's own line.
    song.bars[0].part_words = {"B": ["one two three"]}
    problems = build_song(song, "Song").problems
    assert [(p.voice, p.verse) for p in problems] == [("B", 1)]
    # Without the switch the bass's words are kept but not sung: it sings the main words.
    song.own_words = []
    sung_now = [e.lyric for e in build_song(song, "Song").score.measures[0].events if e.part_id == "B" and e.lyric]
    assert sung_now == []  # written once, on the soprano: the bass sings them from there


def _sung(built, voice: str) -> list[str]:
    return [
        f"{e.pitch.step}={e.lyric}" if e.lyric else e.pitch.step
        for m in built.score.measures for e in m.events
        if e.part_id == voice and e.kind == "note" and e.tie not in ("stop", "continue") and e.pitch
    ]


def test_the_main_words_are_written_once_for_the_whole_choir() -> None:
    # A syllable stands where some voice strikes a note and is written once, on the highest note
    # struck then (every voice with a note there sings it from there); a note needs no syllable.
    bar = {"S": "d :- :m :f", "T": "m :- :- .f :s", "B": "d :.s, :l, :t,", "words": "Ho-ly God"}
    built = build_song(_song(bar), "x")
    assert _sung(built, "S") == ["C=Ho", "E=ly", "F=God"]
    assert _sung(built, "T") == ["E", "F", "G"] and _sung(built, "B") == ["C", "G", "A", "B"]
    assert not built.problems
    # The upper voices hold: the syllables go on the tenor's notes, and that is no mistake.
    built = build_song(_song({"S": "d :- :- :-", "A": "d :- :- :-", "T": "m :f :s :l", "B": "d :r :m :f",
                              "words": "A-men a-men"}), "x")
    assert _sung(built, "S") == ["C=A"] and _sung(built, "T") == ["E", "F=men", "G=a", "A=men"]
    assert not built.problems
    # ... and the sheet prints them once, as one line.
    rows = word_rows(build_bars(built.score), built.score.parts, 1)
    assert len(rows.middle) == 1 and not rows.low
    assert [word.text for word in rows.middle[0][0].values()] == ["A", "men", "a", "men"]
    # Every syllable needs a note somewhere.
    built = build_song(_song({"S": "d :- :- :-", "B": "d :- :s, :-", "words": "one two three"}), "x")
    assert [p.message for p in built.problems] == ["3 syllables but notes in only 2 places of this bar."]


def test_a_key_set_at_a_bar_holds_from_there_on() -> None:
    song = _song({"S": "d :r :m :-"}, {"S": "d :r :m :-"}, {"S": "d :r :m :-"}, doh="C")
    song.bars[1].doh = "G"
    built = build_song(song, "Key change")
    assert not built.problems
    assert [_line(m.events) for m in built.score.measures] == [
        ["C4/1", "D4/1", "E4/2"], ["G4/1", "A4/1", "B4/2"], ["G4/1", "A4/1", "B4/2"],
    ]
    signatures = [m.key_signature.fifths if m.key_signature else None for m in built.score.measures]
    assert signatures == [0, 1, 1]
    conversion = convert_score(built.score, built.context)
    assert [r.syllable for r in conversion.results if r.syllable] == ["doh", "ray", "me"] * 3
    pdf = render_sheet_pdf(built.score, conversion, ProfileRegistry().get("curwen_la_minor_v1"), "solfa")
    import pypdfium2 as pdfium

    text = "".join(page.get_textpage().get_text_range() for page in pdfium.PdfDocument(pdf))
    assert text.count("Doh = ") == 2 and "Doh = G" in text


def test_a_bar_key_must_have_a_signature() -> None:
    with pytest.raises(ValidationError):
        Song(bars=[SongBar(), SongBar(doh="Fb")])


def test_the_melody_takes_the_syllables_before_a_lower_voice_on_the_beat() -> None:
    # The soprano holds over beat 2 and moves half a beat later; the alto strikes on beat 2.
    song = _song({"S": "m :-.f :-.m :r", "A": "l, :l, :-.l, :l,", "words": "a wo nwa de"})
    built = build_song(song, "Melody first")
    sung = {(e.part_id, e.onset): e.lyric for e in built.score.measures[0].events if e.lyric}
    assert sung == {("S", "0"): "a", ("S", "3/2"): "wo", ("S", "5/2"): "nwa", ("S", "3"): "de"}


def test_notes_read_into_the_wrong_voice_can_be_moved_or_swapped() -> None:
    from music_engine.editing import MoveToPartOp, apply_edits

    # Bar 2: the tenor's line was read into the bass, and the bass's into the tenor.
    built = build_song(_song(
        {"T": "m :r :d :-", "B": "d, :s, :d, :-"},
        {"T": "d :s, :d :-", "B": "m :r :d :-", "words": "A-men"},
    ), "Swap")
    wrong = built.score.measures[1]
    bass = [e.event_id for e in wrong.events if e.part_id == "B" and e.kind == "note"]
    swapped = apply_edits(built.score, [MoveToPartOp(event_ids=bass, to_part="T", swap=True)])
    fixed = swapped.measures[1].events
    assert _line(fixed, "T") == ["E3/1", "D3/1", "C3/2"]
    assert _line(fixed, "B") == ["C3/1", "G2/1", "C3/2"]
    assert [e.lyric for e in fixed if e.part_id == "T" and e.lyric] == [e.lyric for e in wrong.events
                                                                        if e.event_id in bass and e.lyric]
    # Without swap the tenor's notes there are replaced and the bass keeps a rest.
    moved = apply_edits(built.score, [MoveToPartOp(event_ids=bass[:2], to_part="T")])
    events = moved.measures[1].events
    assert _line(events, "T") == ["E3/1", "D3/1", "C3/2"]
    assert _line(events, "B") == ["r/2", "C3/2"]


def test_a_time_set_at_a_bar_holds_from_there_on() -> None:
    bar = {"S": "d :r :m :f", "words": "one two three"}
    song = _song(bar, bar, bar, {"S": "d :r :m :d :r :m", "words": "a b c d e f"}, bar)
    song.bars[1].time, song.bars[3].time, song.bars[4].time = "3/4", "6/8", "4/4"
    built = build_song(song, "Time change")
    assert not built.problems
    measures = built.score.measures
    assert [f"{m.time_signature.numerator}/{m.time_signature.denominator}" for m in measures if m.time_signature] == [
        "4/4", "3/4", "3/4", "6/8", "4/4",
    ]
    assert [m.start_offset for m in measures] == ["0", "4", "7", "10", "13"]
    assert _line(measures[1].events) == ["C4/1", "D4/1", "E4/1"]
    assert _line(measures[3].events)[:2] == ["C4/1/2", "D4/1/2"]
    assert [e.lyric for e in measures[3].events] == list("abcdef")
    conversion = convert_score(built.score, built.context)
    import pypdfium2 as pdfium

    profile = ProfileRegistry().get("curwen_la_minor_v1")
    text = pdfium.PdfDocument(render_sheet_pdf(built.score, conversion, profile, "solfa"))[0].get_textpage()
    printed = text.get_text_range()
    assert "3/4" in printed and "6/8" in printed and printed.count("4/4") == 1


def test_the_first_bar_time_is_the_song_s() -> None:
    song = Song(bars=[SongBar(time="3/4"), SongBar()])
    assert (song.beats, song.beat_type, song.bars[0].time) == (3, 4, None)
    for wrong in ("13/4", "0/4", "3/5", "3"):
        with pytest.raises(ValidationError):
            Song(bars=[SongBar(), SongBar(time=wrong)])
