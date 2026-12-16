"""Staff notation in closed score, as choir sheets print it.

Soprano and alto share the treble staff (stems up and down), tenor and bass
the bass staff, with the words between the two staves and a brace joining
them. Parts that are none of the four voices get a staff of their own.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from functools import lru_cache

from music_engine.models.score import MusicEvent, Part, WrittenPitch
from music_engine.theory.keys import signature_alter
from solfa_omr.sheet import glyphs
from solfa_omr.sheet.bars import Bar, Grid, Places, Word, WordRows
from solfa_omr.sheet.canvas import Canvas, text_width
from solfa_omr.sheet.solfa import draw_markings, draw_words, reserve_words

WORD_FONT = "Times-Roman"
SPACE = 5.0  # distance between two staff lines
WORD_SIZE = 9.5
_STEPS = "CDEFGAB"
# Degrees above the bottom line of each sharp or flat, by clef (treble: True).
_SHARPS = {True: (8, 5, 9, 6, 3, 7, 4), False: (6, 3, 7, 4, 1, 5, 2)}
_FLATS = {True: (4, 7, 3, 6, 2, 5, 1), False: (2, 5, 1, 4, 0, 3, -1)}
_SIGNATURE_STEP = 0.95


@dataclass
class Staff:
    parts: list[Part]
    treble: bool

    @property
    def lowest_line(self) -> int:
        """Diatonic number of the bottom line: E4 or G2."""
        return 4 * 7 + 2 if self.treble else 2 * 7 + 4

    def degree(self, pitch: WrittenPitch) -> int:
        """Steps above the bottom line (0 = bottom line, 8 = top line)."""
        octave = pitch.octave + pitch.sounding_octave_shift
        return octave * 7 + _STEPS.index(pitch.step) - self.lowest_line


def group_staves(parts: list[Part], bars: list[Bar]) -> list[Staff]:
    staves: list[Staff] = []
    for roles, treble in ((("S", "A"), True), (("T", "B"), False)):
        shared = [part for part in parts if part.voice_role in roles]
        if shared:
            staves.append(Staff(shared, treble))
    for part in parts:
        if part.voice_role == "unknown":
            heights = sorted(e.pitch.sounding_midi for bar in bars for e in bar.voices[part.part_id] if e.pitch)
            staves.append(Staff([part], not heights or heights[len(heights) // 2] >= 60))
    return staves


# --------------------------------------------------------------------------- note values


@dataclass
class Value:
    """A printed note value: 1 whole, 2 half, 4 quarter ... with dots; 0 is a breve."""

    denominator: int
    dots: int
    length: Fraction  # in quarters, as printed (before any tuplet)

    @property
    def flags(self) -> int:
        return max(0, self.denominator.bit_length() - 3)


_VALUES = sorted(
    (
        Value(denominator, dots, base * (2 - Fraction(1, 2**dots)))
        for denominator, base in ((0, Fraction(8)), *((2**n, Fraction(4, 2**n)) for n in range(7)))
        for dots in (0, 1, 2)
    ),
    key=lambda value: (-value.length, value.dots),
)


@lru_cache(maxsize=512)
def split_value(length: Fraction) -> list[Value]:
    """A length -> the printed values (tied together) that make it up."""
    exact = [value for value in _VALUES if value.length == length]
    if exact:
        return exact[:1]
    values: list[Value] = []
    while length > 0:
        fitting = next((value for value in _VALUES if value.length <= length and value.dots < 2), None)
        if fitting is None:
            break
        values.append(fitting)
        length -= fitting.length
    return values or [_VALUES[-1]]


def tuplet_of(length: Fraction) -> tuple[int, int]:
    """(3, 2) for a triplet note, (5, 4), (7, 4) ...; (1, 1) for an ordinary one."""
    odd = length.denominator
    while odd % 2 == 0:
        odd //= 2
    if odd == 1:
        return 1, 1
    normal = 1
    while normal * 2 < odd:
        normal *= 2
    return odd, normal


@dataclass
class Note:
    """One printed head or rest: a whole event, or one link of a tied chain."""

    event: MusicEvent
    place: Fraction
    length: Fraction  # how long it sounds, in quarters
    value: Value
    tuplet: int
    up: bool
    voice: int
    degree: int | None  # None for a rest
    sign: int | None = None  # printed accidental
    tied_in: bool = False  # tied to the link before it, in the same event
    shift: float = 0.0  # moved sideways off another voice's head, in staff spaces
    x: float = 0.0
    y: float = 0.0
    stem_end: float = 0.0
    beamed: bool = False


def staff_notes(staff: Staff, bar: Bar) -> list[Note]:
    notes: list[Note] = []
    for voice, part in enumerate(staff.parts):
        for event in bar.voices[part.part_id]:
            place = bar.at(event)
            odd, normal = tuplet_of(event.duration_f)
            degree = staff.degree(event.pitch) if event.kind == "note" and event.pitch else None
            up = voice < len(staff.parts) / 2 if len(staff.parts) > 1 else degree is not None and degree < 4
            values = [
                value for piece in _at_the_beat(bar, place, event.duration_f)
                for value in split_value(piece * odd / normal)
            ]
            for link, value in enumerate(values):
                length = value.length * normal / odd
                notes.append(Note(event, place, length, value, odd, up, voice, degree, tied_in=link > 0))
                place += length
    _set_accidentals(bar, notes)
    _part_heads(notes)
    return notes


def _at_the_beat(bar: Bar, place: Fraction, length: Fraction) -> list[Fraction]:
    """Split a note that starts on a weak part of a beat and runs into the next one,
    so the beat stays visible. A plain off-beat note (♪ ♩ ♪) is left whole."""
    beat = _beat(bar)
    into = (place + bar.lead) % beat
    left = beat - into
    if into == 0 or length <= left or into == beat / 2 or length.denominator % 3 == 0:
        return [length]
    return [left, length - left]


def _set_accidentals(bar: Bar, notes: list[Note]) -> None:
    """An accidental lasts to the barline, for every voice on the staff."""
    carried: dict[int, int] = {}
    for note in sorted(notes, key=lambda n: (n.place, n.voice)):
        pitch = note.event.pitch
        if note.degree is None or pitch is None:
            continue
        current = carried.get(note.degree, signature_alter(pitch.step, bar.fifths))
        tied = note.tied_in or note.event.tie in ("stop", "continue")
        if pitch.alter == current or tied:
            continue  # a note tied over the barline keeps its sign without printing it
        note.sign = pitch.alter
        carried[note.degree] = pitch.alter


def _part_heads(notes: list[Note]) -> None:
    """Move a lower voice aside where its head would run into the upper voice's."""
    by_place: dict[Fraction, list[Note]] = {}
    for note in notes:
        if note.degree is not None:
            by_place.setdefault(note.place, []).append(note)
    for together in by_place.values():
        for upper in together:
            for lower in together:
                if lower.voice <= upper.voice or lower.degree is None or upper.degree is None:
                    continue
                gap = upper.degree - lower.degree
                alike = (upper.value.denominator >= 4) == (lower.value.denominator >= 4)
                one_head = gap == 0 and alike and upper.value.dots == lower.value.dots
                if upper.up != lower.up and not one_head and gap <= 1:
                    lower.shift = glyphs.HEAD_WIDTH + (0.1 if gap < 0 else 0.0)


# --------------------------------------------------------------------------- spacing


def reserve(grid: Grid, bar: Bar, staves: list[Staff], rows: list[dict[Fraction, Word]]) -> None:
    """Ask the grid for the room the notes and words of one bar take."""
    s = SPACE
    for staff in staves:
        notes = staff_notes(staff, bar)
        places = sorted({note.place for note in notes})
        for index, place in enumerate(places):
            here = [note for note in notes if note.place == place]
            following = places[index + 1] if index + 1 < len(places) else grid.end
            # Longer notes get more room, but not in proportion.
            room = 2.1 + 1.5 * min(float(following - place), 4.0) ** 0.6
            room += max(note.shift + 0.6 * note.value.dots for note in here)
            signs = [_sign_width(note) for note in notes if note.place == following and note.sign is not None]
            room += max(signs, default=0.0) * 0.8
            grid.need(place, following, room * s)
        opening = [_sign_width(note) for note in notes if note.place == 0 and note.sign is not None]
        grid.left = max(grid.left, (1.3 + max(opening, default=0.0)) * s)
    reserve_words(grid, rows, WORD_FONT, WORD_SIZE, centred=True)
    for row in rows:
        if Fraction(0) in row:
            width = text_width(row[Fraction(0)].text, WORD_FONT, WORD_SIZE)
            grid.left = max(grid.left, width / 2 - 0.2 * s)


def _sign_width(note: Note) -> float:
    return glyphs.ACCIDENTAL_WIDTHS[note.sign or 0] + 0.35


def signature_width(fifths: int) -> float:
    return abs(fifths) * _SIGNATURE_STEP * SPACE + (0.6 * SPACE if fifths else 0)


def prefix_width(bar: Bar, show_meter: bool) -> float:
    """Room for the clef, key signature and meter at the start of a system."""
    return 3.6 * SPACE + signature_width(bar.fifths) + (2.2 * SPACE if show_meter else 0)


def change_width(bar: Bar, previous: Bar) -> float:
    """Room for a key or meter change at the start of a bar inside a system."""
    width = 0.0
    if bar.new_key:
        width += signature_width(bar.fifths or previous.fifths) + 0.6 * SPACE
    if bar.new_meter:
        width += 2.6 * SPACE
    return width


# --------------------------------------------------------------------------- drawing


@dataclass
class StaffSystem:
    """One engraved line of music, measured first so that its height is known."""

    bars: list[Bar]
    places: list[Places]
    staves: list[Staff]
    words: WordRows
    left: float  # where the staff lines begin
    changes: list[float]  # room taken by a key or meter change at each bar's start
    show_meter: bool
    is_last: bool
    numbered: bool = True  # off when the sol-fa below numbers every bar
    notes: list[list[list[Note]]] = field(default_factory=list)  # staff -> bar -> notes

    def __post_init__(self) -> None:
        s = SPACE
        for staff in self.staves:
            per_bar = [staff_notes(staff, bar) for bar in self.bars]
            for bar, spots, notes in zip(self.bars, self.places, per_bar, strict=True):
                for note in notes:
                    note.x = spots.at(note.place) + note.shift * s
                    note.y = (note.degree if note.degree is not None else 4) * s / 2
                    reach = 3.5 + 0.75 * max(0, note.value.flags - 2)
                    note.stem_end = note.y + (reach if note.up else -reach) * s
                    if len(staff.parts) == 1:  # a far ledger note's stem reaches the middle line
                        note.stem_end = max(note.stem_end, 2 * s) if note.up else min(note.stem_end, 2 * s)
                for group in beam_groups(bar, notes):
                    _set_beam(group)
            self.notes.append(per_bar)
        self.rows: list[list[list[dict[Fraction, Word]]]] = [[] for _ in self.staves]  # staff -> lines of words
        self.rows[0] += [row for row in self.words.middle if any(row)]
        self.rows[-1] += [row for row in self.words.low if any(row)]
        self._stack()

    def _stack(self) -> None:
        """Set the staves and the words under them clear of every note and stem."""
        s = SPACE
        line = WORD_SIZE * 1.15
        extents = [self._extent(index) for index in range(len(self.staves))]
        marked = any(bar.measure.markings or bar.measure.repeat_ending for bar in self.bars)
        clear = max(extents[0][0] - 4 * s, 0.0)
        self.mark_y = 4 * s + clear + 1.2 * s
        self.above = max(clear + (4.2 * s if marked else 1.0 * s), 3.8 * s)
        self.offsets = [0.0]  # bottom line of each staff, down from the first one's
        self.word_y: list[float] = []
        self.depth = 0.0
        for index, rows in enumerate(self.rows):
            lowest = self.offsets[-1] + extents[index][1]
            base = lowest - WORD_SIZE
            self.word_y.append(base)
            end = base - (len(rows) - 1) * line - WORD_SIZE * 0.3 if rows else lowest
            if index + 1 < len(self.staves):
                top = max(extents[index + 1][0], 4 * s)
                self.offsets.append(min(end - 0.6 * s - top, self.offsets[-1] - 10.5 * s))
            else:
                self.depth = -end

    def _extent(self, index: int) -> tuple[float, float]:
        heights = [0.0, 4 * SPACE]
        for notes in self.notes[index]:
            for note in notes:
                if note.degree is not None:
                    heights += [note.y - 0.6 * SPACE, note.y + 0.6 * SPACE]
                    if note.value.denominator >= 2:
                        heights.append(note.stem_end)
        return max(heights), min(heights)

    @property
    def height(self) -> float:
        """From the topmost marking to the lowest line of words."""
        return 4 * SPACE + self.above + self.depth

    def draw(self, canvas: Canvas, top: float) -> None:
        s = SPACE
        first = top - self.above - 4 * s  # bottom line of the top staff
        right = self.places[-1].right
        bottoms = [first + offset for offset in self.offsets]
        for staff, bottom, per_bar in zip(self.staves, bottoms, self.notes, strict=True):
            for number in range(5):
                canvas.line(self.left, bottom + number * s, right, bottom + number * s, 0.5)
            self._draw_prefix(canvas, staff, bottom)
            for index, (bar, notes) in enumerate(zip(self.bars, per_bar, strict=True)):
                if self.changes[index]:
                    self._draw_change(canvas, staff, bottom, index)
                draw_notes(canvas, staff, bar, self.places[index], notes, bottom)
            self._draw_ties(canvas, per_bar, bottom, right)
            self._draw_slurs(canvas, per_bar, bottom, right)
        self._draw_barlines(canvas, bottoms)
        indexes = [bar.index for bar in self.bars]
        if self.rows[0]:  # the notes of the top staff, where a dragged word may be put down
            low = first + self.word_y[0] - len(self.rows[0]) * WORD_SIZE * 1.15
            for index, notes in enumerate(self.notes[0]):
                for place in sorted({note.place for note in notes if note.degree is not None}):
                    x = self.places[index].at(place) + 0.6 * s
                    canvas.spot("note", indexes[index], place, x - 0.9 * s, low, 1.8 * s, first + 5 * s - low)
        for base, rows in zip(self.word_y, self.rows, strict=True):
            for number, row in enumerate(rows):
                y = first + base - number * WORD_SIZE * 1.15
                draw_words(canvas, row, self.places, y, WORD_FONT, WORD_SIZE, centred=True, offset=0.6 * s,
                           bars=indexes)
        self._draw_signs(canvas, first)

    def _draw_prefix(self, canvas: Canvas, staff: Staff, bottom: float) -> None:
        s = SPACE
        x = self.left + 0.5 * s
        if staff.treble:
            glyphs.treble_clef(canvas, x, bottom + s, s)
        else:
            glyphs.bass_clef(canvas, x, bottom + 3 * s, s)
        x += 3.1 * s
        fifths = self.bars[0].fifths
        _draw_signature(canvas, staff, x, bottom, fifths)
        if self.show_meter:
            _draw_meter(canvas, x + signature_width(fifths) + 0.5 * s, bottom, self.bars[0].meter)

    def _draw_change(self, canvas: Canvas, staff: Staff, bottom: float, index: int) -> None:
        bar = self.bars[index]
        x = self.places[index].x + 0.6 * SPACE
        if bar.new_key:
            shown = bar.fifths or self.bars[index - 1].fifths
            _draw_signature(canvas, staff, x, bottom, shown, natural=bar.fifths == 0)
            x += signature_width(shown)
        if bar.new_meter:
            _draw_meter(canvas, x + 0.6 * SPACE, bottom, bar.meter)

    def _draw_barlines(self, canvas: Canvas, bottoms: list[float]) -> None:
        s = SPACE
        top, bottom = bottoms[0] + 4 * s, bottoms[-1]
        if len(bottoms) > 1:
            canvas.line(self.left, bottom, self.left, top, 0.7)
            glyphs.brace(canvas, self.left - 0.5 * s, bottom, top, 1.7 * s)
        for index in range(len(self.bars) + 1):
            after = self.bars[index].measure if index < len(self.bars) else None
            ends = index > 0 and self.bars[index - 1].measure.repeat_end
            starts = after is not None and after.repeat_start
            final = after is None and self.is_last
            x = self.places[index].x if after is not None else self.places[-1].right
            if index == 0:
                if not starts:
                    continue
                # A repeat that begins the line comes after the clef.
                x = self.places[0].known[Fraction(0)] - 2.4 * s
            if not (ends or starts or final):
                canvas.line(x, bottom, x, top, 0.7)
                continue
            if after is None:
                x -= 0.25 * s
            canvas.box(x - 0.25 * s, bottom, 0.5 * s, top - bottom)
            for side, thin, dotted in ((-1, ends or (final and not starts), ends), (1, starts, starts)):
                if thin:
                    canvas.line(x + side * 0.7 * s, bottom, x + side * 0.7 * s, top, 0.7)
                if dotted:
                    for base in bottoms:
                        for level in (1.5, 2.5):
                            glyphs.dot(canvas, x + side * 1.2 * s, base + level * s, s)

    def _draw_signs(self, canvas: Canvas, first: float) -> None:
        """Bar number, first and second endings, and the markings above the top staff."""
        s = SPACE
        y = first + self.mark_y
        if self.numbered and self.bars[0].index > 0:
            number = self.bars[0].measure.number
            label = str(number if number is not None else self.bars[0].index + 1)
            width = text_width(label, "Times-Roman", 8) + 4
            canvas.box(self.left, first + 5.9 * s, width, 9.0, 0.5)
            canvas.text(self.left + 2, first + 5.9 * s + 2.0, label, "Times-Roman", 8)
        for index, (bar, spots) in enumerate(zip(self.bars, self.places, strict=True)):
            ending = bar.measure.repeat_ending
            start = spots.x if index else spots.known[Fraction(0)] - s
            if ending:
                top = y + 1.9 * s
                opens = index == 0 or self.bars[index - 1].measure.repeat_ending != ending
                closes = index + 1 == len(self.bars) or self.bars[index + 1].measure.repeat_ending != ending
                canvas.line(start + (1 if opens else 0), top, spots.right - (1 if closes else 0), top, 0.7)
                if closes and bar.measure.repeat_end:
                    canvas.line(spots.right - 1, top, spots.right - 1, top - 2 * s, 0.7)
                if opens:
                    canvas.line(start + 1, top, start + 1, top - 2 * s, 0.7)
                    start += 8 + canvas.text(start + 4, y, f"{ending}.", "Times-Roman", 8.5)
            draw_markings(canvas, bar, spots, y, start, 9.5)

    def _draw_ties(self, canvas: Canvas, per_bar: list[list[Note]], bottom: float, right: float) -> None:
        heads: list[tuple[Fraction, Note]] = []
        for bar, notes in zip(self.bars, per_bar, strict=True):
            begin = bar.measure.start_offset_f
            heads += [(begin + note.place, note) for note in notes if note.degree is not None]
        at = {(note.voice, note.degree, when): note for when, note in heads}
        line_end = self.bars[-1].measure.start_offset_f + self.bars[-1].length
        joined: set[int] = set()
        for when, note in heads:
            end = when + note.length
            inner = end < note.event.onset_f + note.event.duration_f
            if not inner and note.event.tie not in ("start", "continue"):
                continue
            x0 = note.x + glyphs.HEAD_WIDTH * SPACE + 0.5
            target = at.get((note.voice, note.degree, end))
            if target is not None:
                joined.add(id(target))
                _arc(canvas, x0, target.x - 0.5, bottom + note.y, note.up)
            elif end >= line_end:
                _arc(canvas, x0, right - 1, bottom + note.y, note.up)
        for when, note in heads:  # carried over from the line before, or into a second ending
            carried = when == note.event.onset_f and note.event.tie in ("stop", "continue")
            if carried and id(note) not in joined:
                _arc(canvas, note.x - 2.4 * SPACE, note.x - 0.5, bottom + note.y, note.up)


    def _draw_slurs(self, canvas: Canvas, per_bar: list[list[Note]], bottom: float, right: float) -> None:
        """A slur from its first note to its last, over the stems of an upper voice and under
        those of a lower one; one that runs on to the next line is drawn to the line's end."""
        by_voice: dict[int, list[Note]] = {}
        for notes in per_bar:
            for note in notes:
                if note.degree is not None and not note.tied_in:
                    by_voice.setdefault(note.voice, []).append(note)
        for heads in by_voice.values():
            group: list[Note] = []
            carried = False  # begun on the line before
            for note in heads:
                if note.event.slur == "start":
                    group, carried = [note], False
                elif note.event.slur in ("continue", "stop"):
                    if not group:
                        carried = True
                    group.append(note)
                if group and note.event.slur == "stop":
                    _slur(canvas, group, bottom, group[0].x - 1.5 * SPACE if carried else None, None)
                    group = []
            if group:
                _slur(canvas, group, bottom, group[0].x - 1.5 * SPACE if carried else None, right - 1)


def _slur(canvas: Canvas, group: list[Note], bottom: float, start: float | None, end: float | None) -> None:
    above = group[0].up
    sign = 1 if above else -1

    def reach(note: Note) -> float:
        stem = note.value.denominator >= 2 and note.up == above
        tip = note.stem_end if stem else note.y
        return sign * max(sign * note.y + 0.8 * SPACE, sign * tip + 0.5 * SPACE)

    x0 = start if start is not None else group[0].x + glyphs.HEAD_WIDTH * SPACE / 2
    x1 = end if end is not None else group[-1].x + glyphs.HEAD_WIDTH * SPACE / 2
    if x1 - x0 < 4:
        x0, x1 = x0 - 2, x1 + 2
    y0, y1 = bottom + reach(group[0]), bottom + reach(group[-1])
    peak = sign * max(sign * (bottom + reach(note)) for note in group) + sign * min(1.5, 0.6 + (x1 - x0) / 80) * SPACE
    third = (x1 - x0) / 4
    thick = 0.55
    canvas.path((x0, y0), [
        ((x0 + third, peak), (x1 - third, peak), (x1, y1)),
        ((x1 - third, peak - sign * thick), (x0 + third, peak - sign * thick), (x0, y0)),
    ])


def _arc(canvas: Canvas, x0: float, x1: float, y: float, up: bool) -> None:
    if x1 - x0 < 3:
        middle = (x0 + x1) / 2
        x0, x1 = middle - 2, middle + 2
    sign = 1 if up else -1
    base = y + sign * 0.55 * SPACE
    bulge = min(1.6, 0.7 + (x1 - x0) / 60) * SPACE
    third = (x1 - x0) / 3.5
    inner = bulge - 1.1
    canvas.path((x0, base), [
        ((x0 + third, base + sign * bulge), (x1 - third, base + sign * bulge), (x1, base)),
        ((x1 - third, base + sign * inner), (x0 + third, base + sign * inner), (x0, base)),
    ])


def _draw_signature(canvas: Canvas, staff: Staff, x: float, bottom: float, fifths: int, natural: bool = False) -> None:
    order = (_SHARPS if fifths > 0 else _FLATS)[staff.treble]
    for index, degree in enumerate(order[: abs(fifths)]):
        alter = 0 if natural else 1 if fifths > 0 else -1
        glyphs.accidental(canvas, x + index * _SIGNATURE_STEP * SPACE, bottom + degree * SPACE / 2, SPACE, alter)


def _draw_meter(canvas: Canvas, x: float, bottom: float, meter: tuple[int, int]) -> None:
    for value, level in ((meter[0], 2.05), (meter[1], 0.05)):
        canvas.text(x + 0.9 * SPACE, bottom + level * SPACE, str(value), "Times-Bold", SPACE * 2.9, "center")


# --------------------------------------------------------------------------- beams


def _beat(bar: Bar) -> Fraction:
    return bar.unit * 3 if bar.compound else max(bar.unit, Fraction(1))


def beam_groups(bar: Bar, notes: list[Note]) -> list[list[Note]]:
    """Runs of flagged notes within one beat, voice by voice."""
    beat = _beat(bar)
    groups: list[list[Note]] = []
    for voice in sorted({note.voice for note in notes}):
        current: list[Note] = []
        end = Fraction(-1)
        places: set[Fraction] = set()
        for note in (n for n in notes if n.voice == voice):
            if note.place in places:
                continue  # chord tones share the first head's beam
            places.add(note.place)
            flagged = note.degree is not None and note.value.flags > 0
            same_beat = bool(current) and (current[0].place + bar.lead) // beat == (note.place + bar.lead) // beat
            if not (flagged and same_beat and note.place == end):
                groups.append(current)
                current = []
            if flagged:
                current.append(note)
            end = note.place + note.length
        groups.append(current)
    return [group for group in groups if len(group) > 1]


def _set_beam(group: list[Note]) -> None:
    """Straighten the stem ends of a group onto one gently sloping beam."""
    s = SPACE
    if len({note.up for note in group}) > 1:  # a voice alone on its staff: one direction for all
        up = sum(note.degree or 0 for note in group) / len(group) < 4
        for note in group:
            note.up = up
    sign = 1 if group[0].up else -1
    first, last = group[0], group[-1]
    run = last.x - first.x or 1.0
    steepest = min(0.16, s / abs(run))
    slope = max(-steepest, min(steepest, (last.y - first.y) * 0.5 / run))
    reach = (3.1 + 0.6 * (max(note.value.flags for note in group) - 1)) * s
    level = sign * (max(sign * (note.y - slope * (note.x - first.x)) for note in group) + reach)
    for note in group:
        note.beamed = True
        note.stem_end = level + slope * (note.x - first.x)


def _draw_beams(canvas: Canvas, group: list[Note], bottom: float) -> None:
    s = SPACE
    sign = 1 if group[0].up else -1
    half = glyphs.STEM * s / 2

    def beam(x0: float, y0: float, x1: float, y1: float, level: int) -> None:
        near = -sign * level * 0.75 * s + bottom
        far = near - sign * 0.5 * s
        canvas.polygon([(x0, y0 + near), (x1, y1 + near), (x1, y1 + far), (x0, y0 + far)])

    for level in range(max(note.value.flags for note in group)):
        for index, note in enumerate(group):
            if note.value.flags <= level:
                continue
            following = group[index + 1] if index + 1 < len(group) else None
            x, y = _stem_x(note), note.stem_end
            if following is not None and following.value.flags > level:
                beam(x - half, y, _stem_x(following) + half, following.stem_end, level)
            elif index == 0 or group[index - 1].value.flags <= level:
                # A shorter note on its own gets a stub towards its neighbour.
                other = following or group[index - 1]
                way = 1 if following is not None else -1
                slope = (other.stem_end - y) / ((_stem_x(other) - x) or 1.0)
                stub = way * 1.1 * s
                beam(x, y, x + stub, y + slope * stub, level)


# --------------------------------------------------------------------------- notes and rests


def draw_notes(canvas: Canvas, staff: Staff, bar: Bar, spots: Places, notes: list[Note], bottom: float) -> None:
    s = SPACE
    _draw_rests(canvas, staff, spots, notes, bottom)
    sounding = [note for note in notes if note.degree is not None]
    for place in sorted({note.place for note in sounding}):
        _draw_accidentals(canvas, [note for note in sounding if note.place == place], bottom)
    for note in sounding:
        assert note.degree is not None
        y = bottom + note.y
        denominator = note.value.denominator
        for level in [*range(-2, note.degree - 1, -2), *range(10, note.degree + 1, 2)]:
            line = bottom + level * s / 2
            canvas.line(note.x - 0.4 * s, line, note.x + (glyphs.HEAD_WIDTH + 0.4) * s, line, 0.7)
        glyphs.note_head(canvas, note.x, y, s, {0: "breve", 1: "whole", 2: "half"}.get(denominator, "black"))
        for number in range(note.value.dots):
            lift = 0.0
            if note.degree % 2 == 0:  # off the line; the lower voice's dot goes below it
                lift = 0.5 * s if note.up or len(staff.parts) == 1 else -0.5 * s
            glyphs.dot(canvas, note.x + (glyphs.HEAD_WIDTH + 0.5 + 0.6 * number) * s, y + lift, s)
        if denominator >= 2:
            stem, end = _stem_x(note), bottom + note.stem_end
            canvas.line(stem, y + (0.15 if note.up else -0.15) * s, stem, end, glyphs.STEM * s)
            if note.value.flags and not note.beamed:
                glyphs.flags(canvas, stem - glyphs.STEM * s / 2, end, s, note.value.flags, note.up)
    for group in beam_groups(bar, notes):
        _draw_beams(canvas, group, bottom)
    _draw_tuplets(canvas, bar, notes, bottom)


def _stem_x(note: Note) -> float:
    edge = glyphs.STEM / 2
    return note.x + (glyphs.HEAD_WIDTH - edge if note.up else edge) * SPACE


def _draw_accidentals(canvas: Canvas, chord: list[Note], bottom: float) -> None:
    s = SPACE
    left = min(note.x for note in chord)
    taken: list[tuple[int, float]] = []
    for note in sorted((n for n in chord if n.sign is not None), key=lambda n: -(n.degree or 0)):
        assert note.degree is not None and note.sign is not None
        width = glyphs.ACCIDENTAL_WIDTHS[note.sign]
        x = left - (width + 0.3) * s
        for degree, edge in taken:
            if abs(degree - note.degree) < 6:
                x = min(x, edge - (width + 0.15) * s)
        taken.append((note.degree, x))
        glyphs.accidental(canvas, x, bottom + note.y, s, note.sign)


def _draw_tuplets(canvas: Canvas, bar: Bar, notes: list[Note], bottom: float) -> None:
    runs: dict[tuple[int, int, int], list[Note]] = {}
    for note in notes:
        if note.tuplet > 1:
            runs.setdefault((note.voice, note.tuplet, int((note.place + bar.lead) // _beat(bar))), []).append(note)
    for (_voice, count, _beat_number), run in runs.items():
        up = run[0].up
        sign = 1 if up else -1
        ends = [note.stem_end if note.degree is not None else (5 if up else -1) * SPACE for note in run]
        y = bottom + (max(ends) if up else min(ends)) + sign * 0.5 * SPACE
        x0, x1 = run[0].x, run[-1].x + glyphs.HEAD_WIDTH * SPACE
        centre = (x0 + x1) / 2
        canvas.text(centre, y - (0 if up else 5), str(count), "Times-BoldItalic", 7.5, "center")
        if len(run) > 1 and not all(note.beamed for note in run):
            line = y + sign * 2.5
            for a, b, hook in ((x0, centre - 4, x0), (centre + 4, x1, x1)):
                canvas.line(a, line, b, line, 0.5)
                canvas.line(hook, line, hook, line - sign * 3, 0.5)


def _draw_rests(canvas: Canvas, staff: Staff, spots: Places, notes: list[Note], bottom: float) -> None:
    s = SPACE
    middle = bottom + 2 * s
    if not any(note.degree is not None for note in notes):
        # Nobody on this staff sings: one whole-bar rest in the middle of the bar.
        centre = (spots.known[Fraction(0)] + spots.right) / 2
        glyphs.rest(canvas, centre - 0.6 * s, middle, s, 1)
        return
    drawn: set[tuple[Fraction, Fraction]] = set()
    for note in notes:
        if note.degree is not None:
            continue
        key = (note.place, note.value.length)
        others = [n for n in notes if n.voice != note.voice]
        if not others or any(n.degree is None and (n.place, n.value.length) == key for n in others):
            if key in drawn:
                continue  # the voices rest together: one rest for both
            drawn.add(key)
            y = middle
        else:
            # One voice rests while the other sings: keep the rest off its notes.
            near = [n.y for n in others if n.degree is not None and n.place < note.place + note.length
                    and note.place < n.place + n.length] or [2 * s]
            height = max(4 * s, max(near) + 2.5 * s) if note.up else min(0.0, min(near) - 2.5 * s)
            y = bottom + round(height / s) * s
        glyphs.rest(canvas, note.x, y, s, note.value.denominator or 1)
        for number in range(note.value.dots):
            glyphs.dot(canvas, note.x + (glyphs.REST_WIDTH + 0.45 + 0.6 * number) * s, y + 0.5 * s, s)
