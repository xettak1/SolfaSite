"""M3 tests: harmonic/melodic minor, repeats/endings, lyrics, metre, HTML, recompute."""

from __future__ import annotations

from conftest import measure, note, score_xml

from music_engine.models.score import KeyContext
from music_engine.solfa.convert import convert_score
from music_engine.solfa.profiles import ProfileRegistry
from music_engine.verification.recompute import recompute_check
from music_engine.verification.roundtrip import roundtrip_check

LA = "curwen_la_minor_v1"
DOH = "movable_do_doh_minor_v1"


def _import(xml: str):
    from music_engine.importers.musicxml import musicxml_to_score

    return musicxml_to_score(xml.encode("utf-8"))


def _convert(xml: str, tonic: str, mode: str, profile_id: str):
    score, import_findings = _import(xml)
    conversion = convert_score(
        score,
        KeyContext(tonic=tonic, mode=mode, source="explicit"),
        profile_id=profile_id,
    )
    return score, conversion, import_findings


def _syllables(conversion) -> list[str | None]:
    return [r.syllable for r in conversion.results]


def test_doh_minor_harmonic_seventh_is_ti():
    xml = score_xml(
        "C minor",
        [{"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
            measure([note("C", 3, 1), note("D", 3, 1), note("E", 3, 1, alter=-1),
                     note("F", 3, 1), note("G", 3, 1), note("A", 3, 1, alter=-1),
                     note("B", 3, 1), note("C", 4, 1)]),
        ]}],
        key=(-3, "minor"),
    )
    score, conversion, import_findings = _convert(xml, "C", "minor", DOH)
    assert not import_findings
    # C D Eb F G Ab B C -> do re me fa so le TI do (D12: A.2 major-table names)
    assert _syllables(conversion)[:7] == ["do", "re", "me", "fa", "so", "le", "ti"]
    assert not [f for f in conversion.findings if f.code == "E_NO_SYLLABLE"]
    assert not roundtrip_check(score, conversion, -3, "minor", DOH)
    assert not recompute_check(score, conversion, -3, "minor", DOH)


def test_doh_minor_melodic_raised_sixth_and_descending_natural():
    xml = score_xml(
        "C melodic",
        [{"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
            measure([note("A", 3, 1), note("B", 3, 1), note("C", 4, 1)]),
            measure([note("A", 3, 1, alter=-1), note("G", 3, 1), note("F", 3, 1)]),
        ]}],
        key=(-3, "minor"),
    )
    _score, conversion, _f = _convert(xml, "C", "minor", DOH)
    # Ascending melodic: A -> la, B -> ti; descending: Ab -> le, G -> so, F -> fa
    assert _syllables(conversion) == ["la", "ti", "do", "le", "so", "fa"]


def test_la_minor_harmonic_and_melodic_colours():
    xml = score_xml(
        "A minor",
        [{"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
            measure([note("F", 3, 1, alter=1), note("G", 3, 1, alter=1), note("A", 3, 1)]),
            measure([note("G", 3, 1), note("F", 3, 1), note("E", 3, 1)]),
        ]}],
        key=(0, "minor"),
    )
    _score, conversion, _f = _convert(xml, "A", "minor", LA)
    # la-based A minor: F# -> fi, G# -> si (harmonic); descending G, F -> so, fa
    assert _syllables(conversion) == ["fe", "se", "lah", "soh", "fah", "me"]


def test_recompute_check_detects_tampering():
    xml = score_xml(
        "Tamper",
        [{"name": "Soprano", "measures": [measure([note("C", 4, 1), note("D", 4, 1)])]}],
    )
    score, _f = _import(xml)
    conversion = convert_score(score, KeyContext(tonic="C", mode="major", source="explicit"))
    assert not recompute_check(score, conversion, 0, "major", LA)
    conversion.results[0].letter = "r"  # tamper: C claimed as re
    findings = recompute_check(score, conversion, 0, "major", LA)
    assert any(f.code == "E_RECOMPUTE_MISMATCH" for f in findings)


def test_recompute_agrees_on_major_chromatic_colours():
    # Regression: raised chromatics in a *major* key were looked up in the
    # lower table by the recompute path (si->se, fi->None, ri->ra).
    xml = score_xml(
        "Major chromatics",
        [{"name": "Soprano", "measures": [
            measure([note("C", 4, 1, alter=1), note("D", 4, 1, alter=1),
                     note("F", 4, 1, alter=1), note("G", 4, 1, alter=1),
                     note("A", 4, 1, alter=1), note("C", 5, 1)]),
            measure([note("E", 4, 1, alter=-1), note("A", 4, 1, alter=-1),
                     note("B", 4, 1, alter=-1), note("C", 4, 1)]),
        ]}],
        key=(0, "major"),
    )
    score, conversion, _f = _convert(xml, "C", "major", LA)
    # Raised: di ri fi si li; lowered: me le te (C major, offset-keyed tables).
    assert _syllables(conversion) == [
        "de", "re", "fe", "se", "le", "doh",
        "ma", "lo", "ta", "doh",
    ]
    assert not recompute_check(score, conversion, 0, "major", LA)


def test_every_unsupported_case_yields_finding():
    # Double accidental (F##) in C major must be an explicit error finding.
    xml = score_xml(
        "Double",
        [{"name": "Soprano", "measures": [measure([note("F", 4, 4, alter=2)])]}],
    )
    _score, conversion, _f = _convert(xml, "C", "major", LA)
    assert any(
        f.code == "E_DOUBLE_ACCIDENTAL" and f.severity == "error"
        for f in conversion.findings
    )


def test_repeats_and_endings_imported_and_rendered():
    barline_fwd = (
        '<barline location="left"><bar-style>heavy-light</bar-style>'
        '<repeat direction="forward"/></barline>'
    )
    barline_back = (
        '<barline location="right"><bar-style>light-heavy</bar-style>'
        '<repeat direction="backward"/></barline>'
    )
    ending1 = '<barline location="left"><ending number="1" type="start"/></barline>'
    xml = score_xml(
        "Repeats",
        [{"name": "Soprano", "measures": [
            measure([note("C", 4, 4), barline_fwd]),
            measure([note("D", 4, 4), ending1]),
            measure([note("E", 4, 4), barline_back]),
        ]}],
    )
    score, _import_findings = _import(xml)
    assert score.measures[0].repeat_start is True
    assert score.measures[1].repeat_ending == 1
    assert score.measures[2].repeat_end is True
    conversion = convert_score(score, KeyContext(tonic="C", mode="major", source="explicit"))
    from music_engine.render.text import render_score_text

    text, _rf = render_score_text(score, conversion, ProfileRegistry().get(LA))
    assert "|:" in text
    assert "[1]" in text
    assert ":|" in text


def test_lyrics_hyphenation_and_melisma_render_under_voice():
    def lyric_note(step, octv, dur, text, syllabic=None, extend=False):
        inner = "<extend/>" if extend else ""
        if text:
            inner += f"<text>{text}</text>"
        if syllabic:
            inner += f"<syllabic>{syllabic}</syllabic>"
        ly = f"<lyric>{inner}</lyric>"
        return note(step, octv, dur).replace("<note>", f"<note>{ly}")

    xml = score_xml(
        "Lyrics",
        [{"name": "Soprano", "measures": [
            measure([
                lyric_note("C", 4, 1, "Glo", "begin"),
                lyric_note("D", 4, 1, "ry", "middle"),
                lyric_note("E", 4, 1, "a", "single", extend=True),
                lyric_note("F", 4, 1, "", extend=True),
                lyric_note("G", 4, 1, "al", "end"),
            ]),
        ]}],
    )
    score, _f = _import(xml)
    conversion = convert_score(score, KeyContext(tonic="C", mode="major", source="explicit"))
    from music_engine.render.text import render_score_text

    text, _rf = render_score_text(score, conversion, ProfileRegistry().get(LA))
    assert "Glo-" in text
    assert "-ry-" in text
    assert "_" in text  # melisma continuation
    assert "Sl:" in text  # lyric row under the S voice
    text2, _ = render_score_text(
        score, conversion, ProfileRegistry().get(LA), show_lyrics=False
    )
    assert "Sl:" not in text2


def test_metre_change_mid_score_annotated():
    ts_change = "<attributes><time><beats>3</beats><beat-type>4</beat-type></time></attributes>"
    xml = score_xml(
        "Metre",
        [{"name": "Soprano", "measures": [
            measure([note("C", 4, 4)]),
            measure([ts_change, note("D", 4, 3)]),
        ]}],
    )
    score, _f = _import(xml)
    assert score.measures[1].time_signature is not None
    conversion = convert_score(score, KeyContext(tonic="C", mode="major", source="explicit"))
    from music_engine.render.text import render_score_text

    text, _rf = render_score_text(score, conversion, ProfileRegistry().get(LA))
    assert "3/4" in text and "bar 2" in text


def test_compound_meter_dotted_quarter_beats():
    xml = score_xml(
        "Compound",
        [{"name": "Soprano", "measures": [
            measure([note("C", 4, 1), note("C", 4, 1), note("C", 4, 1),
                     note("C", 4, 1), note("C", 4, 1), note("C", 4, 1)]),
        ]}],
        time=(6, 8),
        divisions=2,
    )
    score, _f = _import(xml)
    conversion = convert_score(score, KeyContext(tonic="C", mode="major", source="explicit"))
    from music_engine.render.text import render_measure_cells

    cells, _rf = render_measure_cells(
        score.measures[0], score.parts[0].part_id, conversion, ProfileRegistry().get(LA), False
    )
    assert len(cells) == 2  # two dotted-quarter beats in 6/8
    assert cells[0] == "d : d : d"  # eighths separated by ':', beats by '/'


def test_html_renderer_full_layout():
    xml = score_xml(
        "HTML &amp; sol-fa",
        [{"name": "Soprano", "measures": [measure([note("C", 4, 4)])]},
         {"name": "Alto", "measures": [measure([note("E", 4, 4)])]}],
    )
    score, _f = _import(xml)
    conversion = convert_score(score, KeyContext(tonic="C", mode="major", source="explicit"))
    from music_engine.render.html import render_score_html

    html_text, _rf = render_score_html(score, conversion, ProfileRegistry().get(LA))
    assert html_text.startswith("<!DOCTYPE html>")
    assert "HTML &amp; sol-fa" in html_text  # escaping
    assert "<td>d - - -</td>" in html_text  # soprano C4 rendered as held do

def test_every_verse_is_imported_rendered_and_exported():
    def verses_note(step, octv, dur, *lyrics):
        body = "".join(f'<lyric number="{n}"><text>{t}</text></lyric>' for n, t in lyrics)
        return note(step, octv, dur).replace("<note>", f"<note>{body}")

    xml = score_xml(
        "Verses",
        [{"name": "Soprano", "measures": [
            measure([
                verses_note("C", 4, 2, (1, "Praise"), (2, "Sing")),
                verses_note("D", 4, 2, (2, "now")),  # only the second verse has words here
            ]),
        ]}],
    )
    score, _f = _import(xml)
    first, second = sorted(score.measures[0].events, key=lambda e: e.onset_f)
    assert first.lyric == "Praise" and first.lyric_for(2) == ("Sing", None, False)
    assert second.lyric is None and second.lyric_for(2) == ("now", None, False)

    conversion = convert_score(score, KeyContext(tonic="C", mode="major", source="explicit"))
    from music_engine.exporters.musicxml import score_to_musicxml
    from music_engine.render.text import render_score_text

    text, _rf = render_score_text(score, conversion, ProfileRegistry().get(LA))
    assert "Sl: Praise" in text and "Sl2: Sing" in text
    again, _f = _import(score_to_musicxml(score).decode())
    assert [e.lyric_for(2) for e in sorted(again.measures[0].events, key=lambda e: e.onset_f)] == [
        ("Sing", None, False), ("now", None, False)
    ]


def test_markings_and_repeats_are_kept_and_written_back():
    def direction(inner, sound=""):
        return f"<direction><direction-type>{inner}</direction-type>{sound}</direction>"

    fermata_note = note("G", 4, 2).replace("<voice>", "<notations><fermata/></notations><voice>")
    bar1 = [direction("<dynamics><mf/></dynamics>"), note("C", 4, 1), direction('<wedge type="crescendo"/>'),
            note("D", 4, 1), note("E", 4, 1), direction('<wedge type="stop"/>'), note("F", 4, 1)]
    bar2 = ['<barline location="left"><ending number="1" type="start"/></barline>',
            note("E", 4, 2), fermata_note,
            '<barline location="right"><ending number="1" type="stop"/><repeat direction="backward"/></barline>']
    bar3 = ['<barline location="left"><ending number="2" type="start"/></barline>',
            direction("<words>Fine</words>", '<sound fine="yes"/>'), note("C", 4, 4)]
    bar4 = [direction("<words>D.C. al Fine</words>", '<sound dacapo="yes"/>'), note("C", 4, 4)]
    xml = score_xml("Marks", [{"name": "Soprano", "measures": [
        {"notes": bar1}, {"notes": bar2}, {"notes": bar3}, {"notes": bar4},
    ]}])
    score, _f = _import(xml)

    def marks(s):
        return [[(m.kind, m.value, m.offset) for m in measure.markings] for measure in s.measures]

    repeats = [(False, None), (True, 1), (False, 2), (False, None)]
    got = marks(score)
    assert got[0] == [("dynamic", "mf", "0"), ("wedge", "crescendo", "1"), ("wedge", "stop", "3")]
    assert got[1] == [("fermata", "fermata", "2")]
    assert ("jump", "fine", "0") in got[2]
    assert ("jump", "dacapo", "0") in got[3]
    assert [(m.repeat_end, m.repeat_ending) for m in score.measures] == repeats

    from music_engine.exporters.musicxml import score_to_musicxml

    again, _f = _import(score_to_musicxml(score).decode())
    assert marks(again) == got
    assert [(m.repeat_end, m.repeat_ending) for m in again.measures] == repeats
