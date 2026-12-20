"""Words of a staff sheet, taken from the PDF's own text.

A PDF made by a notation program holds its words as text with exact places.
That is far more reliable than recognising them from the picture, above all for
Ghanaian languages. The recogniser's layout numbers say where each staff and
note is on the page; each syllable goes to the note it is printed under.

Old fonts for Ghanaian languages draw ɛ and ɔ in place of x and q, not all in
the same way round, so the letter is settled by the shape that is printed.
"""

from __future__ import annotations

import ctypes
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, cast
from xml.etree import ElementTree as ET

import numpy as np

from music_engine.models.findings import VerificationFinding
from music_engine.models.score import LyricVerse, MusicEvent, SheetPlace
from solfa_omr.tonic_layout import (
    Glyph,
    Syllable,
    TextLine,
    _marks_spans,
    _place_line,
    _syllables,
    _text_lines,
    header_credits,
)

if TYPE_CHECKING:
    from solfa_omr.scan.page import Page

_STAFF_HEIGHT = 40.0  # tenths, by definition in MusicXML
_SAME_COLUMN = 8.0  # tenths: notes struck together
_ABOVE_STAFF = 12.0  # tenths a words line may climb into the staff it belongs to
_ROOM = 12.0  # points between the middles of two syllables of one line
_SHAPES = {"x", "X", "q", "Q"}
_READ_WIDTH = 2000  # pixels a picture is first brought to, to see how large its words are
_LETTER = 18.0  # pixels: how tall a small letter must be for the reader of words
_POINTS_WIDE = 595.0  # a page is taken to be this wide, as the PDFs are
_WORTH = 0.6  # the words read must be at least this share of those the recogniser found


# --------------------------------------------------------------------------- the page's text


def _font_name(raw: Any, textpage: Any, index: int) -> str:
    buffer = ctypes.create_string_buffer(256)
    flags = ctypes.c_int()
    raw.FPDFText_GetFontInfo(textpage.raw, index, buffer, 256, flags)
    return buffer.value.decode("utf-8", "replace")


def _open_side(image: Any, box: tuple[int, int, int, int]) -> str | None:
    """ "ɛ" or "ɔ" when the printed letter is open to one side, else None."""
    crop = image.crop(box)
    width, height = crop.size
    if width < 8 or height < 8:
        return None
    pixels = crop.load()
    # Away from the middle arm of ɛ and from the curved top and bottom.
    bands = [*range(int(height * 0.28), int(height * 0.42)), *range(int(height * 0.60), int(height * 0.74))]
    left = sum(pixels[x, y] < 128 for y in bands for x in range(width // 2))
    right = sum(pixels[x, y] < 128 for y in bands for x in range(width - width // 2, width))
    if left + right == 0:
        return None
    share = left / (left + right)
    return "ɛ" if share > 0.8 else "ɔ" if share < 0.2 else None


def _page_text(page: Any) -> list[Glyph]:
    """The page's letters without the music symbols, as printed."""
    import pypdfium2.raw as raw

    textpage = page.get_textpage()
    found: list[tuple[str, Glyph]] = []
    by_font: dict[str, Counter[bool]] = defaultdict(Counter)
    spaced = False
    for index in range(textpage.count_chars()):
        text = textpage.get_text_range(index, 1)
        if not text.strip():
            spaced = spaced or text == " "
            continue
        if text in "￾￿" or text < " ":  # no letter, and not allowed in MusicXML
            continue
        left, bottom, right, top = textpage.get_charbox(index)
        if right <= left and top <= bottom:
            continue
        font = _font_name(raw, textpage, index)
        by_font[font]["a" <= text.lower() <= "z"] += 1
        if not "\ue000" <= text <= "\uf8ff":
            found.append((font, Glyph(text, left, right, bottom, top, space_before=spaced)))
        spaced = False
    # Music fonts put notes and stems on ordinary characters; few are letters.
    wordy = {font for font, counts in by_font.items() if counts[True] > counts[False]}
    letters: list[tuple[str, Glyph]] = []
    printed: dict[str, list[Glyph]] = defaultdict(list)
    for font, glyph in found:
        if font not in wordy:
            continue
        # Bold print is sometimes made by printing a letter or a word twice.
        if any(abs(g.x0 - glyph.x0) < 0.8 and abs(g.bottom - glyph.bottom) < 0.8 for g in printed[glyph.text]):
            continue
        printed[glyph.text].append(glyph)
        letters.append((font, glyph))
    _settle_shapes(page, letters)
    return [glyph for _font, glyph in letters]


def _settle_shapes(page: Any, letters: list[tuple[str, Glyph]]) -> None:
    asked: dict[tuple[str, str], list[Glyph]] = defaultdict(list)
    for font, glyph in letters:
        if glyph.text in _SHAPES:
            asked[font, glyph.text].append(glyph)
    if not asked:
        return
    scale = 8.0
    height = page.get_height()
    image = page.render(scale=scale).to_pil().convert("L")
    settled: dict[tuple[str, str], str] = {}
    for (font, letter), glyphs in asked.items():
        votes: Counter[str | None] = Counter()
        for glyph in glyphs[:15]:
            votes[
                _open_side(
                    image,
                    (
                        int(glyph.x0 * scale), int((height - glyph.top) * scale),
                        int(glyph.x1 * scale) + 1, int((height - glyph.bottom) * scale) + 1,
                    ),
                )
            ] += 1
        shape = votes.most_common(1)[0][0]
        if shape is not None:
            settled[font, letter] = shape
    for (font, letter), glyphs in asked.items():
        shape = settled.get((font, letter))
        if shape is None:
            # Print over the letter can hide its shape. If the font's other letter is
            # one of the two, this one is the other; the capital Ɔ sits on Q in all.
            others = {other: found for (name, other), found in settled.items() if name == font}
            if not others:
                continue
            partner = others.get("q" if letter == "x" else "x")
            shape = {"Q": "ɔ", "X": "ɛ"}.get(letter) or {"ɛ": "ɔ", "ɔ": "ɛ"}.get(partner or "")
        if shape is not None:
            for glyph in glyphs:
                glyph.text = {"ɛ": "Ɛ", "ɔ": "Ɔ"}[shape] if letter.isupper() else shape


# --------------------------------------------------------------------------- the page's staves


@dataclass(eq=False)
class _Struck:
    """A struck note as ``_place_line`` sees it."""

    onset: str
    note: ET.Element
    lyric: str | None = None
    lyric_syllabic: str | None = None
    more_lyrics: list[LyricVerse] = field(default_factory=list)


@dataclass
class _Staff:
    top: float  # tenths from the top of the page
    # (centre, note) per moment: the top voice's note, and the lowest one.
    columns: list[tuple[float, _Struck]] = field(default_factory=list)
    lowest: list[tuple[float, _Struck]] = field(default_factory=list)


@dataclass
class _System:
    page: int
    staves: list[_Staff]
    bars: list[tuple[float, float]] = field(default_factory=list)  # left and right edge, in tenths


def _float(element: ET.Element | None, path: str, default: float = 0.0) -> float:
    try:
        return float((element.findtext(path) if element is not None else None) or default)
    except ValueError:
        return default


_STEPS = {"C": 0, "D": 1, "E": 2, "F": 3, "G": 4, "A": 5, "B": 6}


def _height(note: ET.Element) -> int:
    return int(_float(note, "pitch/octave")) * 7 + _STEPS.get(note.findtext("pitch/step") or "C", 0)


def _is_struck(note: ET.Element) -> bool:
    if note.find("pitch") is None or note.find("grace") is not None:
        return False
    ties = {tie.get("type") for tie in (*note.findall("tie"), *note.findall("notations/tied"))}
    return "stop" not in ties


def _systems(root: ET.Element) -> list[_System]:
    """Where the recogniser found each staff and struck note.

    Its page margins are nominal: places count from the edge of the page."""
    parts = root.findall("part")
    count = max((len(part.findall("measure")) for part in parts), default=0)
    systems: list[_System] = []
    staff_gap: dict[tuple[int, int], float] = {}
    left = 0.0
    page = 0
    staves_of = [
        max([int(_float(a, "staves", 1)) for a in part.findall("measure/attributes")] or [1]) for part in parts
    ]
    for index in range(count):
        measures = [m[index] if index < len(m := part.findall("measure")) else None for part in parts]
        lead = measures[0]
        prints = lead.findall("print") if lead is not None else []
        new_page = any(p.get("new-page") == "yes" for p in prints)
        if index == 0 or new_page or any(p.get("new-system") == "yes" for p in prints):
            page += 1 if new_page and index else 0
            layout = next((p for p in prints if p.find("system-layout") is not None), None)
            left = _float(layout, "system-layout/system-margins/left-margin")
            if index == 0 or new_page or not systems:
                top = _float(layout, "system-layout/top-system-distance")
            else:
                top = systems[-1].staves[-1].top + _STAFF_HEIGHT + _float(layout, "system-layout/system-distance")
            staves: list[_Staff] = []
            for number, measure in enumerate(measures):
                for printed in measure.findall("print") if measure is not None else []:
                    for gap in printed.findall("staff-layout"):
                        staff_gap[number, int(gap.get("number") or 1)] = _float(gap, "staff-distance")
                for staff in range(1, staves_of[number] + 1):
                    if staves:
                        top += _STAFF_HEIGHT + staff_gap.get((number, staff), 0.0)
                    staves.append(_Staff(top))
            systems.append(_System(page, staves))
        offset = 0
        for number, measure in enumerate(measures):
            if measure is not None:
                _read_notes(measure, systems[-1].staves[offset : offset + staves_of[number]], left, index)
            offset += staves_of[number]
        width = max((float(m.get("width") or 0) for m in measures if m is not None), default=0.0)
        systems[-1].bars.append((left, left + width))
        left += width
    return systems


def bar_places(root: ET.Element) -> list[SheetPlace | None]:
    """Where each bar stands on the sheet, from the recogniser's own measurements."""
    layout = root.find("defaults/page-layout")
    width, height = (
        _float(layout, size) - sum(_float(layout, f"page-margins/{side}-margin") for side in sides)
        for size, sides in (("page-width", ("left", "right")), ("page-height", ("top", "bottom")))
    )
    if width <= 0 or height <= 0:
        return []
    return [
        SheetPlace.of(
            system.page + 1, left / width, (system.staves[0].top - _STAFF_HEIGHT / 2) / height,
            right / width, (system.staves[-1].top + 1.5 * _STAFF_HEIGHT) / height,
        )
        for system in _systems(root) for left, right in system.bars
    ]


def _read_notes(measure: ET.Element, staves: list[_Staff], left: float, bar: int) -> None:
    """Add the bar's struck notes to its staves, by moment."""
    found: list[list[tuple[float, tuple[int, int], _Struck]]] = [[] for _ in staves]
    chords: list[list[ET.Element]] = []
    for note in measure.findall("note"):
        if note.find("chord") is not None and chords:
            chords[-1].append(note)
        else:
            chords.append([note])
    for chord in chords:
        struck = [n for n in chord if n.get("default-x") and _is_struck(n)]
        if not struck:
            continue
        note = max(struck, key=_height)  # the upper voice of a chord leads
        staff = int(_float(note, "staff", 1)) - 1
        x = note.get("default-x") or "0"
        if not 0 <= staff < len(staves):
            continue
        # The place of a note is its left edge; a head is about 12 wide.
        # Two voices on one head: the first voice leads.
        rank = (-_height(note), int(_float(note, "voice", 1)))
        found[staff].append((left + float(x) + 6.0, rank, _Struck("", note)))
    for staff, notes in enumerate(found):
        columns: list[list[tuple[float, tuple[int, int], _Struck]]] = []
        for item in sorted(notes, key=lambda n: n[0]):
            if columns and item[0] - columns[-1][0][0] <= _SAME_COLUMN:
                columns[-1].append(item)
            else:
                columns.append([item])
        for column in columns:
            for item in column:
                item[2].onset = f"{bar}:{round(column[0][0] / 12)}"
            top, low = min(column, key=lambda n: n[1]), max(column, key=lambda n: n[1])
            staves[staff].columns.append((top[0], top[2]))
            staves[staff].lowest.append((low[0], low[2]))


# --------------------------------------------------------------------------- putting them together


def _centred(line: TextLine) -> list[Syllable]:
    """The line's syllables, placed by their middle, without instructions (D.S., Fine)."""
    said = _marks_spans([line], float("-inf"), float("inf"), {"jump", "repeat", "dynamic"})
    glyphs = [replace(g) for g in line.glyphs if not any(x0 - 1 <= g.x0 <= x1 + 1 for x0, x1, *_ in said)]
    for before, glyph in zip(glyphs, glyphs[1:], strict=False):
        # Words are set close where the notes are; two on one note are put together again.
        gap = glyph.x0 - before.x1
        letters = before.text.isalpha() and glyph.text.isalpha()
        capital = before.text.islower() and glyph.text.isupper()  # "faNya" is "fa Nya"
        if gap > 2.0 or (gap > 1.55 and letters) or capital:
            glyph.space_before = True
    syllables = _syllables(TextLine(line.baseline, glyphs))
    centred = []
    for syllable in syllables:
        # A syllable ends with its last letter before the next hyphen or gap.
        start = next(i for i, g in enumerate(glyphs) if g.x0 >= syllable.x - 0.01)
        end = min(start + len(syllable.text), len(glyphs)) - 1
        centred.append(Syllable(syllable.text, (syllable.x + glyphs[end].x1) / 2, syllable.syllabic))
    return centred


def _rows(lines: list[TextLine]) -> list[TextLine]:
    """Join lines too close together to be two: words set a little unevenly."""
    rows: list[TextLine] = []
    for line in lines:
        if rows and rows[-1].baseline - line.baseline < 6.0:
            rows[-1].glyphs = sorted(rows[-1].glyphs + line.glyphs, key=lambda g: g.x0)
        else:
            rows.append(line)
    return rows


def _verses(lines: list[TextLine]) -> list[list[Syllable]]:
    """The lines under a staff as verses, top first. A line that only fills
    room another leaves (words set a little higher or lower in one bar)
    belongs to the same verse."""
    verses: list[list[Syllable]] = []
    for line in lines:
        syllables = _centred(line)
        if not syllables:
            continue
        for verse in verses:
            if all(abs(a.x - b.x) > _ROOM for a in syllables for b in verse):
                verse.extend(syllables)
                verse.sort(key=lambda syllable: syllable.x)
                break
        else:
            verses.append(syllables)
    return verses


def _lines_by_staff(system: _System, following: _System | None, lines: list[TextLine], scale: float, height: float) \
        -> dict[int, list[TextLine]]:
    """The words lines under each staff of a system, top to bottom."""
    under: dict[int, list[TextLine]] = defaultdict(list)
    for line in lines:
        y = (height - line.baseline) / scale
        for index, staff in enumerate(system.staves):
            bottom = staff.top + _STAFF_HEIGHT
            if index + 1 < len(system.staves):
                limit = system.staves[index + 1].top + _ABOVE_STAFF
            else:
                # Between two systems, words belong to the staff they are nearer to.
                limit = bottom + 70
                if following is not None and following.page == system.page:
                    limit = min(limit, (bottom + following.staves[0].top) / 2 + 15)
            if bottom - _ABOVE_STAFF < y <= limit:
                under[index].append(line)
                break
    return under


def _place_rows(system: _System, under: dict[int, list[list[Syllable]]], scale: float) \
        -> tuple[int, int, list[_Struck]]:
    """Put the verses under each staff on its notes. Gives how many syllables were placed and
    left out, and the notes; ``scale`` brings the notes' places to those of the words."""
    placed = missed = 0
    columns = [[(x * scale, s) for x, s in staff.columns] for staff in system.staves]
    last = len(columns) - 1
    if last > 0:  # words under the bottom staff are the bass's own
        columns[last] = [(x * scale, s) for x, s in system.staves[last].lowest]
    for staff, verses in under.items():
        # Words between two staves are for both; the upper one leads.
        below = columns[staff + 1 : staff + 2]
        notes = cast("list[list[tuple[float, MusicEvent]]]", [columns[staff], *below])
        for verse, syllables in enumerate(verses, start=1):
            done, left_out = _place_line(syllables, notes, verse)
            placed += done
            missed += left_out
    return placed, missed, [s for staff in columns for _x, s in staff]


def _replace_lyrics(root: ET.Element, struck: list[_Struck]) -> None:
    for note in root.iterfind("part/measure/note"):
        for lyric in note.findall("lyric"):
            note.remove(lyric)
    for item in struck:
        _write_lyrics(item.note, item)


def _write_lyrics(note: ET.Element, struck: _Struck) -> None:
    verses = [(1, struck.lyric, struck.lyric_syllabic)] if struck.lyric else []
    verses += [(v.verse, v.text, v.syllabic) for v in struck.more_lyrics]
    for number, text, syllabic in verses:
        lyric = ET.SubElement(note, "lyric", {"number": str(number)})
        ET.SubElement(lyric, "syllabic").text = syllabic or "single"
        ET.SubElement(lyric, "text").text = text


def place_printed_words(root: ET.Element, pdf: bytes) -> list[VerificationFinding]:
    """Put the PDF's own words on the recognised notes, in place.

    Does nothing when the PDF has no text (a scan) or the layout is missing;
    the words the recogniser read then stay.
    """
    import pypdfium2 as pdfium

    page_width = _float(root, "defaults/page-layout/page-width")
    margins = root.find("defaults/page-layout/page-margins")
    width = page_width - _float(margins, "left-margin") - _float(margins, "right-margin")
    systems = _systems(root)
    if width <= 0 or not systems:
        return []
    try:
        document = pdfium.PdfDocument(pdf)
    except pdfium.PdfiumError:
        return []
    struck: list[_Struck] = []
    placed = missed = 0
    try:
        for number in range(len(document)):
            here = [(i, s) for i, s in enumerate(systems) if s.page == number]
            if not here:
                continue
            page = document[number]
            lines = _rows(_text_lines(_page_text(page)))
            scale = page.get_width() / width
            for index, system in here:
                following = systems[index + 1] if index + 1 < len(systems) else None
                under = _lines_by_staff(system, following, lines, scale, page.get_height())
                verses = {staff: _verses(printed) for staff, printed in under.items()}
                done, left_out, notes = _place_rows(system, verses, scale)
                placed += done
                missed += left_out
                struck += notes
    finally:
        document.close()
    if not placed:
        return []
    _replace_lyrics(root, struck)
    message = "The words were taken from the PDF's own text; check that each syllable sits under the right note."
    if missed:
        message += f" {missed} syllable(s) had no free note to go under and were left out."
    return [
        VerificationFinding(
            code="R_OMR_LYRICS", severity="review", message=message, affected=["lyrics"], origin="deterministic"
        )
    ]


def _letter_height(page: Page, spaces: list[tuple[float, float]]) -> float | None:
    """How tall the small letters under the staves are; None when hardly any stand there."""
    import cv2

    heights = []
    for top, bottom in spaces:
        area = page.ink[max(int(top), 0) : max(int(bottom), 0)].astype(np.uint8)
        if area.shape[0] < 8:
            continue
        _, _, boxes, _ = cv2.connectedComponentsWithStats(area)
        heights += [h for _x, y, w, h, _a in boxes[1:]
                    if 7 <= h <= 40 and 4 <= w <= 2 * h and y > 0 and y + h < area.shape[0]]
    return float(np.percentile(heights, 40)) if len(heights) >= 12 else None


def place_scanned_words(root: ET.Element, sheet: bytes, *, is_pdf: bool) -> list[VerificationFinding]:
    """Read the words under the staves of a picture and put them on the recognised notes.

    The recogniser reads words with a program that knows no ɛ or ɔ; its own words stay only
    where these cannot be read."""
    from solfa_omr.scan.page import cleaned, pictures, resized
    from solfa_omr.scan.rows import rows_under
    from solfa_omr.scan.words import read_rows

    page_width = _float(root, "defaults/page-layout/page-width")
    margins = root.find("defaults/page-layout/page-margins")
    width = page_width - _float(margins, "left-margin") - _float(margins, "right-margin")
    systems = _systems(root)
    if width <= 0 or not systems:
        return []
    struck: list[_Struck] = []
    placed = missed = 0
    for number, picture in enumerate(pictures(sheet, is_pdf)):
        here = [(i, s) for i, s in enumerate(systems) if s.page == number]
        if not here:
            continue

        def spaces(
            scale: float, staves: list[tuple[int, _System]] = here
        ) -> dict[tuple[int, int], tuple[float, float]]:
            """Per system and staff, where its words may stand, down the page."""
            found = {}
            for index, system in staves:
                after = systems[index + 1] if index + 1 < len(systems) else None
                for staff, at in enumerate(system.staves):
                    bottom = at.top + _STAFF_HEIGHT
                    if staff + 1 < len(system.staves):
                        limit = system.staves[staff + 1].top
                    else:
                        limit = bottom + 80
                        if after is not None and after.page == system.page:
                            limit = min(limit, (bottom + after.staves[0].top) / 2 + 15)
                    found[index, staff] = (bottom * scale, limit * scale)
            return found

        page = cleaned(resized(picture, _READ_WIDTH))
        height = _letter_height(page, list(spaces(_READ_WIDTH / width).values()))
        if height is None:
            continue
        across = round(_READ_WIDTH * min(max(_LETTER / height, 0.5), 2.2))
        page = cleaned(resized(picture, across))
        scale, points = across / width, _POINTS_WIDE / across
        read: dict[int, dict[int, list[list[Syllable]]]] = defaultdict(dict)
        for (index, staff), (top, bottom) in spaces(scale).items():
            places = [x * scale for column in systems[index].staves for x, _ in column.columns]
            if not places:
                continue
            left, right = max(int(min(places)) - 70, 0), min(int(max(places)) + 110, across)
            ground = np.full(right - left, top)
            rows = read_rows(rows_under(page, ground, left, right, 12.0, bottom - top, far=True), staff=True)
            if rows:
                read[index][staff] = [
                    [Syllable(s.text, s.x * points, s.syllabic) for s in row.syllables] for row in rows
                ]
        for index, system in here:
            done, left_out, notes = _place_rows(system, read[index], _POINTS_WIDE / width)
            placed += done
            missed += left_out
            struck += notes
    if placed < _WORTH * len(root.findall("part/measure/note/lyric")) or not placed:
        return []
    _replace_lyrics(root, struck)
    message = "The words were read from the picture; check their spelling, and that each sits under the right note."
    if missed:
        message += f" {missed} syllable(s) had no free note to go under and were left out."
    return [
        VerificationFinding(
            code="R_OMR_LYRICS", severity="review", message=message, affected=["lyrics"], origin="deterministic"
        )
    ]


def place_printed_credits(root: ET.Element, pdf: bytes) -> bool:
    """Put the title, composer and description printed above the first staff into the score."""
    import pypdfium2 as pdfium

    page_width = _float(root, "defaults/page-layout/page-width")
    margins = root.find("defaults/page-layout/page-margins")
    width = page_width - _float(margins, "left-margin") - _float(margins, "right-margin")
    systems = _systems(root)
    if width <= 0 or not systems or systems[0].page != 0:
        return False
    try:
        document = pdfium.PdfDocument(pdf)
    except pdfium.PdfiumError:
        return False
    try:
        page = document[0]
        top = page.get_height() - systems[0].staves[0].top * page.get_width() / width
        lines = [line for line in _text_lines(_page_text(page)) if line.baseline > top + 12]
        title, composer, subtitle = header_credits(lines, page.get_width())
    finally:
        document.close()
    if not (title or composer or subtitle):
        return False
    if title:
        for old in (*root.findall("movement-title"), *root.findall("work")):
            root.remove(old)
        heading = ET.Element("movement-title")
        heading.text = title
        root.insert(0, heading)
    if composer:
        identification = root.find("identification")
        if identification is None:
            identification = ET.Element("identification")
            root.insert(1 if title else 0, identification)
        for creator in identification.findall("creator"):
            identification.remove(creator)
        named = ET.Element("creator", type="composer")
        named.text = composer
        identification.insert(0, named)
    if subtitle:
        credit = ET.Element("credit")
        ET.SubElement(credit, "credit-type").text = "subtitle"
        ET.SubElement(credit, "credit-words").text = subtitle
        before = next((i for i, child in enumerate(root) if child.tag == "part-list"), len(root))
        root.insert(before, credit)
    return True
