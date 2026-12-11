"""Reverse path tests: text-layer PDF -> score -> MusicXML and staff PDF."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from pdf_notation_reader import solfa_rows_from_pdf
from solfa_omr.cli import main
from solfa_omr.combined_pdf import render_staff_and_solfa_pdf
from solfa_omr.solfa_pdf import SolfaPDFError, parse_solfa_text
from solfa_omr.staff_pdf import render_staff_pdf

from music_engine.exporters.musicxml import score_to_musicxml
from music_engine.importers.musicxml import musicxml_to_score
from music_engine.models.score import KeyContext, TimeSignature
from music_engine.render.text import render_score_text
from music_engine.solfa.convert import convert_score
from music_engine.solfa.profiles import ProfileRegistry
from music_engine.theory.keys import tonic_for

SOLFA = """== Phase 4 scale
key: C major (user)
profile: curwen_la_minor_v1
metre: 4/4
S: d':r':m':f' | s':l':t':d''
A: s:l:t:d' | r':m':f':s'
T: m:f:s:l | t:d':r':m'
B: d,:s,,:d,:m, | d,:s,,:d,:d,
"""


def make_text_pdf(text: str) -> bytes:
    commands: list[str] = []
    y = 760
    for line in text.splitlines():
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        commands.append(f"BT /F1 10 Tf 45 {y} Td ({safe}) Tj ET\n")
        y -= 18
    stream = "".join(commands).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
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


def test_parse_solfa_grid_reconstructs_spelled_pitches_and_durations() -> None:
    parsed = parse_solfa_text(SOLFA)
    soprano = [event for measure in parsed.score.measures for event in measure.events if event.part_id == "S"]
    assert [event.pitch.step for event in soprano if event.pitch] == list("CDEFGABC")
    assert [event.pitch.octave for event in soprano if event.pitch] == [5, 5, 5, 5, 5, 5, 5, 6]
    assert all(event.duration == "1" for event in soprano)
    assert parsed.context.tonic == "C" and parsed.context.mode == "major"


def test_rejects_key_changes_and_unknown_symbols() -> None:
    with pytest.raises(SolfaPDFError, match="one key signature"):
        parse_solfa_text(SOLFA + "key changes: bar 2: d = s\n")
    with pytest.raises(SolfaPDFError, match="Unsupported sol-fa symbol"):
        parse_solfa_text(SOLFA.replace("d':r':m':f'", "x:r':m':f'", 1))


def test_rejects_incomplete_bars_instead_of_shifting_later_measures() -> None:
    incomplete = (
        SOLFA.replace("s':l':t':d''", "s':l':t'")
        .replace("r':m':f':s'", "r':m':f'")
        .replace("t:d':r':m'", "t:d':r'")
        .replace("d,:s,,:d,:d,", "d,:s,,:d,")
    )
    with pytest.raises(SolfaPDFError, match="Use explicit rests"):
        parse_solfa_text(incomplete)


def test_compound_meter_uses_dotted_beat_groups() -> None:
    text = """== Compound scale
key: C major
profile: curwen_la_minor_v1
metre: 6/8
S: d:r:m / f:s:l
"""
    parsed = parse_solfa_text(text)
    events = parsed.score.measures[0].events
    assert len(events) == 6
    assert [event.duration for event in events] == ["1/2"] * 6
    assert parsed.score.measures[0].total_length_f == 3


def test_unicode_octave_marks_are_preserved() -> None:
    text = """== Octaves
key: C major
profile: curwen_la_minor_v1
metre: 4/4
S: d¹:r':m₂:f
"""
    parsed = parse_solfa_text(text)
    octaves = [event.pitch.octave for event in parsed.score.measures[0].events if event.pitch]
    # The digit is a count, as the forward renderer writes it: m₂ is two octaves below.
    assert octaves == [5, 5, 2, 4]


def test_superscript_and_subscript_digits_count_octaves() -> None:
    text = "key: C major\nmetre: 4/4\nS: d²:d³:d₂:d₃\nB: d,,:d''':d'':d,,,\n"
    events = parse_solfa_text(text).score.measures[0].events
    octaves = {part: [e.pitch.octave for e in events if e.part_id == part and e.pitch] for part in ("S", "B")}
    # Bass marks count from the bass-staff doh (C3), soprano from the doh nearest middle C.
    assert octaves == {"S": [6, 7, 2, 1], "B": [1, 6, 5, 0]}


GOLDEN = Path(__file__).resolve().parents[3] / "golden"
GOLDEN_PIECES = json.loads((GOLDEN / "manifest.json").read_text(encoding="utf-8"))["pieces"]
# Structures the v1 reverse parser refuses on purpose (one key, one metre, full bars, no repeats).
UNSUPPORTED = {
    "g05_modulation_c_to_g",
    "g06_pickup_bar",
    "g19_time_change_3_4_to_4_4",
    "g20_repeat_endings",
    "g28_modulation_c_to_f",
    "g30_modulation_c_to_e_flat",
}
# g07 ties a note across a rest, which a sol-fa hold cannot express.
MALFORMED = {"g07_ties_and_rests"}


@pytest.mark.parametrize("ascii_mode", [False, True], ids=["unicode", "ascii"])
@pytest.mark.parametrize("entry", GOLDEN_PIECES, ids=[p["id"] for p in GOLDEN_PIECES])
def test_sol_fa_text_converts_back_to_the_same_staff_notes(entry: dict, ascii_mode: bool) -> None:
    if entry["id"] in MALFORMED:
        pytest.skip("golden file ties a note across a rest")
    score, _ = musicxml_to_score((GOLDEN / entry["musicxml"]).read_bytes(), origin=entry["id"])
    mode = entry["key"][1]
    context = KeyContext(tonic=tonic_for(entry["key"][0], mode).name(), mode=mode, source="user")
    profile = ProfileRegistry().get(entry["profile"])
    conversion = convert_score(score, context, entry["profile"])
    text, _ = render_score_text(score, conversion, profile, ascii_mode=ascii_mode)

    def parse():
        return parse_solfa_text(text, tonic_override=context.tonic, mode_override=mode, profile_override=profile.id)

    if entry["id"] in UNSUPPORTED:
        with pytest.raises(SolfaPDFError):
            parse()
        return

    def notes(s):
        # A tied chain is split differently by sol-fa holds, so compare tied notes by onset and pitch.
        return Counter(
            (e.onset, e.duration if e.tie == "none" else None, e.pitch.step, e.pitch.alter, e.pitch.sounding_midi)
            for m in s.measures
            for e in m.events
            if e.kind == "note" and e.pitch
        )

    assert notes(parse().score) == notes(score)


def test_holds_extend_notes_and_tie_across_bar_lines() -> None:
    text = """== Held notes
key: C major
profile: curwen_la_minor_v1
metre: 4/4
    S: d:-:r:f | -:s:l:t
"""
    parsed = parse_solfa_text(text)
    soprano = [event for measure in parsed.score.measures for event in measure.events]
    assert (soprano[0].duration, soprano[0].tie) == ("2", "none")
    assert soprano[2].tie == "start"
    assert (soprano[3].duration, soprano[3].tie) == ("1", "stop")
    restored, _ = musicxml_to_score(score_to_musicxml(parsed.score), origin="ties.musicxml")
    restored_soprano = [event for measure in restored.measures for event in measure.events]
    assert [event.tie for event in restored_soprano] == [event.tie for event in soprano]


def test_musicxml_export_roundtrips_and_vector_staff_pdf_renders() -> None:
    parsed = parse_solfa_text(SOLFA)
    musicxml = score_to_musicxml(parsed.score)
    restored, _ = musicxml_to_score(musicxml, origin="reverse.musicxml")
    source_events = [event for measure in parsed.score.measures for event in measure.events]
    restored_events = [event for measure in restored.measures for event in measure.events]

    def normalize(events):
        return sorted(
            (
                event.part_id,
                event.onset,
                event.kind,
                (event.pitch.step, event.pitch.alter, event.pitch.octave) if event.pitch else None,
                event.duration,
            )
            for event in events
        )

    assert normalize(restored_events) == normalize(source_events)

    rendered = pdfium.PdfDocument(render_staff_pdf(parsed.score))
    assert len(rendered) == 1
    image = rendered[0].render(scale=1).to_pil()
    assert image.width > 500 and image.height > 350
    assert image.convert("L").getextrema()[0] < 250
    rendered.close()


def test_reverse_cli_writes_musicxml_pdf_and_review_report(tmp_path: Path) -> None:
    source = tmp_path / "solfa.pdf"
    source.write_bytes(make_text_pdf(SOLFA))
    output = tmp_path / "output"
    assert main(["reverse", str(source), "--output-dir", str(output)]) == 0
    musicxml_path = output / "solfa-staff.musicxml"
    pdf_path = output / "solfa-staff.pdf"
    review_path = output / "solfa-reverse-review.json"
    assert musicxml_path.is_file() and pdf_path.is_file() and review_path.is_file()
    score, _ = musicxml_to_score(musicxml_path.read_bytes(), origin=musicxml_path.name)
    assert len(score.measures) == 2
    staff_pdf = pdfium.PdfDocument(pdf_path.read_bytes())
    assert len(staff_pdf) == 1
    staff_pdf.close()
    assert main(["reverse", str(source), "--output-dir", str(output)]) == 2



def test_combined_staff_and_solfa_pdf_draws_both_notations() -> None:
    parsed = parse_solfa_text(SOLFA)
    conversion = convert_score(parsed.score, parsed.context, profile_id=parsed.profile_id)
    profile = ProfileRegistry().get(parsed.profile_id)
    pdf_bytes = render_staff_and_solfa_pdf(parsed.score, conversion, profile)
    document = pdfium.PdfDocument(pdf_bytes)
    try:
        assert len(document) == 1
        page = document[0]
        # Standard PDF fonts map ' to quoteright, which extracts as U+2019.
        text = page.get_textpage().get_text_range().replace("’", "'")
        assert "Tonic Sol-fa" in text
        # The sol-fa carries the movable-doh key line; the staff needs none.
        assert "Doh = C" in text and "Key:" not in text
        staff_only = pdfium.PdfDocument(render_staff_pdf(parsed.score))
        staff_text = staff_only[0].get_textpage().get_text_range()
        staff_only.close()
        assert "Doh" not in staff_text and "Key:" not in staff_text
        # Octave marks are drawn as small raised/lowered digits (d¹, s₂), as on
        # printed sol-fa; read back in ASCII form they match the text layout.
        rows = solfa_rows_from_pdf(pdf_bytes)
        assert rows["S"] == ["d' :r' :m' :f' | s' :l' :t' :d''"]
        assert rows["B"] == ["d, :s,, :d, :m, | d, :s,, :d, :d,"]
        image = page.render(scale=1).to_pil().convert("L")
        assert image.width > 800 and image.getextrema()[0] < 250
    finally:
        document.close()
    plain = pdfium.PdfDocument(render_staff_and_solfa_pdf(parsed.score, conversion, profile, show_octave=False))
    try:
        assert "S: d :r :m :f | s :l :t :d" in plain[0].get_textpage().get_text_range()
    finally:
        plain.close()


def test_combined_pdf_skips_unsupported_meters_and_rejects_empty_result() -> None:
    parsed = parse_solfa_text(SOLFA)
    conversion = convert_score(parsed.score, parsed.context, profile_id=parsed.profile_id)
    profile = ProfileRegistry().get(parsed.profile_id)
    five_four = TimeSignature(numerator=5, denominator=4)
    first, *rest = parsed.score.measures
    mixed = parsed.score.model_copy(
        update={"measures": [first.model_copy(update={"time_signature": five_four}), *rest]}
    )
    assert len(pdfium.PdfDocument(render_staff_and_solfa_pdf(mixed, conversion, profile))) == 1
    unsupported = parsed.score.model_copy(
        update={
            "measures": [
                measure.model_copy(update={"time_signature": five_four}) for measure in parsed.score.measures
            ]
        }
    )
    with pytest.raises(ValueError, match="supported meter"):
        render_staff_and_solfa_pdf(unsupported, conversion, profile)


@pytest.mark.parametrize(
    "header, tonic, mode",
    [("Doh = F", "F", "major"), ("Doh is Bb major", "Bb", "major"), ("Doh = C (A minor)", "A", "minor"),
     ("doh = Eb", "Eb", "major")],
)
def test_doh_header_sets_the_key(header: str, tonic: str, mode: str) -> None:
    parsed = parse_solfa_text(f"{header}\nmetre: 4/4\nS: d:r:m:f\n")
    assert (parsed.context.tonic, parsed.context.mode) == (tonic, mode)
    first = parsed.score.measures[0].events[0].pitch
    doh = {"F": "F", "Bb": "B", "A": "C", "Eb": "E"}[tonic]
    assert first is not None and first.step == doh
