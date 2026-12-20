"""Songs written in the composer: a grid of typed tonic sol-fa that becomes a score.

The grid is what the writer typed, one text per pulse, and it is kept exactly
so, finished or not. The score is always made from it. A cell that cannot be
read never stops the rest: it sounds as a rest and is reported with its place.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from typing import Literal, cast

from pydantic import BaseModel, Field, field_validator, model_validator

from music_engine.models.score import (
    KeyContext,
    KeySignature,
    LyricVerse,
    Marking,
    MarkingKind,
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
from music_engine.theory.keys import major_tonic_of_fifths, parse_tonic
from solfa_omr.solfa_pdf import SolfaPDFError, _pulse_slots, _symbol_pitch

Voice = Literal["S", "A", "T", "B"]
_NAMES = {"S": "Soprano", "A": "Alto", "T": "Tenor", "B": "Bass"}
_SEMITONES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_LOWEST, _HIGHEST = 24, 96  # sounding MIDI; beyond this an octave mark was typed too often
MAX_BARS = 300


DYNAMICS = ("ppp", "pp", "p", "mp", "mf", "f", "ff", "fff", "sfz", "fp")
_MARK_VALUES: dict[str, tuple[str, ...]] = {
    "dynamic": DYNAMICS, "wedge": ("crescendo", "diminuendo", "stop"), "fermata": ("fermata",),
    "segno": ("segno",), "coda": ("coda",), "jump": ("dacapo", "dalsegno", "fine", "tocoda"),
}


class SongMark(BaseModel):
    """A marking over a pulse of a bar: "mf", a crescendo, "rit.", a pause, D.C. and the like."""

    kind: MarkingKind
    value: str = Field(min_length=1, max_length=40)
    pulse: int = Field(default=0, ge=0, le=15)
    voice: Voice | None = None  # none: every voice

    @model_validator(mode="after")
    def _known(self) -> SongMark:
        known = _MARK_VALUES.get(self.kind)
        if known is not None and self.value not in known:
            raise ValueError(f"{self.value} is not a {self.kind} marking")
        if not self.value.strip():
            raise ValueError("a marking needs a text")
        return self


class SongBar(BaseModel):
    cells: dict[Voice, list[str]] = Field(default_factory=dict)  # one text per pulse
    words: list[str] = Field(default_factory=list, max_length=8)  # one line per verse
    # A voice with words of its own (one line per verse); the other voices sing ``words``.
    part_words: dict[Voice, list[str]] = Field(default_factory=dict)
    repeat_start: bool = False
    repeat_end: bool = False
    ending: int | None = Field(default=None, ge=1, le=4)
    doh: str | None = Field(default=None, pattern="^[A-G][b#]?$")  # a new key from this bar on
    time: str | None = Field(default=None, pattern="^([1-9]|1[0-2])/[248]$")  # a new time from this bar on
    marks: list[SongMark] = Field(default_factory=list, max_length=60)
    sheet: list[SheetPlace] = Field(default_factory=list, max_length=4)  # where it stands on the uploaded sheet

    @field_validator("cells")
    @classmethod
    def _short_cells(cls, value: dict[Voice, list[str]]) -> dict[Voice, list[str]]:
        for texts in value.values():
            if len(texts) > 16 or any(len(text) > 24 for text in texts):
                raise ValueError("a bar has at most 16 pulses of at most 24 characters")
        return value

    @field_validator("words")
    @classmethod
    def _short_words(cls, value: list[str]) -> list[str]:
        if any(len(line) > 300 for line in value):
            raise ValueError("the words of one bar take at most 300 characters")
        return value

    @field_validator("part_words")
    @classmethod
    def _short_part_words(cls, value: dict[Voice, list[str]]) -> dict[Voice, list[str]]:
        if any(len(lines) > 8 or any(len(line) > 300 for line in lines) for lines in value.values()):
            raise ValueError("the words of one bar take at most 300 characters")
        return value


class Song(BaseModel):
    doh: str = Field(default="C", pattern="^[A-G][b#]?$")
    beats: int = Field(default=4, ge=1, le=12)
    beat_type: Literal[2, 4, 8] = 4
    pickup: int = Field(default=0, ge=0, le=11)  # pulses in a short first bar
    tempo: int = Field(default=90, ge=30, le=240)
    voices: list[Voice] = Field(default=["S", "A", "T", "B"], min_length=1, max_length=4)
    own_words: list[Voice] = Field(default_factory=list, max_length=4)  # voices that sing words of their own
    bars: list[SongBar] = Field(min_length=1, max_length=MAX_BARS)
    # Compared with its sheet and called done: the composer opens it as a complete piece in this notation.
    finished: Literal["solfa", "staff"] | None = None

    @model_validator(mode="after")
    def _check(self) -> Song:
        if self.bars[0].time:  # the first bar's time is the song's
            self.beats, self.beat_type = _time_of(self.bars[0].time)
            self.bars[0].time = None
        if self.pickup >= self.beats:
            raise ValueError("a pickup is shorter than a full bar")
        if len(set(self.voices)) != len(self.voices):
            raise ValueError("a voice can be listed only once")
        for doh in [self.doh, *(bar.doh for bar in self.bars if bar.doh)]:
            signature_of(doh)
        return self

    def times(self) -> list[tuple[int, Literal[2, 4, 8]]]:
        """The time of every bar: one set at a bar holds until another bar sets one."""
        now = (self.beats, self.beat_type)
        found = []
        for bar in self.bars:
            now = _time_of(bar.time) if bar.time else now
            found.append(now)
        return found

    def lengths(self) -> list[int]:
        """How many pulses each bar has."""
        return [self.pickup if index == 0 and self.pickup else beats for index, (beats, _) in enumerate(self.times())]


def _time_of(text: str) -> tuple[int, Literal[2, 4, 8]]:
    beats, beat_type = text.split("/")
    return int(beats), cast(Literal[2, 4, 8], int(beat_type))


class Problem(BaseModel):
    """Something in the grid that could not be read as written."""

    bar: int  # index of the bar, from 0
    voice: Voice | None = None
    pulse: int | None = None
    verse: int | None = None
    message: str


@dataclass(frozen=True)
class BuiltSong:
    score: NormalizedScore
    context: KeyContext
    problems: list[Problem]


def signature_of(doh: str) -> int:
    """Key signature (sharps above zero, flats below) of the major key on doh."""
    tonic = parse_tonic(doh)
    for fifths in range(-7, 8):
        if major_tonic_of_fifths(fifths) == tonic:
            return fifths
    raise ValueError(f"no key signature has {doh} as doh")


def build_song(song: Song, title: str, profile_id: str = DEFAULT_PROFILE_ID) -> BuiltSong:
    profile = ProfileRegistry().get(profile_id)
    voices = [voice for voice in ("S", "A", "T", "B") if voice in song.voices]
    dohs: list[str] = []
    for bar in song.bars:  # the key set at a bar holds until another bar sets one
        dohs.append(bar.doh or (dohs[-1] if dohs else song.doh))
    fifths_of = {doh: signature_of(doh) for doh in set(dohs)}

    def references_of(doh: str) -> dict[Voice, int]:
        tonic = parse_tonic(doh)
        pitch_class = (_SEMITONES[tonic.letter] + tonic.alter) % 12
        return {
            voice: doh_reference_for(
                pitch_class, profile.octave_reference, profile.octave_tie_resolves, part_is_lower_staff(voice)
            )
            for voice in voices
        }

    references = {doh: references_of(doh) for doh in fifths_of}
    times, lengths = song.times(), song.lengths()
    units = [Fraction(4, beat_type) for _, beat_type in times]  # one pulse of each bar
    starts = [Fraction(0)]
    for unit, count in zip(units, lengths, strict=True):
        starts.append(starts[-1] + unit * count)
    problems: list[Problem] = []
    by_bar: list[list[MusicEvent]] = [[] for _ in song.bars]

    for voice in voices:
        held: MusicEvent | None = None  # the note a "-" would carry on
        slurred: MusicEvent | None = None  # the last note under an open slur
        slur_from: tuple[int, int] = (0, 0)
        for index, bar in enumerate(song.bars):
            cells = bar.cells.get(voice, [])
            pulse = units[index]
            count = 0
            for number in range(lengths[index]):
                text, opens, closes = _slur_marks(cells[number].strip() if number < len(cells) else "")
                start = starts[index] + pulse * number
                symbol_number = -1
                try:
                    slots = _pulse_slots(text)
                    pitches = [_pitch(
                        symbol, dohs[index], fifths_of[dohs[index]], references[dohs[index]][voice], profile_id
                    ) for symbol, _ in slots]
                except SolfaPDFError as exc:
                    problems.append(Problem(bar=index, voice=voice, pulse=number, message=_plain(text, exc)))
                    slots, pitches = [("", Fraction(1))], [None]
                for (symbol, share), pitch in zip(slots, pitches, strict=True):
                    length = pulse * share
                    if symbol:
                        symbol_number += 1
                    if symbol == "-" and held is None:
                        problems.append(Problem(
                            bar=index, voice=voice, pulse=number, message="There is no note before this - to hold."
                        ))
                    if symbol == "-" and held is not None and held.measure_id == f"m{index + 1}":
                        held.duration = format_fraction(held.duration_f + length)
                        start += length
                        if symbol_number in closes:
                            slurred = _close_slur(slurred, held, index, voice, number, problems)
                        continue
                    carried = held if symbol == "-" else None
                    count += 1
                    event = MusicEvent(
                        event_id=f"{voice}-m{index + 1}-e{count}", part_id=voice, measure_id=f"m{index + 1}",
                        onset=format_fraction(start), duration=format_fraction(length),
                        kind="note" if pitch or carried else "rest",
                        pitch=carried.pitch if carried else pitch,
                    )
                    if carried:
                        carried.tie = "start" if carried.tie == "none" else "continue"
                        event.tie = "stop"
                    by_bar[index].append(event)
                    held = event if event.kind == "note" else None
                    start += length
                    if event.kind == "note" and symbol_number in opens:
                        if slurred is not None:
                            problems.append(Problem(bar=index, voice=voice, pulse=number,
                                                    message="A slur starts here before the one before it ends."))
                        event.slur, slurred, slur_from = "start", event, (index, number)
                    elif event.kind == "note" and slurred is not None:
                        event.slur, slurred = "continue", event
                    if symbol_number in closes:
                        slurred = _close_slur(slurred, held, index, voice, number, problems)
        if slurred is not None:
            if slurred.slur == "start":
                slurred.slur = "none"
            else:
                slurred.slur = "stop"
            problems.append(Problem(bar=slur_from[0], voice=voice, pulse=slur_from[1],
                                    message="This slur is not closed; put ) after its last note."))

    problems.extend(_lost_signs(song))
    _put_main_words(song, voices, by_bar, problems, starts, units)
    # In a bar where a voice has words of its own it sings them; elsewhere it sings the main words.
    for voice in voices[1:]:
        if voice in song.own_words:
            _put_words(song, voice, by_bar, problems, starts, units,
                       _own_lines(voice), own=True)
    score = NormalizedScore(
        movement_title=title,
        parts=[
            Part(
                part_id=voice, label=_NAMES[voice], voice_role=voice, voice_role_source="user",
                clef="F-4" if voice in ("T", "B") else "G-2", staff_index=2 if voice in ("T", "B") else 1,
            )
            for voice in voices
        ],
        measures=[
            Measure(
                measure_id=f"m{index + 1}",
                number=index + (0 if song.pickup else 1), label=str(index + (0 if song.pickup else 1)),
                time_signature=TimeSignature(numerator=times[index][0], denominator=times[index][1]),
                key_signature=KeySignature(fifths=fifths_of[dohs[index]], mode="major"),
                is_pickup=index == 0 and song.pickup > 0,
                repeat_start=bar.repeat_start, repeat_end=bar.repeat_end, repeat_ending=bar.ending,
                start_offset=format_fraction(starts[index]), events=by_bar[index],
                markings=_markings(song.bars[index], lengths[index], voices, units[index]),
            )
            for index, bar in enumerate(song.bars)
        ],
    )
    return BuiltSong(score, KeyContext(tonic=song.doh, mode="major", source="user"), problems)


def _markings(bar: SongBar, count: int, voices: list[Voice], pulse: Fraction) -> list[Marking]:
    """The markings of one bar. One for a single voice names it, as they all print above the music."""
    printed = {"crescendo": "cresc.", "diminuendo": "dim."}
    return [
        Marking(
            kind=mark.kind, value=mark.value, offset=format_fraction(pulse * mark.pulse), part_id=mark.voice,
            text=f"{mark.voice}: {printed.get(mark.value, mark.value)}"
            if mark.voice and mark.value != "stop" else None,
        )
        for mark in sorted(bar.marks, key=lambda mark: mark.pulse)
        if mark.pulse < count and (mark.voice is None or mark.voice in voices)
    ]


def _lost_signs(song: Song) -> list[Problem]:
    """D.S. without a sign to go back to, and To Coda without a coda after it."""
    at: dict[str, list[int]] = {}
    for index, bar in enumerate(song.bars):
        for mark in bar.marks:
            at.setdefault(mark.value, []).append(index)
    problems = [Problem(bar=bar, message="D.S. goes back to the sign, but no Segno stands before it.")
                for bar in at.get("dalsegno", []) if not any(sign <= bar for sign in at.get("segno", []))]
    problems += [Problem(bar=bar, message="To Coda has no Coda after it to go to.")
                 for bar in at.get("tocoda", []) if not any(sign > bar for sign in at.get("coda", []))]
    return problems


def _slur_marks(text: str) -> tuple[str, set[int], set[int]]:
    """A cell as typed -> its text without slur marks, and which of its notes (counting
    each note and "-" from 0) a slur starts on ("(d") or ends on ("d)")."""
    clean, opens, closes = "", set(), set()
    count = -1
    for char in text:
        if char == "(":
            opens.add(count + 1)
            continue
        if char == ")":
            closes.add(count)
            continue
        if char == "-" or (char.isalpha() and not (clean and clean[-1].isalpha())):
            count += 1
        clean += char
    return clean, opens, closes


def _close_slur(
    slurred: MusicEvent | None, last: MusicEvent | None, bar: int, voice: Voice, pulse: int, problems: list[Problem],
) -> None:
    """End the open slur on its last note; a ")" with no slur open is reported."""
    if slurred is None or last is None or last is not slurred:
        problems.append(Problem(bar=bar, voice=voice, pulse=pulse,
                                message="This ) closes no slur; put ( before its first note."))
        return None
    slurred.slur = "none" if slurred.slur == "start" else "stop"  # a slur over one note is no slur
    return None


@lru_cache(maxsize=4096)
def _pitch(symbol: str, doh: str, fifths: int, reference: int, profile_id: str) -> WrittenPitch | None:
    if symbol in ("", "-"):
        return None
    profile = ProfileRegistry().get(profile_id)
    pitch = _symbol_pitch(symbol, parse_tonic(doh), "major", fifths, profile, reference)
    if not _LOWEST <= pitch.sounding_midi <= _HIGHEST:
        raise SolfaPDFError("out of range")
    return pitch


def _plain(text: str, error: Exception) -> str:
    if "out of range" in str(error):
        return f"{text} is too high or too low to sing."
    if "punctuation" in str(error):
        return f"The . and , in {text} do not fit in one pulse."
    return f"{text} is not a sol-fa note. Use d r m f s l t, or a chromatic name such as fe or ta."


def _syllables(line: str) -> list[tuple[str, bool]]:
    """Words as typed -> (syllable, the word goes on). "_" keeps a note without a syllable."""
    found: list[tuple[str, bool]] = []
    for word in line.split():
        pieces = re.split(r"(?<=[^\s-])-+", word) if word.strip("-") else []
        for number, piece in enumerate(pieces):
            if piece.strip("-"):
                found.append((piece.strip("-"), number + 1 < len(pieces)))
    return found


def _sung_notes(notes: list[MusicEvent], count: int, pulse_of: dict[str, int]) -> list[MusicEvent]:
    """The notes that take the syllables of a bar, in order.

    A syllable for every note: each note has its own. Fewer: as on a sol-fa
    sheet, a syllable goes under a pulse, so the first note struck in each pulse
    takes it and the rest of that pulse (the "d" of "r.d") is sung on the same
    syllable; any syllables left over go to those notes, from the first."""
    if count >= len(notes):
        return notes
    firsts = [note for number, note in enumerate(notes)
              if number == 0 or pulse_of[note.event_id] != pulse_of[notes[number - 1].event_id]]
    if count <= len(firsts):
        return firsts
    extra = [note for note in notes if note not in firsts][: count - len(firsts)]
    return [note for note in notes if note in firsts or note in extra]


def _put_words(
    song: Song, voice: Voice, by_bar: list[list[MusicEvent]], problems: list[Problem],
    starts: list[Fraction], units: list[Fraction], lines_of: Callable[[SongBar], list[str]], own: bool = False,
) -> None:
    """Give the syllables of a bar to the notes struck in ``voice`` (see ``_sung_notes``):
    the main words to the top voice, or a voice's own words to it (``own``)."""
    verses = max((len(lines_of(bar)) for bar in song.bars), default=0)
    for verse in range(1, verses + 1):
        inside = False  # a word begun earlier goes on
        for index, bar in enumerate(song.bars):
            lines = lines_of(bar)
            syllables = _syllables(lines[verse - 1]) if len(lines) >= verse else []
            notes = [
                event for event in by_bar[index]
                if event.part_id == voice and event.kind == "note" and _struck_anew(event)
            ]
            # A note held into the next bar was struck here: its tie is "start".
            if len(syllables) > len(notes):
                problems.append(Problem(
                    bar=index, verse=verse, voice=voice if own else None,
                    message=f"{len(syllables)} syllables but {len(notes)} "
                    f"note{'' if len(notes) == 1 else 's'} in the {_NAMES[voice].lower()}.",
                ))
            pulse_of = {note.event_id: int((note.onset_f - starts[index]) // units[index]) for note in notes}
            for note, (text, goes_on) in zip(_sung_notes(notes, len(syllables), pulse_of), syllables, strict=False):
                if text == "_":
                    continue
                part: Literal["single", "begin", "middle", "end"] = (
                    ("middle" if goes_on else "end") if inside else ("begin" if goes_on else "single")
                )
                inside = goes_on
                if verse == 1:
                    note.lyric, note.lyric_syllabic = text, part
                else:
                    note.more_lyrics = [*note.more_lyrics, LyricVerse(verse=verse, text=text, syllabic=part)]


def _struck_anew(event: MusicEvent) -> bool:
    """A note that can take a syllable: not held on by a tie, and not sung on inside a slur."""
    return event.tie not in ("stop", "continue") and event.slur not in ("stop", "continue")


def _struck(events: list[MusicEvent], voices: list[Voice]) -> list[MusicEvent]:
    """The notes struck (not held on from before) in these voices."""
    return [
        event for event in events
        if event.part_id in voices and event.kind == "note" and _struck_anew(event)
    ]


def _has_own(song: Song, voice: Voice, bar: SongBar, verse: int) -> bool:
    """Whether a voice sings words of its own in this bar and verse (never the top voice)."""
    lines = bar.part_words.get(voice, [])
    return (
        voice in song.own_words and voice != song.voices[0] and len(lines) >= verse and bool(lines[verse - 1].strip())
    )


def _sung_places(places: list[Fraction], count: int, pulse_of: Callable[[Fraction], int]) -> list[Fraction]:
    """The moments that take the syllables of a bar, in order: as ``_sung_notes``, for moments."""
    if count >= len(places):
        return places
    firsts = [place for number, place in enumerate(places)
              if number == 0 or pulse_of(place) != pulse_of(places[number - 1])]
    if count <= len(firsts):
        return firsts
    extra = [place for place in places if place not in firsts][: count - len(firsts)]
    return [place for place in places if place in firsts or place in extra]


def _put_main_words(
    song: Song, voices: list[Voice], by_bar: list[list[MusicEvent]], problems: list[Problem],
    starts: list[Fraction], units: list[Fraction],
) -> None:
    """The main words are the whole choir's.

    A syllable stands at a moment where some voice singing the main words strikes a note; every
    voice with a note struck there sings it, and a voice with none sings nothing then. Every
    syllable needs a note in some voice; a note needs no syllable (it goes on with the one before).
    A syllable is written once, on the highest note struck then: the others sing it from there.
    With fewer syllables than such moments, the melody's notes take them first, one a pulse as on
    a sol-fa sheet (see ``_sung_places``), then the alto's, then the other voices' notes."""
    above = [voice for voice in voices if voice in ("S", "A")] or voices
    verses = max((len(bar.words) for bar in song.bars), default=0)
    for verse in range(1, verses + 1):
        inside = False  # a word begun earlier goes on
        for index, bar in enumerate(song.bars):
            singing = [voice for voice in voices if not _has_own(song, voice, bar, verse)]
            syllables = _syllables(bar.words[verse - 1]) if len(bar.words) >= verse else []
            if not syllables:
                continue
            struck = _struck(by_bar[index], singing)
            moments = sorted({event.onset_f for event in struck})
            if len(syllables) > len(moments):
                problems.append(Problem(
                    bar=index, verse=verse,
                    message=f"{len(syllables)} syllables but notes in only {len(moments)} "
                    f"place{'' if len(moments) == 1 else 's'} of this bar.",
                ))
            pulse_of = lambda moment, start=starts[index], unit=units[index]: int((moment - start) // unit)  # noqa: E731
            # The melody's notes first, then the rest of soprano and alto, then the lower voices.
            tiers = [[voices[0]], above, voices]
            chosen: list[Fraction] = []
            for tier in tiers:
                need = len(syllables) - len(chosen)
                if need <= 0:
                    break
                new = sorted({event.onset_f for event in struck if event.part_id in tier} - set(chosen))
                chosen = sorted([*chosen, *_sung_places(new, need, pulse_of)[:need]])
            for moment, (text, goes_on) in zip(chosen, syllables, strict=False):
                if text == "_":
                    continue
                part: Literal["single", "begin", "middle", "end"] = (
                    ("middle" if goes_on else "end") if inside else ("begin" if goes_on else "single")
                )
                inside = goes_on
                note = min((event for event in struck if event.onset_f == moment),
                           key=lambda event: voices.index(event.part_id))  # type: ignore[arg-type]
                if verse == 1:
                    note.lyric, note.lyric_syllabic = text, part
                else:
                    note.more_lyrics = [*note.more_lyrics, LyricVerse(verse=verse, text=text, syllabic=part)]


def _own_lines(voice: Voice) -> Callable[[SongBar], list[str]]:
    """The lines of a voice's own words in a bar."""
    return lambda bar: bar.part_words.get(voice, [])
