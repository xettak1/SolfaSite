"""The tonic sol-fa table, set out as on printed choir sheets.

Each system is a ruled box: bar numbers on top, one row per voice with the
pulses of all voices in line, the words between alto and tenor, and the bass
words underneath when the basses sing something else. ``:`` comes before each
pulse, ``|`` halves a 4-pulse bar, ``/`` parts the beats of a compound bar,
``.`` marks a half pulse and ``,`` a quarter; ``-`` holds, a blank rests.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction

from music_engine.models.score import Marking, Part
from music_engine.models.solfa import SolfaResult
from solfa_omr.sheet import glyphs
from solfa_omr.sheet.bars import Bar, Grid, Places, Word, WordRows
from solfa_omr.sheet.canvas import Canvas, text_width

NOTE_FONT = "Courier"
WORD_FONT = "Times-Roman"  # the words as on the staff: a plain book face, not a heavy one
_RAISED = {"¹": "1", "²": "2", "³": "3"}
_LOWERED = {"₁": "1", "₂": "2", "₃": "3"}
_MARK_SCALE = 0.62
_HALF, _QUARTER, _THREE = Fraction(1, 2), Fraction(1, 4), Fraction(3, 4)


@dataclass
class Style:
    note: float = 11.0
    word: float = 11.5
    number: float = 8.0
    markings: bool = True  # off when a staff above the table already shows them
    labels: bool = False  # the voice's letter before each row

    @property
    def row(self) -> float:
        return self.note * 1.3


@dataclass
class Cell:
    """One printed symbol: its separator sits just left of ``place``."""

    place: Fraction
    separator: str
    text: str
    marks: str = ""  # octave marks, as in the conversion ("¹", "₁")


def _pulse_separator(bar: Bar, pulse: int) -> str:
    if pulse == 0:
        return ""
    if bar.compound:
        return "/" if pulse % 3 == 0 else ":"
    if bar.meter[0] == 4 and pulse == 2:
        return "|"
    return ":"


def voice_cells(bar: Bar, part_id: str, results: dict[str, SolfaResult], show_octave: bool = True) -> list[Cell]:
    """The symbols of one voice in one bar, in printing order."""
    unit = bar.unit
    # place -> (text, marks); later events at the same place (chords) are dropped.
    struck: dict[Fraction, tuple[str, str]] = {}
    sounding: list[tuple[Fraction, Fraction]] = []
    for event in bar.voices[part_id]:
        place = bar.at(event)
        if place in struck:
            continue
        if event.kind != "note":
            struck[place] = ("", "")
            continue
        tied = event.tie in ("stop", "continue")
        if tied and sounding and sounding[-1][0] < place <= sounding[-1][1]:
            # One held note written in pieces: it needs a "-" only where a pulse asks for one.
            sounding[-1] = (sounding[-1][0], max(sounding[-1][1], place + event.duration_f))
            continue
        sounding.append((place, place + event.duration_f))
        if tied:
            struck[place] = ("-", "")
            continue
        result = results.get(event.event_id)
        text = (result.letter or result.syllable or "?") if result is not None else "?"
        struck[place] = (text, result.octave_marker if result is not None and show_octave else "")

    def held(place: Fraction) -> bool:
        return any(start < place < stop for start, stop in sounding)

    cells: list[Cell] = []
    # A pickup begins part-way through a bar: its pulses keep their full-bar places.
    place = -(bar.lead % unit)
    pulse = int((bar.lead + place) / unit)
    while place < bar.length:
        inside = sorted(p for p in struck if place < p < place + unit)
        if place in struck:
            text, marks = struck[place]
        else:
            text, marks = ("-" if held(place) else ""), ""
        separator = _pulse_separator(bar, pulse)
        if place >= 0:
            cells.append(Cell(place, separator, text, marks))
        _divide(cells, place, unit, inside, struck, held)
        place += unit
        pulse += 1
    return cells


def _divide(
    cells: list[Cell], place: Fraction, unit: Fraction, inside: list[Fraction],
    struck: dict[Fraction, tuple[str, str]], held: Callable[[Fraction], bool],
) -> None:
    """Add what is printed inside one pulse (``.`` half, ``,`` quarter, ``.,`` three quarters)."""
    shares = {(p - place) / unit: p for p in inside}
    if any(share.denominator % 3 == 0 for share in shares):
        # Thirds of a pulse take inverted commas (d ‘r ‘m).
        cells.extend(Cell(p, "‘", *struck[p]) for p in inside)
        return
    if any(share not in (_HALF, _QUARTER, _THREE) for share in shares):
        cells.extend(Cell(p, "," if (p - place) / unit != _HALF else ".", *struck[p]) for p in inside)
        return
    middle = place + unit / 2
    if _QUARTER in shares and _HALF not in shares and held(middle):
        shares[_HALF] = middle
    for share in sorted(shares):
        p = shares[share]
        separator = "." if share == _HALF else "," if share == _QUARTER or _HALF in shares else ".,"
        cells.append(Cell(p, separator, *struck.get(p, ("-", ""))))


def _marks_width(marks: str, size: float) -> float:
    return text_width("1" * len(marks), NOTE_FONT, size * _MARK_SCALE)


def _separator_width(separator: str, size: float) -> float:
    # Courier's narrow punctuation wastes most of its advance; set it tighter.
    return len(separator) * size * 0.34


def _cell_width(cell: Cell, size: float) -> float:
    return text_width(cell.text, NOTE_FONT, size) + _marks_width(cell.marks, size)


def reserve(
    grid: Grid, bar: Bar, voices: list[list[Cell]], rows: list[dict[Fraction, Word]], style: Style
) -> None:
    """Ask the grid for the room the symbols and words of one bar take."""
    size = style.note
    pulse = size * (2.2 if bar.unit >= 1 else 1.7)
    place = Fraction(0)
    while place + bar.unit <= bar.length:
        grid.need(place, place + bar.unit, pulse)
        place += bar.unit
    for cells in voices:
        for cell, following in zip(cells, cells[1:], strict=False):
            gap = size * (0.28 if cell.text else 0.1)
            grid.need(cell.place, following.place,
                      _cell_width(cell, size) + gap + _separator_width(following.separator, size))
        if cells:
            grid.need(cells[-1].place, grid.end, _cell_width(cells[-1], size) + size * 0.4)
            grid.left = max(grid.left, size * 0.45 + _separator_width(cells[0].separator, size))
    reserve_words(grid, rows, WORD_FONT, style.word, centred=False)


def reserve_words(
    grid: Grid, rows: list[dict[Fraction, Word]], font: str, size: float, centred: bool
) -> None:
    for row in rows:
        places = sorted(row)
        for place, following in zip(places, places[1:], strict=False):
            width = text_width(row[place].text, font, size)
            if centred:
                width = (width + text_width(row[following].text, font, size)) / 2
            grid.need(place, following, width + size * (0.5 if row[place].joined else 0.3))
        if places:
            last = row[places[-1]]
            width = text_width(last.text, font, size)
            edge = size * (1.0 if last.joined else 0.35)  # room for the hyphen before the barline
            grid.need(places[-1], grid.end, width / (2 if centred else 1) + edge)


def draw_words(
    canvas: Canvas, rows: list[dict[Fraction, Word]], places: list[Places], y: float, font: str, size: float,
    centred: bool, offset: float = 0.0, bars: list[int] | None = None,
) -> None:
    """One line of words across a system; hyphens join the syllables of a word."""
    line: list[tuple[float, float, Word]] = []
    for number, (row, spots) in enumerate(zip(rows, places, strict=True)):
        for place in sorted(row):
            word = row[place]
            width = text_width(word.text, font, size)
            x = spots.at(place) + offset - (width / 2 if centred else 0)
            line.append((x, x + width, word))
            if bars is not None:  # an area to take hold of the word by
                canvas.spot("word", bars[number], place, x - size * 0.3, y - size * 0.3, width + size * 0.6,
                            size * 1.3, word.verse)
    barlines = [*(spots.x for spots in places[1:]), places[-1].right]
    clear = size * 0.45
    for index, (left, right, word) in enumerate(line):
        canvas.text(left, y, word.text, font, size)
        if word.joined:
            after = line[index + 1][0] if index + 1 < len(line) else right + size * 0.8
            # Long gaps repeat the hyphen, as engraved scores do.
            count = max(1, int((after - right) // (size * 5)))
            for step in range(count):
                centre = right + (after - right) * (step + 0.5) / count
                for barline in barlines:
                    if abs(centre - barline) < clear:
                        centre = barline - clear if barline - clear > right else barline + clear
                canvas.text(centre, y, "-", font, size, "center")


def marking_text(marking: Marking) -> str:
    if marking.kind == "wedge":
        return marking.text or {"crescendo": "cresc.", "diminuendo": "dim."}.get(marking.value, "")
    if marking.kind == "jump":
        named = {"dacapo": "D.C.", "dalsegno": "D.S.", "fine": "FINE", "tocoda": "To Coda"}
        # Typed sheets write "#" for the segno; here the sign itself is drawn.
        own = marking.text if marking.text and "#" not in marking.text else None
        return own or named.get(marking.value, marking.value)
    return marking.text or marking.value


def label_height(bars: list[Bar], style: Style) -> float:
    """Room above the box for bar numbers, and for the markings when there are any."""
    marked = style.markings and any(bar.measure.markings or bar.measure.repeat_ending for bar in bars)
    return style.number * 1.5 + (style.number * 1.55 if marked else 0)


def box_height(middle: int, low: int, voices: int, style: Style) -> float:
    return voices * style.row + (middle + low) * style.word * 1.35 + style.note * 0.5


def draw_box(
    canvas: Canvas, top: float, bars: list[Bar], places: list[Places], parts: list[Part],
    cells: list[list[list[Cell]]], words: WordRows, style: Style, dohs: list[str | None],
) -> float:
    """Draw one system (``cells`` is voice -> bar -> symbols); returns the bottom of its box."""
    size = style.note
    middle = [row for row in words.middle if any(row)]
    low = [row for row in words.low if any(row)]
    height = box_height(len(middle), len(low), len(parts), style)
    bottom = top - height
    upper = sum(1 for part in parts if part.voice_role in ("S", "A")) or 1
    y = top - size * 1.05
    for number, part in enumerate(parts):
        if style.labels and part.voice_role != "unknown":
            canvas.text(places[0].x - size * 0.55, y, part.voice_role, "Helvetica-Bold", size * 0.8, "center")
        for index, spots in enumerate(places):
            for cell in cells[number][index]:
                _draw_cell(canvas, spots.at(cell.place), y, cell, size)
        _draw_slurs(canvas, bars, places, part.part_id, cells[number], y, size)
        y -= style.row
        if number + 1 == min(upper, len(parts)):
            y = _draw_word_rows(canvas, middle, places, y, style)
    _draw_word_rows(canvas, low, places, y, style)
    _draw_frame(canvas, top, bottom, bars, places)
    _draw_labels(canvas, top, bars, places, style, dohs)
    return bottom


def _draw_slurs(
    canvas: Canvas, bars: list[Bar], places: list[Places], part_id: str, cells: list[list[Cell]], y: float, size: float,
) -> None:
    """A slur is an arc over the notes it joins; one carried over a line is drawn to the line's edge."""
    begin: float | None = None
    for index, (bar, spots) in enumerate(zip(bars, places, strict=True)):
        shown = {cell.place: cell for cell in cells[index]}
        for event in bar.voices.get(part_id, []):
            if event.kind != "note" or event.slur == "none":
                continue
            place = bar.at(event)
            x = spots.at(place)
            if event.slur == "start":
                begin = x
            elif begin is None:
                begin = places[0].x + size * 0.3  # begun on the line before
            if event.slur == "stop":
                cell = shown.get(place)
                _slur_arc(canvas, begin, x + (_cell_width(cell, size) if cell else size * 0.5), y, size)
                begin = None
    if begin is not None:
        _slur_arc(canvas, begin, places[-1].right - size * 0.3, y, size)


def _slur_arc(canvas: Canvas, x0: float, x1: float, y: float, size: float) -> None:
    base, rise = y + size * 0.78, min(size * 0.2, size * 0.1 + (x1 - x0) / 60)
    third = (x1 - x0) / 4
    canvas.path((x0, base), [
        ((x0 + third, base + rise), (x1 - third, base + rise), (x1, base)),
        ((x1 - third, base + rise - size * 0.06), (x0 + third, base + rise - size * 0.06), (x0, base)),
    ])


def _draw_word_rows(
    canvas: Canvas, rows: list[list[dict[Fraction, Word]]], places: list[Places], y: float, style: Style
) -> float:
    for row in rows:
        draw_words(canvas, row, places, y + style.word * 0.12, WORD_FONT, style.word, centred=False)
        y -= style.word * 1.35
    return y


def _draw_cell(canvas: Canvas, x: float, y: float, cell: Cell, size: float) -> None:
    advance = size * 0.34
    for index, sign in enumerate(cell.separator):
        left = x - (len(cell.separator) - index) * advance - size * 0.06
        canvas.text(left + advance / 2, y, sign, NOTE_FONT, size, "center")
    width = canvas.text(x, y, cell.text, NOTE_FONT, size)
    small = size * _MARK_SCALE
    for mark in cell.marks:
        digit = _RAISED.get(mark) or _LOWERED.get(mark)
        if digit is None:
            continue
        canvas.text(x + width, y + (size * 0.36 if mark in _RAISED else -size * 0.18), digit, NOTE_FONT, small)
        width += text_width(digit, NOTE_FONT, small)


def _draw_frame(canvas: Canvas, top: float, bottom: float, bars: list[Bar], places: list[Places]) -> None:
    left, right = places[0].x, places[-1].right
    canvas.line(left, top, right, top, 0.9)
    canvas.line(left, bottom, right, bottom, 0.9)
    middle = (top + bottom) / 2
    for index in range(len(places) + 1):
        x = places[index].x if index < len(places) else right
        before = bars[index - 1] if index else None
        after = bars[index] if index < len(bars) else None
        ends, starts = bool(before and before.measure.repeat_end), bool(after and after.measure.repeat_start)
        if ends or starts:
            canvas.box(x - 1.5, bottom, 3.0, top - bottom)
            for side in ([-4.2] if ends else []) + ([4.2] if starts else []):
                for shift in (-3.2, 3.2):
                    canvas.ellipse(x + side, middle + shift, 1.1, 1.1)
        else:
            canvas.line(x, bottom, x, top, 0.9)


def _draw_labels(
    canvas: Canvas, top: float, bars: list[Bar], places: list[Places], style: Style, dohs: list[str | None]
) -> None:
    size = style.number
    marks_y = top + size * 1.75
    for bar, spots, doh in zip(bars, places, dohs, strict=True):
        start = spots.x + 2.0
        if doh is not None:
            start += canvas.text(start, top + size * 0.45, f"Doh = {doh}", "Times-Bold", size) + size
        if bar.new_meter and bar.index:
            time = f"{bar.meter[0]}/{bar.meter[1]}"
            start += canvas.text(start, top + size * 0.45, time, "Times-Bold", size) + size
        if not bar.measure.is_pickup:
            number = bar.measure.number if bar.measure.number is not None else bar.index + 1
            middle = max(spots.x + spots.width / 2, start + size * 0.6)  # clear of a new key and time
            canvas.text(middle, top + size * 0.45, str(number), "Helvetica", size, "center")
        if not style.markings:
            continue
        if bar.measure.repeat_ending:
            ending = bar.measure.repeat_ending
            suffix = {1: "st", 2: "nd", 3: "rd"}.get(ending, "th")
            start += canvas.text(start, marks_y, f"{ending}{suffix} Time", "Times-BoldItalic", size * 1.1) + size
        draw_markings(canvas, bar, spots, marks_y, start, size)


def draw_markings(canvas: Canvas, bar: Bar, spots: Places, y: float, start: float, size: float) -> None:
    """Signs and words over one bar, left to right, never on top of each other."""
    space = size * 0.36
    gap = size * 0.5
    signs: list[tuple[float, float, Marking]] = []  # wanted x, width
    seen: set[tuple[str, str, Fraction, str | None]] = set()
    for marking in sorted(bar.measure.markings, key=lambda item: item.offset_f):
        key = (marking.kind, marking.value, marking.offset_f, marking.text)
        if key in seen:
            continue
        seen.add(key)
        x = spots.at(marking.offset_f)
        if marking.kind == "fermata":
            glyphs.fermata(canvas, max(x, start) + size * 0.3, y, size * 0.4)
        elif marking.kind in ("segno", "coda"):
            signs.append((x, 6 * space, marking))
        elif text := marking_text(marking):
            width = text_width(text, _marking_font(marking), size)
            at_end = marking.kind == "jump" and marking.offset_f + bar.unit >= bar.length
            signs.append((spots.right - width - 2 if at_end else x, width, marking))
    placed: list[float] = []
    for x, width, _marking in signs:
        placed.append(max(x, start))
        start = placed[-1] + width + gap
    limit = spots.right - 1
    for index in range(len(signs) - 1, -1, -1):  # push back what runs over the barline
        placed[index] = min(placed[index], limit - signs[index][1])
        limit = placed[index] - gap
    for x, (_wanted, _width, marking) in zip(placed, signs, strict=True):
        if marking.kind == "segno":
            glyphs.segno(canvas, x + 3 * space, y + size * 0.3, space)
            canvas.hidden_text(x, y, "Segno", size * 0.8)
        elif marking.kind == "coda":
            glyphs.coda(canvas, x + 3 * space, y + size * 0.3, space)
            canvas.hidden_text(x, y, "Coda", size * 0.8)
        else:
            canvas.text(x, y, marking_text(marking), _marking_font(marking), size)


def _marking_font(marking: Marking) -> str:
    return "Helvetica-Bold" if marking.kind == "jump" else "Times-BoldItalic"
