"""Printed sol-fa read from a picture. The pages are drawn here: no hymn book is kept in the repository."""

from __future__ import annotations

import io

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont
from solfa_omr.from_score import song_from_score
from solfa_omr.scan import parse_scan, parse_solfa_sheet, reader
from solfa_omr.scan.letters import _INDEX, PAD, Reading, _candidates, _dotted, _places
from solfa_omr.scan.page import BarBox, Page, System
from solfa_omr.scan.reader import _Bar, _metre, key_in, time_in
from solfa_omr.tonic_layout import TonicKeyError, TonicScanError

# Two lines of music; "(" and ")" are the ends of a line drawn under the notes.
LINES = [
    {"S": ["d:r:m", "(s:f):m", "r:-:r", "m:-:-"], "A": ["d:d:d", "(m:r):d", "d:-:d", "d:-:-"],
     "T": ["m:f:s", "s:s:s", "s:-:f", "s:-:-"], "B": ["d:d:d", "d:d:d", "s:-:s", "d:-:-"]},
    {"S": ["m:m:f", "s:-:s", "f:m:r", "d:-:-"], "A": ["d:d:d", "d:-:d", "d:d:d", "d:-:-"],
     "T": ["s:s:l", "s:-:m", "l:s:f", "m:-:-"], "B": ["d:d:f", "(m:-:d)", "f:s:s", "d:-:-"]},
]


def _sheet(lines: list[dict[str, list[str]]] = LINES, shade: bool = True, words: bool = False) -> bytes:
    page = Image.new("L", (1800, 1300), 255)
    draw = ImageDraw.Draw(page)
    font = ImageFont.load_default(size=40)
    for number, line in enumerate(lines):
        top, left, width, tall = 250 + number * 420, 150, 370, 283 if words else 225
        for edge in range(5):
            draw.line([(left + edge * width, top), (left + edge * width, top + tall)], fill=0, width=5)
        for row, voice in enumerate("SATB"):
            foot = top + 34 + 58 * (row + (words and row > 1))
            if words and row == 1:
                for edge in range(4):
                    draw.text((left + edge * width + 30, foot + 58), "Onyame ne hene", font=font, fill=0, anchor="ls")
            for bar, text in enumerate(line[voice]):
                start = None
                for pulse, cell in enumerate(text.split(":")):
                    x = left + bar * width + 35 + pulse * 110
                    if pulse:
                        draw.text((x - 18, foot), ":", font=font, fill=0, anchor="ls")
                    note = cell.strip("()")
                    draw.text((x, foot), note, font=font, fill=0, anchor="ls")
                    start = x if cell.startswith("(") else start
                    if cell.endswith(")"):
                        draw.line([(start, foot + 8), (x + 24, foot + 8)], fill=0, width=4)
    grey = np.asarray(page, np.float32)
    if shade:  # a photo: darker to one side
        grey = grey * np.linspace(1.0, 0.7, grey.shape[1])[None]
    out = io.BytesIO()
    Image.fromarray(grey.astype(np.uint8)).save(out, "PNG")
    return out.getvalue()


@pytest.fixture(scope="module")
def song():
    score, context, findings = parse_scan(_sheet(), source_name="drawn", is_pdf=False, tonic="G", mode="major")
    return song_from_score(score, context, "curwen_la_minor_v1").song, context, findings


def _cells(song, voice: str) -> list[str]:
    return [":".join(bar.cells[voice]) for bar in song.bars]


def test_a_drawn_sheet_is_read_note_for_note(song) -> None:
    made, context, _ = song
    assert (made.beats, made.beat_type, made.pickup, context.tonic) == (3, 4, 0, "G")
    for voice in "SATB":
        expected = [text.replace("(", "").replace(")", "") for line in LINES for text in line[voice]]
        assert [text.replace("(", "").replace(")", "") for text in _cells(made, voice)] == expected


def test_every_bar_knows_its_place_on_the_sheet(song) -> None:
    made, _, _ = song
    for number, bar in enumerate(made.bars):
        (place,) = bar.sheet
        left, top = 150 + 370 * (number % 4), 250 + 420 * (number // 4)  # as the page was drawn
        assert place.page == 1
        assert abs(place.left * 1800 - left) < 25 and abs(place.right * 1800 - left - 370) < 25
        assert abs(place.top * 1300 - top) < 30 and abs(place.bottom * 1300 - top - 225) < 30


def test_a_place_found_on_a_straightened_page_is_turned_back() -> None:
    paper = np.ones((1000, 800))
    box = BarBox(100.0, 300.0, np.array([400.0, 458.0, 516.0, 574.0]), 0.0)
    page = Page(paper, paper < 0, np.zeros((0, 2)), [])
    straight = page.place(1, box)
    page.tilt = 5.0  # the page had been turned by 5 degrees before it was read
    turned = page.place(1, box)
    assert straight is not None and turned is not None
    assert turned.right - turned.left > straight.right - straight.left  # the box around a leaning bar
    # Turned as the page was, the middle of the place on the photo is the middle of the bar that was read.
    middle = [((p.left + p.right) * 400, (p.top + p.bottom) * 500) for p in (straight, turned)]
    assert abs(middle[0][1] - middle[1][1]) > 15
    again = cv2.getRotationMatrix2D((400, 500), 5.0, 1) @ np.array([*middle[1], 1])
    assert np.allclose(again, middle[0], atol=1)


def test_a_line_under_notes_is_a_slur(song) -> None:
    made, _, _ = song
    assert _cells(made, "S")[1] == "(s:f):m" and _cells(made, "A")[1] == "(m:r):d"
    assert _cells(made, "B")[5] == "(m:-:d)"
    assert sum("(" in text for voice in "SATB" for text in _cells(made, voice)) == 3


def test_a_sheet_without_a_key_asks_for_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reader, "_printed_text", lambda picture, layout=6: "")
    with pytest.raises(TonicKeyError):
        parse_scan(_sheet(), source_name="drawn", is_pdf=False)


def test_only_the_first_of_two_tunes_is_read_and_the_other_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    left = iter(["Doh = G", "Doh = E Flat"])
    monkeypatch.setattr(reader, "_heading", lambda page, system, above: next(left))
    score, context, findings = parse_scan(_sheet(), source_name="drawn", is_pdf=False)
    assert len(score.measures) == 4 and context.tonic == "G"
    assert "R_SCAN_MORE_TUNES" in {finding.code for finding in findings}


def test_a_picture_without_sol_fa_is_refused() -> None:
    blank = io.BytesIO()
    Image.new("L", (900, 1200), 240).save(blank, "PNG")
    with pytest.raises(TonicScanError):
        parse_solfa_sheet(blank.getvalue(), source_name="blank", is_pdf=False)


@pytest.mark.parametrize(
    ("text", "key"),
    [("FROGMORE.\nDoh = E Flat", "Eb"), ("Doh =F", "F"), ("Doh = A    9.8.9.8.D.", "A"), ("Doh—B♭", "Bb"),
     ("Doh = G 4.4.8.D.", "G"), ("Onyame ne hene", None), ("Doh = Frank", None),
     ("Doh ::: E Flat", "Eb"), ("Key G  7.6.7.6.", "G"), ("KEY: B flat", "Bb"), ("Key of F#", "F#"), ("Do a di", None),
     ("Dch=B Faz 8.7", "Bb"), ("Deh = E Flac", "Eb"), ("DOM =G", "G"), ("Coh =F 8.7", "F"), ("Doh =: & Flat", "Eb"),
     ("Doh = & Flat", "Eb"), ("Doh = F Flat", "Eb"),
     ("Da Emmanuel", None)],
)
def test_the_key_line(text: str, key: str | None) -> None:
    found, minor = key_in(text)
    assert (found.name() if found else None) == key and not minor


def test_an_unclear_key_is_taken_by_most_readings_and_listed_for_checking(monkeypatch: pytest.MonkeyPatch) -> None:
    words = iter(["Doh = E Faz", "Dch=B Fiz", "Deh = B Flt", "", "", ""])
    monkeypatch.setattr(reader, "_printed_text", lambda picture, layout=6: next(words, ""))
    _, context, findings = parse_scan(_sheet(LINES[:1]), source_name="drawn", is_pdf=False)
    assert context.tonic == "Bb"
    assert "R_SCAN_KEY_UNSURE" in {finding.code for finding in findings}


def test_lah_names_a_minor_key() -> None:
    found, minor = key_in("Lah = E")
    assert found is not None and found.name() == "G" and minor


def test_the_band_over_a_sloping_line_is_level_and_ends_at_the_music() -> None:
    paper = np.ones((600, 1000), np.float32)
    for x in range(100, 900):  # a line of print over music that climbs to the right
        paper[int(400 - 0.1 * x) : int(400 - 0.1 * x) + 6, x] = 0
    feet = np.array([460, 518, 576, 634])
    bars = [BarBox(left, left + 200, feet - 0.1 * (left + 100), -0.1) for left in (100, 400, 700)]
    band = reader._band(Page(paper, paper < 0.5, np.zeros((0, 2)), []), System(330, 640, bars), 200)
    rows = np.nonzero((band[:, 100:900] < 128).sum(1) > 400)[0]
    assert rows.size and rows[-1] - rows[0] < 9


def _columns(text: str) -> np.ndarray:
    """What the network would give for a clearly printed ``text``."""
    from solfa_omr.scan.letters import _INDEX

    columns = np.full((4 * len(text) + 2, len(_INDEX) + 1), 1e-4)
    columns[:, 0] = 0.99
    for number, letter in enumerate(text):
        columns[4 * number + 2, 0], columns[4 * number + 2, _INDEX[letter]] = 1e-4, 0.99
    return columns


def test_only_possible_sol_fa_is_offered_and_each_letter_is_placed() -> None:
    columns = _columns("d:r1.m")
    assert _candidates(columns)[0][0] == "d:r1.m"
    assert _places(columns, "d:r1.m") == tuple(4 * n + 2 for n in range(6))
    assert all("dr" not in text for text, _ in _candidates(_columns("dr")))


def test_a_bar_is_doubted_when_a_voice_is_unsure_or_out_of_step() -> None:
    sure = Reading("d:r:m", 0.99)
    assert reader._doubts([sure] * 4) == set()
    assert reader._doubts([sure, sure, Reading("d:r", 0.99), sure]) == {"T"}
    assert reader._doubts([Reading("d:r:m", 0.6), sure, sure, sure]) == {"S"}


@pytest.mark.parametrize(
    ("lengths", "printed", "time"),
    [([1, 4, 4, 4, 3], None, (4, 4)), ([3, 3, 3], None, (3, 4)), ([2, 2, 2], None, (2, 4)), ([6, 6, 6], None, (6, 8)),
     ([6, 6], (6, 4), (6, 4)), ([4, 4], (3, 4), (4, 4)), ([1, 1, 1, 4, 4], None, (4, 4)), ([5, 5, 5], None, (5, 4))],
)
def test_the_time_is_told_from_the_beats(
    lengths: list[int], printed: tuple[int, int] | None, time: tuple[int, int]
) -> None:
    assert _metre([_Bar({}, length, None) for length in lengths], printed) == time


def test_a_printed_time_is_not_a_verse_metre() -> None:
    assert time_in("Doh = F   6/8") == (6, 8)
    assert time_in("Doh = F  8.7.8.7.") is None and time_in("12/4/1965") is None


def test_a_crooked_photo_is_turned_straight() -> None:
    with Image.open(io.BytesIO(_sheet())) as sheet:
        crooked = io.BytesIO()
        sheet.rotate(-4, fillcolor=230, expand=True).save(crooked, "PNG")
    score, context, _ = parse_scan(crooked.getvalue(), source_name="photo", is_pdf=False, tonic="G", mode="major")
    made = song_from_score(score, context, "curwen_la_minor_v1").song
    assert len(made.bars) == 8 and _cells(made, "S")[0] == "d:r:m" and _cells(made, "B")[7] == "d:-:-"


@pytest.mark.parametrize(("least", "refused"), [(0.5, False), (0.1, True)])
def test_hard_print_is_read_with_checks_and_only_other_print_is_refused(
    monkeypatch: pytest.MonkeyPatch, least: float, refused: bool
) -> None:
    clear = reader.read_page

    def dim(pages, usual=None):
        return [
            [[Reading(one.text, least, one.columns) for one in bar] for bar in line] for line in clear(pages, usual)
        ]

    monkeypatch.setattr(reader, "read_page", dim)
    if refused:
        with pytest.raises(TonicScanError):
            parse_scan(_sheet(), source_name="drawn", is_pdf=False, tonic="G", mode="major")
        return
    score, _, findings = parse_scan(_sheet(), source_name="drawn", is_pdf=False, tonic="G", mode="major")
    assert len(score.measures) == 8
    assert sum(finding.code == "R_SCAN_UNSURE" for finding in findings) == 8


def test_words_between_alto_and_tenor_are_not_taken_for_a_voice() -> None:
    score, context, _ = parse_scan(_sheet(words=True), source_name="drawn", is_pdf=False, tonic="G", mode="major")
    made = song_from_score(score, context, "curwen_la_minor_v1").song
    for voice in "SATB":
        expected = [text.replace("(", "").replace(")", "") for line in LINES for text in line[voice]]
        assert [text.replace("(", "").replace(")", "") for text in _cells(made, voice)] == expected


@pytest.mark.parametrize(("upper", "likelier"), [(None, "."), (0, ":"), (170, None)])
def test_one_dot_or_two_is_settled_by_the_ink(upper: int | None, likelier: str | None) -> None:
    strip = np.full((48, 80), 255, np.uint8)
    strip[25:30, 40:45] = 0
    if upper is not None:  # 170: the other dot is worn faint
        strip[13:18, 40:45] = upper
    score = np.zeros((40 + 2 * PAD, len(_INDEX) + 1))
    score[:, 0] = 1.0
    sure = "." if likelier == ":" else ":"
    score[15 + PAD, [0, _INDEX[sure]]] = 0.02, 0.98  # named a little before the mark, and wrongly
    point, colon = _dotted(strip, score)[15 + PAD, [_INDEX["."], _INDEX[":"]]]
    assert (point < colon) if likelier is None else ((point > colon) == (likelier == "."))


def test_a_dot_at_the_foot_is_no_dash() -> None:
    score = np.zeros((40 + 2 * PAD, len(_INDEX) + 1))
    score[21 + PAD, _INDEX["-"]] = 0.8
    dot, dash = (np.full((48, 80), 255, np.uint8) for _ in range(2))
    dot[25:30, 40:45] = 0
    dash[17:21, 38:48] = 0
    assert _dotted(dot, score)[21 + PAD, _INDEX["-"]] < 0.1 and _dotted(dash, score)[21 + PAD, _INDEX["-"]] == 0.8
