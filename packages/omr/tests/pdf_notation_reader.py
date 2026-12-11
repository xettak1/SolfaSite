"""Read generated staff / staff+sol-fa PDFs back as notation, for accuracy tests.

The renderer's page streams are decoded and their drawing commands classified
(note heads, stems, flags, dots, rests, ties, staff lines, text). Each staff is
then read the way a musician would: clef label + head position give the step
and octave; accidentals last to the barline on top of the *displayed* key
signature; head / stem / flags / dot give the note value. Every difference from
the score is reported as ``(kind, detail)``.
"""

from __future__ import annotations

import re
import zlib
from collections import defaultdict
from dataclasses import dataclass, field
from fractions import Fraction

from music_engine.models.score import Measure, MusicEvent, NormalizedScore, Part
from music_engine.theory.keys import signature_alter

NUM = r"(-?\d+(?:\.\d+)?)"
STEPS = "CDEFGAB"
STAFF_LEFT, STAFF_RIGHT = 64.0, 804.0
EPS = 0.05
ACCIDENTALS = {"x": 2, "#": 1, "n": 0, "b": -1, "bb": -2}
VOICE = re.compile(r"^(S|A|T|B): (.*)$")
Issue = tuple[str, str]


@dataclass
class Page:
    text: list[tuple[str, float, float, float, str]] = field(default_factory=list)  # font, size, x, y, text
    lines: list[tuple[float, float, float, float, float]] = field(default_factory=list)  # width, x1, y1, x2, y2
    ellipses: list[tuple[float, float, float, bool]] = field(default_factory=list)  # cx, cy, rx, filled
    flags: list[tuple[float, float]] = field(default_factory=list)
    ties: list[tuple[float, float]] = field(default_factory=list)
    rects: list[tuple[float, float]] = field(default_factory=list)
    rests: list[tuple[float, float]] = field(default_factory=list)  # quarter-rest zigzags
    rest_flags: list[tuple[float, float]] = field(default_factory=list)


def _numbers(line: str) -> list[float]:
    return [float(n) for n in re.findall(NUM, line)]


def page_streams(pdf: bytes) -> list[str]:
    streams = []
    for match in re.finditer(rb"<< /Length (\d+)( /Filter /FlateDecode)? >>\nstream\n", pdf):
        data = pdf[match.end() : match.end() + int(match.group(1))]
        streams.append((zlib.decompress(data) if match.group(2) else data).decode("latin-1"))
    return streams


_MARKED_HEAD = re.compile(rf"BT /(F\d) {NUM} Tf {NUM} {NUM} Td ")
_MARKED_PART = re.compile(r"\(((?:\\.|[^\\)])*)\) Tj|(-?[\d.]+) Ts \[\((\d)\) -?[\d.]+\] TJ")


def _marked_text(line: str) -> tuple[str, float, float, float, str] | None:
    """A sol-fa row whose octave marks are raised/lowered digits, read back in
    the ASCII form (d' / d,) the golden rows use."""
    head = _MARKED_HEAD.match(line)
    if head is None or " Ts " not in line:
        return None
    value = ""
    for part in _MARKED_PART.finditer(line, head.end()):
        if part.group(1) is not None:
            value += part.group(1).replace("\\(", "(").replace("\\)", ")").replace("\\\\", "\\")
        elif float(part.group(2)) != 0:
            value += ("'" if float(part.group(2)) > 0 else ",") * int(part.group(3))
    return head.group(1), float(head.group(2)), float(head.group(3)), float(head.group(4)), value


def parse(stream: str) -> Page:
    page = Page()
    text_re = re.compile(rf"BT /(F\d) {NUM} Tf {NUM} {NUM} Td \((.*)\) Tj ET")
    line_re = re.compile(rf"{NUM} w {NUM} {NUM} m {NUM} {NUM} l S")
    for line in stream.splitlines():
        if marked := _marked_text(line):
            page.text.append(marked)
        elif m := text_re.fullmatch(line):
            value = m.group(5).replace("\\(", "(").replace("\\)", ")").replace("\\\\", "\\")
            page.text.append((m.group(1), float(m.group(2)), float(m.group(3)), float(m.group(4)), value))
        elif m := line_re.fullmatch(line):
            w, x1, y1, x2, y2 = (float(g) for g in m.groups())
            page.lines.append((w, x1, y1, x2, y2))
        elif line.startswith("0.90 w ") and line.endswith(" c S"):
            nums = _numbers(line)
            page.ties.append((nums[1], nums[2]))
        elif line.endswith(" re f"):
            nums = _numbers(line)
            page.rects.append((nums[0], nums[1]))
        elif line.count(" c") == 4:
            # Starts at (cx + rx, cy); the first curve ends at (cx, cy + ry).
            nums = _numbers(line)
            page.ellipses.append((nums[6], nums[1], round(nums[0] - nums[6], 2), line.endswith("f")))
        elif line.endswith(" c S"):
            nums = _numbers(line)
            page.flags.append((nums[0], nums[1]))
        elif line.endswith(" l S") and line.count(" l") == 3:
            nums = _numbers(line)
            page.rests.append((nums[0] - 1, nums[1]))
        elif line.endswith(" l S") and line.count(" l") == 2:
            nums = _numbers(line)
            page.rest_flags.append((nums[0] + 2, nums[1]))
    return page


def staff_bottoms(page: Page) -> list[float]:
    ys = sorted({round(y1, 2) for w, x1, y1, x2, _ in page.lines if w == 0.65 and x2 - x1 > 600})
    return sorted(
        (y for y in ys if any(abs(o - (y + 32)) < 0.01 for o in ys) and not any(abs(o - (y - 8)) < 0.01 for o in ys)),
        reverse=True,
    )


def read_duration(open_head: bool, stem: bool, flags: int, dotted: bool) -> Fraction | None:
    if open_head:
        if flags:
            return None
        base = Fraction(2) if stem else Fraction(4)
    else:
        if not stem:
            return None
        base = Fraction(1, 2**flags)
    return base * Fraction(3, 2) if dotted else base


def _pitch_order(event: MusicEvent) -> int:
    return event.pitch.octave * 7 + STEPS.index(event.pitch.step)


class StaffReader:
    """Reads one part's staff on one page."""

    def __init__(self, page: Page, part: Part, bottom: float, bottoms: list[float]) -> None:
        self.page, self.part, self.bottom, self.bottoms = page, part, bottom, bottoms
        self.issues: list[Issue] = []
        self.heads = [e for e in page.ellipses if abs(e[2] - 5.8) < EPS]
        self.dots = [e for e in page.ellipses if abs(e[2] - 1.2) < EPS]
        self.stems = [(x1, y1, y2) for w, x1, y1, x2, y2 in page.lines if w == 1.1 and x1 == x2]

    def owns(self, y: float) -> bool:
        if not self.bottom - 48 <= y <= self.bottom + 80:
            return False
        return min(self.bottoms, key=lambda b: abs(b + 16 - y)) == self.bottom

    def key_glyphs(self, xa: float, xb: float) -> list[str]:
        return [
            t
            for _f, size, x, y, t in self.page.text
            if size == 9 and t in ("#", "b", "n") and xa <= x < xb and self.bottom - 10 < y < self.bottom + 50
        ]

    @staticmethod
    def fifths_of(glyphs: list[str]) -> int:
        sharps = glyphs.count("#")
        return sharps if sharps else -glyphs.count("b")

    def clef(self) -> str | None:
        labels = ("Treble", "Treble 8", "Bass")
        return next(
            (t for _f, _s, _x, y, t in self.page.text if t in labels and abs(y - (self.bottom + 39)) < 0.1),
            None,
        )

    def accidental_at(self, hx: float, hy: float) -> str | None:
        for _f, size, x, y, t in self.page.text:
            glyph_x = hx - 14 - 5 * (len(t) - 1)
            if size == 12 and t in ACCIDENTALS and abs(y - (hy - 4)) < EPS and abs(x - glyph_x) < EPS:
                return t
        return None

    def note_value(self, hx: float, hy: float, filled: bool) -> Fraction | None:
        stem = next(
            (s for s in self.stems if abs(abs(s[0] - hx) - 5) < EPS and abs(s[1] - hy) < EPS),
            None,
        )
        flags = 0
        if stem is not None:
            low, high = min(stem[1], stem[2]), max(stem[1], stem[2])
            flags = sum(
                1
                for fx, fy in self.page.flags
                if abs(fx - stem[0]) < EPS and low - 25 <= fy <= high + 1 and abs(fy - stem[2]) <= 16
            )
        dotted = any(abs(d[0] - (hx + 10)) < EPS and abs(d[1] - hy) < EPS for d in self.dots)
        return read_duration(not filled, stem is not None, flags, dotted)

    def rest_value(self, kind: str, rx: float, ry: float) -> Fraction:
        if kind == "rect":
            value = Fraction(4) if abs(ry - (self.bottom + 16)) < 0.1 else Fraction(2)
        else:
            extra = sum(
                1
                for fx, fy in self.page.rest_flags
                if abs(fx - rx) < 0.1 and self.bottom + 6 < fy <= self.bottom + 19.1
            )
            value = Fraction(1) if extra == 0 else Fraction(1, 2 ** (extra + 1))
        if any(abs(d[0] - (rx + 7)) < 0.1 and abs(d[1] - (self.bottom + 20)) < 0.1 for d in self.dots):
            value *= Fraction(3, 2)
        return value


def _check_notes(
    reader: StaffReader,
    measure: Measure,
    notes: list[MusicEvent],
    x0: float,
    x1: float,
    width: float,
    lead: float,
    ref: int,
    key_fifths: int,
) -> None:
    label = f"m{measure.number} {reader.part.voice_role}"
    drawn = [h for h in reader.heads if x0 < h[0] < x1 and reader.owns(h[1])]
    if len(drawn) != len(notes):
        reader.issues.append(("note-count", f"{label}: {len(drawn)} heads for {len(notes)} notes"))
        return
    by_onset: dict[Fraction, list[MusicEvent]] = defaultdict(list)
    for event in notes:
        by_onset[event.onset_f].append(event)
    by_x: dict[float, list] = defaultdict(list)
    for head in drawn:
        by_x[round(head[0], 1)].append(head)
    if len(by_onset) != len(by_x):
        reader.issues.append(("rhythm-position", f"{label}: {len(by_x)} onsets drawn vs {len(by_onset)}"))
        return
    length = measure.total_length_f or Fraction(4)
    carried: dict[tuple[str, int], int] = {}
    for (onset, chord), (hx, heads) in zip(sorted(by_onset.items()), sorted(by_x.items()), strict=True):
        expected_x = x0 + lead + float((onset - measure.start_offset_f) / length) * max(1, width - lead - 12)
        if abs(hx - expected_x) > 0.6:
            reader.issues.append(("rhythm-position", f"{label}: onset {onset} at x={hx:.1f}, want {expected_x:.1f}"))
        pairs = zip(sorted(chord, key=_pitch_order), sorted(heads, key=lambda h: h[1]), strict=True)
        for event, (head_x, head_y, _rx, filled) in pairs:
            position = ref + round((head_y - reader.bottom) / 4)
            step, octave = STEPS[position % 7], position // 7
            glyph = reader.accidental_at(head_x, head_y)
            if glyph is not None:
                carried[(step, octave)] = ACCIDENTALS[glyph]
            alter = carried.get((step, octave), signature_alter(step, key_fifths))
            pitch = event.pitch
            if (step, octave) != (pitch.step, pitch.octave):
                reader.issues.append(("pitch", f"{label}: drawn {step}{octave}, score {pitch.step}{pitch.octave}"))
            elif alter != pitch.alter:
                reader.issues.append(
                    ("accidental", f"{label}: {step}{octave} reads alter {alter}, score {pitch.alter} (glyph {glyph})")
                )
            value = reader.note_value(head_x, head_y, filled)
            if value != event.duration_f:
                reader.issues.append(("duration", f"{label}: {step}{octave} reads {value}, score {event.duration_f}"))
            has_arc = any(
                abs(tx - (head_x + 6)) < EPS and abs(abs(ty - head_y) - 5) < EPS for tx, ty in reader.page.ties
            )
            if event.tie in ("start", "continue") and not has_arc:
                reader.issues.append(("tie", f"{label}: tied {step}{octave} has no tie arc"))
            if event.tie in ("none", "stop") and has_arc:
                reader.issues.append(("tie", f"{label}: tie arc on untied {step}{octave}"))


def _check_rests(reader: StaffReader, measure: Measure, rests: list[MusicEvent], x0: float, x1: float) -> None:
    label = f"m{measure.number} {reader.part.voice_role}"
    drawn = [("rect", x + 4, y) for x, y in reader.page.rects if x0 < x + 4 < x1 and reader.owns(y)]
    drawn += [("zig", x, y) for x, y in reader.page.rests if x0 < x < x1 and reader.owns(y)]
    if len(drawn) != len(rests):
        reader.issues.append(("rest-count", f"{label}: {len(drawn)} rests drawn for {len(rests)}"))
        return
    for (kind, rx, ry), event in zip(sorted(drawn, key=lambda r: r[1]), rests, strict=True):
        value = reader.rest_value(kind, rx, ry)
        if value != event.duration_f:
            reader.issues.append(("rest-duration", f"{label}: rest reads {value}, score {event.duration_f}"))


def check_pdf(pdf: bytes, score: NormalizedScore, page_measures: list[list[Measure]]) -> list[Issue]:
    """Read every page back and list each way it differs from ``score``."""
    issues: list[Issue] = []
    streams = page_streams(pdf)
    if len(streams) != len(page_measures):
        return [("pages", f"{len(streams)} pages drawn, expected {len(page_measures)}")]
    shown_meter: tuple[int, int] | None = None
    for page_no, (stream, measures) in enumerate(zip(streams, page_measures, strict=True), 1):
        page = parse(stream)
        bottoms = staff_bottoms(page)
        if len(bottoms) != len(score.parts):
            issues.append(("layout", f"p{page_no}: {len(bottoms)} staves for {len(score.parts)} parts"))
            continue
        width = (STAFF_RIGHT - STAFF_LEFT) / len(measures)
        for part, bottom in zip(score.parts, bottoms, strict=True):
            reader = StaffReader(page, part, bottom, bottoms)
            clef = reader.clef()
            if clef is None:
                issues.append(("clef", f"p{page_no} {part.voice_role}: no clef label"))
                continue
            ref = 4 * 7 + 2 if clef != "Bass" else 2 * 7 + 4
            octave_down = any(
                e.pitch.sounding_octave_shift
                for m in measures
                for e in m.events
                if e.part_id == part.part_id and e.pitch
            )
            if octave_down and clef != "Treble 8":
                issues.append(("transposing-clef", f"p{page_no} {part.voice_role}: octave-transposing part '{clef}'"))
            system_key = reader.key_glyphs(STAFF_LEFT, STAFF_LEFT + 200)
            shown_fifths = reader.fifths_of(system_key)
            for mi, measure in enumerate(measures):
                x0 = STAFF_LEFT + mi * width
                x1 = x0 + width
                if part is score.parts[0]:
                    shown_meter = _check_meter(issues, page, measure, x0, x1, shown_meter)
                change = reader.key_glyphs(x0 + 1, x0 + 70) if mi > 0 else []
                if change:
                    shown_fifths = reader.fifths_of(change)
                real = measure.key_signature.fifths if measure.key_signature else 0
                if shown_fifths != real:
                    issues.append(
                        ("key", f"m{measure.number} {part.voice_role}: reader in {shown_fifths} fifths, score {real}")
                    )
                # Where the renderer starts placing notes: after the clef/key block.
                lead = 64 + len(system_key) * 8 if mi == 0 else (16 + len(change) * 8 if change else 10)
                events = sorted((e for e in measure.events if e.part_id == part.part_id), key=lambda e: e.onset_f)
                notes = [e for e in events if e.kind == "note"]
                rests = [e for e in events if e.kind == "rest"]
                _check_notes(reader, measure, notes, x0, x1, width, lead, ref, shown_fifths)
                _check_rests(reader, measure, rests, x0, x1)
            issues.extend(reader.issues)
    return issues


def _check_meter(
    issues: list[Issue], page: Page, measure: Measure, x0: float, x1: float, shown: tuple[int, int] | None
) -> tuple[int, int] | None:
    ts = measure.time_signature
    if ts is None:
        return shown
    pair = (ts.numerator, ts.denominator)
    drawn = any(t == f"{pair[0]}/{pair[1]}" for _f, _s, x, _y, t in page.text if x0 <= x < x1)
    if pair != shown and not drawn:
        issues.append(("meter", f"m{measure.number}: meter {pair[0]}/{pair[1]} not shown (reader still in {shown})"))
    return pair if drawn or shown is None else shown


def solfa_rows_from_pdf(pdf: bytes) -> dict[str, list[str]]:
    rows: dict[str, list[str]] = defaultdict(list)
    for stream in page_streams(pdf):
        for font, _s, _x, _y, value in parse(stream).text:
            if font == "F2" and (m := VOICE.match(value)):
                rows[m.group(1)].append(m.group(2).strip())
    return rows


def norm_cells(row: str) -> list[str]:
    """Split a sol-fa row into measure cells, ignoring repeat / volta markup."""
    row = re.sub(r"\|:|:\|\||:\||\|\[\d\]|\[\d\]", "|", row)
    return [cell.strip() for cell in row.split("|") if cell.strip()]
