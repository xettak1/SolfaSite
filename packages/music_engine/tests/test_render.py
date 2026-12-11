from __future__ import annotations

from fractions import Fraction

from conftest import measure, rests, score_xml

from music_engine.models.score import KeyContext, TimeSignature
from music_engine.render.text import beat_length, render_score_text
from music_engine.solfa.convert import ConversionOptions, convert_score
from music_engine.solfa.profiles import ProfileRegistry


def q2(step, octave, dur=1, **kw):
    from conftest import note

    return note(step, octave, dur, **kw)


def _lines_for(xml: str, tonic="C", mode="major", profile_id="curwen_la_minor_v1") -> list[str]:
    from music_engine.importers.musicxml import musicxml_to_score

    score, _ = musicxml_to_score(xml.encode("utf-8"))
    result = convert_score(
        score, KeyContext(tonic=tonic, mode=mode, source="user"),
        profile_id, ConversionOptions(ascii_marks=True),
    )
    text, _findings = render_score_text(
        score, result, ProfileRegistry().get(profile_id), ascii_mode=True
    )
    return [line for line in text.splitlines() if line.startswith(("S:", "A:", "T:", "B:"))]


def test_beat_lengths():
    assert beat_length(None) == Fraction(1)
    # Simple meters: one beat = one denominator unit (quarter, half, eighth ...).
    assert beat_length(TimeSignature(numerator=4, denominator=4)) == Fraction(1)
    assert beat_length(TimeSignature(numerator=3, denominator=4)) == Fraction(1)
    assert beat_length(TimeSignature(numerator=2, denominator=4)) == Fraction(1)
    assert beat_length(TimeSignature(numerator=2, denominator=2)) == Fraction(2)  # cut time: half-note beats
    assert beat_length(TimeSignature(numerator=3, denominator=2)) == Fraction(2)
    assert beat_length(TimeSignature(numerator=3, denominator=8)) == Fraction(1, 2)  # simple triple eighths
    assert beat_length(TimeSignature(numerator=5, denominator=8)) == Fraction(1, 2)
    assert beat_length(TimeSignature(numerator=4, denominator=16)) == Fraction(1, 4)
    # Compound meters (numerator >= 6 and divisible by 3): dotted beat = three units.
    assert beat_length(TimeSignature(numerator=6, denominator=8)) == Fraction(3, 2)
    assert beat_length(TimeSignature(numerator=9, denominator=8)) == Fraction(3, 2)
    assert beat_length(TimeSignature(numerator=12, denominator=8)) == Fraction(3, 2)
    assert beat_length(TimeSignature(numerator=6, denominator=4)) == Fraction(3)
    assert beat_length(TimeSignature(numerator=6, denominator=16)) == Fraction(3, 4)
    assert beat_length(TimeSignature(numerator=12, denominator=16)) == Fraction(3, 4)


def test_holds_within_and_across_bars():
    xml = score_xml(
        "Holds",
        [{"name": "Soprano", "measures": [
            measure([q2("C", 5, 2), q2("D", 5, 2)]),
            measure([q2("C", 4), q2("E", 5, 2), q2("D", 5)]),
        ]}],
    )
    lines = _lines_for(xml)
    # beat1 sings, the second beat it holds shows '-', then the next note sings.
    assert lines == ["S: d' :- :r' :- | d :m' :- :r'"]


def test_tie_across_barline_renders_hold():
    xml = score_xml(
        "Tie hold",
        [{"name": "Soprano", "measures": [
            measure([q2("C", 5, 2, tie="start"), q2("D", 5, 2)]),
            measure([q2("C", 5, tie="stop"), q2("D", 5), q2("E", 5), q2("F", 5)]),
        ]}],
    )
    lines = _lines_for(xml)
    assert lines == ["S: d' :- :r' :- | - :r' :m' :f'"]


def test_rest_blank_cell_and_eighth_subdivision():
    xml = score_xml(
        "Subdiv",
        [{"name": "Soprano", "measures": [
            measure([
                q2("C", 5, 2), rests(2),
                q2("D", 5, 1), q2("E", 5, 1), q2("G", 5, 2),
            ]),
        ]}],
        divisions=2,  # eighth = 1
    )
    lines = _lines_for(xml)
    # beat2 is a rest (blank), beat3 carries two eighths joined by '.'.
    assert lines == ["S: d' : :r' .m' :s'"]


def test_compound_meter_6_8_group_punctuation():
    xml = score_xml(
        "Compound",
        [{"name": "Soprano", "measures": [
            measure([
                q2("C", 5, 1), q2("D", 5, 1), q2("E", 5, 1),
                q2("F", 5, 1), q2("G", 5, 1), q2("A", 5, 1),
            ]),
        ]}],
        key=(0, "major"),
        time=(6, 8),
        divisions=2,
    )
    lines = _lines_for(xml)
    # compound meter: ':' within each dotted beat, '/' between beats:
    #   | d : r : m / f : s : l |
    assert lines == ["S: | d' : r' : m' / f' : s' : l' |"]


def test_pickup_bar_shorter_grid():
    xml = score_xml(
        "Pickup",
        [{"name": "Soprano", "measures": [
            measure([q2("G", 4)], implicit=True),
            measure([q2("C", 5), q2("D", 5), q2("E", 5), q2("F", 5)]),
        ]}],
    )
    lines = _lines_for(xml)
    assert lines == ["S: s | d' :r' :m' :f'"]


def test_simple_duple_2_4_renders_two_beats():
    xml = score_xml(
        "Duple",
        [{"name": "Soprano", "measures": [
            measure([q2("C", 5), q2("D", 5)]),
            measure([q2("E", 5), q2("C", 5)]),
        ]}],
        time=(2, 4),
    )
    lines = _lines_for(xml)
    assert lines == ["S: d' :r' | m' :d'"]


def test_cut_time_2_2_uses_half_note_beats():
    xml = score_xml(
        "Cut",
        [{"name": "Soprano", "measures": [
            measure([q2("C", 5, 2), q2("D", 5, 2)]),
            measure([q2("E", 5), q2("D", 5), q2("C", 5), q2("D", 5)]),
            measure([q2("E", 5, 4)]),
        ]}],
        time=(2, 2),
    )
    lines = _lines_for(xml)
    # Two half-note beats per bar; quarter pairs share a beat; the whole note holds both.
    assert lines == ["S: d' :r' | m' .r' :d' .r' | m' :-"]


def test_html_and_text_agree_when_a_shared_staff_voice_drops_out():
    # Two voices on one staff: when the alto has no note on a beat the soprano
    # covers, both layouts show a blank cell rather than a '?' gap.
    import pathlib
    import re

    from music_engine.importers.musicxml import musicxml_to_score
    from music_engine.render.html import render_score_html

    golden = pathlib.Path(__file__).resolve().parents[3] / "golden" / "musicxml"
    score, _ = musicxml_to_score(
        (golden / "g08_two_staff_piano_satb.musicxml").read_bytes(), origin="g08"
    )
    first = score.measures[0]
    alto_beat_two = next(e for e in first.events if e.part_id.endswith("-a") and e.onset == "1")
    first.events.remove(alto_beat_two)
    conversion = convert_score(score, KeyContext(tonic="C", mode="major", source="user"), "curwen_la_minor_v1")
    profile = ProfileRegistry().get("curwen_la_minor_v1")
    text, _ = render_score_text(score, conversion, profile)
    html_text, _ = render_score_html(score, conversion, profile)
    alto_text = next(line for line in text.splitlines() if line.startswith("A:"))
    assert "?" not in alto_text
    assert not any("?" in cell for cell in re.findall(r"<td>([^<]*)</td>", html_text))


def test_doh_label_names_the_doh_and_a_minor_tonic():
    from music_engine.render.text import doh_label
    from music_engine.solfa.profiles import ProfileRegistry

    la = ProfileRegistry().get("curwen_la_minor_v1")
    doh_minor = ProfileRegistry().get("movable_do_doh_minor_v1")
    assert doh_label("F", "major", la) == "Doh = F"
    assert doh_label("Bb", "minor", la) == "Doh = Bb (G minor)"
    assert doh_label("D", "minor", doh_minor) == "Doh = D (D minor)"
