"""Pages of a printable sheet: title, key line, and one system after another."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, get_args

from music_engine.models.score import NormalizedScore
from music_engine.models.solfa import ConversionResult, SolfaResult
from music_engine.render.text import doh_by_measure, doh_label, results_by_event
from music_engine.solfa.profiles import ConventionProfile
from solfa_omr.sheet import solfa, staff
from solfa_omr.sheet.bars import (
    Bar,
    Grid,
    Places,
    Spacing,
    WordRows,
    break_into_systems,
    build_bars,
    ordered_parts,
    word_rows,
)
from solfa_omr.sheet.canvas import Canvas, text_width
from solfa_omr.sheet.svg import SvgCanvas

Layout = Literal["solfa", "staff", "both"]
LAYOUTS: tuple[str, ...] = get_args(Layout)

PAGE_WIDTH, PAGE_HEIGHT = 595.0, 842.0  # A4
MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 36.0, 34.0, 34.0
MAX_BARS = 6  # in one line of music
MAX_BARS_BOTH = 4  # fewer when staff and sol-fa stand together, so both stay large
MAX_STRETCH = 1.7  # the last line is not pulled wider than this
BRACE = 11.0
SYSTEM_GAP = 11.0
# With both notations, each staff sits close to its own sol-fa and well clear of the next line.
SYSTEM_GAP_BOTH, STAFF_TO_BOX = 13.0, 3.0
MAX_EXTRA_GAP = 26.0  # what a full page may add between its lines of music


@dataclass
class _System:
    bars: list[Bar]
    places: list[Places]
    words: WordRows
    staves: staff.StaffSystem | None
    cells: list[list[list[solfa.Cell]]] | None
    height: float


def render_sheet_pdf(
    score: NormalizedScore,
    conversion: ConversionResult | None,
    profile: ConventionProfile | None,
    layout: Layout = "both",
    *,
    title: str | None = None,
    show_octave: bool = True,
) -> bytes:
    """Draw the score as a sheet singers can read from.

    ``layout`` picks tonic sol-fa, staff notation, or the staff with its
    sol-fa table under every line of music. ``title`` is used when the score
    has none of its own. Staff notation alone needs no ``conversion`` or ``profile``.
    """
    sheet, key_line = _prepared(score, conversion, profile, layout, show_octave)
    heading = re.sub(r"\.(pdf|musicxml|mxl|xml)$", "", score.movement_title or title or "", flags=re.IGNORECASE).strip()
    return sheet.draw(heading or "Untitled", key_line, score.composer, score.subtitle)


def render_sheet_svg(
    score: NormalizedScore, conversion: ConversionResult | None, profile: ConventionProfile | None, layout: Layout,
    *, title: str | None = None,
) -> str:
    """Any layout on one endless page for the screen, every bar clickable (see ``render_staff_svg``).

    With a ``title`` it is the complete piece: title, key and credits stand over it as on the printed sheet.
    """
    sheet, key_line = _prepared(score, conversion, profile, layout, True)
    if title is None:
        return sheet.draw_strip()
    return sheet.draw_strip((title, key_line, score.composer, score.subtitle))


def _prepared(
    score: NormalizedScore, conversion: ConversionResult | None, profile: ConventionProfile | None,
    layout: Layout, show_octave: bool,
) -> tuple[_Sheet, str]:
    if not score.parts or not score.measures:
        raise ValueError("a score needs at least one part and one measure")
    if layout not in LAYOUTS:
        raise ValueError(f"unknown sheet layout {layout!r}")
    dohs: dict[str, str] = {}
    key_line = ""
    if layout != "staff":
        if conversion is None or profile is None:
            raise ValueError("a sol-fa sheet needs the sol-fa conversion and its profile")
        dohs = doh_by_measure(score, conversion, profile)
        mode = conversion.results[0].mode if conversion.results else "major"
        key_line = doh_label(dohs[score.measures[0].measure_id], mode, profile) if dohs else ""
    results = results_by_event(conversion) if conversion is not None else {}
    return _Sheet(score, results, layout, show_octave, dohs), key_line


def render_staff_svg(score: NormalizedScore) -> str:
    """The staff on one endless page, for the screen: no title, every bar clickable."""
    if not score.parts or not score.measures:
        raise ValueError("a score needs at least one part and one measure")
    return _Sheet(score, {}, "staff", False, {}).draw_strip()


def _fitted(text: str, font: str, size: float, width: float) -> str:
    """``text``, cut with dots when it would not fit in ``width``."""
    if text_width(text, font, size) <= width:
        return text
    while text and text_width(text + "...", font, size) > width:
        text = text[:-1]
    return text.rstrip() + "..."


class _Sheet:
    def __init__(
        self, score: NormalizedScore, results: dict[str, SolfaResult], layout: Layout, show_octave: bool,
        dohs: dict[str, str],
    ) -> None:
        self.has_solfa, self.has_staff = layout != "staff", layout != "solfa"
        self.parts = ordered_parts(score)
        self.bars = build_bars(score)
        self.dohs = dohs
        self.style = (
            solfa.Style(note=10.5, word=10.5, number=8.0, markings=False, labels=True) if self.has_staff
            else solfa.Style()
        )
        self.staves = staff.group_staves(self.parts, self.bars) if self.has_staff else []
        self.left = MARGIN_X + (BRACE if self.has_staff else 0.0)
        self.right = PAGE_WIDTH - MARGIN_X
        verses = max((event.verse_count for m in score.measures for event in m.events), default=0)
        self.words = word_rows(self.bars, self.parts, verses)
        self.cells: list[list[list[solfa.Cell]]] = [
            [solfa.voice_cells(bar, part.part_id, results, show_octave) for bar in self.bars] for part in self.parts
        ] if self.has_solfa else []
        self.spacing = [self._space(index) for index in range(len(self.bars))]

    # ------------------------------------------------------------------ layout

    def _space(self, index: int) -> Spacing:
        bar = self.bars[index]
        grid = Grid(bar.length)
        rows = [row[index] for row in (*self.words.middle, *self.words.low)]
        tail = 0.0
        if self.has_solfa:
            solfa.reserve(grid, bar, [voice[index] for voice in self.cells], rows, self.style)
        if self.has_staff:
            staff.reserve(grid, bar, self.staves, rows)
            if bar.measure.repeat_start:
                grid.left += 1.4 * staff.SPACE
            if bar.measure.repeat_end:
                tail = 1.2 * staff.SPACE
        positions = grid.solve()
        return Spacing(grid.left, positions, grid.left + positions[bar.length] + tail)

    def _lead_in(self, start: int, index: int) -> float:
        """Room before a bar's notes for clef, key and meter."""
        if not self.has_staff:
            return 0.0
        bar = self.bars[index]
        if index == start:
            return staff.prefix_width(bar, bar.new_meter)
        return staff.change_width(bar, self.bars[index - 1])

    def _systems(self) -> list[_System]:
        room = self.right - self.left
        widths = [space.width + (self._lead_in(0, i) if i else 0.0) for i, space in enumerate(self.spacing)]
        first = room - self._lead_in(0, 0)
        rest = room - max(staff.prefix_width(bar, False) for bar in self.bars) if self.has_staff else room
        most = MAX_BARS_BOTH if self.has_staff and self.has_solfa else MAX_BARS
        return [self._system(start, stop) for start, stop in break_into_systems(widths, first, rest, most)]

    def _system(self, start: int, stop: int) -> _System:
        bars = self.bars[start:stop]
        is_last = stop == len(self.bars)
        lead_ins = [self._lead_in(start, index) for index in range(start, stop)]
        natural = sum(self.spacing[index].width for index in range(start, stop))
        stretch = (self.right - self.left - sum(lead_ins)) / natural
        if is_last:
            stretch = min(stretch, MAX_STRETCH)
        places: list[Places] = []
        x = self.left
        for index, lead_in in zip(range(start, stop), lead_ins, strict=True):
            width = self.spacing[index].width * stretch
            spots = self.spacing[index].placed(x + lead_in, width)
            places.append(Places(x, width + lead_in, spots.known))
            x += width + lead_in
        words = WordRows([row[start:stop] for row in self.words.middle], [row[start:stop] for row in self.words.low])
        staves = cells = None
        height = 0.0
        if self.has_staff:
            # With the sol-fa table under it the words are printed once, in the table.
            sung = WordRows([], []) if self.has_solfa else words
            staves = staff.StaffSystem(
                bars, places, self.staves, sung, self.left, [0.0, *lead_ins[1:]], bars[0].new_meter, is_last,
                numbered=not self.has_solfa,
            )
            height += staves.height
        if self.has_solfa:
            cells = [voice[start:stop] for voice in self.cells]
            middle, low = (sum(1 for row in rows if any(row)) for rows in (words.middle, words.low))
            height += (STAFF_TO_BOX if self.has_staff else 0.0) + solfa.label_height(bars, self.style)
            height += solfa.box_height(middle, low, len(self.parts), self.style)
        return _System(bars, places, words, staves, cells, height)

    # ------------------------------------------------------------------ pages

    def draw(
        self, heading: str, key_line: str, composer: str | None = None, subtitle: str | None = None
    ) -> bytes:
        canvas = Canvas(PAGE_WIDTH, PAGE_HEIGHT)
        canvas.new_page()
        y = self._draw_heading(canvas, heading, key_line, composer, subtitle)
        both = self.has_staff and self.has_solfa
        gap = SYSTEM_GAP_BOTH if both else SYSTEM_GAP
        pages: list[tuple[list[_System], float]] = [([], y - MARGIN_BOTTOM)]  # systems, room left
        for system in self._systems():
            on_page, left = pages[-1]
            if on_page and left < system.height:
                on_page, left = [], PAGE_HEIGHT - MARGIN_TOP - MARGIN_BOTTOM
                pages.append((on_page, left))
            on_page.append(system)
            pages[-1] = (on_page, left - system.height - gap)
        for number, (on_page, left) in enumerate(pages):
            if number:
                canvas.new_page()
                y = PAGE_HEIGHT - MARGIN_TOP
            extra = 0.0
            if both and len(on_page) > 1 and number + 1 < len(pages):  # a full page spreads over its whole height
                extra = min(max(left + gap, 0.0) / (len(on_page) - 1), MAX_EXTRA_GAP)
            elif both and number:  # the last page keeps the same air
                extra = min(max(left + gap, 0.0) / max(len(on_page) - 1, 1), MAX_EXTRA_GAP / 2)
            for system in on_page:
                self._draw_system(canvas, system, y)
                y -= system.height + gap + extra
        if len(canvas.pages) > 1:
            canvas.label_pages(lambda page, count: (PAGE_WIDTH / 2, 18.0, f"{heading}  –  {page} / {count}"))
        return canvas.to_pdf()

    def draw_strip(self, heading: tuple[str, str, str | None, str | None] | None = None) -> str:
        systems = self._systems()
        gap = SYSTEM_GAP + 6
        over = gap
        if heading:  # drawn once aside, to see how much room it takes
            aside = SvgCanvas(PAGE_WIDTH, 0.0)
            aside.new_page()
            over = -self._draw_heading(aside, *heading, top=0.0)
        canvas = SvgCanvas(PAGE_WIDTH, sum(system.height + gap for system in systems) + over)
        canvas.new_page()
        if heading:
            self._draw_heading(canvas, *heading, top=canvas.height)
        y = canvas.height - over
        for system in systems:
            for bar, spots in zip(system.bars, system.places, strict=True):
                canvas.bar_area(bar.index, spots.x, y + 3, spots.width, system.height + 6)
            self._draw_system(canvas, system, y)
            y -= system.height + gap
        return canvas.to_svg()

    def _draw_heading(
        self, canvas: Canvas, heading: str, key_line: str, composer: str | None, subtitle: str | None,
        top: float = PAGE_HEIGHT,
    ) -> float:
        """Title in the middle, what it is about under it, who wrote it at the right, as choir sheets do."""
        size = 18.0
        while size > 9 and text_width(heading, "Times-Bold", size) > self.right - self.left:
            size -= 0.5
        y = top - MARGIN_TOP - size * 0.7
        half = canvas.text(PAGE_WIDTH / 2, y, heading, "Times-Bold", size, "center") / 2
        canvas.line(PAGE_WIDTH / 2 - half, y - 4, PAGE_WIDTH / 2 + half, y - 4, 1.0)
        y -= 5
        for text in (subtitle or "").splitlines()[:6]:
            y -= 12
            canvas.text(PAGE_WIDTH / 2, y, _fitted(text, "Times-Roman", 10, self.right - self.left),
                        "Times-Roman", 10, "center")
        names = (composer or "").splitlines()[:5]
        if self.has_solfa:
            y -= 25
            x = MARGIN_X + canvas.text(MARGIN_X, y, key_line, "Times-Roman", 13) + 14
            upper, lower = self.bars[0].meter
            canvas.text(x, y + 4.5, str(upper), "Times-Bold", 11, "center")
            canvas.text(x, y - 5, str(lower), "Times-Bold", 11, "center")
            below = y
            y += 12 * max(len(names) - 1, 0) if not subtitle else 0.0
        else:  # the staff shows its own key and meter
            y -= 3
            below = y
        for number, name in enumerate(names):
            style = "Times-Bold" if number == 0 else "Times-Roman"
            if number or not self.has_solfa:
                y -= 12
            canvas.text(self.right, y, _fitted(name, style, 10.5, 0.5 * (self.right - self.left)), style, 10.5, "right")
        return min(below, y) - 12

    def _draw_system(self, canvas: Canvas, system: _System, top: float) -> None:
        if system.staves is not None:
            system.staves.draw(canvas, top)
            top -= system.staves.height + STAFF_TO_BOX
        if system.cells is None:
            return
        top -= solfa.label_height(system.bars, self.style)
        changed: list[str | None] = []
        for bar in system.bars:
            doh = self.dohs.get(bar.measure.measure_id)
            before = self.dohs.get(self.bars[bar.index - 1].measure.measure_id) if bar.index else doh
            changed.append(doh if doh != before else None)
        solfa.draw_box(
            canvas, top, system.bars, system.places, self.parts, system.cells, system.words, self.style, changed
        )
