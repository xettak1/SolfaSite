"""Read printed SATB tonic sol-fa sheets (hymnal layout) from a PDF's text layer.

These sheets are typeset as tables: every system is a row of bar cells, and
each cell stacks the soprano and alto lines, a lyrics line, then the tenor and
bass lines. The reader works from positions on the page, not from text order:

* solid vertical rules are barlines, dashed vertical rules are half-bar beat
  dividers (some typesetters write ``|`` in the text instead);
* characters are grouped into text lines by baseline, and a small ``1``,
  ``2``, ``l`` or ``I`` set below the baseline is a lower octave mark, set
  above it an upper mark (``s₁``, ``d¹``);
* a line is a voice line when it reads as sol-fa notation; the voice lines of
  a system are soprano, alto, tenor, bass from top to bottom.

Rhythm follows Curwen punctuation: ``:`` and ``|`` separate pulses, ``.``
marks the half pulse, ``,`` a quarter (``.,`` the three-quarter point), ``-``
holds the previous note and an empty place is a rest. Chromatic notes use the
traditional Curwen names (de re fe se le / ra ma ba lo ta). Anything the
reader cannot place exactly becomes a review finding; the result always
needs checking against the source.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Literal, cast

from music_engine.models.findings import VerificationFinding
from music_engine.models.score import (
    KeyContext,
    KeySignature,
    Measure,
    MusicEvent,
    NormalizedScore,
    Part,
    TimeSignature,
    WrittenPitch,
    format_fraction,
)
from music_engine.solfa.octave import doh_reference_for, part_is_lower_staff
from music_engine.solfa.profiles import DEFAULT_PROFILE_ID, ProfileRegistry
from music_engine.theory.keys import (
    STEP_TO_SEMITONE,
    STEPS,
    TonicPitch,
    major_tonic_of_fifths,
    parse_tonic,
    transpose_tonic,
)

# Symbol -> (scale degree from doh, chromatic step). Letters first; then the
# traditional Curwen chromatic names these sheets use, then the unambiguous
# American spellings. ("se" and "le" mean raised soh/lah in Curwen, so the
# American "lowered" readings of those two are deliberately not accepted.)
SYMBOLS: dict[str, tuple[int, int]] = {
    "d": (0, 0), "r": (1, 0), "m": (2, 0), "f": (3, 0), "s": (4, 0), "l": (5, 0), "t": (6, 0),
    "de": (0, 1), "re": (1, 1), "fe": (3, 1), "se": (4, 1), "le": (5, 1),
    "ra": (1, -1), "ma": (2, -1), "ba": (4, -1), "lo": (5, -1), "ta": (6, -1),
    "di": (0, 1), "ri": (1, 1), "fi": (3, 1), "si": (4, 1), "li": (5, 1),
    "me": (2, -1), "te": (6, -1),
}
_MARK_GLYPHS = {"1": 1, "2": 2, "3": 3, "l": 1, "I": 1, "i": 1}
_UNICODE_MARKS = {"¹": 1, "²": 2, "³": 3, "₁": -1, "₂": -2, "₃": -3}
_PULSE_SEPARATORS = {":", "|", ";"}
_SUB_SEPARATORS = {".", ","}
_HOLDS = {"-", "–", "—"}
# Glyphs that do not sit on the baseline (descenders, marks, and italic f,
# which hangs below it in lyrics) never define a line's baseline.
_NO_BASELINE = set("fgjpqy,|_-–—'’`.:;Il1¹²³₁₂₃")
# A run of sol-fa symbols, each optionally followed by an octave-mark glyph.
_NOTATION_WORD = re.compile(
    "(?:(?:" + "|".join(sorted(SYMBOLS, key=len, reverse=True)) + ")[1-3lI]?)+"
)
VOICES: tuple[str, ...] = ("S", "A", "T", "B")
VOICE_LABELS = {"S": "Soprano", "A": "Alto", "T": "Tenor", "B": "Bass"}


class TonicLayoutError(ValueError):
    """The PDF does not look like a sol-fa table this reader understands."""


@dataclass
class Glyph:
    text: str
    x0: float
    x1: float
    bottom: float
    top: float
    mark: int = 0  # octave mark value when this glyph is a raised/lowered mark
    space_before: bool = False  # the PDF text has a space just before this glyph


@dataclass
class TextLine:
    baseline: float
    glyphs: list[Glyph] = field(default_factory=list)

    def text(self) -> str:
        out: list[str] = []
        previous: Glyph | None = None
        for glyph in self.glyphs:
            if previous is not None and glyph.x0 - previous.x1 > 2.0:
                out.append(" ")
            out.append(glyph.text)
            previous = glyph
        return "".join(out)

    def words(self) -> str:
        """Text split at the PDF's own spaces when it has them (titles are
        often letter-spaced, so gaps alone would split their words)."""
        if not any(glyph.space_before for glyph in self.glyphs):
            return self.text()
        return "".join((" " if glyph.space_before and i else "") + glyph.text for i, glyph in enumerate(self.glyphs))


@dataclass(frozen=True)
class Rule:
    x: float
    bottom: float
    top: float
    dashed: bool


@dataclass
class Item:
    """One note, hold or rest inside a bar, with its exact place in quarters."""

    start: Fraction
    end: Fraction
    kind: Literal["note", "hold", "rest"]
    degree: int = 0
    chromatic: int = 0
    rank: int = 0
    symbol: str = ""


@dataclass
class ReadBar:
    items: list[Item]
    length: Fraction
    pulses: int
    ending: int | None = None


@dataclass
class TonicLayout:
    title: str
    doh: TonicPitch | None
    minor: bool
    numerator: int | None
    denominator: int | None
    voice_bars: dict[str, list[ReadBar]]
    findings: list[VerificationFinding]


# --------------------------------------------------------------------------- page geometry


def _page_glyphs(page: object) -> list[Glyph]:
    import pypdfium2.raw as raw

    textpage = page.get_textpage()  # type: ignore[attr-defined]
    glyphs: list[Glyph] = []
    spaced = False
    for index in range(textpage.count_chars()):
        text = textpage.get_text_range(index, 1)
        if not text.strip() or text in "￾￿":
            spaced = spaced or text == " "
            continue
        left, bottom, right, top = textpage.get_charbox(index)
        if right <= left and top <= bottom:
            continue
        _ = raw  # the raw module stays importable for callers that need font data
        glyphs.append(Glyph(text, left, right, bottom, top, space_before=spaced))
        spaced = False
    return glyphs


def _page_rules(page: object) -> list[Rule]:
    import pypdfium2.raw as raw

    rules: list[Rule] = []
    for obj in page.get_objects(max_depth=6):  # type: ignore[attr-defined]
        if obj.type != raw.FPDF_PAGEOBJ_PATH:
            continue
        left, bottom, right, top = obj.get_bounds()
        if right - left > 6 or top - bottom < 6:
            continue
        dashed = raw.FPDFPageObj_GetDashCount(obj.raw) > 0
        rules.append(Rule((left + right) / 2, bottom, top, dashed))
    return rules


def _text_lines(glyphs: list[Glyph]) -> list[TextLine]:
    """Group glyphs into lines by baseline; small raised/lowered digits become octave marks."""
    anchors = sorted(g.bottom for g in glyphs if g.text.isalpha() and g.text not in _NO_BASELINE)
    # Cells of one row are not always set on exactly one baseline (2pt jitter
    # is common), so cluster loosely; rows are at least ~10pt apart.
    clusters: list[list[float]] = []
    for bottom in anchors:
        if clusters and bottom - clusters[-1][-1] < 2.5:
            clusters[-1].append(bottom)
        else:
            clusters.append([bottom])
    # A raised letter (the "b" of "B♭", the "st" of "1st") is not a line of its own.
    major = [c for c in clusters if len(c) > 2]
    kept = [
        c for c in clusters
        if len(c) > 2 or not any(abs(sorted(m)[len(m) // 2] - sorted(c)[len(c) // 2]) < 6 for m in major)
    ]
    baselines = [sorted(c)[len(c) // 2] for c in kept]
    if not baselines:
        return []
    lines = {baseline: TextLine(baseline) for baseline in baselines}
    for glyph in glyphs:
        nearest = min(baselines, key=lambda baseline: abs(glyph.bottom - baseline))
        if abs(glyph.bottom - nearest) > 8:
            continue
        lines[nearest].glyphs.append(glyph)
    result = []
    for line in lines.values():
        line.glyphs.sort(key=lambda g: g.x0)
        # Ascender height (d, t, l, f): octave marks are set clearly smaller than that.
        tall = sorted(g.top - g.bottom for g in line.glyphs if g.text in "dtlfbhk" and not g.mark)
        any_height = [g.top - g.bottom for g in line.glyphs if g.text.isalpha()]
        letter_height = tall[len(tall) // 2] if tall else max(any_height, default=7.0)
        for position, glyph in enumerate(line.glyphs):
            if glyph.text in _UNICODE_MARKS:
                glyph.mark = _UNICODE_MARKS[glyph.text]
            elif glyph.text in _MARK_GLYPHS:
                # Measure against the note the mark follows: single cells are
                # sometimes set a point or two off the row's baseline.
                before = line.glyphs[position - 1] if position else None
                reference = line.baseline
                if (
                    before is not None
                    and before.text.isalpha()
                    and before.text not in "gjpqy"
                    and not before.mark
                    and glyph.x0 - before.x1 < 3
                ):
                    reference = before.bottom
                offset = glyph.bottom - reference
                small = (glyph.top - glyph.bottom) < 0.8 * letter_height
                if offset < -1.2 or (small and offset < -0.4):
                    glyph.mark = -_MARK_GLYPHS[glyph.text]
                elif offset > 0.45 * letter_height or (small and offset > 0.25 * letter_height):
                    glyph.mark = _MARK_GLYPHS[glyph.text]
        result.append(line)
    return sorted(result, key=lambda line: -line.baseline)


# --------------------------------------------------------------------------- notation tokens


@dataclass
class Token:
    kind: Literal["note", "hold", "sep", "sub", "unknown"]
    text: str
    x: float
    rank: int = 0


def _tokens(glyphs: list[Glyph], dividers: list[float]) -> list[Token]:
    """Glyphs of one cell (x order) -> notation tokens; dashed dividers become ``|``."""
    tokens: list[Token] = []
    pending = sorted(dividers)
    index = 0
    while index < len(glyphs):
        glyph = glyphs[index]
        while pending and pending[0] < glyph.x0:
            tokens.append(Token("sep", "|", pending.pop(0)))
        if glyph.mark:
            if tokens and tokens[-1].kind == "note":
                tokens[-1].rank += glyph.mark
            else:
                tokens.append(Token("unknown", glyph.text, glyph.x0))
            index += 1
            continue
        text = glyph.text
        if text.isalpha():
            word = text
            end = glyph.x1
            index += 1
            while (
                index < len(glyphs)
                and glyphs[index].text.isalpha()
                and not glyphs[index].mark
                and glyphs[index].x0 - end < 2.0
            ):
                word += glyphs[index].text
                end = glyphs[index].x1
                index += 1
            tokens.append(Token("note" if word in SYMBOLS else "unknown", word, glyph.x0))
            continue
        index += 1
        if text in _PULSE_SEPARATORS:
            tokens.append(Token("sep", "|" if text == "|" else ":", glyph.x0))
        elif text in _SUB_SEPARATORS:
            tokens.append(Token("sub", text, glyph.x0))
        elif text in _HOLDS:
            tokens.append(Token("hold", "-", glyph.x0))
        elif text in "_":
            continue
        else:
            tokens.append(Token("unknown", text, glyph.x0))
    for x in pending:
        tokens.append(Token("sep", "|", x))
    return tokens


def is_notation_line(text: str) -> bool:
    """True when a text line reads as sol-fa notation rather than lyrics or headings."""
    words = re.findall(r"[A-Za-z]+", text)
    if not words:
        return False
    stripped = re.sub(r"[\s:|;.,\-–—_'’¹²³₁₂₃]", "", text)
    if not stripped:
        return False
    notes = sum(1 for word in words if _NOTATION_WORD.fullmatch(word))
    separators = len(re.findall(r"[:|.]", text))
    return notes >= 2 and separators >= 1 and notes / len(words) >= 0.8


def _pulse_items(tokens: list[Token], start: Fraction, length: Fraction) -> tuple[list[Item], list[str]]:
    """Place the notes of one pulse by Curwen punctuation (``.`` half, ``,`` quarter)."""
    problems: list[str] = []
    placed: list[tuple[Fraction, Token]] = []
    position = Fraction(0)
    pending = ""
    for token in tokens:
        if token.kind == "sub":
            pending += token.text
            continue
        if token.kind == "unknown":
            problems.append(f"unreadable symbol {token.text!r}")
            continue
        if pending:
            if "." in pending and "," in pending:
                new = Fraction(3, 4)
            elif pending.startswith("."):
                new = Fraction(1, 2)
            else:  # quarter marks step a quarter on from where we are
                new = position + Fraction(1, 4) * len(pending) if placed or position else Fraction(1, 4) * len(pending)
            if placed and new <= placed[-1][0]:
                problems.append("pulse punctuation does not advance")
                new = placed[-1][0] + Fraction(1, 4)
            position = new
            pending = ""
        elif placed:
            problems.append("two symbols share one place in a pulse")
            position = placed[-1][0] + Fraction(1, 4)
        placed.append((position, token))
    if any(pos >= 1 for pos, _ in placed):
        problems.append("pulse punctuation runs past the pulse")
        # Fall back to equal division so the bar keeps its length.
        placed = [(Fraction(i, len(placed)), token) for i, (_, token) in enumerate(placed)]
    items: list[Item] = []
    if not placed:
        return [Item(start, start + length, "rest")], problems
    if placed[0][0] > 0:
        items.append(Item(start, start + placed[0][0] * length, "rest"))
    for number, (pos, token) in enumerate(placed):
        end = placed[number + 1][0] if number + 1 < len(placed) else Fraction(1)
        begin_q, end_q = start + pos * length, start + end * length
        if token.kind == "hold":
            items.append(Item(begin_q, end_q, "hold"))
        else:
            degree, chromatic = SYMBOLS[token.text]
            items.append(Item(begin_q, end_q, "note", degree, chromatic, token.rank, token.text))
    return items, problems


def _split_pulses(tokens: list[Token]) -> list[list[Token]]:
    pulses: list[list[Token]] = [[]]
    for token in tokens:
        if token.kind == "sep":
            pulses.append([])
        else:
            pulses[-1].append(token)
    return pulses


def read_bar(tokens: list[Token], expected: int | None, pulse_length: Fraction) -> tuple[ReadBar, list[str]]:
    """Tokens of one voice in one bar -> timed items (pulse count is checked by the caller)."""
    pulses = _split_pulses(tokens)
    # Repeat dots and stray leading/trailing beat marks leave empty edge pulses.
    while expected is not None and len(pulses) > expected and not pulses[0]:
        pulses.pop(0)
    while expected is not None and len(pulses) > expected and not pulses[-1]:
        pulses.pop()
    if expected is None:
        while len(pulses) > 1 and not pulses[0]:
            pulses.pop(0)
        while len(pulses) > 1 and not pulses[-1]:
            pulses.pop()
    items: list[Item] = []
    problems: list[str] = []
    for number, pulse in enumerate(pulses):
        pulse_items, pulse_problems = _pulse_items(pulse, pulse_length * number, pulse_length)
        items.extend(pulse_items)
        problems.extend(pulse_problems)
    return ReadBar(items, pulse_length * len(pulses), len(pulses)), problems


# --------------------------------------------------------------------------- header


def _header_key_and_time(lines: list[TextLine]) -> tuple[TonicPitch | None, bool, int | None, int | None]:
    doh: TonicPitch | None = None
    minor = False
    numerator = denominator = None
    for line in lines:
        text = line.text()
        match = re.search(r"\bdoh\s*(?:=|is)\s*([A-G])\s*([b#♭♯])?(?![a-z])", text, re.I)
        if match and doh is None:
            accidental = {"b": "b", "♭": "b", "#": "#", "♯": "#"}.get(match.group(2) or "", "")
            doh = parse_tonic(match.group(1).upper() + accidental)
            minor = bool(re.search(r"\bminor\b", text, re.I))
        if re.search(r"\b(?:doh|time)\b", text, re.I) and numerator is None:
            digits = [g for g in line.glyphs if g.text.isdigit()]
            for upper in digits:
                lower = next(
                    (g for g in digits if g is not upper and abs(g.x0 - upper.x0) < 12 and g.bottom < upper.bottom - 2),
                    None,
                )
                if lower is not None:
                    numerator, denominator = int(upper.text), int(lower.text)
                    break
            inline = re.search(r"\btime\s*=?\s*(\d{1,2})\s*/\s*(\d{1,2})", text, re.I)
            if numerator is None and inline:
                numerator, denominator = int(inline.group(1)), int(inline.group(2))
    return doh, minor, numerator, denominator


# --------------------------------------------------------------------------- systems and bars


@dataclass
class _System:
    lines: list[TextLine]
    barlines: list[Rule]
    dividers: list[Rule]
    labels: list[TextLine]


def _systems(lines: list[TextLine], rules: list[Rule]) -> list[_System]:
    voice_lines = [line for line in lines if is_notation_line(line.text())]
    solid = [rule for rule in rules if not rule.dashed]
    systems: list[_System] = []
    used: set[int] = set()
    for line in voice_lines:
        if id(line) in used:
            continue
        crossing = [rule for rule in solid if rule.bottom - 2 <= line.baseline <= rule.top + 2]
        if len(crossing) < 2:
            continue
        top = max(rule.top for rule in crossing)
        bottom = min(rule.bottom for rule in crossing)
        members = [
            other for other in voice_lines
            if id(other) not in used and bottom - 2 <= other.baseline <= top + 2
        ]
        for member in members:
            used.add(id(member))
        # Bar numbers and "1st Time" / "2nd Time" labels sit just above the soprano line.
        first = max(member.baseline for member in members)
        labels = [
            other for other in lines
            if other not in voice_lines and first + 4 <= other.baseline <= first + 36
        ]
        dividers = [rule for rule in rules if rule.dashed and rule.bottom <= top and rule.top >= bottom]
        systems.append(_System(members, solid, dividers, labels))
    return systems


def _barlines_for(line: TextLine, rules: list[Rule]) -> list[float]:
    xs = sorted(rule.x for rule in rules if rule.bottom - 2 <= line.baseline <= rule.top + 2)
    merged: list[float] = []
    for x in xs:
        if merged and x - merged[-1] < 4.5:
            continue
        merged.append(x)
    return merged


def _cells(line: TextLine, barlines: list[float]) -> list[tuple[float, float, list[Glyph]]]:
    cells = []
    for left, right in zip(barlines, barlines[1:], strict=False):
        glyphs = [g for g in line.glyphs if left < (g.x0 + g.x1) / 2 < right]
        cells.append((left, right, glyphs))
    return cells


def _ending_number(labels: list[TextLine], left: float, right: float) -> int | None:
    # Raised "st"/"nd" may form a line of their own, so read all label glyphs together.
    glyphs = sorted(
        (g for label in labels for g in label.glyphs if left - 2 <= (g.x0 + g.x1) / 2 <= right + 2),
        key=lambda g: g.x0,
    )
    squeezed = "".join(g.text for g in glyphs).lower()
    match = re.search(r"([12])(?:st|nd)time", squeezed)
    return int(match.group(1)) if match else None


def _strip_anacrusis_mark(raw_bars: dict[str, list[tuple[list[Token], int | None, str]]], numerator: int) -> None:
    """A pickup is printed after its beat mark (":s" is one beat), so a short
    first bar whose first pulse is empty in every voice starts at that mark."""
    firsts = [bars[0][0] for bars in raw_bars.values() if bars]
    if not firsts:
        return
    pulses = [_split_pulses(tokens) for tokens in firsts]
    if all(len(p) < numerator and len(p) > 1 and not p[0] for p in pulses):
        for bars in raw_bars.values():
            if bars:
                tokens, ending, where = bars[0]
                first_sep = next(i for i, t in enumerate(tokens) if t.kind == "sep")
                bars[0] = (tokens[first_sep + 1 :], ending, where)


def read_tonic_layout(data: bytes) -> TonicLayout:
    """Read every system of a table-layout sol-fa PDF into per-voice bars."""
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(data)
    findings: list[VerificationFinding] = []
    raw_bars: dict[str, list[tuple[list[Token], int | None, str]]] = {voice: [] for voice in VOICES}
    header_lines: list[TextLine] = []
    title = ""
    try:
        for page_index, page in enumerate(document):
            glyphs = _page_glyphs(page)
            lines = _text_lines(glyphs)
            rules = _page_rules(page)
            systems = _systems(lines, rules)
            if page_index == 0:
                first_top = max((max(r.top for r in s.barlines if r.bottom - 2 <= s.lines[0].baseline <= r.top + 2)
                                 for s in systems if s.lines), default=0.0)
                header_lines = [line for line in lines if line.baseline > first_top + 2]
                if header_lines:
                    title = header_lines[0].words().strip()
            for system_number, system in enumerate(systems, start=1):
                where = f"page {page_index + 1}, system {system_number}"
                if len(system.lines) != 4:
                    findings.append(
                        VerificationFinding(
                            code="R_TONIC_SYSTEM_VOICES",
                            severity="review",
                            message=(
                                f"{where} has {len(system.lines)} sol-fa lines; the reader expects soprano, "
                                "alto, tenor and bass. Those lines were skipped."
                            ),
                            affected=[where],
                        )
                    )
                    continue
                line_cells = [_cells(line, _barlines_for(line, system.barlines)) for line in system.lines]
                counts = {len(cells) for cells in line_cells}
                if len(counts) == 1:
                    # A thin border beside a thick repeat bar leaves an empty sliver,
                    # and a side note ("Transcribed by ...") can share the table row;
                    # a bar has notation in at least two voices.
                    def notation(cell: tuple[float, float, list[Glyph]]) -> bool:
                        return any(t.kind in ("note", "hold", "sep") for t in _tokens(cell[2], []))

                    keep = [
                        sum(notation(cells[i]) for cells in line_cells) >= 2 for i in range(len(line_cells[0]))
                    ]
                    line_cells = [
                        [cell for cell, kept in zip(cells, keep, strict=True) if kept] for cells in line_cells
                    ]
                for voice, line, cells in zip(VOICES, system.lines, line_cells, strict=True):
                    for left, right, cell_glyphs in cells:
                        dividers = [r.x for r in system.dividers if left < r.x < right
                                    and r.bottom - 2 <= line.baseline <= r.top + 2]
                        tokens = _tokens(cell_glyphs, dividers)
                        ending = _ending_number(system.labels, left, right)
                        raw_bars[voice].append((tokens, ending, f"{where}, {VOICE_LABELS[voice].lower()}"))
                if len(counts) != 1:
                    findings.append(
                        VerificationFinding(
                            code="E_TONIC_BAR_ALIGNMENT",
                            severity="error",
                            message=f"The four voices of {where} are divided into different numbers of bars.",
                            affected=[where],
                        )
                    )
    finally:
        document.close()

    doh, minor, numerator, denominator = _header_key_and_time(header_lines)
    pulse_counts = Counter(
        len(_split_pulses(tokens)) for tokens, _, _ in raw_bars["S"] if any(t.kind != "sep" for t in tokens)
    )
    if numerator is None:
        guess = max((count for count, _ in pulse_counts.most_common(2)), default=4)
        numerator, denominator = guess, 4
        findings.append(
            VerificationFinding(
                code="R_TONIC_TIME_INFERRED",
                severity="review",
                message=f"No time signature was found; {numerator}/{denominator} was inferred from the bars.",
                affected=["time signature"],
            )
        )
    assert denominator is not None
    pulse_length = Fraction(4, denominator)
    _strip_anacrusis_mark(raw_bars, numerator)
    voice_bars: dict[str, list[ReadBar]] = {}
    for voice in VOICES:
        bars: list[ReadBar] = []
        for tokens, ending, where in raw_bars[voice]:
            bar, problems = read_bar(tokens, numerator, pulse_length)
            bar.ending = ending
            for problem in sorted(set(problems)):
                findings.append(
                    VerificationFinding(
                        code="R_TONIC_SYMBOL",
                        severity="review",
                        message=f"Bar {len(bars) + 1} ({where}): {problem}; check this bar against the source.",
                        affected=[where],
                    )
                )
            bars.append(bar)
        voice_bars[voice] = bars
    return TonicLayout(title, doh, minor, numerator, denominator, voice_bars, findings)


# --------------------------------------------------------------------------- score


_MAJOR_SCALE = (0, 2, 4, 5, 7, 9, 11)


def _pitch(item: Item, doh: TonicPitch, reference_midi: int) -> WrittenPitch:
    """Spell a sol-fa note: its letter counts up from doh, its accidental comes
    from the interval (degree of the major scale above doh, raised or lowered)."""
    letter_index = doh.letter_index + item.degree
    step = cast(Literal["C", "D", "E", "F", "G", "A", "B"], STEPS[letter_index % 7])
    octave = reference_midi // 12 - 1 + letter_index // 7 + item.rank
    target = (doh.pc + _MAJOR_SCALE[item.degree] + item.chromatic) % 12
    alter = max(-2, min(2, (target - STEP_TO_SEMITONE[step] + 6) % 12 - 6))
    return WrittenPitch(step=step, alter=alter, octave=octave)


def _fifths_of_major(doh: TonicPitch) -> int:
    for fifths in range(-7, 8):
        if major_tonic_of_fifths(fifths) == doh:
            return fifths
    raise TonicLayoutError(f"No standard key signature has doh {doh.name()}")


def layout_to_score(
    layout: TonicLayout,
    *,
    source_name: str,
    doh_override: TonicPitch | None = None,
    profile_id: str = DEFAULT_PROFILE_ID,
) -> tuple[NormalizedScore, KeyContext, list[VerificationFinding]]:
    findings = list(layout.findings)
    doh = doh_override or layout.doh
    if doh is None:
        raise TonicLayoutError("The sheet does not state its key (for example 'Doh = F'); choose the key")
    profile = ProfileRegistry().get(profile_id)
    doh_minor = layout.minor and profile.minor_basis == "doh"
    # The key signature is the doh's major key, or for doh-based minor the minor key on doh.
    fifths = _fifths_of_major(transpose_tonic(doh, 2, 3) if doh_minor else doh)
    numerator, denominator = layout.numerator or 4, layout.denominator or 4
    signature = TimeSignature(numerator=numerator, denominator=denominator)
    full = Fraction(4 * numerator, denominator)
    voices = [voice for voice in VOICES if layout.voice_bars.get(voice)]
    if not voices:
        raise TonicLayoutError("No soprano/alto/tenor/bass sol-fa lines were found in the PDF")
    bar_count = min(len(layout.voice_bars[voice]) for voice in voices)
    if any(len(layout.voice_bars[voice]) != bar_count for voice in voices):
        findings.append(
            VerificationFinding(
                code="E_TONIC_BAR_ALIGNMENT",
                severity="error",
                message="The voices have different numbers of bars; extra bars at the end were dropped.",
                affected=["score"],
            )
        )

    # Bar lengths: a short first bar is a pickup; any other bar is laid out at
    # full length, with missing pulses filled by rests and flagged.
    lengths: list[Fraction] = []
    for index in range(bar_count):
        longest = max(layout.voice_bars[voice][index].length for voice in voices)
        if index == 0 and longest < full:
            lengths.append(longest)
        else:
            lengths.append(full)
            if longest != full:
                findings.append(
                    VerificationFinding(
                        code="R_TONIC_BAR_LENGTH",
                        severity="review",
                        message=(
                            f"Bar {index + 1} reads as {longest} quarter notes but {numerator}/{denominator} "
                            f"needs {full}; it was {'padded with rests' if longest < full else 'cut short'}."
                        ),
                        affected=[f"m{index + 1}"],
                    )
                )

    parts = [
        Part(
            part_id=voice,
            label=VOICE_LABELS[voice],
            voice_role=cast(Literal["S", "A", "T", "B"], voice),
            voice_role_source="explicit",
            clef="F-4" if voice in ("T", "B") else "G-2",
            staff_index=2 if voice in ("T", "B") else 1,
        )
        for voice in voices
    ]
    references = {
        voice: doh_reference_for(
            doh.pc, profile.octave_reference, profile.octave_tie_resolves, part_is_lower_staff(voice)
        )
        for voice in voices
    }
    starts: list[Fraction] = []
    offset = Fraction(0)
    for length in lengths:
        starts.append(offset)
        offset += length

    events_by_bar: list[list[MusicEvent]] = [[] for _ in range(bar_count)]
    for voice in voices:
        last: MusicEvent | None = None
        before_endings: MusicEvent | None = None
        for index in range(bar_count):
            bar = layout.voice_bars[voice][index]
            # A second-time bar follows the bar before the first-time bar, so a
            # hold at its start continues that bar's last note.
            if bar.ending == 1 and (index == 0 or layout.voice_bars[voice][index - 1].ending != 1):
                before_endings = last
            resumed = bar.ending == 2 and (index == 0 or layout.voice_bars[voice][index - 1].ending != 2)
            measure_id = f"m{index + 1}"
            bar_events = events_by_bar[index]
            counter = 0

            def new_event(
                start: Fraction, end: Fraction, kind: Literal["note", "rest"], pitch: WrittenPitch | None,
                _voice: str = voice, _measure_id: str = measure_id, _bar_events: list[MusicEvent] = bar_events,
            ) -> MusicEvent:
                nonlocal counter
                counter += 1
                event = MusicEvent(
                    event_id=f"{_voice}-{_measure_id}-e{counter}",
                    part_id=_voice,
                    measure_id=_measure_id,
                    onset=format_fraction(start),
                    duration=format_fraction(end - start),
                    kind=kind,
                    pitch=pitch,
                )
                _bar_events.append(event)
                return event

            base = starts[index]
            for item in bar.items:
                start, end = base + item.start, base + min(item.end, lengths[index])
                if end <= start:
                    continue
                if item.kind == "note":
                    last = new_event(start, end, "note", _pitch(item, doh, references[voice]))
                elif item.kind == "hold":
                    if resumed and start == base and before_endings is not None and before_endings.kind == "note":
                        last = new_event(start, end, "note", before_endings.pitch)
                    elif (
                        last is not None
                        and last.kind == "note"
                        and Fraction(last.onset) + Fraction(last.duration) == start
                    ):
                        if last.measure_id == measure_id:
                            last.duration = format_fraction(Fraction(last.duration) + end - start)
                        else:
                            last.tie = "start" if last.tie == "none" else "continue"
                            continued = new_event(start, end, "note", last.pitch)
                            continued.tie = "stop"
                            last = continued
                    else:
                        findings.append(
                            VerificationFinding(
                                code="R_TONIC_HOLD",
                                severity="review",
                                message=(
                                    f"Bar {index + 1} ({VOICE_LABELS[voice].lower()}): "
                                    "a hold has no note before it; read as a rest."
                                ),
                                affected=[measure_id],
                            )
                        )
                        last = new_event(start, end, "rest", None)
                else:
                    if last is not None and last.kind == "rest" and last.measure_id == measure_id:
                        last.duration = format_fraction(Fraction(last.duration) + end - start)
                    else:
                        last = new_event(start, end, "rest", None)
            filled = bar.length if index or bar.length >= lengths[index] else lengths[index]
            if filled < lengths[index]:
                last = new_event(base + filled, base + lengths[index], "rest", None)

    key_signature = KeySignature(fifths=fifths, mode="minor" if layout.minor else "major")
    measures = [
        Measure(
            measure_id=f"m{index + 1}",
            number=index + (0 if lengths[0] < full else 1),
            label=str(index + (0 if lengths[0] < full else 1)),
            time_signature=signature,
            key_signature=key_signature,
            is_pickup=index == 0 and lengths[0] < full,
            repeat_ending=layout.voice_bars[voices[0]][index].ending,
            start_offset=format_fraction(starts[index]),
            events=events_by_bar[index],
        )
        for index in range(bar_count)
    ]
    if any(measure.repeat_ending for measure in measures):
        findings.append(
            VerificationFinding(
                code="R_TONIC_REPEATS",
                severity="review",
                message="First- and second-time bars are kept in printed order; check the repeat structure.",
                affected=[m.measure_id for m in measures if m.repeat_ending],
            )
        )
    findings.append(
        VerificationFinding(
            code="R_REVERSE_LYRICS_REVIEW",
            severity="review",
            message="Lyrics are not read from sol-fa sheets yet; add them to the staff score manually.",
            affected=["lyrics"],
        )
    )
    key_tonic = transpose_tonic(doh, -2, -3) if layout.minor and not doh_minor else doh
    context = KeyContext(tonic=key_tonic.name(), mode="minor" if layout.minor else "major", source="user")
    score = NormalizedScore(movement_title=layout.title or source_name, parts=parts, measures=measures)
    return score, context, findings


def parse_tonic_pdf(
    data: bytes,
    *,
    source_name: str,
    tonic: str | None = None,
    mode: Literal["major", "minor"] | None = None,
    profile_id: str = DEFAULT_PROFILE_ID,
) -> tuple[NormalizedScore, KeyContext, list[VerificationFinding]]:
    """A printed SATB sol-fa PDF -> staff score. ``tonic``/``mode`` override the sheet's Doh line.

    Raises :class:`TonicLayoutError` when the PDF holds no sol-fa table, so a
    caller can fall back to staff-notation recognition.
    """
    layout = read_tonic_layout(data)
    if sum(len(bars) for bars in layout.voice_bars.values()) == 0:
        raise TonicLayoutError("No soprano/alto/tenor/bass sol-fa lines were found in the PDF")
    doh_override: TonicPitch | None = None
    if tonic:
        key_tonic = parse_tonic(tonic)
        layout.minor = mode == "minor"
        profile = ProfileRegistry().get(profile_id)
        doh_override = transpose_tonic(key_tonic, 2, 3) if layout.minor and profile.minor_basis == "la" else key_tonic
    return layout_to_score(layout, source_name=source_name, doh_override=doh_override, profile_id=profile_id)
