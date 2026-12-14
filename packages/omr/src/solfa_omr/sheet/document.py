"""Pages of a printable sheet: title, key line, and one system after another."""

from __future__ import annotations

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

Layout = Literal["solfa", "staff", "both"]
LAYOUTS: tuple[str, ...] = get_args(Layout)

PAGE_WIDTH, PAGE_HEIGHT = 595.0, 842.0  # A4
MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 36.0, 40.0, 38.0
MAX_BARS = 6  # in one line of music
MAX_STRETCH = 1.7  # the last line is not pulled wider than this
BRACE = 11.0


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
    sheet = _Sheet(score, results, layout, show_octave, dohs)
    return sheet.draw(score.movement_title or title or "Untitled", key_line)


class _Sheet:
    def __init__(
        self, score: NormalizedScore, results: dict[str, SolfaResult], layout: Layout, show_octave: bool,
        dohs: dict[str, str],
    ) -> None:
        self.has_solfa, self.has_staff = layout != "staff", layout != "solfa"
        self.parts = ordered_parts(score)
        self.bars = build_bars(score)
        self.dohs = dohs
        self.style = solfa.Style(note=9.5, word=8.5, number=7.5, markings=False) if self.has_staff else solfa.Style()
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
        return [self._system(start, stop) for start, stop in break_into_systems(widths, first, rest, MAX_BARS)]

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
            staves = staff.StaffSystem(
                bars, places, self.staves, words, self.left, [0.0, *lead_ins[1:]], bars[0].new_meter, is_last
            )
            height += staves.height
        if self.has_solfa:
            cells = [voice[start:stop] for voice in self.cells]
            middle, low = (sum(1 for row in rows if any(row)) for rows in (words.middle, words.low))
            height += solfa.label_height(bars, self.style)
            height += solfa.box_height(middle, low, len(self.parts), self.style)
        return _System(bars, places, words, staves, cells, height)

    # ------------------------------------------------------------------ pages

    def draw(self, heading: str, key_line: str) -> bytes:
        canvas = Canvas(PAGE_WIDTH, PAGE_HEIGHT)
        canvas.new_page()
        y = self._draw_heading(canvas, heading, key_line)
        gap = 11.0
        for number, system in enumerate(self._systems()):
            if number and y - system.height < MARGIN_BOTTOM:
                canvas.new_page()
                y = PAGE_HEIGHT - MARGIN_TOP
            self._draw_system(canvas, system, y)
            y -= system.height + gap
        if len(canvas.pages) > 1:
            canvas.label_pages(lambda page, count: (PAGE_WIDTH / 2, 22.0, f"{heading}  –  {page} / {count}"))
        return canvas.to_pdf()

    def _draw_heading(self, canvas: Canvas, heading: str, key_line: str) -> float:
        size = 18.0
        while size > 9 and text_width(heading, "Times-Bold", size) > self.right - self.left:
            size -= 0.5
        y = PAGE_HEIGHT - MARGIN_TOP - size * 0.7
        half = canvas.text(PAGE_WIDTH / 2, y, heading, "Times-Bold", size, "center") / 2
        canvas.line(PAGE_WIDTH / 2 - half, y - 4, PAGE_WIDTH / 2 + half, y - 4, 1.0)
        if not self.has_solfa:  # the staff shows its own key and meter
            return y - 20
        y -= 30
        x = MARGIN_X + canvas.text(MARGIN_X, y, key_line, "Times-Roman", 13) + 14
        upper, lower = self.bars[0].meter
        canvas.text(x, y + 4.5, str(upper), "Times-Bold", 11, "center")
        canvas.text(x, y - 5, str(lower), "Times-Bold", 11, "center")
        return y - 12

    def _draw_system(self, canvas: Canvas, system: _System, top: float) -> None:
        if system.staves is not None:
            system.staves.draw(canvas, top)
            top -= system.staves.height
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
