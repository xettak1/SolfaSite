"""A small vector-PDF canvas: lines, filled shapes and Unicode words.

Text uses the standard PDF fonts, which every viewer has, so nothing is
embedded. Those fonts stop at Latin-1; the open vowels and other letters of
Akan, Ewe and Ga words (ɔ ɛ ŋ ɣ ...) are set from glyphs that have the same
shape (ɔ is a mirrored c, ɛ the Greek epsilon) and carry their real Unicode
value, so the words can still be searched, copied and read back.
"""

from __future__ import annotations

import unicodedata
import zlib
from collections.abc import Callable, Sequence
from fractions import Fraction

Point = tuple[float, float]

# Advance widths (1/1000 em) of characters 32-126, from the fonts' published metrics.
_WIDTHS: dict[str, tuple[int, ...]] = {
    "Times-Roman": (
        250, 333, 408, 500, 500, 833, 778, 180, 333, 333, 500, 564, 250, 333, 250, 278, 500, 500, 500, 500,
        500, 500, 500, 500, 500, 500, 278, 278, 564, 564, 564, 444, 921, 722, 667, 667, 722, 611, 556, 722,
        722, 333, 389, 722, 611, 889, 722, 722, 556, 722, 667, 556, 611, 722, 722, 944, 722, 722, 611, 333,
        278, 333, 469, 500, 333, 444, 500, 444, 500, 444, 333, 500, 500, 278, 278, 500, 278, 778, 500, 500,
        500, 500, 333, 389, 278, 500, 500, 722, 500, 500, 444, 480, 200, 480, 541,
    ),
    "Times-Bold": (
        250, 333, 555, 500, 500, 1000, 833, 278, 333, 333, 500, 570, 250, 333, 250, 278, 500, 500, 500, 500,
        500, 500, 500, 500, 500, 500, 333, 333, 570, 570, 570, 500, 930, 722, 667, 722, 722, 667, 611, 778,
        778, 389, 500, 778, 667, 944, 722, 778, 611, 778, 722, 556, 667, 722, 722, 1000, 722, 722, 667, 333,
        278, 333, 581, 500, 333, 500, 556, 444, 556, 444, 333, 500, 556, 278, 333, 556, 278, 833, 556, 500,
        556, 556, 444, 389, 333, 556, 500, 722, 500, 500, 444, 394, 220, 394, 520,
    ),
    "Times-BoldItalic": (
        250, 389, 555, 500, 500, 833, 778, 278, 333, 333, 500, 570, 250, 333, 250, 278, 500, 500, 500, 500,
        500, 500, 500, 500, 500, 500, 333, 333, 570, 570, 570, 500, 832, 667, 667, 667, 722, 667, 667, 722,
        778, 389, 500, 667, 611, 889, 722, 722, 611, 722, 667, 556, 611, 722, 667, 889, 667, 611, 611, 333,
        278, 333, 570, 500, 333, 500, 500, 444, 500, 444, 333, 500, 556, 278, 278, 500, 278, 778, 556, 500,
        500, 500, 389, 389, 278, 556, 444, 667, 500, 444, 389, 348, 220, 348, 570,
    ),
    "Helvetica": (
        278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556,
        556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778,
        722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278,
        278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
        556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
    ),
    "Helvetica-Bold": (
        278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556,
        556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778,
        722, 278, 556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333,
        278, 333, 584, 556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611,
        611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584,
    ),
}
# letter -> (glyph, its width in 1/1000 em) in the Symbol font.
_SYMBOL = {"ɛ": ("e", 439), "ε": ("e", 439), "ŋ": ("h", 603), "ɣ": ("g", 411), "ʋ": ("u", 576)}
# letter -> (a small letter of the Symbol font with its shape, its width, how far it is raised), set
# larger: the capitals are the same shapes at the height of a capital.
_SYMBOL_CAPITALS = {"Ʋ": ("u", 576, 0.0), "Ɣ": ("g", 411, 0.22)}
_CAPITAL_SCALE = 1.3
# letter -> (the glyph it is made of, where its tail starts across that glyph, which way the tail turns).
_TAILED = {"ɖ": ("d", 0.83, 1), "Ŋ": ("N", 0.84, -1), "Ƒ": ("F", 0.29, -1), "Ɖ": ("Ð", 0.0, 0)}
# letter -> the glyph it mirrors.
_MIRRORED = {"ɔ": "c", "ᴐ": "c", "Ɔ": "C", "Ɛ": "3"}
_PLAIN = {"ɩ": "i", "ʼ": "’", "‐": "-", "‑": "-", "♭": "b", "♯": "#",
          "¹": "1", "²": "2", "³": "3", "₁": "1", "₂": "2", "₃": "3", "\u00a0": " "}
_ACCENTS = {"\u0300": "`", "\u0301": "´", "\u0302": "ˆ", "\u0303": "˜", "\u0308": "¨", "\u0304": "¯"}
_DOT_BELOW = "\u0323"
_PUNCTUATION_WIDTHS = {"’": 333, "‘": 333, "“": 500, "”": 500, "–": 500, "—": 1000, "…": 1000, "•": 350}
FONTS = ("Times-Roman", "Times-Bold", "Times-BoldItalic", "Helvetica", "Helvetica-Bold", "Courier")


def _char_width(char: str, font: str) -> float:
    if font == "Courier":
        return 600
    if char in _SYMBOL:
        return _SYMBOL[char][1]
    if char in _SYMBOL_CAPITALS:
        return _SYMBOL_CAPITALS[char][1] * _CAPITAL_SCALE
    if char in _TAILED:
        char = {"Ɖ": "D"}.get(char, _TAILED[char][0])
    char = _MIRRORED.get(char, _PLAIN.get(char, char))
    if char in _PUNCTUATION_WIDTHS:
        return _PUNCTUATION_WIDTHS[char]
    base = unicodedata.normalize("NFD", char)[0]
    code = ord(base) - 32
    table = _WIDTHS[font]
    return table[code] if 0 <= code < len(table) else 500


def _letters(text: str) -> list[tuple[str, str]]:
    """Text -> (letter, combining accents drawn over or under it)."""
    letters: list[tuple[str, str]] = []
    for char in unicodedata.normalize("NFC", text):
        if unicodedata.combining(char):
            if letters:
                letters[-1] = (letters[-1][0], letters[-1][1] + char)
            continue
        if _is_special(char) or char in _PLAIN or _encodable(char):
            letters.append((char, ""))
            continue
        parts = unicodedata.normalize("NFD", char)
        letters.append((parts[0], parts[1:]))
    return letters


def _is_special(char: str) -> bool:
    return char in _SYMBOL or char in _SYMBOL_CAPITALS or char in _TAILED or char in _MIRRORED


def _encodable(char: str) -> bool:
    try:
        char.encode("cp1252")
    except UnicodeEncodeError:
        return False
    return True


def text_width(text: str, font: str, size: float) -> float:
    return sum(_char_width(letter, font) for letter, _ in _letters(text)) * size / 1000


def _literal(value: str) -> str:
    """A PDF string literal (WinAnsi), returned as latin-1 text."""
    raw = value.encode("cp1252", errors="replace").decode("latin-1")
    return "(" + raw.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ")"


class Canvas:
    """Pages of drawing commands; the origin is the bottom-left corner, units are points."""

    def __init__(self, width: float, height: float) -> None:
        self.width, self.height = width, height
        self.pages: list[list[str]] = []

    def new_page(self) -> None:
        self.pages.append(["0 G 0 g 1 j\n"])

    def _add(self, command: str) -> None:
        self.pages[-1].append(command + "\n")

    def line(self, x0: float, y0: float, x1: float, y1: float, width: float = 0.6) -> None:
        self._add(f"{width:.2f} w {x0:.2f} {y0:.2f} m {x1:.2f} {y1:.2f} l S")

    def polygon(self, points: Sequence[Point]) -> None:
        first, *rest = points
        path = " ".join(f"{x:.2f} {y:.2f} l" for x, y in rest)
        self._add(f"{first[0]:.2f} {first[1]:.2f} m {path} h f")

    def box(self, x: float, y: float, width: float, height: float, stroke: float | None = None) -> None:
        paint = "f" if stroke is None else "S"
        prefix = "" if stroke is None else f"{stroke:.2f} w "
        self._add(f"{prefix}{x:.2f} {y:.2f} {width:.2f} {height:.2f} re {paint}")

    def path(self, start: Point, curves: Sequence[tuple[Point, Point, Point]], stroke: float | None = None) -> None:
        """A closed filled shape (or an open stroke) made of Bezier curves."""
        body = " ".join(" ".join(f"{x:.2f} {y:.2f}" for x, y in curve) + " c" for curve in curves)
        prefix, paint = ("", "h f") if stroke is None else (f"{stroke:.2f} w ", "S")
        self._add(f"{prefix}{start[0]:.2f} {start[1]:.2f} m {body} {paint}")

    def ellipse(self, x: float, y: float, rx: float, ry: float, tilt: float = 0.0, hole: float = 0.0) -> None:
        """A filled ellipse sheared by ``tilt``; ``hole`` (0-1) leaves an inner one open."""
        k = 0.5523

        def ring(a: float, b: float) -> str:
            def at(px: float, py: float) -> str:
                return f"{x + px * a:.2f} {y + py * b + px * a * tilt:.2f}"

            return (
                f"{at(1, 0)} m {at(1, k)} {at(k, 1)} {at(0, 1)} c {at(-k, 1)} {at(-1, k)} {at(-1, 0)} c "
                f"{at(-1, -k)} {at(-k, -1)} {at(0, -1)} c {at(k, -1)} {at(1, -k)} {at(1, 0)} c h"
            )

        inner = f" {ring(rx * hole, ry * hole)}" if hole else ""
        self._add(f"{ring(rx, ry)}{inner} f*")

    def text(self, x: float, y: float, value: str, font: str, size: float, align: str = "left") -> float:
        """Set a line of text; returns its width."""
        total = text_width(value, font, size)
        if align == "center":
            x -= total / 2
        elif align == "right":
            x -= total
        run = ""
        run_x = cursor = x
        bold = "Bold" in font

        def flush() -> None:
            nonlocal run
            if run:
                # Courier is drawn very thin; a hairline outline gives it the weight of print.
                weight = f"2 Tr {size * 0.025:.2f} w " if font == "Courier" else ""
                self._add(f"q BT /{_font_name(font)} {size:.2f} Tf {weight}{run_x:.2f} {y:.2f} Td "
                          f"{_literal(run)} Tj ET Q")
            run = ""

        for letter, accents in _letters(value):
            width = _char_width(letter, font) * size / 1000
            if _is_special(letter):
                flush()
                self._special(letter, cursor, y, font, size, width, bold)
                run_x = cursor + width
            else:
                if not run:
                    run_x = cursor
                run += _PLAIN.get(letter, letter)
            for accent in accents:
                if accent == _DOT_BELOW:
                    self.ellipse(cursor + width / 2, y - size * 0.15, size * 0.05, size * 0.05)
                elif accent in _ACCENTS:
                    raised = y + (size * 0.2 if letter.isupper() else 0)
                    glyph = _literal(_ACCENTS[accent])
                    self._add(f"BT /{_font_name(font)} {size:.2f} Tf {cursor + width / 2 - size / 6:.2f} "
                              f"{raised:.2f} Td {glyph} Tj ET")
            cursor += width
        flush()
        return total

    def spot(self, kind: str, bar: int, place: Fraction, x: float, y: float, width: float, height: float,
             verse: int = 0) -> None:
        """Where a word or a note sits, for dragging words on screen; nothing in a PDF."""

    def hidden_text(self, x: float, y: float, value: str, size: float) -> None:
        """The name of a drawn sign, for search and for reading the sheet back; not visible."""
        self._add(f"BT /{_font_name('Helvetica')} {size:.2f} Tf 3 Tr {x:.2f} {y:.2f} Td {_literal(value)} Tj 0 Tr ET")

    def _special(self, letter: str, x: float, y: float, font: str, size: float, width: float, bold: bool) -> None:
        if letter in _SYMBOL:
            glyph = _SYMBOL[letter][0]
            weight = f"2 Tr {size * 0.035:.2f} w " if bold else ""
            self._add(f"q BT /Sy {size:.2f} Tf {weight}{x:.2f} {y:.2f} Td ({glyph}) Tj ET Q")
            return
        if letter in _SYMBOL_CAPITALS:
            glyph, _, raised = _SYMBOL_CAPITALS[letter]
            weight = f"2 Tr {size * 0.035:.2f} w " if bold else ""
            self._add(f"q BT /Sc {size * _CAPITAL_SCALE:.2f} Tf {weight}{x:.2f} {y + raised * size:.2f} Td "
                      f"({glyph}) Tj ET Q")
            return
        if letter in _TAILED:
            glyph, across, turn = _TAILED[letter]
            self._add(f"BT /{_font_name(font)}m {size:.2f} Tf {x:.2f} {y:.2f} Td {_literal(glyph)} Tj ET")
            if turn:
                tail = x + width * across
                self.path(
                    (tail, y + size * 0.03),
                    [((tail, y - size * 0.13), (tail + turn * size * 0.02, y - size * 0.2),
                      (tail + turn * size * 0.17, y - size * 0.17))],
                    stroke=size * (0.085 if bold else 0.055),
                )
            return
        glyph = _MIRRORED[letter]
        self._add(f"BT /{_font_name(font)}m {size:.2f} Tf -1 0 0 1 {x + width:.2f} {y:.2f} Tm ({glyph}) Tj ET")

    def label_pages(self, label: Callable[[int, int], tuple[float, float, str]]) -> None:
        """Centre a small line of text on every page; ``label`` gets (page, page count)."""
        pages = self.pages
        for index, page in enumerate(pages):
            x, y, value = label(index + 1, len(pages))
            self.pages = [page]
            self.text(x, y, value, "Times-Roman", 8.5, "center")
        self.pages = pages

    def to_pdf(self) -> bytes:
        objects: list[bytes] = [b"", b""]

        def add(body: bytes) -> int:
            objects.append(body)
            return len(objects)

        def stream(data: bytes) -> bytes:
            packed = zlib.compress(data, 6)
            return b"<< /Length %d /Filter /FlateDecode >>\nstream\n%s\nendstream" % (len(packed), packed)

        fonts = []
        mirrored = add(stream(_to_unicode({"c": "ɔ", "C": "Ɔ", "3": "Ɛ", "d": "ɖ", "N": "Ŋ", "F": "Ƒ", "Ð": "Ɖ"})))
        symbol = add(stream(_to_unicode({"e": "ɛ", "h": "ŋ", "g": "ɣ", "u": "ʋ"})))
        for font in FONTS:
            base = f"<< /Type /Font /Subtype /Type1 /BaseFont /{font} /Encoding /WinAnsiEncoding"
            fonts.append(f"/{_font_name(font)} {add(f'{base} >>'.encode('ascii'))} 0 R")
            fonts.append(f"/{_font_name(font)}m {add(f'{base} /ToUnicode {mirrored} 0 R >>'.encode('ascii'))} 0 R")
        greek = f"<< /Type /Font /Subtype /Type1 /BaseFont /Symbol /ToUnicode {symbol} 0 R >>"
        symbol_font = add(greek.encode("ascii"))
        fonts.append(f"/Sy {symbol_font} 0 R")
        capital = add(stream(_to_unicode({"g": "Ɣ", "u": "Ʋ"})))
        greek = f"<< /Type /Font /Subtype /Type1 /BaseFont /Symbol /ToUnicode {capital} 0 R >>"
        fonts.append(f"/Sc {add(greek.encode('ascii'))} 0 R")
        resources = f"<< /Font << {' '.join(fonts)} >> >>"
        kids = []
        for page in self.pages:
            content = add(stream("".join(page).encode("latin-1", errors="replace")))
            kids.append(add(
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {self.width:g} {self.height:g}] "
                f"/Resources {resources} /Contents {content} 0 R >>".encode("ascii")
            ))
        objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
        listed = " ".join(f"{kid} 0 R" for kid in kids)
        objects[1] = f"<< /Type /Pages /Kids [{listed}] /Count {len(kids)} >>".encode("ascii")
        output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for number, body in enumerate(objects, start=1):
            offsets.append(len(output))
            output += b"%d 0 obj\n%s\nendobj\n" % (number, body)
        xref = len(output)
        output += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
        for offset in offsets:
            output += b"%010d 00000 n \n" % offset
        output += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
        return bytes(output)


def _font_name(font: str) -> str:
    return f"F{FONTS.index(font)}"


def _to_unicode(mapping: dict[str, str]) -> bytes:
    rows = "\n".join(f"<{ord(code):02X}> <{ord(char):04X}>" for code, char in mapping.items())
    return (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        "/CMapName /Letters def /CMapType 2 def\n"
        "1 begincodespacerange <00> <FF> endcodespacerange\n"
        f"{len(mapping)} beginbfchar\n{rows}\nendbfchar\nendcmap end end\n"
    ).encode("ascii")
