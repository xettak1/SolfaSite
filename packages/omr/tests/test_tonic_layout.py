"""Reader for printed (hymnal-style) tonic sol-fa PDFs: four voice lines in a ruled table."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path

import pytest
from solfa_omr.solfa_pdf import parse_solfa_pdf
from solfa_omr.tonic_layout import (
    Glyph,
    TextLine,
    TonicKeyError,
    TonicLayoutError,
    _fix_missing_octave_marks,
    _restore_akan,
    _syllables,
    _tokens,
    is_notation_line,
    parse_tonic_pdf,
    read_tonic_layout,
)

from music_engine.exporters.musicxml import score_to_musicxml
from music_engine.models.score import MusicEvent, NormalizedScore, WrittenPitch

SAMPLES = Path(__file__).resolve().parents[3] / "test"

# One run of text per voice and bar. "^" raises the next character as an octave
# mark (d^1 = d¹) and "_" lowers it (t_1 = t₁), the way printed sheets draw them.
VOICE_BARS = {
    "S": ["d :r .m :f", "s :- :d^1"],
    "A": ["d :t_1 :d", "d :- :m"],
    "T": ["m :s :l", "s :- :s"],
    "B": ["d :s_1 :f_1", "m_1 :- :d"],
}
BARLINES = (60, 200, 340)


def _run(text: str) -> str:
    """PDF text operators for one run, raising or lowering marked characters."""
    parts: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char in "^_" and index + 1 < len(text):
            rise = 4 if char == "^" else -3
            parts.append(f"/F1 6 Tf {rise} Ts ({text[index + 1]}) Tj /F1 10 Tf 0 Ts")
            index += 2
            continue
        parts.append(f"({char}) Tj")
        index += 1
    return " ".join(parts)


def make_tonic_pdf(
    voice_bars: dict[str, list[str]] = VOICE_BARS,
    *,
    header: bool = True,
    barlines: tuple[int, ...] = BARLINES,
    heading: str = "Doh is F     Time = 3/4",
    words: list[tuple[float, str]] = (),  # type: ignore[assignment]
    more_words: list[tuple[float, float, str]] = (),  # type: ignore[assignment]  # (x, baseline, text)
) -> bytes:
    commands: list[str] = []
    if header:
        commands.append("BT /F1 16 Tf 200 780 Td (Sample Hymn) Tj ET\n")
        commands.append(f"BT /F1 10 Tf 60 750 Td ({heading}) Tj ET\n")
    for row, voice in enumerate("SATB"):
        baseline = 700 - 15 * row
        for bar, text in enumerate(voice_bars[voice]):
            commands.append(f"BT /F1 10 Tf {barlines[bar] + 10} {baseline} Td {_run(text)} ET\n")
    for x, text in words:  # the words line, between alto and tenor
        commands.append(f"BT /F1 8 Tf {x} 677 Td ({text}) Tj ET\n")
    for x, y, text in more_words:
        commands.append(f"BT /F1 8 Tf {x} {y} Td ({text}) Tj ET\n")
    for x in barlines:
        commands.append(f"0.8 w {x} 648 m {x} 712 l S\n")
    stream = "".join(commands).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
        ),
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{number} 0 obj\n".encode())
        output.extend(body + b"\nendobj\n")
    xref = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(output)


def _notes(score: NormalizedScore, part_id: str) -> list[list[str]]:
    """Per bar: "C5/2" style (pitch / quarters) for notes, "r/1" for rests, "~" when tied on."""
    bars: list[list[str]] = []
    for measure in score.measures:
        bar: list[str] = []
        for event in sorted((e for e in measure.events if e.part_id == part_id), key=lambda e: Fraction(e.onset)):
            length = Fraction(event.duration)
            if event.pitch is None:
                bar.append(f"r/{length}")
                continue
            accidental = {-1: "b", 0: "", 1: "#"}[event.pitch.alter]
            tie = "~" if event.tie in ("start", "continue") else ""
            bar.append(f"{event.pitch.step}{accidental}{event.pitch.octave}/{length}{tie}")
        bars.append(bar)
    return bars


def test_reads_key_time_and_title_from_the_header() -> None:
    layout = read_tonic_layout(make_tonic_pdf())
    assert layout.title == "Sample Hymn"
    assert layout.doh is not None and layout.doh.name() == "F"
    assert (layout.numerator, layout.denominator) == (3, 4)
    assert {voice: len(bars) for voice, bars in layout.voice_bars.items()} == {"S": 2, "A": 2, "T": 2, "B": 2}
    assert not layout.findings


def test_every_bar_knows_its_place_on_the_page() -> None:
    score, _, _ = parse_tonic_pdf(make_tonic_pdf(), source_name="sample.pdf")
    for index, measure in enumerate(score.measures):
        (place,) = measure.sheet
        assert place.page == 1
        assert abs(place.left * 595 - BARLINES[index]) < 2 and abs(place.right * 595 - BARLINES[index + 1]) < 2
        assert 842 - 716 < place.top * 842 <= 842 - 710 and 842 - 655 < place.bottom * 842 < 842 - 645


def test_sheet_becomes_a_staff_score_with_per_staff_octaves() -> None:
    score, context, findings = parse_tonic_pdf(make_tonic_pdf(), source_name="sample.pdf")
    assert score.movement_title == "Sample Hymn"
    assert context.tonic == "F" and context.mode == "major"
    # Key and time are on every bar, so each staff system draws them correctly.
    assert all(m.key_signature is not None and m.key_signature.fifths == -1 for m in score.measures)
    assert all(m.time_signature is not None and m.time_signature.numerator == 3 for m in score.measures)
    # Soprano and alto count from doh F4 (treble); "." splits the pulse in half,
    # "-" holds the note, and d¹ is the doh above.
    assert _notes(score, "S") == [["F4/1", "G4/1/2", "A4/1/2", "Bb4/1"], ["C5/2", "F5/1"]]
    assert _notes(score, "A") == [["F4/1", "E4/1", "F4/1"], ["F4/2", "A4/1"]]
    # Tenor and bass count from doh F3 (bass clef).
    assert _notes(score, "T") == [["A3/1", "C4/1", "D4/1"], ["C4/2", "C4/1"]]
    assert _notes(score, "B") == [["F3/1", "C3/1", "Bb2/1"], ["A2/2", "F3/1"]]
    assert [p.clef for p in score.parts] == ["G-2", "G-2", "F-4", "F-4"]
    assert not findings


def test_short_first_bar_is_a_pickup_and_holds_tie_across_bars() -> None:
    bars = {
        "S": [":s_1", "d :- :-", "- :r :m"],
        "A": [":s_1", "s_1 :- :-", "- :t_1 :d"],
        "T": [":m", "m :- :-", "- :s :s"],
        "B": [":d", "d :- :-", "- :s_1 :d"],
    }
    pdf = make_tonic_pdf(bars, barlines=(60, 200, 340, 480))
    score, _context, _findings = parse_tonic_pdf(pdf, source_name="pickup.pdf")
    assert score.measures[0].is_pickup
    assert [m.number for m in score.measures] == [0, 1, 2]
    assert _notes(score, "S") == [["C4/1"], ["F4/3~"], ["F4/1", "G4/1", "A4/1"]]


def test_a_blank_is_a_held_note_when_another_voice_prints_the_dash() -> None:
    bars = {
        "S": ["d : :m", "d : :m", "d :r :m"],
        "A": ["d :- :d", "d : :d", "d :- :-"],
        "T": ["s :- :s", "s : :s", "s : :"],
        "B": ["d :d :d", "d : :d", "d :- :-"],
    }
    score, _context, findings = parse_tonic_pdf(
        make_tonic_pdf(bars, barlines=(60, 200, 340, 480)), source_name="blank.pdf"
    )
    soprano = _notes(score, "S")
    assert soprano[0] == ["F4/2", "A4/1"]  # alto and tenor hold there
    assert soprano[1] == ["F4/1", "r/1", "A4/1"]  # nobody does: a rest
    assert _notes(score, "T")[2][1:] == ["r/2"]  # the end of a line is a real rest
    filled = [f for f in findings if f.code == "R_TONIC_HOLD_FILLED"]
    assert [f.affected for f in filled] == [["m1"]] and "soprano" in filled[0].message


def test_missing_key_needs_a_user_choice() -> None:
    pdf = make_tonic_pdf(header=False)
    with pytest.raises(TonicLayoutError):
        parse_tonic_pdf(pdf, source_name="nokey.pdf")
    score, context, findings = parse_tonic_pdf(pdf, source_name="nokey.pdf", tonic="G", mode="major")
    assert context.tonic == "G"
    assert _notes(score, "S")[0][0] == "G4/1"
    assert "R_TONIC_TIME_INFERRED" in {f.code for f in findings}


def test_unlabelled_sol_fa_pdf_uses_the_table_reader() -> None:
    parsed = parse_solfa_pdf(make_tonic_pdf(), "sample.pdf")
    assert len(parsed.score.measures) == 2


def test_notation_lines_are_told_apart_from_lyrics() -> None:
    assert is_notation_line("d :r .m :f")
    assert is_notation_line("s₁ :- :d")
    assert not is_notation_line("Let us give thanks to God")
    assert not is_notation_line("Doh is F     Time = 3/4")


def test_tenor_on_octave_treble_clef_exports_clef_octave_change() -> None:
    score, _context, _findings = parse_tonic_pdf(make_tonic_pdf(), source_name="sample.pdf")
    tenor = next(p for p in score.parts if p.part_id == "T")
    tenor.clef = "G-2(oct -1)"
    xml = score_to_musicxml(score).decode()
    assert "<clef-octave-change>-1</clef-octave-change>" in xml
    assert xml.count("<sign>F</sign>") >= 1  # the bass keeps its bass clef


@pytest.mark.parametrize(
    ("name", "bars", "doh"),
    [("MIDA AKPE (tonic).pdf", 24, "Bb"), ("tonic 1.pdf", 44, "F")],
)
def test_sample_sheets(name: str, bars: int, doh: str) -> None:
    path = SAMPLES / name
    if not path.exists():
        pytest.skip("sample sheet not present (test/*.pdf is not committed)")
    score, context, findings = parse_tonic_pdf(path.read_bytes(), source_name=name)
    assert len(score.measures) == bars
    assert context.tonic == doh
    assert not [f for f in findings if f.severity == "error"]
    assert {f.code for f in findings} <= {
        "R_TONIC_REPEATS", "R_TONIC_LYRICS", "R_TONIC_LYRICS_UNPLACED", "R_TONIC_OCTAVE_MARK"
    }
    # "deeds." and "and com-fort" are words, not D.S. and D.C.
    assert not [k for m in score.measures for k in m.markings if k.value in ("dacapo", "dalsegno")]
    # A side note in an empty cell of the table is not a verse.
    assert not any(e.more_lyrics for m in score.measures for e in m.events)
    sung = [e for m in score.measures for e in m.events if e.lyric]
    assert len(sung) > 100
    assert sum(e.part_id == "S" for e in sung) > 0.6 * len(sung)


def _words(score: NormalizedScore, part_id: str, verse: int = 1) -> list[str]:
    hyphens = {"begin": "{}-", "middle": "-{}-", "end": "{}", "single": "{}"}
    found = [
        e.lyric_for(verse)
        for m in score.measures
        for e in sorted(m.events, key=lambda e: Fraction(e.onset))
        if e.part_id == part_id
    ]
    return [hyphens[w[1] or "single"].format(w[0]) for w in found if w is not None]


# Wide gaps so each syllable can be printed under its note.
WORDS_BARS = {
    "S": ["d     :-     :m"],
    "A": ["d     :r     :m"],
    "T": ["m     :s     :s"],
    "B": ["d     :s_1     :d"],
}


def test_words_line_goes_on_the_notes_above_it() -> None:
    # "Glo - ry be": the soprano holds on the second beat, so "ry" is the alto's.
    pdf = make_tonic_pdf(WORDS_BARS, barlines=(60, 200), words=[(70, "Glo"), (84, "-"), (92, "ry"), (112, "be")])
    score, _context, findings = parse_tonic_pdf(pdf, source_name="words.pdf")
    assert _words(score, "S") == ["Glo-", "be"]
    assert _words(score, "A") == ["ry"]
    assert _words(score, "T") == [] and _words(score, "B") == []
    assert {f.code for f in findings} == {"R_TONIC_LYRICS"}


def test_syllables_without_hyphens_are_split_at_gaps() -> None:
    # Some sheets set "Mi da" apart with a gap and no hyphen (no space in the
    # text); a space ends the word, and a hyphen glyph joins syllables too.
    def glyphs(spec: str) -> TextLine:
        line = TextLine(0.0)
        x = 0.0
        for char in spec:
            if char == "~":  # a gap with no space in the text
                x += 10
            elif char == " ":
                x += 10
                line.glyphs.append(Glyph("", x, x, 0, 0))  # marker, removed below
            else:
                spaced = bool(line.glyphs) and line.glyphs[-1].text == ""
                if spaced:
                    line.glyphs.pop()
                line.glyphs.append(Glyph(char, x, x + 4, 0, 6, space_before=spaced))
                x += 4
        return line

    def read(spec: str) -> list[str]:
        hyphens = {"begin": "{}-", "middle": "-{}-", "end": "{}", "single": "{}"}
        return [hyphens[s.syllabic].format(s.text) for s in _syllables(glyphs(spec))]

    assert read("Mi~da a kpe") == ["Mi-", "da", "a", "kpe"]
    assert read("de – vil po–wer") == ["de-", "vil", "po-", "wer"]
    assert read("temp-ta – tions, my") == ["temp-", "-ta-", "tions,", "my"]
    assert read(": : trials") == ["trials"]


def test_every_printed_words_line_is_kept_as_a_verse() -> None:
    bars = {**WORDS_BARS, "S": ["d     :r     :m"], "B": ["d     :s     :d"]}
    pdf = make_tonic_pdf(
        bars,
        barlines=(60, 200),
        more_words=[
            (70, 680, "Glo"), (84, 680, "-"), (92, 680, "ry"), (112, 680, "be"),  # verse 1
            (70, 673, "The"), (92, 673, "to"), (112, 673, "God"),  # verse 2, under it
            (70, 648, "A"), (92, 648, "men"), (112, 648, "so"),  # the bass's own line
        ],
    )
    score, _context, _findings = parse_tonic_pdf(pdf, source_name="verses.pdf")
    assert _words(score, "S") == ["Glo-", "ry", "be"]
    assert _words(score, "S", 2) == ["The", "to", "God"]
    assert _words(score, "B") == ["A", "men", "so"]
    assert _words(score, "B", 2) == []
    # Every verse goes out to MusicXML, numbered.
    xml = score_to_musicxml(score).decode()
    assert '<lyric number="2">' in xml and "<text>The</text>" in xml


def test_markings_above_the_soprano_are_kept() -> None:
    bars = {**WORDS_BARS, "S": ["d     :r     :m"]}
    pdf = make_tonic_pdf(
        bars, barlines=(60, 200), more_words=[(70, 712, "p"), (92, 712, "cresc."), (112, 712, "D.C.")]
    )
    score, _context, _findings = parse_tonic_pdf(pdf, source_name="marks.pdf")
    got = [(m.kind, m.value, m.offset) for m in score.measures[0].markings]
    assert got == [("dynamic", "p", "0"), ("words", "cresc.", "1"), ("jump", "dacapo", "2")]


def test_a_missing_octave_mark_is_put_right() -> None:
    """A soprano note printed without its mark falls below the alto between two high notes."""
    def bar(*notes: tuple[str, int]) -> list[MusicEvent]:
        return [
            MusicEvent(event_id=f"{voice}{i}", part_id=voice, measure_id="m1", onset=str(i), duration="1", kind="note",
                       pitch=WrittenPitch(step=name[0], octave=int(name[1])))
            for i, (name, voice) in enumerate(notes)
        ]

    soprano = bar(("F5", "S"), ("G4", "S"), ("E5", "S"))
    alto = bar(("B4", "A"), ("B4", "A"), ("G4", "A"))
    findings = _fix_missing_octave_marks([soprano + alto], ["S", "A"])
    assert [e.pitch.octave for e in soprano if e.pitch] == [5, 5, 5]
    assert [f.code for f in findings] == ["R_TONIC_OCTAVE_MARK"]
    # The same leap that stays above the alto is what the composer wrote.
    soprano = bar(("F5", "S"), ("G4", "S"), ("E5", "S"))
    low = bar(("D4", "A"), ("D4", "A"), ("D4", "A"))
    assert not _fix_missing_octave_marks([soprano + low], ["S", "A"])


@pytest.mark.parametrize(
    ("heading", "doh"),
    [("KEY F", "F"), ("KEY: A", "A"), ("KEY Eb", "Eb"), ("Key B flat major", "Bb"), ("Doh = D", "D"),
     ("Doh is G", "G"), ("KEY F#", "F#")],
)
def test_every_usual_way_of_naming_the_key(heading: str, doh: str) -> None:
    _score, context, _findings = parse_tonic_pdf(make_tonic_pdf(heading=heading), source_name="x")
    assert context.tonic == doh


def test_a_missing_key_is_asked_for_not_guessed() -> None:
    with pytest.raises(TonicKeyError):
        parse_tonic_pdf(make_tonic_pdf(heading="Lively"), source_name="x")


def test_the_top_of_the_sheet_gives_title_composer_and_description() -> None:
    top = [(420, 760, "Kenneth Kafui"), (430, 748, "Accra 2011"), (215, 765, "Let us give thanks")]
    score, _context, _findings = parse_tonic_pdf(make_tonic_pdf(more_words=top), source_name="x")  # type: ignore[arg-type]
    assert score.movement_title == "Sample Hymn"
    assert score.composer == "Kenneth Kafui\nAccra 2011"
    assert score.subtitle == "Let us give thanks"


def test_octave_marks_on_the_baseline_and_upper_ticks() -> None:
    glyphs = [Glyph(c, x, x + 4, 0, 7) for c, x in (("s", 0), ("l", 4), (":", 12), ("d", 20), ("'", 25))]
    tokens = [(t.text, t.rank) for t in _tokens(glyphs, []) if t.kind == "note"]
    assert tokens == [("s", -1), ("d", 1)]


def test_older_akan_fonts() -> None:
    line = TextLine(0, [Glyph(c, i * 5, i * 5 + 4, 0, 7) for i, c in enumerate("d]]y[")])
    _restore_akan([line], None)
    assert "".join(g.text for g in line.glyphs) == "dɔɔyɛ"
