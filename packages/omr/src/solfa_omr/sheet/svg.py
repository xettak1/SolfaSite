"""The same drawing as the PDF canvas, as SVG for the browser."""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction
from html import escape

from solfa_omr.sheet.canvas import Canvas, Point, text_width

_FAMILIES = {
    "Times": "'Times New Roman', Times, 'Liberation Serif', serif",
    "Helvetica": "Arial, Helvetica, 'Liberation Sans', sans-serif",
    "Courier": "'Courier New', Courier, monospace",
}


class SvgCanvas(Canvas):
    """One drawing; the origin stays at the bottom left, as on the PDF page."""

    def _point(self, x: float, y: float) -> str:
        return f"{x:.2f} {self.height - y:.2f}"

    def new_page(self) -> None:
        self.pages.append([])

    def line(self, x0: float, y0: float, x1: float, y1: float, width: float = 0.6) -> None:
        self._add(f'<path d="M{self._point(x0, y0)}L{self._point(x1, y1)}" class="s" stroke-width="{width:.2f}"/>')

    def polygon(self, points: Sequence[Point]) -> None:
        self._add(f'<path d="M{"L".join(self._point(*point) for point in points)}Z"/>')

    def box(self, x: float, y: float, width: float, height: float, stroke: float | None = None) -> None:
        paint = "" if stroke is None else f' class="s" stroke-width="{stroke:.2f}"'
        self._add(
            f'<rect x="{x:.2f}" y="{self.height - y - height:.2f}" width="{width:.2f}" height="{height:.2f}"{paint}/>'
        )

    def path(self, start: Point, curves: Sequence[tuple[Point, Point, Point]], stroke: float | None = None) -> None:
        body = "".join("C" + " ".join(self._point(*point) for point in curve) for curve in curves)
        paint = 'Z"' if stroke is None else f'" class="s" stroke-width="{stroke:.2f}"'
        self._add(f'<path d="M{self._point(*start)}{body}{paint}/>')

    def ellipse(self, x: float, y: float, rx: float, ry: float, tilt: float = 0.0, hole: float = 0.0) -> None:
        k = 0.5523

        def ring(a: float, b: float) -> str:
            def at(px: float, py: float) -> str:
                return self._point(x + px * a, y + py * b + px * a * tilt)

            return (
                f"M{at(1, 0)}C{at(1, k)} {at(k, 1)} {at(0, 1)}C{at(-k, 1)} {at(-1, k)} {at(-1, 0)}"
                f"C{at(-1, -k)} {at(-k, -1)} {at(0, -1)}C{at(k, -1)} {at(1, -k)} {at(1, 0)}Z"
            )

        inner = ring(rx * hole, ry * hole) if hole else ""
        self._add(f'<path fill-rule="evenodd" d="{ring(rx, ry)}{inner}"/>')

    def text(self, x: float, y: float, value: str, font: str, size: float, align: str = "left") -> float:
        total = text_width(value, font, size)
        if not value:
            return total
        x -= {"center": total / 2, "right": total}.get(align, 0.0)
        family, _, style = font.partition("-")
        weight = ' font-weight="700"' if "Bold" in style else ""
        slant = ' font-style="italic"' if "Italic" in style else ""
        self._add(
            f'<text x="{x:.2f}" y="{self.height - y:.2f}" font-family="{_FAMILIES[family]}" font-size="{size:.2f}"'
            f'{weight}{slant} textLength="{total:.2f}" lengthAdjust="spacingAndGlyphs">{escape(value)}</text>'
        )
        return total

    def hidden_text(self, x: float, y: float, value: str, size: float) -> None:
        """Search text is for the PDF only."""

    def spot(self, kind: str, bar: int, place: Fraction, x: float, y: float, width: float, height: float,
             verse: int = 0) -> None:
        """An invisible area over one word or one note of a bar (y is its bottom)."""
        more = f' data-verse="{verse}"' if verse else ""
        self._add(
            f'<rect class="{kind}-spot" data-bar="{bar}" data-at="{place}"{more} fill="transparent" x="{x:.2f}" '
            f'y="{self.height - y - height:.2f}" width="{width:.2f}" height="{height:.2f}"/>'
        )

    def bar_area(self, index: int, x: float, y: float, width: float, height: float) -> None:
        """An invisible area over a bar, for clicking on it and lighting it up."""
        self._add(
            f'<rect class="bar-area" data-bar="{index}" x="{x:.2f}" y="{self.height - y:.2f}" '
            f'width="{width:.2f}" height="{height:.2f}"/>'
        )

    def to_svg(self) -> str:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.width:.0f} {self.height:.0f}" '
            f'class="staff-svg" role="img" aria-label="Staff notation">{"".join(self.pages[0])}</svg>'
        )
