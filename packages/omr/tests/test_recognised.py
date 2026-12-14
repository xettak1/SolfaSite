"""Corrections to recogniser output: timing, stray rests and the PDF's own words."""

from __future__ import annotations

from fractions import Fraction

from solfa_omr.recognised import correct_recognised
from solfa_omr.sheet.canvas import Canvas

from music_engine.importers.musicxml import musicxml_to_score
from music_engine.models.score import MusicEvent

_PAGE = (600.0, 800.0)  # points; one tenth is half a point below


def _note(pitch: str, duration: int, voice: int, staff: int, x: float, extra: str = "") -> str:
    body = "<rest/>" if pitch == "r" else f"<pitch><step>{pitch[0]}</step><octave>{pitch[1]}</octave></pitch>"
    return (
        f'<note default-x="{x}">{extra}{body}<duration>{duration}</duration>'
        f"<voice>{voice}</voice><staff>{staff}</staff></note>"
    )


def _back(duration: int) -> str:
    return f"<backup><duration>{duration}</duration></backup>"


def _score(*bars: str, beats: int = 6, beat_type: int = 8, divisions: int = 2) -> bytes:
    """One system of two staves: tops at 200 and 360 tenths, bars 250 tenths wide from 100."""
    out = []
    for number, bar in enumerate(bars, start=1):
        head = ""
        if number == 1:
            head = (
                "<print><system-layout><system-margins><left-margin>100</left-margin><right-margin>0</right-margin>"
                "</system-margins><top-system-distance>200</top-system-distance></system-layout>"
                '<staff-layout number="2"><staff-distance>120</staff-distance></staff-layout></print>'
                f"<attributes><divisions>{divisions}</divisions><key><fifths>0</fifths></key>"
                f"<time><beats>{beats}</beats><beat-type>{beat_type}</beat-type></time><staves>2</staves>"
                '<clef number="1"><sign>G</sign><line>2</line></clef>'
                '<clef number="2"><sign>F</sign><line>4</line></clef></attributes>'
            )
        out.append(f'<measure number="{number}" width="250">{head}{bar}</measure>')
    return (
        '<?xml version="1.0"?><score-partwise version="4.0"><defaults><page-layout><page-height>1760</page-height>'
        '<page-width>1360</page-width><page-margins type="both"><left-margin>80</left-margin>'
        "<right-margin>80</right-margin><top-margin>80</top-margin><bottom-margin>80</bottom-margin></page-margins>"
        '</page-layout></defaults><part-list><score-part id="P1"><part-name>Voices</part-name></score-part>'
        f'</part-list><part id="P1">{"".join(out)}</part></score-partwise>'
    ).encode()


def _events(data: bytes, bar: int = 0) -> list[MusicEvent]:
    score, _ = musicxml_to_score(data)
    return score.measures[bar].events


def _at(events: list[MusicEvent], step: str, octave: int) -> MusicEvent:
    return next(e for e in events if e.pitch and e.pitch.step == step and e.pitch.octave == octave)


def _two_staves(soprano: list[tuple[str, int, float]], bass: list[tuple[str, int, float]]) -> str:
    return (
        "".join(_note(p, d, 1, 1, x) for p, d, x in soprano)
        + _back(sum(d for _p, d, _x in soprano))
        + "".join(_note(p, d, 5, 2, x) for p, d, x in bass)
    )


def test_moments_joined_by_the_recogniser_are_pulled_apart() -> None:
    # "c rest e f f": the rest (x 55) and the e (x 90) were put at the same moment.
    bar = (
        _note("C5", 1, 1, 1, 20) + _note("r", 1, 1, 1, 55)
        + _back(1) + _note("E5", 1, 3, 1, 90) + _note("F5", 2, 3, 1, 123) + _note("F5", 1, 3, 1, 176)
        + _back(5) + _note("A3", 1, 5, 2, 19) + _note("r", 1, 5, 2, 54)
        + _back(1) + _note("B3", 1, 6, 2, 90) + _note("D3", 2, 6, 2, 123) + _note("D3", 1, 6, 2, 176)
    )
    fixed, findings = correct_recognised(_score(bar))
    assert [f.code for f in findings] == ["R_OMR_TIMING"]
    assert findings[0].affected == ["1"]
    events = _events(fixed)
    assert [Fraction(_at(events, s, o).onset) for s, o in (("C", 5), ("E", 5), ("F", 5))] == [0, 1, Fraction(3, 2)]
    assert Fraction(_at(events, "B", 3).onset) == 1


def test_a_short_bar_without_wide_moments_is_left_alone() -> None:
    data = _score(_two_staves([("C5", 2, 20), ("D5", 2, 90)], [("C3", 2, 20), ("D3", 2, 90)]))
    assert correct_recognised(data) == (data, [])


def test_a_rest_with_no_room_for_it_is_dropped() -> None:
    bar = (
        _note("G5", 6, 1, 1, 24) + _back(6) + _note("E4", 6, 2, 1, 24) + _back(6) + _note("r", 1, 3, 1, 12)
        + _back(1) + _note("C3", 6, 5, 2, 24)
    )
    fixed, findings = correct_recognised(_score(bar))
    assert [f.code for f in findings] == ["R_OMR_TIMING"]
    assert not [e for e in _events(fixed) if e.kind == "rest"]


def test_a_rest_beside_one_voice_stays() -> None:
    bar = _note("G5", 6, 1, 1, 24) + _back(6) + _note("r", 6, 2, 1, 24) + _back(6) + _note("C3", 6, 5, 2, 24)
    data = _score(bar)
    assert correct_recognised(data) == (data, [])


def _sheet(lines: list[tuple[float, list[tuple[float, str]]]]) -> bytes:
    """A page with words; heights and places are in tenths from the top left."""
    canvas = Canvas(*_PAGE)
    canvas.new_page()
    for y, words in lines:
        for x, text in words:
            canvas.text(x / 2, _PAGE[1] - y / 2, text, "Times-Roman", 9)
    return canvas.to_pdf()


_MELODY = _two_staves(
    [("C5", 2, 20), ("D5", 2, 80), ("E5", 2, 160)], [("C3", 2, 20), ("D3", 2, 80), ("E3", 2, 160)]
)


def test_words_come_from_the_pdf() -> None:
    sheet = _sheet(
        [
            (100, [(300, "A TITLE")]),
            (270, [(115, "Ye -"), (180, "sue"), (262, "me")]),
            (300, [(118, "Wo"), (180, "bra"), (262, "ha")]),
            (430, [(262, "oo")]),
            (1500, [(300, "a footer")]),
        ]
    )
    fixed, findings = correct_recognised(_score(_MELODY, beats=3, beat_type=4, divisions=2), sheet)
    assert [f.code for f in findings] == ["R_OMR_LYRICS"]
    events = _events(fixed)
    soprano = [_at(events, s, 5) for s in "CDE"]
    assert [(e.lyric, e.lyric_syllabic) for e in soprano] == [("Ye", "begin"), ("sue", "end"), ("me", "single")]
    assert [[v.text for v in e.more_lyrics] for e in soprano] == [["Wo"], ["bra"], ["ha"]]
    assert [_at(events, s, 3).lyric for s in "CDE"] == [None, None, "oo"]


def test_printed_words_replace_recognised_ones() -> None:
    wrong = '<lyric number="1"><text>Y3</text></lyric></note>'
    bar = _MELODY.replace("</note>", wrong, 1)
    fixed, _ = correct_recognised(_score(bar, beats=3, beat_type=4), _sheet([(270, [(118, "Ye")])]))
    assert [e.lyric for e in _events(fixed) if e.lyric] == ["Ye"]


def test_recognised_words_stay_without_text_in_the_pdf() -> None:
    bar = _MELODY.replace("</note>", '<lyric number="1"><text>Ye</text></lyric></note>', 1)
    data = _score(bar, beats=3, beat_type=4)
    assert correct_recognised(data, _sheet([])) == (data, [])


def test_instructions_are_not_words() -> None:
    sheet = _sheet([(270, [(118, "Ye"), (262, "D.S.")])])
    fixed, _ = correct_recognised(_score(_MELODY, beats=3, beat_type=4), sheet)
    assert [e.lyric for e in _events(fixed) if e.lyric] == ["Ye"]


def test_words_set_unevenly_or_twice_are_one_verse() -> None:
    sheet = _sheet([(270, [(115, "Ye"), (180, "sue"), (115, "Ye"), (180, "sue")]), (277, [(262, "yi")])])
    fixed, _ = correct_recognised(_score(_MELODY, beats=3, beat_type=4), sheet)
    events = _events(fixed)
    assert [e.lyric for e in events if e.lyric] == ["Ye", "sue", "yi"]
    assert not any(e.more_lyrics for e in events)


def _slur(kind: str) -> str:
    return f'<notations><slur type="{kind}" number="1"/></notations>'


def _arc_bars(second_soprano: str) -> bytes:
    """One slur from the alto's last note to the soprano's first, as over a line's end."""
    alto = _note("E4", 6, 2, 1, 120).replace("</note>", _slur("start") + "</note>")
    first = _note("A4", 6, 1, 1, 120) + _back(6) + alto
    second = _note(second_soprano, 6, 1, 1, 120).replace("</note>", _slur("stop") + "</note>") + _back(6)
    return _score(first, second + _note("E4", 6, 2, 1, 120))


def test_an_arc_over_the_barline_between_equal_notes_is_a_tie() -> None:
    data, findings = correct_recognised(_arc_bars("A4"))
    assert [(f.code, f.affected) for f in findings] == [("R_OMR_TIES", ["2"])]
    assert [_at(_events(data), step, 4).tie for step in "AE"] == ["start", "start"]
    assert [_at(_events(data, 1), step, 4).tie for step in "AE"] == ["stop", "stop"]


def test_an_arc_to_another_pitch_stays_a_slur() -> None:
    data, _ = correct_recognised(_arc_bars("B4"))
    assert _at(_events(data, 1), "B", 4).tie == "none"
    assert _at(_events(data, 1), "E", 4).tie == "stop"


def test_an_arc_inside_a_bar_is_left_alone() -> None:
    bar = (_note("A4", 3, 1, 1, 120).replace("</note>", _slur("start") + "</note>")
           + _note("A4", 3, 1, 1, 200).replace("</note>", _slur("stop") + "</note>"))
    _, findings = correct_recognised(_score(bar))
    assert not findings
