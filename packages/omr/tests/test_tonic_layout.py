"""Reader for printed (hymnal-style) tonic sol-fa PDFs: four voice lines in a ruled table."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path

import pytest
from solfa_omr.solfa_pdf import parse_solfa_pdf
from solfa_omr.tonic_layout import (
    TonicLayoutError,
    is_notation_line,
    parse_tonic_pdf,
    read_tonic_layout,
)

from music_engine.exporters.musicxml import score_to_musicxml
from music_engine.models.score import NormalizedScore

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
) -> bytes:
    commands: list[str] = []
    if header:
        commands.append("BT /F1 16 Tf 200 780 Td (Sample Hymn) Tj ET\n")
        commands.append("BT /F1 10 Tf 60 750 Td (Doh is F     Time = 3/4) Tj ET\n")
    for row, voice in enumerate("SATB"):
        baseline = 700 - 15 * row
        for bar, text in enumerate(voice_bars[voice]):
            commands.append(f"BT /F1 10 Tf {barlines[bar] + 10} {baseline} Td {_run(text)} ET\n")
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
    assert {f.code for f in findings} <= {"R_REVERSE_LYRICS_REVIEW"}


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
    assert {f.code for f in findings} <= {"R_TONIC_REPEATS", "R_REVERSE_LYRICS_REVIEW"}
