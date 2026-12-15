"""What every sheet layout shares: the bars, their words, and horizontal spacing."""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction

from music_engine.models.score import Measure, MusicEvent, NormalizedScore, Part

ORDER = ("S", "A", "T", "B")


@dataclass
class Word:
    text: str
    joined: bool  # more of the same word follows
    verse: int = 1


Words = dict[Fraction, Word]  # place in the bar -> syllable


@dataclass
class Bar:
    """One measure with its key and meter filled in and its events sorted by voice."""

    measure: Measure
    index: int
    length: Fraction  # what is printed, in quarters
    lead: Fraction  # a pickup starts this far into a full bar
    meter: tuple[int, int]
    fifths: int
    new_meter: bool
    new_key: bool
    voices: dict[str, list[MusicEvent]] = field(default_factory=dict)

    def at(self, event: MusicEvent) -> Fraction:
        return event.onset_f - self.measure.start_offset_f

    @property
    def unit(self) -> Fraction:
        """One pulse: the written beat, or the short beat of a compound meter."""
        return Fraction(4, self.meter[1])

    @property
    def compound(self) -> bool:
        return self.meter[0] >= 6 and self.meter[0] % 3 == 0


def ordered_parts(score: NormalizedScore) -> list[Part]:
    def rank(part: Part) -> int:
        return ORDER.index(part.voice_role) if part.voice_role in ORDER else 4

    return sorted(score.parts, key=rank)


def build_bars(score: NormalizedScore) -> list[Bar]:
    bars: list[Bar] = []
    meter, fifths = (4, 4), 0
    for index, measure in enumerate(score.measures):
        old = (meter, fifths)
        if measure.time_signature is not None:
            meter = (measure.time_signature.numerator, measure.time_signature.denominator)
        if measure.key_signature is not None:
            fifths = measure.key_signature.fifths
        full = Fraction(4 * meter[0], meter[1])
        start = measure.start_offset_f
        sounding = max((event.onset_f + event.duration_f - start for event in measure.events), default=full)
        length = full
        if measure.is_pickup:
            later = score.measures[index + 1].start_offset_f - start if index + 1 < len(score.measures) else sounding
            length = min(full, later) if later > 0 else min(full, sounding)
        length = max(length, sounding)
        lead = full - length if measure.is_pickup and length < full else Fraction(0)
        bar = Bar(measure, index, length, lead, meter, fifths, index == 0 or old[0] != meter,
                  index > 0 and old[1] != fifths)
        for part in score.parts:
            bar.voices[part.part_id] = sorted(
                (event for event in measure.events if event.part_id == part.part_id),
                key=lambda event: (event.onset_f, -(event.pitch.sounding_midi if event.pitch else 0)),
            )
        bars.append(bar)
    return bars


# --------------------------------------------------------------------------- words


def _voice_words(bar: Bar, part_id: str, verse: int) -> Words:
    words: Words = {}
    for event in bar.voices[part_id]:
        sung = event.lyric_for(verse)
        if sung is not None and sung[0].strip() and event.kind == "note":
            words[bar.at(event)] = Word(sung[0].strip(), sung[1] in ("begin", "middle"), verse)
    return words


def _plain(text: str) -> str:
    return "".join(char for char in text.casefold() if char.isalnum())


def _differs(words: Words, main: Words) -> bool:
    """Whether a voice sings something else than the main line of words in this bar.

    Other words where both have one, or a rhythm of words of its own (two or more, none where the
    main line has one). Words where the main line has none, beside shared ones, are the main words
    on notes only this voice strikes (as when the upper voices hold): they join the main line."""
    if not main or not words:
        return False
    shared = [place for place in words if place in main]
    if any(_plain(words[place].text) != _plain(main[place].text) for place in shared):
        return True
    return not shared and len(words) >= 2


@dataclass
class WordRows:
    """The lines of words of one system: each line is one ``Words`` per bar."""

    middle: list[list[Words]]  # under the upper voices
    low: list[list[Words]]  # under the lowest voice, when it sings its own words


def word_rows(bars: list[Bar], parts: list[Part], verses: int) -> WordRows:
    """Words are printed once for the voices that sing them together. A voice
    with its own words gets its own line; the bass line goes under the bass."""
    upper = [part for part in parts if part.voice_role != "B"] or parts[:1]
    lowest = [part for part in parts if part.voice_role == "B" and part not in upper]
    middle: list[list[Words]] = []
    low: list[list[Words]] = []
    for verse in range(1, verses + 1):
        main: list[Words] = [{} for _ in bars]
        own: list[list[Words]] = []
        for part in upper:
            sung = [_voice_words(bar, part.part_id, verse) for bar in bars]
            if any(_differs(words, line) for words, line in zip(sung, main, strict=True)):
                own.append(sung)
                continue
            for words, line in zip(sung, main, strict=True):
                for place, word in words.items():
                    line.setdefault(place, word)
        for part in lowest:
            sung = [_voice_words(bar, part.part_id, verse) for bar in bars]
            if not any(main):
                main = sung
            elif any(_differs(words, line) for words, line in zip(sung, main, strict=True)):
                low.append(sung)  # its own words, under the bass
            else:  # the main words, some perhaps on notes only the bass strikes
                for words, line in zip(sung, main, strict=True):
                    for place, word in words.items():
                        line.setdefault(place, word)
        middle += [line for line in (main, *own) if any(line)]
    return WordRows(middle, low)


# --------------------------------------------------------------------------- spacing


class Grid:
    """The places of one bar that need room, and the least distance between them.

    Each layer (notation, words, staff) asks for distances; the longest path
    gives every place its position, so all layers of a bar line up."""

    def __init__(self, end: Fraction) -> None:
        self.end = end
        self._places: set[Fraction] = {Fraction(0), end}
        self._needs: list[tuple[Fraction, Fraction, float]] = []
        self.left = 0.0  # room before the first place

    def need(self, start: Fraction, stop: Fraction, distance: float) -> None:
        if stop <= start:
            return
        self._places.update((start, stop))
        self._needs.append((start, stop, distance))

    def solve(self) -> dict[Fraction, float]:
        places = sorted(self._places)
        position = {place: 0.0 for place in places}
        by_stop: dict[Fraction, list[tuple[Fraction, float]]] = {}
        for start, stop, distance in self._needs:
            by_stop.setdefault(stop, []).append((start, distance))
        previous = None
        for place in places:
            lowest = position[previous] if previous is not None else 0.0
            for start, distance in by_stop.get(place, []):
                lowest = max(lowest, position[start] + distance)
            position[place] = lowest
            previous = place
        return position


@dataclass
class Spacing:
    """Solved places of a bar, stretched to the width it gets in its system."""

    left: float
    positions: dict[Fraction, float]
    width: float  # natural width, barline to barline

    def placed(self, x: float, width: float) -> Places:
        inner = self.width - self.left
        stretch = (width - self.left) / inner if inner > 0 else 1.0
        return Places(x, width, {place: x + self.left + offset * stretch for place, offset in self.positions.items()})


@dataclass
class Places:
    x: float
    width: float
    known: dict[Fraction, float]

    @property
    def right(self) -> float:
        return self.x + self.width

    def at(self, place: Fraction) -> float:
        """The x of a place in the bar, between its neighbours when nothing is printed there."""
        if place in self.known:
            return self.known[place]
        before = max((known for known in self.known if known < place), default=None)
        after = min((known for known in self.known if known > place), default=None)
        if before is None or after is None:
            return self.known[before if before is not None else after] if self.known else self.x  # type: ignore[index]
        share = float((place - before) / (after - before))
        return self.known[before] + share * (self.known[after] - self.known[before])


def break_into_systems(widths: list[float], first: float, rest: float, most: int) -> list[tuple[int, int]]:
    """Choose line breaks so that the bars of every system are stretched about alike."""
    count = len(widths)
    best: list[tuple[float, int]] = [(0.0, 0)] + [(float("inf"), 0)] * count
    for stop in range(1, count + 1):
        for start in range(max(0, stop - most), stop):
            room = first if start == 0 else rest
            used = sum(widths[start:stop])
            if used > room and stop - start > 1:
                continue
            slack = max(0.0, room / used - 1) if used else 0.0
            cost = slack**2 * (0.3 if stop == count else 1.0) + 0.02 + (used > room)
            if best[start][0] + cost < best[stop][0]:
                best[stop] = (best[start][0] + cost, start)
    systems: list[tuple[int, int]] = []
    stop = count
    while stop > 0:
        start = best[stop][1]
        systems.append((start, stop))
        stop = start
    return systems[::-1]
