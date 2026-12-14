"""Golden-corpus accuracy check of the printed sheets.

Every golden piece is printed and then read back the way a singer would: the
sol-fa sheet goes through the sol-fa PDF reader and must give the same notes,
and on the staff the height of every drawn head must name the right pitch and
the printed values must add up to each note's length.
"""

from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from solfa_omr.sheet import LAYOUTS, glyphs, render_sheet_pdf, staff
from solfa_omr.sheet.bars import build_bars, ordered_parts
from solfa_omr.sheet.canvas import Canvas
from solfa_omr.sheet.solfa import voice_cells
from solfa_omr.tonic_layout import parse_tonic_pdf

from music_engine.importers.musicxml import musicxml_to_score
from music_engine.models.score import KeyContext, LyricVerse, Marking, NormalizedScore
from music_engine.render.text import results_by_event
from music_engine.solfa.convert import convert_score
from music_engine.solfa.profiles import ProfileRegistry
from music_engine.theory.keys import tonic_for

GOLDEN = Path(__file__).resolve().parents[3] / "golden"
SAMPLES = Path(__file__).resolve().parents[3] / "test"
PIECES = json.loads((GOLDEN / "manifest.json").read_text(encoding="utf-8"))["pieces"]
by_id = pytest.mark.parametrize("entry", PIECES, ids=[p["id"] for p in PIECES])
STEPS = "CDEFGAB"


def _load(entry: dict):
    score, _ = musicxml_to_score((GOLDEN / entry["musicxml"]).read_bytes(), origin=entry["id"])
    mode = entry["key"][1]
    context = KeyContext(tonic=tonic_for(entry["key"][0], mode).name(), mode=mode, source="user")
    conversion = convert_score(score, context, entry["profile"])
    return score, conversion, ProfileRegistry().get(entry["profile"])


def _text(pdf: bytes) -> str:
    document = pdfium.PdfDocument(pdf)
    try:
        return "\n".join(page.get_textpage().get_text_range() for page in document)
    finally:
        document.close()


def _sung(score: NormalizedScore) -> dict[str, list[tuple[Fraction, Fraction, int]]]:
    """Voice -> (onset, length, sounding pitch), tied notes joined into one."""
    voices: dict[str, list[tuple[Fraction, Fraction, int]]] = {}
    for part in score.parts:
        notes: list[tuple[Fraction, Fraction, int]] = []
        events = (e for m in score.measures for e in m.events if e.part_id == part.part_id and e.pitch)
        for event in sorted(events, key=lambda e: e.onset_f):
            assert event.pitch is not None
            here = (event.onset_f, event.duration_f, event.pitch.sounding_midi)
            if event.tie in ("stop", "continue") and notes and notes[-1][0] + notes[-1][1] == here[0]:
                notes[-1] = (notes[-1][0], notes[-1][1] + here[1], notes[-1][2])
            else:
                notes.append(here)
        voices[part.voice_role] = notes
    return voices


@by_id
@pytest.mark.parametrize("layout", LAYOUTS)
def test_every_piece_prints_in_every_layout(entry: dict, layout: str) -> None:
    score, conversion, profile = _load(entry)
    pdf = render_sheet_pdf(score, conversion, profile, layout, title="A title")
    text = _text(pdf)
    assert (score.movement_title or "A title") in text
    assert ("Doh =" in text) == (layout != "staff")


@by_id
def test_sol_fa_sheet_reads_back_as_the_score(entry: dict) -> None:
    score, conversion, profile = _load(entry)
    meters = {(m.time_signature.numerator, m.time_signature.denominator) for m in score.measures if m.time_signature}
    if [p.voice_role for p in ordered_parts(score)] != ["S", "A", "T", "B"]:
        pytest.skip("the reader needs the four voices")
    if conversion.key_changes or len(meters) > 1:
        pytest.skip("the reader takes one key and one meter per sheet")
    if entry["key"][1] == "minor" and profile.minor_basis == "doh":
        pytest.skip("doh-based minor prints plain degree letters; the mode gives the lowered notes")
    read, _context, findings = parse_tonic_pdf(
        render_sheet_pdf(score, conversion, profile, "solfa", title="x"), source_name="sheet.pdf"
    )
    assert not [f for f in findings if f.severity == "error"]
    expected, got = _sung(score), _sung(read)
    for voice, notes in expected.items():
        assert [(on, length, pitch % 12) for on, length, pitch in got[voice]] == [
            (on, length, pitch % 12) for on, length, pitch in notes
        ], f"{voice} differs"


@by_id
def test_staff_heads_stand_at_the_right_height(entry: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    score, _, _ = _load(entry)
    heads: list[tuple[float, float]] = []
    long_lines: list[float] = []
    real_line = Canvas.line
    monkeypatch.setattr(glyphs, "note_head", lambda canvas, x, y, s, kind: heads.append((x, y)))

    def line(self: Canvas, x0: float, y0: float, x1: float, y1: float, width: float = 0.6) -> None:
        if y0 == y1 and width == 0.5 and x1 - x0 > 60:
            long_lines.append(y0)
        real_line(self, x0, y0, x1, y1, width)

    monkeypatch.setattr(Canvas, "line", line)
    render_sheet_pdf(score, None, None, "staff", title="x")
    # Lines come in fives, bottom first; which clef each staff has follows the part order.
    staves = staff.group_staves(ordered_parts(score), build_bars(score))
    bottoms = long_lines[::5]
    assert len(long_lines) % 5 == 0 and len(bottoms) % len(staves) == 0
    got: dict[str, int] = {}
    for _x, y in heads:
        # A head belongs to a staff it was drawn for; count each reading on its nearest staff.
        index = min(range(len(bottoms)), key=lambda i: abs(y - bottoms[i] - 2 * staff.SPACE))
        degree = (y - bottoms[index]) / (staff.SPACE / 2)
        assert abs(degree - round(degree)) < 0.01
        number = round(degree) + staves[index % len(staves)].lowest_line
        name = f"{STEPS[number % 7]}{number // 7}"
        got[name] = got.get(name, 0) + 1
    expected: dict[str, int] = {}
    for measure in score.measures:
        for event in measure.events:
            if event.pitch is not None:
                name = f"{event.pitch.step}{event.pitch.octave + event.pitch.sounding_octave_shift}"
                expected[name] = expected.get(name, 0) + 1
    assert set(got) == set(expected)
    assert all(got[name] >= count for name, count in expected.items())  # tied links add heads


@by_id
def test_printed_values_add_up(entry: dict) -> None:
    score, _, _ = _load(entry)
    bars = build_bars(score)
    for group in staff.group_staves(ordered_parts(score), bars):
        for bar in bars:
            lengths: dict[str, Fraction] = {}
            for note in staff.staff_notes(group, bar):
                lengths[note.event.event_id] = lengths.get(note.event.event_id, Fraction(0)) + note.length
            for part in group.parts:
                for event in bar.voices[part.part_id]:
                    assert lengths[event.event_id] == event.duration_f


def _satb(entry_id: str = "g01_c_major_scale_satb"):
    entry = next(p for p in PIECES if p["id"].startswith(entry_id[:3]))
    return _load(entry)


def test_words_verses_and_markings_are_printed() -> None:
    score, conversion, profile = _satb()
    soprano = score.parts[0].part_id
    sung = [e for e in score.measures[0].events if e.part_id == soprano and e.kind == "note"]
    sung[0].lyric, sung[0].lyric_syllabic = "ɔbɛn", "single"
    sung[0].more_lyrics = [LyricVerse(verse=2, text="second")]
    score.measures[0].markings = [
        Marking(kind="segno", value="segno"),
        Marking(kind="dynamic", value="mf", offset="1"),
        Marking(kind="jump", value="dalsegno", text="(go to #)", offset="2"),
    ]
    for layout in LAYOUTS:
        text = _text(render_sheet_pdf(score, conversion, profile, layout)).replace(" ", "")
        for wanted in ("ɔbɛn", "second", "mf", "D.S.", "Segno"):
            assert wanted in text, f"{wanted} missing from {layout}"
        assert "#" not in text


def test_bass_words_get_their_own_line_only_when_they_differ() -> None:
    score, conversion, profile = _satb()
    roles = {part.voice_role: part.part_id for part in score.parts}

    def first(voice: str):
        return next(e for e in score.measures[0].events if e.part_id == roles[voice] and e.kind == "note")

    first("S").lyric = first("B").lyric = "Amen"
    assert _text(render_sheet_pdf(score, conversion, profile, "solfa")).count("Amen") == 1
    first("B").lyric = "Osee"
    text = _text(render_sheet_pdf(score, conversion, profile, "solfa"))
    assert text.count("Amen") == 1 and text.count("Osee") == 1


def test_holds_are_dashes_in_compound_time() -> None:
    """A crotchet in 6/8 prints ``d :-``, never the note twice."""
    score, conversion, profile = _satb("g09")
    bar = build_bars(score)[0]
    part = score.parts[0].part_id
    first, second = bar.voices[part][:2]
    first.duration = "1"
    score.measures[0].events.remove(second)
    from music_engine.render.text import render_score_text

    text, _ = render_score_text(score, conversion, profile, ascii_mode=True)
    row = next(line for line in text.splitlines() if line.startswith("S:"))
    assert row.startswith("S: | d' : - : m'")
    assert ":-" in _text(render_sheet_pdf(score, conversion, profile, "solfa")).replace(" ", "")


def test_a_held_note_in_tied_pieces_prints_one_dash_a_pulse() -> None:
    score, conversion, _ = _satb()
    bar = build_bars(score)[0]
    part = score.parts[0].part_id
    first, second, third = bar.voices[part][:3]
    first.duration, first.tie = "1/2", "start"
    second.onset, second.duration, second.tie = "1/2", "5/4", "continue"
    third.onset, third.duration, third.tie = "7/4", "5/4", "stop"
    cells = voice_cells(build_bars(score)[0], part, results_by_event(conversion))
    assert [(str(cell.place), cell.text) for cell in cells[:3]] == [("0", cells[0].text), ("1", "-"), ("2", "-")]


def test_combined_sheet_names_the_voices_and_drops_the_file_ending() -> None:
    score, conversion, profile = _satb()
    score.movement_title = None
    text = _text(render_sheet_pdf(score, conversion, profile, "both", title="Okura me mu.pdf"))
    assert "Okura me mu" in text and ".pdf" not in text
    assert all(letter in text.split() for letter in "SATB")


def test_sol_fa_layout_needs_a_conversion() -> None:
    score, _, _ = _satb()
    with pytest.raises(ValueError, match="conversion"):
        render_sheet_pdf(score, None, None, "solfa")
    with pytest.raises(ValueError, match="at least one part"):
        render_sheet_pdf(NormalizedScore(), None, None, "staff")


@pytest.mark.parametrize("name", ["Okura me mu (tonic).pdf", "tonic 1.pdf", "MIDA AKPE (tonic).pdf"])
def test_printed_sample_sheets_survive_a_round_trip(name: str) -> None:
    path = SAMPLES / name
    if not path.exists():
        pytest.skip("sample sheet not present (test/*.pdf is not committed)")
    score, context, _ = parse_tonic_pdf(path.read_bytes(), source_name=name)
    conversion = convert_score(score, context, "curwen_la_minor_v1")
    profile = ProfileRegistry().get("curwen_la_minor_v1")
    read, again, _ = parse_tonic_pdf(render_sheet_pdf(score, conversion, profile, "solfa"), source_name=name)
    assert again.tonic == context.tonic
    assert _sung(read) == _sung(score)


@pytest.mark.parametrize("font", ["Times-Roman", "Times-Bold", "Times-BoldItalic", "Helvetica"])
def test_every_letter_offered_for_typing_is_printed_as_itself(font: str) -> None:
    # The letters of apps/web/shell.js (LETTERS_GH), small and capital.
    letters = "ɛɔŋɖƒɣʋƐƆŊƉƑƔƲ"
    canvas = Canvas(400, 100)
    canvas.new_page()
    canvas.text(20, 50, "a".join(letters), font, 12)
    read = pdfium.PdfDocument(canvas.to_pdf())[0].get_textpage().get_text_range()
    assert "".join(read.split()) == "a".join(letters)
