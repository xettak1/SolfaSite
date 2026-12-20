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
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Literal, cast

from music_engine.models.findings import VerificationFinding
from music_engine.models.score import (
    KeyContext,
    KeySignature,
    LyricVerse,
    Marking,
    Measure,
    MusicEvent,
    NormalizedScore,
    Part,
    SheetPlace,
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
    "me": (2, -1), "te": (6, -1), "la": (5, -1),
}
_MARK_GLYPHS = {"1": 1, "2": 2, "3": 3, "l": 1, "I": 1, "i": 1, "ı": 1}
_UNICODE_MARKS = {"¹": 1, "²": 2, "³": 3, "₁": -1, "₂": -2, "₃": -3}
# "/" splits a compound bar (6/8: "s :s :s /d :- :-") and is a pulse boundary too.
_PULSE_SEPARATORS = {":", "|", ";", "/"}
_SUB_SEPARATORS = {".", ","}
_HOLDS = {"-", "–", "—"}
_UPPER_TICKS = set("'’‘′ʼˈ")  # d' is the upper doh
# Glyphs that do not sit on the baseline (descenders, marks, and italic f,
# which hangs below it in lyrics) never define a line's baseline.
_NO_BASELINE = set("fgjpqyŋƒɣ,|_-–—'’`.:;/Ilı1¹²³₁₂₃")
# A run of sol-fa symbols, each optionally followed by an octave-mark glyph.
_NOTATION_WORD = re.compile(
    "(?:(?:" + "|".join(sorted(SYMBOLS, key=len, reverse=True)) + ")[1-3lI]?)+"
)
VOICES: tuple[str, ...] = ("S", "A", "T", "B")
VOICE_LABELS = {"S": "Soprano", "A": "Alto", "T": "Tenor", "B": "Bass"}


class TonicLayoutError(ValueError):
    """The PDF does not look like a sol-fa table this reader understands."""


class TonicScanError(TonicLayoutError):
    """The pages are pictures (a scan, a photo, handwriting): there is no text to read."""


class TonicKeyError(TonicLayoutError):
    """The notes were read, but the sheet does not say which key doh is."""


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
    # Words set under a staff, a syllable under each note: syllables stand closer together.
    tight: bool = False

    def text(self) -> str:
        out: list[str] = []
        previous: Glyph | None = None
        for glyph in self.glyphs:
            if previous is not None and glyph.x0 - previous.x1 > 2.0:
                out.append(" ")
            out.append(glyph.text)
            previous = glyph
        return "".join(out)

    def notation(self) -> str:
        """The line without its octave marks, for telling notes from words."""
        plain = TextLine(self.baseline, [glyph for glyph in self.glyphs if not glyph.mark])
        return plain.text()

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
    x: float = 0.0  # where the symbol is printed, for lining up the words
    slur: Literal["none", "start", "stop", "continue"] = "none"


@dataclass
class Syllable:
    """One sung syllable from a words line, with where it is printed."""

    text: str
    x: float
    syllabic: Literal["single", "begin", "middle", "end"] = "single"


@dataclass
class ReadBar:
    items: list[Item]
    length: Fraction
    pulses: int
    ending: int | None = None


@dataclass
class SungLine:
    """One printed row of words under a line of music, with the voices that sing it. The first
    of them leads; the others take what is sung while it holds."""

    voices: tuple[str, ...]
    verse: int
    bars: range
    syllables: list[Syllable]


@dataclass
class TonicLayout:
    title: str
    doh: TonicPitch | None
    minor: bool
    numerator: int | None
    denominator: int | None
    voice_bars: dict[str, list[ReadBar]]
    findings: list[VerificationFinding]
    # Per bar (aligned with the soprano bars), per printed line top to bottom:
    # the words lines between alto and tenor (verse 1, 2, ...), and the lines
    # some sheets print under the bass for the lower voices.
    words: list[list[list[Syllable]]] = field(default_factory=list)
    lower_words: list[list[list[Syllable]]] = field(default_factory=list)
    # Per bar: lines printed between soprano and alto, sung by the soprano alone (a call the
    # others answer on the words between alto and tenor).
    top_words: list[list[list[Syllable]]] = field(default_factory=list)
    # The words of a scanned sheet, a line of music at a time.
    sung: list[SungLine] = field(default_factory=list)
    # Per bar: markings printed above the soprano line, as (x, kind, value, text).
    marks: list[list[tuple[float, str, str, str]]] = field(default_factory=list)
    places: list[list[SheetPlace]] = field(default_factory=list)  # per bar: where it stands on the sheet
    composer: str | None = None
    subtitle: str | None = None
    # The lower voices whose octave marks count from the soprano's doh (the tenor's "d" is the
    # soprano's), as sol-fa printed with the staff often has; a sol-fa table counts the lower
    # voices' marks from a lower doh.
    one_doh: tuple[str, ...] = ()


# --------------------------------------------------------------------------- page geometry


# Ligatures a word processor prints as one glyph; Calibri's "ti" has no character of its own.
_LIGATURES = {"\x14": "ti", "ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl"}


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
        if text in "[]{}" and right - left < 1:
            continue  # a stray glyph with no width, printed over a note
        _ = raw  # the raw module stays importable for callers that need font data
        glyphs.append(Glyph(_LIGATURES.get(text, text), left, right, bottom, top, space_before=spaced))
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
            elif glyph.text == "|" and (glyph.top - glyph.bottom) < 0.7 * letter_height and position:
                # A short stroke under the line right after a note: a low octave ("s|" is s,).
                # A raised stroke ("⁻") some sheets set over the note does not part them.
                back = position - 1
                while back > 0 and line.glyphs[back].text == "⁻":
                    back -= 1
                before = line.glyphs[back]
                note = line.glyphs[back - 1] if back > 0 and before.text in (":", ".") else None
                if before.mark < 0 or (before.text.isalpha() and glyph.x0 - before.x1 < 3) \
                        or (note is not None and note.text.isalpha() and glyph.x0 - note.x1 < 6):
                    glyph.mark = -1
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
            elif glyph.mark < 0 and len(tokens) > 1 and tokens[-1].text in (":", ".") and tokens[-2].kind == "note":
                tokens[-2].rank += glyph.mark  # "m:|", "f.|" - the stroke printed just past the colon or dot
            else:
                tokens.append(Token("unknown", glyph.text, glyph.x0))
            index += 1
            continue
        text = glyph.text
        if text in _UPPER_TICKS and tokens and tokens[-1].kind == "note":
            tokens[-1].rank += 1
            index += 1
            continue
        if text in _UPPER_TICKS and len(tokens) > 1 and tokens[-1].kind == "sep" and tokens[-2].kind == "note" \
                and glyph.x0 - tokens[-1].x < 3:
            tokens[-2].rank += 1  # "m|'" - the tick printed just past the stroke after its note
            index += 1
            continue
        if text.isalpha():
            word = text
            first = last = glyph
            end = glyph.x1
            index += 1
            while (
                index < len(glyphs)
                and glyphs[index].text.isalpha()
                and not glyphs[index].mark
                and glyphs[index].x0 - end < 2.0
            ):
                word += glyphs[index].text
                last = glyphs[index]
                end = last.x1
                index += 1
            if word not in SYMBOLS and len(word) > 1 and word[-1] in "lIiı" and word[:-1] in SYMBOLS:
                # An octave mark set on the note's own baseline ("sl" is a low soh).
                raised = last.bottom - first.bottom > 0.3 * max(first.top - first.bottom, 1.0)
                tokens.append(Token("note", word[:-1], glyph.x0, rank=1 if raised else -1))
                continue
            tokens.append(Token("note" if word in SYMBOLS else "unknown", word, glyph.x0))
            continue
        index += 1
        if text in _PULSE_SEPARATORS:
            tokens.append(Token("sep", "|" if text == "|" else ":", glyph.x0))
        elif text in _SUB_SEPARATORS:
            tokens.append(Token("sub", text, glyph.x0))
        elif text in _HOLDS:
            if tokens and tokens[-1].kind == "hold":
                continue  # one long dash drawn as several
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
    # A lone capital I is an octave mark standing a little way off its note.
    words = [word for word in re.findall(r"[A-Za-z]+", text) if word != "I"]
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
    # A mark with nothing after it ("m . :r .") starts a rest: the note before stops there.
    silent = Fraction(1)
    if pending and placed:
        after = Fraction(3, 4) if "." in pending and "," in pending else Fraction(1, 2) if pending.startswith(".") \
            else position + Fraction(1, 4) * len(pending)
        if placed[-1][0] < after < 1:
            silent = after
    if any(pos >= 1 for pos, _ in placed):
        problems.append("pulse punctuation runs past the pulse")
        # Fall back to equal division so the bar keeps its length.
        placed = [(Fraction(i, len(placed)), token) for i, (_, token) in enumerate(placed)]
        silent = Fraction(1)
    items: list[Item] = []
    if not placed:
        return [Item(start, start + length, "rest")], problems
    if placed[0][0] > 0:
        items.append(Item(start, start + placed[0][0] * length, "rest"))
    for number, (pos, token) in enumerate(placed):
        end = placed[number + 1][0] if number + 1 < len(placed) else silent
        begin_q, end_q = start + pos * length, start + end * length
        if token.kind == "hold":
            items.append(Item(begin_q, end_q, "hold", x=token.x))
        else:
            degree, chromatic = SYMBOLS[token.text]
            items.append(Item(begin_q, end_q, "note", degree, chromatic, token.rank, token.text, token.x))
    if silent < 1:
        items.append(Item(start + silent * length, start + length, "rest"))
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


def _stacked_time(glyphs: list[Glyph], above: float) -> tuple[int, int] | None:
    """A time signature printed as two stacked numbers above the music (6 over 8),
    which no text line holds because digits alone never make a line."""
    digits = sorted((g for g in glyphs if g.text.isdigit() and g.bottom > above + 2), key=lambda g: -g.bottom)
    for upper in digits:
        for lower in digits:
            gap = upper.bottom - lower.bottom
            if lower is not upper and abs(lower.x0 - upper.x0) < 6 and 4 < gap < 24:
                top, bottom = int(upper.text), int(lower.text)
                if top > 0 and bottom in (1, 2, 4, 8, 16, 32):
                    return top, bottom
    return None


# "Doh = F", "Doh is D", "KEY F", "KEY: A", "Key B flat major".
_KEY_LINE = re.compile(
    r"\b(?:doh|key)\s*(?:=|:|is(?=\s*[A-G])|-)?\s*([A-G])\s*(flat|sharp|[b#♭♯])?(?![a-z])", re.IGNORECASE
)
_ACCIDENTALS = {"": "", "b": "b", "♭": "b", "flat": "b", "#": "#", "♯": "#", "sharp": "#"}
# Not part of the title, the composer or the description.
_NOT_A_CREDIT = re.compile(
    r"^(?:doh|key|time)\b|^[\W\d_]*$|^\W*(?:1st|2nd)\s*(?:time|ending)\b|\bD\.?\s?[CS]\b\.?$", re.IGNORECASE
)


def _phrases(line: TextLine) -> list[tuple[str, float, float, float]]:
    """One printed line cut where it leaves a wide gap: (text, left, right, letter height)."""
    groups: list[list[Glyph]] = []
    for glyph in line.glyphs:
        if groups and glyph.x0 - groups[-1][-1].x1 < 14:
            groups[-1].append(glyph)
        else:
            groups.append([glyph])
    found = []
    for group in groups:
        text = re.sub(r"\s+", " ", TextLine(line.baseline, group).words()).strip()
        # Symbol-font glyphs (a drawn time signature) have no text of their own.
        text = "".join(c for c in text if not "\ue000" <= c <= "\uf8ff").strip()
        heights = sorted(g.top - g.bottom for g in group if g.text.isalnum())
        if text and heights:
            found.append((text, group[0].x0, group[-1].x1, heights[-1 - len(heights) // 4]))
    return found


def header_credits(lines: list[TextLine], page_width: float) -> tuple[str | None, str | None, str | None]:
    """Title, composer and description from the lines printed above the music.

    The title is set largest; names, places and dates stand at the right, as
    is the custom on choir sheets; anything else (dedication, translation of
    the title) is the description.
    """
    phrases = [
        (text, left, right, height, line.baseline)
        for line in lines for text, left, right, height in _phrases(line)
        if not _NOT_A_CREDIT.search(text)
    ]
    if not phrases:
        return None, None, None

    def at_right(phrase: tuple[str, float, float, float, float]) -> bool:
        return (phrase[1] + phrase[2]) / 2 > 0.62 * page_width and phrase[1] > 0.45 * page_width

    middle = [phrase for phrase in phrases if not at_right(phrase) and len(phrase[0]) > 1]
    tallest = max((phrase[3] for phrase in middle), default=0.0)
    heading = next((phrase for phrase in middle if phrase[3] >= 0.92 * tallest), None)
    composer: list[str] = []
    about: list[str] = []
    for phrase in phrases:
        if phrase is heading:
            continue
        (composer if at_right(phrase) else about).append(phrase[0])
    title = heading[0] if heading else None
    return title, "\n".join(composer) or None, "\n".join(about) or None


# Older Akan fonts print their own letters in the places of brackets, and some of c and j.
_AKAN_SIGNS = {"[": "ɛ", "{": "ɛ", "]": "ɔ", "}": "ɔ"}
_AKAN_LETTERS = {"c": "ɔ", "j": "ɛ", "C": "Ɔ", "J": "Ɛ"}


def _restore_akan(lines: list[TextLine], title_line: TextLine | None) -> None:
    """Turn the stand-in characters of older Akan fonts back into ɛ and ɔ, in place."""
    for line in lines:
        for position, glyph in enumerate(line.glyphs):
            if glyph.text not in _AKAN_SIGNS:
                continue
            near = [g for g in line.glyphs[max(position - 1, 0) : position + 2] if g.text.isalpha()]
            letter = _AKAN_SIGNS[glyph.text]
            glyph.text = letter.upper() if near and all(g.text.isupper() for g in near) else letter
    # "wc", "yj", "mmrj" cannot be words in any language of these sheets, so c and j are ɔ and ɛ here.
    words = [word for line in lines if line is not title_line for word in re.findall(r"[^\W\d_]+", line.words())]
    if sum(1 for word in words if re.fullmatch(r"[b-df-hj-np-tv-z]*[cj]", word) and len(word) > 1) < 3:
        return
    for line in lines:
        for glyph in line.glyphs:
            glyph.text = _AKAN_LETTERS.get(glyph.text, glyph.text)


def _header_key_and_time(lines: list[TextLine]) -> tuple[TonicPitch | None, bool, int | None, int | None]:
    doh: TonicPitch | None = None
    minor = False
    numerator = denominator = None
    for line in lines:
        text = line.text()
        match = _KEY_LINE.search(text)
        if match and doh is None:
            accidental = _ACCIDENTALS[(match.group(2) or "").lower()]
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
    words: list[TextLine] = field(default_factory=list)  # between alto and tenor, top first
    lower_words: list[TextLine] = field(default_factory=list)  # under the bass, inside the table
    top_words: list[TextLine] = field(default_factory=list)  # between soprano and alto: the soprano's own
    with_staff: bool = False  # sol-fa printed above and below the staves; bars from the system's barlines


def _has_words(line: TextLine) -> bool:
    return sum(1 for glyph in line.glyphs if glyph.text.isalpha()) >= 2


def _systems(lines: list[TextLine], rules: list[Rule]) -> list[_System]:
    voice_lines = [line for line in lines if is_notation_line(line.notation())]
    solid = [rule for rule in rules if not rule.dashed]
    systems: list[_System] = _staff_systems(voice_lines, lines, rules)
    used: set[int] = {id(line) for system in systems for line in system.lines}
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
        system = _System(members, solid, dividers, labels)
        if len(members) == 4:
            ordered = sorted(members, key=lambda member: -member.baseline)
            soprano, alto = ordered[0].baseline, ordered[1].baseline
            tenor, bass = ordered[2].baseline, ordered[3].baseline
            others = [other for other in lines if other not in voice_lines and _has_words(other)]
            system.words = sorted((o for o in others if tenor < o.baseline < alto), key=lambda o: -o.baseline)
            system.top_words = sorted((o for o in others if alto < o.baseline < soprano), key=lambda o: -o.baseline)
            if not system.words:  # the only words, printed under the soprano: everyone's
                system.words, system.top_words = system.top_words, []
            system.lower_words = sorted(
                (o for o in others if bottom - 2 <= o.baseline < bass), key=lambda o: -o.baseline
            )
        systems.append(system)
    return sorted(systems, key=lambda system: -max(line.baseline for line in system.lines))


# A barline through a whole grand staff (both staves) is at least this tall; stems are far shorter.
_SYSTEM_BARLINE = 60.0
# Sol-fa printed with a staff sits this close above the upper staff or below the lower one.
_STAFF_REACH = 30.0


def _staff_systems(voice_lines: list[TextLine], lines: list[TextLine], rules: list[Rule]) -> list[_System]:
    """Sol-fa printed with the staff: soprano over the upper staff, alto under it, tenor over
    the lower staff, bass under it. The barlines through both staves divide the bars, and
    the tall "|" in the sol-fa lines are those same barlines."""
    tall = [rule for rule in rules if not rule.dashed and rule.top - rule.bottom >= _SYSTEM_BARLINE]
    spans: list[tuple[float, float]] = []
    for rule in sorted(tall, key=lambda rule: -rule.top):
        if not any(abs(rule.top - top) < 6 and abs(rule.bottom - bottom) < 6 for bottom, top in spans):
            spans.append((rule.bottom, rule.top))
    systems: list[_System] = []
    used: set[int] = set()
    for bottom, top in spans:
        members = [
            line for line in voice_lines
            if id(line) not in used and bottom - _STAFF_REACH <= line.baseline <= top + _STAFF_REACH
        ]
        # Soprano over the staves and bass under them; a sol-fa table has its barlines through all four.
        if len(members) != 4 or max(line.baseline for line in members) <= top \
                or min(line.baseline for line in members) >= bottom:
            continue
        used.update(id(line) for line in members)
        barlines = [rule for rule in tall if abs(rule.top - top) < 6 and abs(rule.bottom - bottom) < 6]
        ordered = sorted(members, key=lambda line: -line.baseline)
        if len(barlines) < 2:  # each staff barred on its own: the sol-fa's own "|" divide the bars
            barlines = _text_barlines(ordered, barlines, bottom, top)
        for line in ordered:
            _reclaim_raised(line, [other for other in lines if other not in voice_lines])
            _strip_staff_bars(line)
        alto, tenor = ordered[1].baseline, ordered[2].baseline
        between = [
            other for other in lines
            if other not in voice_lines and tenor < other.baseline < alto and _has_words(other)
            and not _music_font(other)
        ]
        system = _System(ordered, barlines, [], [
            other for other in lines if other not in voice_lines and ordered[0].baseline + 2 <= other.baseline
            <= ordered[0].baseline + 30
        ], with_staff=True)
        # The words nearer the alto are the upper voices'; those nearer the tenor the lower voices'.
        system.words = sorted(
            (o for o in between if alto - o.baseline <= o.baseline - tenor), key=lambda o: -o.baseline
        )
        system.lower_words = sorted(
            (o for o in between if alto - o.baseline > o.baseline - tenor), key=lambda o: -o.baseline
        )
        if not system.words:
            system.words, system.lower_words = system.lower_words, []
        for words_line in between:
            words_line.tight = True
        systems.append(system)
    return systems


_STAFF_GLYPHS = set("œ™˙Œ‰∑&?{}jJn⁻")


def _text_barlines(lines: list[TextLine], edges: list[Rule], bottom: float, top: float) -> list[Rule]:
    """Barlines from the tallest "|" typed in the sol-fa lines (a shorter one is the half-bar
    mark, a short one an octave stroke): a bar ends where at least two voices have one. The
    system's left edge starts the first bar and the end of the music closes the last."""
    strokes = [g.top - g.bottom for line in lines for g in line.glyphs if g.text == "|" and not g.mark]
    letters = sorted(g.top - g.bottom for line in lines for g in line.glyphs if g.text.isalpha())
    if not strokes or not letters or max(strokes) < 1.6 * letters[len(letters) // 2]:
        return edges
    tall = 0.8 * max(strokes)
    found = [((g.x0 + g.x1) / 2, number) for number, line in enumerate(lines) for g in line.glyphs
             if g.text == "|" and not g.mark and g.top - g.bottom > tall]
    xs: list[float] = []
    group: list[tuple[float, int]] = []
    for x, number in sorted(found) + [(float("inf"), -1)]:
        if group and x - group[-1][0] > 6:
            if len({n for _, n in group}) >= 2:
                xs.append(sum(gx for gx, _ in group) / len(group))
            group = []
        group.append((x, number))
    if not xs:
        return edges
    left = min((rule.x for rule in edges), default=min(g.x0 for line in lines for g in line.glyphs) - 4)
    right = max(g.x1 for line in lines for g in line.glyphs) + 4
    inner = [x for x in xs if left + 4 < x < right - 4]
    # Before the first barline there may be only a repeat sign: that is no bar of its own.
    if inner and not any(g.text.isalpha() and g.x1 < inner[0] for line in lines for g in line.glyphs):
        left = inner.pop(0)
    cuts = [left] + inner + ([right] if xs[-1] < right - 8 else [])
    return [Rule(x, bottom, top, False) for x in cuts]


def _reclaim_raised(line: TextLine, others: list[TextLine]) -> None:
    """A hold dash and an upper tick sit a little above the sol-fa baseline, so a label line
    printed just above ("2.", "cresc.") can take them; give back the ones at the sol-fa's height."""
    letters = [g for g in line.glyphs if g.text.isalpha()]
    if not letters:
        return
    left, right = min(g.x0 for g in letters) - 20, max(g.x1 for g in letters) + 40
    for other in others:
        if not 0 < other.baseline - line.baseline < 8:
            continue
        taken = [
            g for g in other.glyphs if left <= g.x0 <= right and (
                (g.text in _HOLDS and 1.5 <= g.bottom - line.baseline <= 3.2)
                or (g.text in _UPPER_TICKS and any(0 <= g.x0 - n.x1 < 3 for n in letters)
                    and 2 <= g.bottom - line.baseline <= 6)
            )
        ]
        if taken:
            other.glyphs = [g for g in other.glyphs if g not in taken]
            line.glyphs = sorted(line.glyphs + taken, key=lambda g: g.x0)


def _music_font(line: TextLine) -> bool:
    """A line of staff symbols (notes, rests, clefs) that a music font prints as letters."""
    return sum(glyph.text in _STAFF_GLYPHS for glyph in line.glyphs) * 2 >= len(line.glyphs)


# The letters a sol-fa note ends in: d r m f s l t, and the chromatic fe, ta, lo...
_SOLFA_LETTERS = set("drmfsltaeo")


def _strip_staff_bars(line: TextLine) -> None:
    """Keep the sol-fa: drop the barline strokes (the tallest "|"), staff symbols a music font
    prints as letters, and digits (bar numbers and "1." "2." endings; octaves are strokes here)."""
    line.glyphs = [
        g for g in line.glyphs if g.text not in _STAFF_GLYPHS and not g.text.isdigit()
        # a word printed just above the sol-fa ("so") is not a note
        and not (g.text.isalpha() and g.bottom - line.baseline > 2.5)
        # a dot set well above the line is no half-beat mark (those sit on the line)
        and not (g.text == "." and g.bottom - line.baseline > 3.5)
    ]
    # Some fonts set the low-octave stroke as tall as the letters: it is the stroke that touches
    # its note ("t|" is t,; "t||" two octaves), where a half-bar mark stands apart.
    letters = sorted(g.top - g.bottom for g in line.glyphs if g.text.isalpha())
    letter = letters[len(letters) // 2] if letters else 0.0
    for before, g, after in zip(line.glyphs[:-1], line.glyphs[1:], [*line.glyphs[2:], None], strict=True):
        height = g.top - g.bottom
        # A half-bar mark set close to its note is followed by the next note; a stroke is not.
        next_note = after is not None and after.text.isalpha() and after.x0 - g.x1 < 12
        if g.text == "|" and not g.mark and not next_note and height <= 1.25 * letter and g.x0 - before.x1 < 3 and (
            before.text in _SOLFA_LETTERS
            # a second stroke is set like the first; a taller one after it is the half-bar mark
            or (before.mark < 0 and abs(height - (before.top - before.bottom)) < 1)
        ):
            g.mark = -1
    # A half-bar mark printed twice over itself is one mark.
    line.glyphs = [g for number, g in enumerate(line.glyphs) if not (
        g.text == "|" and not g.mark and number and any(
            other.text == "|" and not other.mark and 0 <= g.x0 - other.x0 < 6
            and abs((g.top - g.bottom) - (other.top - other.bottom)) < 1
            for other in line.glyphs[max(0, number - 3) : number]
        )
    )]
    strokes = [g.top - g.bottom for g in line.glyphs if g.text == "|" and not g.mark]
    letters = sorted(g.top - g.bottom for g in line.glyphs if g.text.isalpha())
    if strokes and letters:
        tallest = max(strokes)
        if tallest > 1.6 * letters[len(letters) // 2]:
            line.glyphs = [g for g in line.glyphs if not (g.text == "|" and g.top - g.bottom > 0.8 * tallest)]


_HYPHENS = {"-", "–", "—", "‐", "‑"}


def _syllables(line: TextLine) -> list[Syllable]:
    """A words line -> syllables. Syllables of one word are joined by a hyphen
    (``po-wer``, ``de – vil``) or, on sheets that use no hyphens, only set
    apart by a gap with no space in the text (``Mi da``)."""
    pieces: list[tuple[str, float, bool]] = []  # text, x, joined to the previous piece
    text = ""
    x = 0.0
    joined = False
    hyphen = False
    previous: Glyph | None = None
    apart = _syllable_gap(line) if line.tight else 3.0
    # A tone mark set as a raised stroke ("kwā") goes on the letter after it in the text.
    marked = {
        id(next((g for g in line.glyphs[number + 1:] if g.text.isalpha()), stroke))
        for number, stroke in enumerate(line.glyphs) if stroke.text == "⁻"
    }
    for glyph in line.glyphs:
        if glyph.text == "⁻":
            continue
        gap = glyph.x0 - previous.x1 if previous is not None else 99.0
        if glyph.text in _HYPHENS:
            if text:
                pieces.append((text, x, joined))
                text = ""
            hyphen = bool(pieces)
            previous = glyph
            continue
        if text and (glyph.space_before or gap > apart):
            pieces.append((text, x, joined))
            text = ""
            hyphen = hyphen or not glyph.space_before
        letter = glyph.text + ("\u0304" if id(glyph) in marked else "")
        if not text:
            text, x = letter, glyph.x0
            # A comma or full stop ends the word, whatever the gap after it.
            joined = hyphen and bool(pieces) and not pieces[-1][0].endswith((",", ";", ".", "!", "?"))
            hyphen = False
        else:
            if glyph.text.isalpha() and not any(ch.isalpha() for ch in text):
                x = glyph.x0  # placed by its first letter, not by an apostrophe before it
            text += letter
        previous = glyph
    if text:
        pieces.append((text, x, joined))
    syllables: list[Syllable] = []
    for index, (piece, where, joined_before) in enumerate(pieces):
        word = unicodedata.normalize("NFC", piece.strip(":;|_"))
        if not any(ch.isalpha() for ch in word):
            continue
        joined_after = index + 1 < len(pieces) and pieces[index + 1][2]
        syllabic: Literal["single", "begin", "middle", "end"] = (
            "middle" if joined_before and joined_after
            else "begin" if joined_after
            else "end" if joined_before
            else "single"
        )
        syllables.append(Syllable(word, where, syllabic))
    return syllables


def _syllable_gap(line: TextLine) -> float:
    """On a sheet that sets words apart only by gaps, the gap that parts two syllables: the
    letters of a syllable sit close and the syllables clearly wider apart, so the line's own
    gaps show where one ends: the first clear jump up from the gaps between letters (the gaps
    between phrases are wider again). Never more than a third of the letters' height: a larger
    type sets its letters wider apart. 1.4 points when there is no such jump."""
    gaps = sorted({
        round(b.x0 - a.x1, 1) for a, b in zip(line.glyphs, line.glyphs[1:], strict=False)
        if a.text.isalpha() and b.text.isalpha() and b.x0 - a.x1 > 0
    })
    small = sorted(g.top - g.bottom for g in line.glyphs if g.text in "aceimnorsuvwxz")
    most = max(1.4, 0.31 * small[len(small) // 2]) if small else 1.4
    for low, high in zip(gaps, gaps[1:], strict=False):
        if low >= 0.3 and high >= 1.2 and high / low > 1.8:
            return min((low * high) ** 0.5, most)
    return 1.4


_MARK_PATTERNS: list[tuple[re.Pattern[str], str, str | None]] = [
    # "(1) DC": the first time through, go back to the start (a repeat to the beginning).
    (re.compile(r"\(\s*1\s*\)\s*D\.?\s?C\.?", re.I), "repeat", "start"),
    (re.compile(r"\(?\s*go\s*to\s*#\s*\)?", re.I), "jump", "dalsegno"),
    (re.compile(r"\(?\s*go\s*to\s*(?:the\s*)?(?:beginning|start|top)\s*\)?", re.I), "jump", "dacapo"),
    (re.compile(r"(?<![\w#])#(?![\w#])"), "segno", "segno"),
    # Small letters need their full stops: "deeds." and "and come" are words.
    (re.compile(r"(?<![A-Za-z])(?:D\.?\s?C|d\.\s?c)(?![A-Za-z])\.?(?:\s*(?i:al\s*(?:Fine|Coda)))?"),
     "jump", "dacapo"),
    (re.compile(r"(?<![A-Za-z])(?:D\.?\s?S|d\.\s?s)(?![A-Za-z])\.?(?:\s*(?i:al\s*(?:Fine|Coda)))?"),
     "jump", "dalsegno"),
    (re.compile(r"\bTo\s*Coda\b", re.I), "jump", "tocoda"),
    (re.compile(r"\bFine\b", re.I), "jump", "fine"),
    (re.compile(r"\bCoda\b", re.I), "coda", "coda"),
    (re.compile(r"\bSegno\b", re.I), "segno", "segno"),
    (
        re.compile(
            r"\b(?:cresc(?:endo)?|cres|decresc(?:endo)?|dim(?:in)?(?:uendo)?|rit(?:ard)?|rall|accel|a\s*tempo)\b\.?",
            re.I,
        ),
        "words",
        None,
    ),
    (re.compile(r"(?<![A-Za-z])(?:ppp|pp|p|mp|mf|f|ff|fff|sfz|sf)(?![A-Za-z])"), "dynamic", None),
]


_WORDS_LINE_KINDS = {"jump", "repeat"}  # instructions sometimes printed in the words line


def _marks_in(
    labels: list[TextLine], left: float, right: float, kinds: set[str] | None = None
) -> list[tuple[float, str, str, str]]:
    """Markings printed above the soprano in one bar: dynamics, cresc./dim./rit.,
    D.C./D.S./Fine/Coda, the segno "#". Returns (x, kind, value, printed text);
    ``kinds`` keeps only some kinds (a words line can hold "(go to #)")."""
    return [(x0, kind, value, text) for x0, _x1, kind, value, text in _marks_spans(labels, left, right, kinds)]


def _marks_spans(
    labels: list[TextLine], left: float, right: float, kinds: set[str] | None = None
) -> list[tuple[float, float, str, str, str]]:
    glyphs = sorted(
        (g for label in labels for g in label.glyphs if left < (g.x0 + g.x1) / 2 < right),
        key=lambda g: g.x0,
    )
    text = ""
    xs: list[float] = []
    previous: Glyph | None = None
    x_ends: list[float] = []
    for glyph in glyphs:
        if previous is not None and (glyph.space_before or glyph.x0 - previous.x1 > 3.0):
            text += " "
            xs.append(glyph.x0)
            x_ends.append(glyph.x0)
        text += glyph.text
        xs.extend([glyph.x0] * len(glyph.text))
        x_ends.extend([glyph.x1] * len(glyph.text))
        previous = glyph
    found: list[tuple[float, float, str, str, str]] = []
    taken: list[range] = []
    for pattern, kind, value in _MARK_PATTERNS:
        if kinds is not None and kind not in kinds:
            continue
        for match in pattern.finditer(text):
            printed = " ".join(match.group(0).split())
            if not printed.strip("() "):
                continue
            # Among the words, "fine" and "go to the top" may well be sung.
            if kinds is not None and not printed.startswith("(") and printed != printed.upper():
                continue
            span = range(match.start(), match.end())
            if any(set(span) & set(other) for other in taken):
                continue
            taken.append(span)
            found.append((xs[match.start()], x_ends[match.end() - 1], kind, value or printed, printed))
    return sorted(found)


def _sung(
    line: TextLine, spans: list[tuple[float, float]], said: list[tuple[float, float, str, str, str]]
) -> list[Syllable]:
    """A words line's syllables inside the bars, minus any instruction printed in it."""
    return [
        syl for syl in _syllables_in(line, spans)
        if not any(x0 - 1 <= syl.x <= x1 + 1 for x0, x1, *_ in said)
    ]


def _syllables_in(line: TextLine, spans: list[tuple[float, float]]) -> list[Syllable]:
    """The syllables of a words line that sit inside the given bars."""
    return [syl for syl in _syllables(line) if any(left < syl.x + 1 < right for left, right in spans)]


def _system_top(system: _System) -> float:
    """Where the music of a system begins at the top (the header is above it)."""
    if system.with_staff:
        return max(glyph.top for glyph in system.lines[0].glyphs)
    return max(r.top for r in system.barlines if r.bottom - 2 <= system.lines[0].baseline <= r.top + 2)


def _bar_place(page: object, number: int, system: _System, left: float, right: float) -> list[SheetPlace]:
    """A bar of a system as a box on its page, which is measured from the bottom up."""
    if page.get_rotation():  # type: ignore[attr-defined]  # the text of a turned page keeps its own directions
        return []
    edge, floor, far, ceiling = page.get_cropbox()  # type: ignore[attr-defined]
    last = [*system.lines, *system.words, *system.lower_words]
    bottom = min(line.baseline for line in last) - 5
    width, height = far - edge, ceiling - floor
    place = SheetPlace.of(
        number, (left - edge) / width, (ceiling - _system_top(system) - 2) / height,
        (right - edge) / width, (ceiling - bottom) / height,
    )
    return [place] if place else []


def _barlines_for(line: TextLine, rules: list[Rule], with_staff: bool = False) -> list[float]:
    xs = sorted(rule.x for rule in rules if with_staff or rule.bottom - 2 <= line.baseline <= rule.top + 2)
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


def _settle_border(before: list[Token], after: list[Token]) -> None:
    """A dash printed over the barline belongs to the bar that is waiting for it."""
    if len(after) > 1 and after[0].kind == "hold" and after[1].kind == "note" and before and before[-1].kind == "sep":
        before.append(after.pop(0))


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
    words: list[list[list[Syllable]]] = []
    lower_words: list[list[list[Syllable]]] = []
    top_words: list[list[list[Syllable]]] = []
    marks: list[list[tuple[float, str, str, str]]] = []
    places: list[list[SheetPlace]] = []
    header_lines: list[TextLine] = []
    stacked_time: tuple[int, int] | None = None
    title = ""
    composer: str | None = None
    subtitle: str | None = None
    with_staff = False
    first_labels: list[TextLine] = []
    try:
        for page_index, page in enumerate(document):
            glyphs = _page_glyphs(page)
            lines = _text_lines(glyphs)
            rules = _page_rules(page)
            systems = _systems(lines, rules)
            sol_fa = {id(line) for system in systems for line in system.lines}
            with_staff = with_staff or any(system.with_staff for system in systems)
            if page_index == 0:
                first_top = max((_system_top(s) for s in systems if s.lines), default=0.0)
                header_lines = [line for line in lines if line.baseline > first_top + 2]
                first_labels = next((s.labels for s in systems if s.lines), [])
                credit_lines = {id(line) for line in header_lines}
                heading = max(header_lines, key=lambda line: max((g.top - g.bottom for g in line.glyphs), default=0.0),
                              default=None)
                _restore_akan(
                    [line for line in lines if id(line) not in sol_fa
                     and (id(line) not in credit_lines or line is heading)], heading,
                )
                found_title, composer, subtitle = header_credits(header_lines, page.get_size()[0])
                title = found_title or ""
                stacked_time = _stacked_time(glyphs, first_top)
                first = next((s for s in systems if s.lines and s.with_staff), None)
                if stacked_time is None and first is not None and len(first.barlines) > 1:
                    # With the staff, the time is printed on the staves, before the first bar's notes.
                    start = sorted(rule.x for rule in first.barlines)[1]
                    stacked_time = _stacked_time(
                        [g for g in glyphs if g.x1 < start], min(line.baseline for line in first.lines) - 30
                    )
            else:
                _restore_akan([line for line in lines if id(line) not in sol_fa], None)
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
                line_cells = [_cells(line, _barlines_for(line, system.barlines, system.with_staff))
                              for line in system.lines]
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
                # Only lines with words inside the bars count (a side note
                # can sit in an empty cell of the table), so verse numbers
                # follow the printed lines.
                spans = [(left, right) for left, right, _ in line_cells[0]]

                upper_lines = system.words or system.lower_words
                lower_lines = system.lower_words if system.words else []
                said = [
                    span
                    for line in upper_lines + lower_lines
                    for span in _marks_spans([line], spans[0][0], float("inf"), _WORDS_LINE_KINDS)
                ] if spans else []
                upper = [found for found in (_sung(line, spans, said) for line in upper_lines) if found]
                lower = [found for found in (_sung(line, spans, said) for line in lower_lines) if found]
                own = [found for found in (_sung(line, spans, said) for line in system.top_words) if found]
                for cell_index, (left, right, _) in enumerate(line_cells[0]):
                    reach_left = float("-inf") if cell_index == 0 else left
                    reach_right = float("inf") if cell_index == len(line_cells[0]) - 1 else right
                    places.append(_bar_place(page, page_index + 1, system, left, right))
                    marks.append(
                        _marks_in(system.labels, reach_left, reach_right)
                        + [(x0, kind, value, text) for x0, _x1, kind, value, text in said if left < x0 + 1 < right
                           or (cell_index == len(line_cells[0]) - 1 and x0 + 1 >= right)]
                    )
                    words.append([[syl for syl in line if left < syl.x + 1 < right] for line in upper])
                    lower_words.append([[syl for syl in line if left < syl.x + 1 < right] for line in lower])
                    top_words.append([[syl for syl in line if left < syl.x + 1 < right] for line in own])
                for voice, line, cells in zip(VOICES, system.lines, line_cells, strict=True):
                    started = len(raw_bars[voice])
                    for left, right, cell_glyphs in cells:
                        dividers = [r.x for r in system.dividers if left < r.x < right
                                    and r.bottom - 2 <= line.baseline <= r.top + 2]
                        tokens = _tokens(cell_glyphs, dividers)
                        ending = _ending_number(system.labels, left, right)
                        if len(raw_bars[voice]) > started:
                            _settle_border(raw_bars[voice][-1][0], tokens)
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
    if doh is None:  # "Doh is D" printed just over the first line of sol-fa
        doh, minor = _header_key_and_time(first_labels)[:2]
    if numerator is None and stacked_time is not None:
        numerator, denominator = stacked_time
    pulse_counts = Counter(
        len(_split_pulses(tokens)) for tokens, _, _ in raw_bars["S"] if any(t.kind != "sep" for t in tokens)
    )
    if numerator is None:
        guess = max((count for count, _ in pulse_counts.most_common(2)), default=4)
        # Six, nine or twelve pulses to a bar are compound time.
        numerator, denominator = guess, 8 if guess in (6, 9, 12) else 4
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
    # Printed with the staff, a lower voice is written either against the soprano's doh, so most
    # of its notes carry a low mark, or in its own octave, with few marks; a sheet may mix them.
    one_doh: list[str] = []
    for voice in ("T", "B"):
        ranks = [item.rank for bar in voice_bars[voice] for item in bar.items if item.kind == "note"]
        if with_staff and ranks and sum(rank < 0 for rank in ranks) * 2 >= len(ranks):
            one_doh.append(voice)
    return TonicLayout(
        title, doh, minor, numerator, denominator, voice_bars, findings,
        words=words, lower_words=lower_words, top_words=top_words, marks=marks, places=places,
        composer=composer, subtitle=subtitle,
        one_doh=tuple(one_doh),
    )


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


# A note sits a sixth or more away from the notes on both sides of it.
_STRAY_LEAP = 8
# Moved an octave, it is within a fourth of both of them.
_NEAR_LEAP = 5


def _fix_missing_octave_marks(events_by_bar: list[list[MusicEvent]], voices: list[str]) -> list[VerificationFinding]:
    """Copyists sometimes leave the octave mark off a note. When an unmarked
    note leaps a sixth or more away from the notes on both sides, crosses the
    next voice, and an octave's move puts it back in the line, it is moved."""
    events = [event for bar in events_by_bar for event in bar]

    def sounding(voice: str, at: Fraction) -> MusicEvent | None:
        for event in events:
            start = Fraction(event.onset)
            if event.part_id == voice and event.kind == "note" and start <= at < start + Fraction(event.duration):
                return event
        return None

    findings: list[VerificationFinding] = []
    for index, voice in enumerate(voices):
        above = voices[index - 1] if index > 0 else None
        below = voices[index + 1] if index + 1 < len(voices) else None
        notes = sorted(
            (e for e in events if e.part_id == voice and e.kind == "note" and e.tie in ("none", "start")),
            key=lambda e: Fraction(e.onset),
        )
        for before, event, after in zip(notes, notes[1:], notes[2:], strict=False):
            assert event.pitch is not None and before.pitch is not None and after.pitch is not None
            here, left, right = event.pitch.midi, before.pitch.midi, after.pitch.midi
            if min(abs(here - left), abs(here - right)) < _STRAY_LEAP or (left > here) != (right > here):
                continue
            shift = 12 if left > here else -12
            if max(abs(here + shift - left), abs(here + shift - right)) > _NEAR_LEAP:
                continue
            at = Fraction(event.onset)
            other = sounding(above, at) if shift > 0 and above else sounding(below, at) if below else None
            if other is None or other.pitch is None:
                continue
            crossed = other.pitch.midi > here if shift > 0 else other.pitch.midi < here
            if not crossed:
                continue
            # Move the note and the notes tied on from it.
            moved: MusicEvent | None = event
            while moved is not None and moved.pitch is not None:
                moved.pitch = moved.pitch.model_copy(update={"octave": moved.pitch.octave + shift // 12})
                if moved.tie not in ("start", "continue"):
                    break
                end = Fraction(moved.onset) + Fraction(moved.duration)
                moved = next(
                    (e for e in events if e.part_id == voice and e.kind == "note" and Fraction(e.onset) == end),
                    None,
                )
            findings.append(
                VerificationFinding(
                    code="R_TONIC_OCTAVE_MARK",
                    severity="review",
                    message=(
                        f"Bar {event.measure_id[1:]} ({VOICE_LABELS[voice].lower()}): a note printed without an "
                        f"octave mark was read an octave {'higher' if shift > 0 else 'lower'} to follow the line. "
                        "Check it."
                    ),
                    affected=[event.measure_id],
                )
            )
    return findings


def _fifths_of_major(doh: TonicPitch) -> int:
    for fifths in range(-7, 8):
        if major_tonic_of_fifths(fifths) == doh:
            return fifths
    raise TonicLayoutError(f"No standard key signature has doh {doh.name()}")


def _bar_markings(
    layout: TonicLayout, voices: list[str], bar_count: int, lengths: list[Fraction]
) -> list[list[Marking]]:
    """Markings per bar, each placed at the soprano symbol printed nearest below it."""
    out: list[list[Marking]] = [[] for _ in range(bar_count)]
    top = voices[0]
    for index in range(min(bar_count, len(layout.marks))):
        items = [item for item in layout.voice_bars[top][index].items if item.kind != "rest"]
        for x, kind, value, text in layout.marks[index]:
            if kind == "repeat":
                # Kept as printed for the reader; playback uses the bar's repeat sign.
                out[index].append(Marking(kind="words", value=text, offset=format_fraction(lengths[index])))
                continue
            nearest = min(items, key=lambda item: abs(item.x - x), default=None)
            offset = min(nearest.start, lengths[index]) if nearest is not None else Fraction(0)
            out[index].append(
                Marking(
                    kind=kind,  # type: ignore[arg-type]
                    value=value,
                    text=text if text != value else None,
                    offset=format_fraction(offset),
                )
            )
    return out


_SKIP_SYLLABLE = 30.0  # cost of leaving a syllable off the main voice
_MATCH_REACH = 40.0  # a syllable is never matched to a note further away than this
_NEAR = 12.0  # how close another voice's note must be to take a skipped syllable


def _set_words(event: MusicEvent, verse: int, text: str, syllabic: str) -> None:
    if verse == 1:
        event.lyric = text
        event.lyric_syllabic = syllabic  # type: ignore[assignment]
        return
    event.more_lyrics = [v for v in event.more_lyrics if v.verse != verse] + [
        LyricVerse(verse=verse, text=text, syllabic=syllabic)  # type: ignore[arg-type]
    ]
    event.more_lyrics.sort(key=lambda v: v.verse)


def _joined(first: str, second: str) -> str:
    """Syllabic of two syllables sung on one note ("su" + "a" -> "suà")."""
    starts_joined = first in ("middle", "end")
    ends_joined = second in ("begin", "middle")
    return {(False, False): "single", (False, True): "begin", (True, False): "end", (True, True): "middle"}[
        (starts_joined, ends_joined)
    ]


def _place_line(
    line: list[Syllable], notes: list[list[tuple[float, MusicEvent]]], verse: int
) -> tuple[int, int]:
    """Put one printed line of one bar on the notes; ``notes`` is per voice, in
    order of preference (the first is the voice the words follow).

    Syllables are matched to the main voice's notes in order, as close as
    possible (words are not always set right under their note): an in-order
    alignment that may pass over notes (melismas) and, at a cost, syllables. A
    passed-over syllable goes to another voice's note right below it (the main
    voice is holding), else it is sung on the previous syllable's note
    ("su a" -> one note) or, at the start of the bar, with the next one, else
    on the nearest free note of any voice.
    Returns (placed, left out).
    """
    main = sorted(notes[0], key=lambda pair: pair[0]) if notes else []
    n, m = len(line), len(main)
    inf = float("inf")
    cost = [[inf] * (m + 1) for _ in range(n + 1)]
    step: list[list[str]] = [[""] * (m + 1) for _ in range(n + 1)]
    for j in range(m + 1):
        cost[0][j] = 0.0
        step[0][j] = "note" if j else ""
    for i in range(n + 1):
        for j in range(m + 1):
            here = cost[i][j]
            if here == inf:
                continue
            if j < m and here < cost[i][j + 1]:
                cost[i][j + 1], step[i][j + 1] = here, "note"
            if i < n and here + _SKIP_SYLLABLE < cost[i + 1][j]:
                cost[i + 1][j], step[i + 1][j] = here + _SKIP_SYLLABLE, "syl"
            if i < n and j < m:
                distance = abs(main[j][0] - line[i].x)
                if distance <= _MATCH_REACH and here + distance < cost[i + 1][j + 1]:
                    cost[i + 1][j + 1], step[i + 1][j + 1] = here + distance, "match"
    matched: dict[int, MusicEvent] = {}
    i, j = n, m
    while i > 0 or j > 0:
        move = step[i][j]
        if move == "match":
            matched[i - 1] = main[j - 1][1]
            i, j = i - 1, j - 1
        elif move == "syl":
            i -= 1
        else:
            j -= 1

    used = {id(event) for event in matched.values()}
    placed = missed = 0
    previous: tuple[MusicEvent, Syllable] | None = None
    waiting: Syllable | None = None  # a syllable that took on the one before it
    for index, syllable in enumerate(line):
        if waiting is not None:
            syllable, waiting = waiting, None
        event = matched.get(index)
        if event is None:
            near = [
                (number, abs(x - syllable.x), ev) for number, voice_notes in enumerate(notes[1:])
                for x, ev in voice_notes
                if id(ev) not in used and abs(x - syllable.x) <= _NEAR
                # A note struck together with the main voice sings the main voice's syllable.
                and not any(ev.onset == sung.onset for _x, sung in main)
            ]
            if near:  # the same voice all along, so a line is not shared out between two
                event = min(near, key=lambda item: item[:2])[2]
            elif previous is not None:
                before, said = previous
                text = f"{said.text} {syllable.text}"
                syllabic = _joined(said.syllabic, syllable.syllabic)
                _set_words(before, verse, text, syllabic)
                previous = (before, Syllable(text, said.x, syllabic))  # type: ignore[arg-type]
                placed += 1
                continue
            elif index + 1 < len(line):
                following = line[index + 1]
                link = "-" if syllable.syllabic in ("begin", "middle") else " "
                text = f"{syllable.text}{link}{following.text}"
                syllabic = _joined(syllable.syllabic, following.syllabic)
                waiting = Syllable(text, following.x, syllabic)  # type: ignore[arg-type]
                placed += 1
                continue
            else:
                spare = [
                    (abs(x - syllable.x), ev) for voice_notes in notes for x, ev in voice_notes if id(ev) not in used
                ]
                if not spare:
                    missed += 1
                    continue
                event = min(spare, key=lambda pair: pair[0])[1]
        used.add(id(event))
        _set_words(event, verse, syllable.text, syllable.syllabic)
        previous = (event, syllable)
        placed += 1
    return placed, missed


def _attach_words(
    layout: TonicLayout,
    struck: dict[str, list[list[tuple[float, MusicEvent]]]],
    bar_count: int,
) -> list[VerificationFinding]:
    """Put each syllable on the note printed above it.

    The words lines between alto and tenor are sung by every voice; a syllable
    goes to the soprano note above it, or to the first other upper voice that
    strikes a note there (the soprano may be holding). Lines under the bass
    belong to the bass. Each printed line keeps its place as a verse (top line
    verse 1). A syllable with no note right above it takes the nearest free
    note after the previous syllable.
    """
    unplaced: list[str] = []
    placed = 0

    def calls(index: int) -> bool:
        return index < len(layout.top_words) and any(layout.top_words[index])

    for printed, order in ((layout.top_words, ("S",)), (layout.words, ("S", "A", "T")), (layout.lower_words, ("B",))):
        for index in range(min(bar_count, len(printed))):
            # Where the soprano sings words of its own, the others answer on the middle line.
            heard = ("A", "T") if printed is layout.words and calls(index) else order
            voices = [voice for voice in heard if voice in struck]
            if not voices:
                continue
            notes = [struck[voice][index] for voice in voices]
            for verse, line in enumerate(printed[index], start=1):
                done, missed = _place_line(line, notes, verse)
                placed += done
                unplaced.extend([f"m{index + 1}"] * missed)
    for row in layout.sung:
        # A note inside a slur is sung on the syllable before it.
        notes = [
            [(x, event) for index in row.bars if index < bar_count for x, event in struck[voice][index]
             if event.slur not in ("continue", "stop")]
            for voice in row.voices if voice in struck
        ]
        if notes:
            done, missed = _place_line(row.syllables, notes, row.verse)
            placed += done
            unplaced.extend([f"m{row.bars.start + 1}"] * missed)
    findings: list[VerificationFinding] = []
    if placed:
        findings.append(
            VerificationFinding(
                code="R_TONIC_LYRICS",
                severity="review",
                message="The words were read from the sheet; check that each syllable sits under the right note.",
                affected=["lyrics"],
            )
        )
    if unplaced:
        missed_bars = sorted(set(unplaced), key=lambda m: int(m[1:]))
        findings.append(
            VerificationFinding(
                code="R_TONIC_LYRICS_UNPLACED",
                severity="review",
                message=f"{len(unplaced)} syllable(s) had no free note to go under and were left out.",
                affected=missed_bars,
            )
        )
    return findings


def _blank_after(items: list[Item], at: int) -> Fraction | None:
    """Where the note before a blank was struck, when the blank sits between two notes."""
    if items[at].kind != "rest" or not any(item.kind == "note" for item in items[at + 1 :]):
        return None
    before = at - 1
    while before >= 0 and items[before].kind == "hold":
        before -= 1
    return items[before].start if before >= 0 and items[before].kind == "note" else None


def _fill_blank_holds(
    layout: TonicLayout, voices: list[str], bar_count: int, first_number: int
) -> list[VerificationFinding]:
    """Write in the "-" that some sheets leave out.

    A blank is a rest. But when another voice struck its note at the same
    moment and prints "-" in that very place, the blank is the same held note.
    When no voice prints it, nothing on the sheet tells a held note from a
    rest, so it stays a rest. In 6/8 and its like, note-blank-note inside one
    beat is so often a long-short pair that the bar is put up for checking.
    """
    numerator, denominator = layout.numerator or 4, layout.denominator or 4
    pulse = Fraction(4, denominator)
    compound = numerator >= 6 and numerator % 3 == 0
    filled: dict[int, list[str]] = {}
    unsure: list[int] = []
    for index in range(bar_count):
        bars = {voice: layout.voice_bars[voice][index].items for voice in voices}
        held: set[tuple[Fraction, Fraction, Fraction]] = set()  # struck, start, end
        for items in bars.values():
            struck: Fraction | None = None
            for item in items:
                if item.kind == "hold" and struck is not None:
                    held.add((struck, item.start, item.end))
                elif item.kind != "hold":
                    struck = item.start if item.kind == "note" else None
        for voice, items in bars.items():
            for at, item in enumerate(items):
                onset = _blank_after(items, at)
                if onset is not None and (onset, item.start, item.end) in held:
                    item.kind = "hold"
                    if voice not in filled.setdefault(index, []):
                        filled[index].append(voice)
        single = [
            {items[at].start for at in range(len(items))
             if _blank_after(items, at) is not None and items[at + 1].kind == "note"
             and items[at].start % (3 * pulse) == pulse and items[at].end - items[at].start == pulse}
            for items in bars.values()
        ]
        if compound and set.intersection(*single):
            unsure.append(index)
    findings = [
        VerificationFinding(
            code="R_TONIC_HOLD_FILLED",
            severity="review",
            message=(
                f"Bar {index + first_number} ({', '.join(VOICE_LABELS[voice].lower() for voice in names)}): a blank "
                "was read as a held note (-), as another voice prints it. Make it a rest if the voices differ there."
            ),
            affected=[f"m{index + 1}"],
        )
        for index, names in sorted(filled.items())
    ]
    findings += [
        VerificationFinding(
            code="R_TONIC_BLANK",
            severity="review",
            message=(
                f"Bar {index + first_number}: the sheet leaves a blank between two notes in every voice, which is read "
                "as a rest. If the note is held there, make it longer so that it prints as -."
            ),
            affected=[f"m{index + 1}"],
        )
        for index in unsure
    ]
    return findings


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
        raise TonicKeyError("The sheet does not state its key (for example 'Doh = F'); choose the key")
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

    first_number = 0 if lengths[0] < full else 1  # a pickup is bar 0
    findings.extend(_fill_blank_holds(layout, voices, bar_count, first_number))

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
            doh.pc, profile.octave_reference, profile.octave_tie_resolves,
            part_is_lower_staff(voice) and voice not in layout.one_doh,
        )
        for voice in voices
    }
    starts: list[Fraction] = []
    offset = Fraction(0)
    for length in lengths:
        starts.append(offset)
        offset += length

    events_by_bar: list[list[MusicEvent]] = [[] for _ in range(bar_count)]
    # voice -> bar -> (printed x, event) of every note struck in that bar, for the words.
    struck: dict[str, list[list[tuple[float, MusicEvent]]]] = {
        voice: [[] for _ in range(bar_count)] for voice in voices
    }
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
                    last.slur = item.slur
                    struck[voice][index].append((item.x, last))
                elif item.kind == "hold":
                    if resumed and start == base and before_endings is not None and before_endings.kind == "note":
                        last = new_event(start, end, "note", before_endings.pitch)
                        last.tie = "stop"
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
                            if last.slur in ("start", "continue"):
                                continued.slur = "continue"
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

    findings.extend(_fix_missing_octave_marks(events_by_bar, voices))
    findings.extend(_attach_words(layout, struck, bar_count))
    key_signature = KeySignature(fifths=fifths, mode="minor" if layout.minor else "major")
    markings = _bar_markings(layout, voices, bar_count, lengths)
    repeat_ends = {
        index for index in range(min(bar_count, len(layout.marks)))
        if any(kind == "repeat" for _x, kind, _v, _t in layout.marks[index])
    }
    measures = [
        Measure(
            measure_id=f"m{index + 1}",
            number=index + (0 if lengths[0] < full else 1),
            label=str(index + (0 if lengths[0] < full else 1)),
            time_signature=signature,
            key_signature=key_signature,
            is_pickup=index == 0 and lengths[0] < full,
            repeat_ending=layout.voice_bars[voices[0]][index].ending,
            repeat_end=index in repeat_ends,
            start_offset=format_fraction(starts[index]),
            events=events_by_bar[index],
            markings=markings[index],
            sheet=layout.places[index] if index < len(layout.places) else [],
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
    key_tonic = transpose_tonic(doh, -2, -3) if layout.minor and not doh_minor else doh
    context = KeyContext(tonic=key_tonic.name(), mode="minor" if layout.minor else "major", source="user")
    score = NormalizedScore(
        movement_title=layout.title or source_name, composer=layout.composer, subtitle=layout.subtitle,
        parts=parts, measures=measures,
    )
    return score, context, findings


def _is_scan(data: bytes) -> bool:
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(data)
    try:
        return all(page.get_textpage().count_chars() < 60 for page in document)
    finally:
        document.close()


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
        if _is_scan(data):
            raise TonicScanError("The pages are pictures, so there is no text to read")
        raise TonicLayoutError("No soprano/alto/tenor/bass sol-fa lines were found in the PDF")
    doh_override: TonicPitch | None = None
    if tonic:
        key_tonic = parse_tonic(tonic)
        layout.minor = mode == "minor"
        profile = ProfileRegistry().get(profile_id)
        doh_override = transpose_tonic(key_tonic, 2, 3) if layout.minor and profile.minor_basis == "la" else key_tonic
    return layout_to_score(layout, source_name=source_name, doh_override=doh_override, profile_id=profile_id)
