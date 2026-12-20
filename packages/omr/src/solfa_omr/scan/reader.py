"""Pictures of printed sol-fa -> one song, with every bar the reader doubts put up for checking."""

from __future__ import annotations

import re
import shutil
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Literal

import cv2
import numpy as np

from music_engine.models.findings import VerificationFinding
from music_engine.models.score import KeyContext, NormalizedScore, SheetPlace
from music_engine.solfa.profiles import DEFAULT_PROFILE_ID, ProfileRegistry
from music_engine.theory.keys import TonicPitch, parse_tonic, transpose_tonic
from solfa_omr.scan.letters import NOTE, Reading, beats, read_page, usual_beats
from solfa_omr.scan.page import Page, System, find_music, levelled, moved, pictures, place_of, slurs, strips
from solfa_omr.scan.words import ReadRow, read_words
from solfa_omr.tonic_layout import (
    VOICE_LABELS,
    VOICES,
    ReadBar,
    SungLine,
    Syllable,
    Token,
    TonicKeyError,
    TonicLayout,
    TonicLayoutError,
    TonicScanError,
    layout_to_score,
    parse_tonic_pdf,
    read_bar,
)

_SURE = 0.85  # a reading less certain than this is put up for checking
_SOLFA = 0.3  # a line whose middle reading is less certain than this is not sol-fa at all
# Where else the four voices may stand, in rows below the place first found for them: all a row
# lower or higher, or with words between alto and tenor, between soprano and alto, or between both.
_ROWS = ((0, 0, 0, 0), (1, 1, 1, 1), (-1, -1, -1, -1), (0, 0, 1, 1), (0, 1, 1, 1), (0, 1, 2, 2))
# Places on one line of music stay apart from those on every other.
_LINE = 100_000.0
_POINTS = 3.0  # the reader's pixels to one of the units typed sheets are measured in

_TOKEN = re.compile(rf"(?P<note>{NOTE})|(?P<hold>-)|(?P<sep>[:/])|(?P<sub>[.,])")
_SMALL = r"(?:[drmfslt][ea]?[12^]?|-)?"
_WELL_FORMED = re.compile(rf"^{_SMALL}(?:[.,]{{0,2}}{_SMALL})*(?:[:/]{_SMALL}(?:[.,]{{0,2}}{_SMALL})*)*$")
_RANKS = {"1": -1, "2": -2, "^": 1}
# The key as a heading gives it, with the letters and signs an old book comes out of the
# text reader with: "Doh = E Flat", "Doh ::: G", "Key B♭", "Key of F", "Lah = E".
# Worn print gives "Flat" as "Flac", "Fiz" or "Flt".
_NOTE = r"([A-G])\s{0,2}(flat|sharp|f[a-z]{2,3}\b|sh[a-z]{2,3}\b|[b#♭♯])?(?![a-z])"
_SIGN = r"[=:~\-—–_.≡«»]"
_KEYS = (
    re.compile(rf"\b(?:[D0O][o0aceu][hnb]?)\s*(?:(?:{_SIGN}\s*)+|is\b)\s*{_NOTE}", re.IGNORECASE),
    re.compile(rf"\b(?:[D0O]oh|[Kk](?:ey|EY))\s*(?:of\b|is\b|{_SIGN}+)?\s*(?-i:(?=[A-G])){_NOTE}", re.IGNORECASE),
    # "DOM =G", "Coh =F": a short word like Doh, where an equals sign and a capital follow.
    re.compile(rf"\b(?:[D0O][^\W\d_]{{1,4}}|[A-Z]oh)\s*[=≡]+\s*(?-i:(?=[A-G])){_NOTE}", re.IGNORECASE),
)
_CLEAR_KEY = re.compile(
    r"\b(?:Doh|DOH|Key|KEY|Lah|LAH)\s*(?:=|is|of|:)?\s*[A-G]"
    r"(?:\s?(?:[Ff]lat|[Ss]harp|[b#♭♯]))?(?![\w♭♯]|\s{0,2}[FfSs][a-z]{2})"
)
_LAH = re.compile(rf"\bLah?\s*(?:(?:{_SIGN}\s*)+|is\b)\s*{_NOTE}", re.IGNORECASE)
# A tune's heading, not a line of words: the key's own word, a verse metre (8.7.8.7., C.M.) or a lone number.
_HEADED = re.compile(
    r"\b[D0O][o0ae]h\b|\bkey\b|\d\s?\.\s?\d|\b[CLS]\.\s?M\b|^\W*\d{1,3}\W*$", re.IGNORECASE | re.MULTILINE
)
_ACCIDENTALS = {"": "", "b": "b", "♭": "b", "flat": "b", "#": "#", "♯": "#", "sharp": "#"}


@dataclass
class _Bar:
    tokens: dict[str, list[Token]]
    pulses: int
    stroke: int | None  # the pulse the half-bar stroke stands before
    doubts: set[str] = field(default_factory=set)
    lines: tuple[int, ...] = ()  # the line of music it stands on; two when it was cut in half
    places: list[SheetPlace] = field(default_factory=list)  # and where on the page


@dataclass
class _Line:
    """One line of music as read: its bars, its slurs, its words, and the key printed over it."""

    number: int
    bars: list[_Bar]
    slurs: dict[str, list[tuple[float, float]]]
    key: TonicPitch | None = None
    minor: bool = False
    time: tuple[int, int] | None = None
    key_unclear: bool = False
    words: list[ReadRow] = field(default_factory=list)


# --------------------------------------------------------------------------- the key line


def _printed_text(picture: np.ndarray, layout: int = 6) -> str:
    """Plain print read by Tesseract; nothing when it is not installed."""
    executable = shutil.which("tesseract")
    if not executable or not picture.size:
        return ""
    done, encoded = cv2.imencode(".png", picture)
    if not done:
        return ""
    try:
        result = subprocess.run(
            [executable, "stdin", "stdout", "--psm", str(layout)], input=encoded.tobytes(),
            capture_output=True, timeout=45, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.decode("utf-8", errors="replace")


def key_in(text: str) -> tuple[TonicPitch | None, bool]:
    """Doh as a heading states it ("Doh = E Flat"), and whether the tune is minor."""
    text = re.sub(r"=[\s:]*&(?=\s*flat\b)", "= E", text, flags=re.IGNORECASE)
    lah = _LAH.search(text)
    match = next((found for form in _KEYS if (found := form.search(text))), None) or lah
    if match is None:
        return None, False
    sign = (match.group(2) or "").lower()
    accidental = _ACCIDENTALS.get(sign, "b" if sign.startswith("f") else "#")
    step = match.group(1).upper()
    if step + accidental == "Fb":
        step = "E"  # no tune is in F flat: the foot of the E is worn away
    named = parse_tonic(step + accidental)
    if match is lah:
        return transpose_tonic(named, 2, 3), True
    line = text[match.start() :].splitlines()[0]
    return named, bool(re.search(r"\bminor\b", line, re.I))


def time_in(text: str) -> tuple[int, int] | None:
    """A time signature printed on one line ("6/8"); a verse metre (8.7.8.7.) is not one."""
    match = re.search(r"(?<![\d./])(\d{1,2})\s?/\s?([248])(?![\d./])", text)
    return (int(match.group(1)), int(match.group(2))) if match and 1 < int(match.group(1)) <= 12 else None


def _band(page: Page, system: System, height: int) -> np.ndarray:
    """The print above a line of music, made level: on a page that slopes, the key at the
    left stands lower than the music at the right."""
    middles = [(bar.left + bar.right) / 2 for bar in system.bars]
    across = np.arange(page.paper.shape[1], dtype=np.float32)
    soprano = np.interp(across, middles, [bar.baselines[0] for bar in system.bars])
    first, last = system.bars[0], system.bars[-1]
    soprano = np.where(across < middles[0], first.baselines[0] + first.slope * (across - middles[0]), soprano)
    soprano = np.where(across > middles[-1], last.baselines[0] + last.slope * (across - middles[-1]), soprano)
    rows = np.arange(height, dtype=np.float32)[:, None] - height - 26 + soprano[None].astype(np.float32)
    level = cv2.remap(
        page.paper.astype(np.float32), np.broadcast_to(across, rows.shape).copy(), rows.astype(np.float32),
        cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=1.0,
    )
    return (255 * level.clip(0, 1)).astype(np.uint8)


def _heading(page: Page, system: System, above: System | None) -> str:
    """What is printed over this line of music, if it names a key."""
    room = system.top - above.bottom if above else 400
    if room < 80:
        return ""  # only words stand between these lines
    band = _band(page, system, int(min(room + 20, 400)))
    left = band[:, : band.shape[1] // 2]  # the key stands at the left; the whole width only adds other print
    text = _printed_text(left)
    if key_in(text)[0] is not None and _CLEAR_KEY.search(text):
        return text
    if above is not None and not _HEADED.search(text):
        return ""
    # Faint or broken print: larger, then blacker, then only the row next to the music.
    # Without one clear reading, the key most of them give is taken.
    found = [text] if key_in(text)[0] is not None else []
    large = cv2.resize(left, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    black = 255 - cv2.convertScaleAbs(255 - cv2.erode(large, np.ones((3, 3), np.uint8)), alpha=1.6)
    for picture, layout in ((large, 6), (black, 6), (large[-150:], 11), (black[-150:], 11), (band, 6)):
        text = _printed_text(picture, layout)
        if key_in(text)[0] is not None:
            if _CLEAR_KEY.search(text):
                return text
            found.append(text)
    named = [key_in(text) for text in found]
    return found[named.index(Counter(named).most_common(1)[0][0])] if found else ""


# --------------------------------------------------------------------------- bars


def _doubts(readings: list[Reading]) -> set[str]:
    """The voices of a bar to check: not certain, not sol-fa, or with other beats than the rest."""
    patterns = [beats(reading.text) for reading in readings]
    usual, count = Counter(patterns).most_common(1)[0]
    return {
        voice
        for voice, reading, pattern in zip(VOICES, readings, patterns, strict=True)
        if reading.confidence < _SURE or count < 3 or pattern != usual
        or not reading.text or not _WELL_FORMED.match(reading.text) or re.search(r"[.,](?:$|[:/])", reading.text)
    }


def _tokens(reading: Reading, place: list[float]) -> list[Token]:
    tokens = []
    for match in _TOKEN.finditer(reading.text):
        x, text = place[match.start()], match.group()
        if match.lastgroup == "note":
            rank = _RANKS.get(text[-1], 0)
            tokens.append(Token("note", text[:-1] if rank else text, x, rank))
        elif match.lastgroup == "hold":
            tokens.append(Token("hold", "-", x))
        elif match.lastgroup == "sep":
            tokens.append(Token("sep", text, x))
        else:
            tokens.append(Token("sub", text, x))
    return tokens


def _line(page: Page, system: System, read: list[list[Reading]], number: int, sheet: int) -> _Line:
    """``number`` counts the lines of music, ``sheet`` the pages."""
    bars = []
    for box, readings in zip(system.bars, read, strict=True):
        if not any(re.search(r"[a-z\-]", reading.text) for reading in readings):
            continue  # the sliver between a brace and its line, or an empty cell
        pattern = Counter(beats(reading.text) for reading in readings).most_common(1)[0][0]
        place = page.place(sheet, box)
        bars.append(_Bar(
            {
                voice: _tokens(reading, [number * _LINE + place_of(box, column) for column in reading.columns])
                for voice, reading in zip(VOICES, readings, strict=True)
            },
            len(pattern) + 1, pattern.index("/") + 1 if "/" in pattern else None, _doubts(readings), (number,),
            [place] if place else [],
        ))
    drawn = {
        voice: [(number * _LINE + left, number * _LINE + right) for left, right in lines]
        for voice, lines in zip(VOICES, slurs(page, system), strict=True)
    }
    return _Line(number, bars, drawn)


def _doubtful(readings: list[list[Reading]]) -> float:
    """The share of a line's bars, voice by voice, that need checking."""
    return sum(len(_doubts(bar)) for bar in readings) / (4 * len(readings)) if readings else 1.0


def _read_systems(page: Page) -> list[tuple[System, list[list[Reading]]]]:
    """Every line of music on a page with its bars read. A line that reads badly is tried
    again with its voices in other rows, as some of the rows found may be words."""

    def clear(readings: list[list[Reading]]) -> float:
        return float(np.mean([reading.confidence for bar in readings for reading in bar])) if readings else 0.0

    read = read_page([[strips(page, box) for box in system.bars] for system in page.systems])
    usual = usual_beats(read)
    best = []
    for system, readings in zip(page.systems, read, strict=True):
        if _doubtful(readings) > 0.4:
            others = [moved(page, system, rows) for rows in _ROWS]
            tries = read_page([[strips(page, box, crowded=True) for box in other.bars] for other in others], usual)
            for other, again in zip(others, tries, strict=True):
                if clear(again) > clear(readings) + 0.05:
                    system, readings = other, again
        best.append((system, readings))
    return best


def _read_page(picture: np.ndarray) -> tuple[Page, list[tuple[System, list[list[Reading]]]]]:
    """A page as it lies, or turned straight where that reads clearly better. Every bar is
    levelled by itself, so turning a page that merely curls can do harm."""
    def unclear(systems: list[tuple[System, list[list[Reading]]]]) -> float:
        return _doubtful([bar for _, readings in systems for bar in readings])

    page = find_music(picture)
    systems = _read_systems(page)
    if unclear(systems) > 0.35:
        straight = levelled(picture)
        if straight is not None:
            other = find_music(straight[0])
            other.tilt = straight[1]
            again = _read_systems(other)
            if unclear(again) < unclear(systems) - 0.05:
                return other, again
    return page, systems


def _metre(bars: list[_Bar], printed: tuple[int, int] | None) -> tuple[int, int]:
    """The time, from the beats most bars have: hymn books seldom print it. A printed one is
    used when the bars agree with it (it tells 6/4 from 6/8, which count the same)."""
    counts = Counter(bar.pulses for bar in bars)
    # Nearly every song is in 2/4, 3/4, 4/4 or 6/8: another length is believed only when it stands alone.
    usual = [count for count in counts.most_common() if count[0] in (2, 3, 4, 6)]
    pulses = (usual or counts.most_common(1))[0][0]
    if printed and printed[0] == pulses:
        return printed
    return pulses, 8 if pulses in (6, 9, 12) else 4


def _join_split_bars(bars: list[_Bar], numerator: int) -> list[_Bar]:
    """A bar may start on one line and end on the next, or be cut by a double line inside a
    verse: two short neighbours that make one full bar are one bar."""
    joined: list[_Bar] = []
    for number, bar in enumerate(bars):
        before = joined[-1] if joined else None
        if before and number > 1 and before.pulses < numerator and before.pulses + bar.pulses == numerator:
            tokens = {
                voice: [*before.tokens[voice], Token("sep", ":", before.tokens[voice][-1].x if before.tokens[voice]
                                                     else 0.0), *bar.tokens[voice]]
                for voice in VOICES
            }
            joined[-1] = _Bar(
                tokens, numerator, before.stroke, before.doubts | bar.doubts, before.lines + bar.lines,
                before.places + bar.places,
            )
        else:
            joined.append(bar)
    return joined


def _sung(lines: list[_Line], bars: list[_Bar]) -> list[SungLine]:
    """Who sings the rows of words. Under the bass they are everyone's, unless other rows stand
    between the voices: then each row belongs to the voices above it."""
    sung = []
    most = max((sum(row.where == "under" for row in line.words) for line in lines[:-1]), default=1)
    for line in lines:
        over = [index for index, bar in enumerate(bars) if line.number in bar.lines]
        stand = {row.where for row in line.words}
        singers: dict[str, tuple[str, ...]] = {
            "top": ("S",),
            "middle": ("A",) if "top" in stand else ("S", "A"),
            "low": ("T",) if stand & {"top", "middle"} else ("S", "A", "T"),
            "under": VOICES if stand == {"under"} else ("B",) if "low" in stand
            else ("T", "B") if "middle" in stand else ("A", "T", "B"),
        }
        verses = Counter[str]()
        for row in line.words:
            verses[row.where] += 1
            if line is lines[-1] and verses[row.where] > max(most, 1):
                continue  # the verses printed after the tune
            syllables = [
                Syllable(said.text, (line.number * _LINE + said.x) / _POINTS, said.syllabic) for said in row.syllables
            ]
            sung.append(SungLine(tuple(singers[row.where]), verses[row.where], range(over[0], over[-1] + 1), syllables))
    return sung


def _mark_slurs(bars: list[ReadBar], lines: list[tuple[float, float]]) -> None:
    """A line drawn under two or more notes is a slur from the first of them to the last."""
    notes = [item for bar in bars for item in bar.items if item.kind == "note"]
    for left, right in lines:
        under = [note for note in notes if left - 12 <= note.x <= right + 12 and note.slur == "none"]
        if len(under) == 1:
            # The line was broken by an octave mark, or printed short: it takes in the nearest note.
            near = [note for note in notes if note is not under[0] and note.slur == "none"
                    and left - 45 <= note.x <= right + 45]
            under += sorted(near, key=lambda note: max(left - note.x, note.x - right))[:1]
            under.sort(key=lambda note: note.x)
        if len(under) < 2:
            continue
        for note in under[1:-1]:
            note.slur = "continue"
        under[0].slur, under[-1].slur = "start", "stop"


# --------------------------------------------------------------------------- the song


def _first_tune(lines: list[_Line]) -> tuple[list[_Line], int]:
    """A hymn book page may hold several tunes, each under its own key: the lines of the
    first, and how many tunes there are."""
    starts = [number for number, line in enumerate(lines) if line.key is not None]
    if not starts:
        return lines, 1
    end = starts[1] if len(starts) > 1 else len(lines)
    # Lines before the first key end a tune from the page before; the tune with the key is the one meant.
    return lines[starts[0] : end], len(starts)


def read_scan_layout(data: bytes, *, is_pdf: bool) -> TonicLayout:
    """Every line of printed sol-fa in a scan -> per-voice bars, as the typed sheets give them."""
    lines: list[_Line] = []
    lost = 0
    for sheet, picture in enumerate(pictures(data, is_pdf), start=1):
        page, read_systems = _read_page(picture)
        systems = page.systems
        for number, (system, readings) in enumerate(read_systems):
            line = _line(page, system, readings, len(lines), sheet)
            sure = [reading.confidence for bar in readings for reading in bar]
            if not sure or float(np.median(sure)) < _SOLFA:
                # A heading between two upright marks, or print too poor to use.
                lost += len(line.bars) > 2
            elif line.bars:
                text = _heading(page, system, systems[number - 1] if number else None)
                (line.key, line.minor), line.time = key_in(text), time_in(text)
                line.key_unclear = line.key is not None and not _CLEAR_KEY.search(text)
                line.words = read_words(page, system, systems[number + 1] if number + 1 < len(systems) else None)
                lines.append(line)
    if not lines:
        raise TonicScanError("The pages are pictures, and no printed sol-fa in four voices could be read on them")

    lines, tunes = _first_tune(lines)
    read = [bar for line in lines for bar in line.bars]
    numerator, denominator = _metre(read, lines[0].time)
    read = _join_split_bars(read, numerator)
    findings: list[VerificationFinding] = []
    if lines[0].time != (numerator, denominator):
        findings.append(VerificationFinding(
            code="R_TONIC_TIME_INFERRED", severity="review", affected=["time signature"],
            message=f"The time was worked out as {numerator}/{denominator} from the beats in the bars.",
        ))
    if lines[0].key is not None and lines[0].key_unclear:
        findings.append(VerificationFinding(
            code="R_SCAN_KEY_UNSURE", severity="review", affected=["key signature"],
            message=f"The key line is hard to read. Doh was taken as {lines[0].key.name()}. Check it on the sheet.",
        ))
    if tunes > 1:
        findings.append(VerificationFinding(
            code="R_SCAN_MORE_TUNES", severity="review", affected=["score"],
            message=f"There are {tunes} tunes on this sheet and only the first was read. To read another, upload a "
                    "picture of that tune alone.",
        ))
    if lost:
        findings.append(VerificationFinding(
            code="R_SCAN_LINE_LOST", severity="error", affected=["score"],
            message=f"{lost} line(s) of music were too hard to read and were left out. Add them from the sheet.",
        ))
    voice_bars: dict[str, list[ReadBar]] = {}
    for voice in VOICES:
        bars = []
        for bar in read:
            made, problems = read_bar(bar.tokens[voice], numerator, Fraction(4, denominator))
            if problems:
                bar.doubts.add(voice)
            bars.append(made)
        _mark_slurs(bars, [drawn for line in lines for drawn in line.slurs[voice]])
        for made in bars:
            for item in made.items:
                item.x /= _POINTS
        voice_bars[voice] = bars
    first_number = 0 if read[0].pulses < numerator else 1
    for index, bar in enumerate(read):
        if bar.doubts:
            names = ", ".join(VOICE_LABELS[voice].lower() for voice in VOICES if voice in bar.doubts)
            findings.append(VerificationFinding(
                code="R_SCAN_UNSURE", severity="review", affected=[f"m{index + 1}"],
                message=f"Bar {index + first_number} ({names}): the print is hard to read here. Check it against "
                        "the sheet.",
            ))
    return TonicLayout(
        "", lines[0].key, lines[0].minor, numerator, denominator, voice_bars, findings, sung=_sung(lines, read),
        places=[bar.places for bar in read],
    )


def parse_scan(
    data: bytes,
    *,
    source_name: str,
    is_pdf: bool,
    tonic: str | None = None,
    mode: Literal["major", "minor"] | None = None,
    profile_id: str = DEFAULT_PROFILE_ID,
) -> tuple[NormalizedScore, KeyContext, list[VerificationFinding]]:
    """Pictures of printed SATB sol-fa -> staff score. Raises ``TonicScanError`` when they
    cannot be read and ``TonicKeyError`` when they do not say the key and none is given."""
    layout = read_scan_layout(data, is_pdf=is_pdf)
    doh: TonicPitch | None = None
    if tonic:
        key = parse_tonic(tonic)
        layout.minor = mode == "minor"
        la_minor = layout.minor and ProfileRegistry().get(profile_id).minor_basis == "la"
        doh = transpose_tonic(key, 2, 3) if la_minor else key
    return layout_to_score(layout, source_name=source_name, doh_override=doh, profile_id=profile_id)


def parse_solfa_sheet(
    data: bytes,
    *,
    source_name: str,
    is_pdf: bool,
    tonic: str | None = None,
    mode: Literal["major", "minor"] | None = None,
    profile_id: str = DEFAULT_PROFILE_ID,
) -> tuple[NormalizedScore, KeyContext, list[VerificationFinding]]:
    """Any printed sol-fa sheet: by its text when it was typed, else by its picture."""
    if not is_pdf:
        return parse_scan(
            data, source_name=source_name, is_pdf=False, tonic=tonic, mode=mode, profile_id=profile_id
        )
    try:
        return parse_tonic_pdf(data, source_name=source_name, tonic=tonic, mode=mode, profile_id=profile_id)
    except TonicKeyError:
        raise
    except TonicLayoutError as typed:
        # A scan, or one whose hidden text is no use.
        try:
            return parse_scan(
                data, source_name=source_name, is_pdf=True, tonic=tonic, mode=mode, profile_id=profile_id
            )
        except TonicScanError:
            raise typed from None
