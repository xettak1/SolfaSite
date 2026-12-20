"""A score that was read (a PDF, a picture, MusicXML) -> a song for the composer.

Each voice is written into the grid the way the sol-fa sheet prints it ("d .r", "s, :-"),
the words become the bar's main words (and a voice's own words where it sings others),
and the song is built again and compared with the score, so every bar that the grid
cannot hold exactly (a chord inside one voice, a tuplet that does not fit a pulse) is
named for the musician to check.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Literal, cast

from music_engine.models.score import KeyContext, MarkingKind, MusicEvent, NormalizedScore
from music_engine.render.text import doh_by_measure
from music_engine.solfa.convert import convert_score
from music_engine.solfa.profiles import ProfileRegistry
from solfa_omr.compose import (
    DEFAULT_PROFILE_ID,
    DYNAMICS,
    MAX_BARS,
    Problem,
    Song,
    SongBar,
    SongMark,
    Voice,
    _struck_anew,
    build_song,
)
from solfa_omr.sheet.bars import Bar, build_bars, ordered_parts
from solfa_omr.sheet.solfa import Cell, voice_cells

_VOICES: tuple[Voice, ...] = ("S", "A", "T", "B")
_PULSE_SEPARATORS = ("", ":", "/", "|")
_MARKS = {"¹": "'", "²": "''", "³": "'''", "₁": ",", "₂": ",,", "₃": ",,,"}


@dataclass(frozen=True)
class FromScore:
    song: Song
    problems: list[Problem]
    composer: str | None
    subtitle: str | None


def song_from_score(
    score: NormalizedScore, context: KeyContext, profile_id: str = DEFAULT_PROFILE_ID
) -> FromScore:
    profile = ProfileRegistry().get(profile_id)
    conversion = convert_score(score, context, profile_id=profile_id)
    results = {result.event_id: result for result in conversion.results}
    bars = build_bars(score)[:MAX_BARS]
    problems: list[Problem] = []
    if len(score.measures) > MAX_BARS:
        problems.append(Problem(bar=MAX_BARS - 1, message=f"Only the first {MAX_BARS} bars fit in a song."))

    parts = ordered_parts(score)
    voice_of: dict[str, Voice] = {}
    for part in parts:
        role = part.voice_role if part.voice_role in _VOICES else None
        voice = cast(Voice, role) if role and role not in voice_of.values() else next(
            (v for v in _VOICES if v not in voice_of.values()), None
        )
        if voice is None:
            problems.append(Problem(bar=0, message=f"{part.label or part.part_id} is a fifth part; it was left out."))
            continue
        voice_of[part.part_id] = voice
    voices = [v for v in _VOICES if v in voice_of.values()]

    meters: list[tuple[int, int]] = []  # each bar's time in the grid
    for bar in bars:
        before = meters[-1] if meters else (4, 4)
        fits = bar.meter[1] in (2, 4, 8) and 1 <= bar.meter[0] <= 12
        meters.append(bar.meter if fits else before)
        if not fits and bar.new_meter:
            problems.append(Problem(bar=bar.index, message=f"The time {bar.meter[0]}/{bar.meter[1]} cannot be written "
                                                           f"in the grid; {before[0]}/{before[1]} was used."))
    beats, beat_type = meters[0]
    first = bars[0]
    pickup = int(first.length / first.unit) if first.measure.is_pickup and first.length < first.unit * beats else 0

    dohs = doh_by_measure(score, conversion, profile)
    song_doh = dohs.get(score.measures[0].measure_id, context.tonic)
    song_bars: list[SongBar] = []
    previous = song_doh
    for bar in bars:
        time = meters[bar.index]
        pulses = pickup if bar.index == 0 and pickup else time[0]
        cells: dict[Voice, list[str]] = {}
        for part_id, voice in voice_of.items():
            cells[voice] = _pulse_texts(_with_slurs(voice_cells(bar, part_id, results), bar, part_id), pulses)
            if _chord(bar.voices.get(part_id, [])):
                problems.append(Problem(bar=bar.index, voice=voice,
                                        message="Two notes at once in one voice; only the top one is in the grid."))
        doh = dohs.get(bar.measure.measure_id, previous)
        song_bars.append(SongBar(
            cells=cells, doh=doh if doh != previous else None,
            time=f"{time[0]}/{time[1]}" if bar.index and time != meters[bar.index - 1] else None,
            repeat_start=bar.measure.repeat_start, repeat_end=bar.measure.repeat_end,
            ending=bar.measure.repeat_ending if bar.measure.repeat_ending in (1, 2, 3, 4) else None,
            sheet=bar.measure.sheet[:4],
        ))
        previous = doh

    song = Song(doh=song_doh, beats=beats, beat_type=cast(Literal[2, 4, 8], beat_type), pickup=pickup,
                voices=voices, bars=song_bars)
    _put_marks(song, bars, voice_of)
    _put_words(song, bars, voice_of)
    problems.extend(_compare(score, song, bars, voice_of, profile_id))
    return FromScore(song, problems, getattr(score, "composer", None), getattr(score, "subtitle", None))


def _pulse_texts(cells: Iterable[object], pulses: int) -> list[str]:
    """Printed cells of one voice -> one typed text per pulse ("d.r", "-", "")."""
    texts: list[str] = []
    for cell in cells:
        separator = cell.separator
        text = cell.text + "".join(_MARKS.get(mark, mark) for mark in cell.marks)
        if separator in _PULSE_SEPARATORS or not texts:
            texts.append(text)
        else:
            texts[-1] += ("." if separator == "‘" else separator) + text
    texts = [_tidy(text) for text in texts]
    if len(texts) > pulses:
        texts = texts[-pulses:]  # a pickup's pulses are the last of a full bar
    return texts + [""] * (pulses - len(texts))


def _with_slurs(cells: list[Cell], bar: Bar, part_id: str) -> list[Cell]:
    """A slur is typed as "(" before its first note and ")" after its last."""
    events = [event for event in bar.voices.get(part_id, []) if event.kind == "note"]
    opens = {bar.at(event) for event in events if event.slur == "start"}
    closes = {bar.at(event) for event in events if event.slur == "stop"}
    if not opens and not closes:
        return cells
    return [
        replace(cell, text=("(" if cell.place in opens else "") + cell.text,
                marks=cell.marks + (")" if cell.place in closes else ""))
        if cell.text and cell.text != "-" or cell.place in closes else cell
        for cell in cells
    ]


def _tidy(text: str) -> str:
    """A pulse that only holds ("-" or "-.-") is typed as one "-"."""
    return "-" if text and set(text) <= {"-", "."} else text


def _chord(events: list[MusicEvent]) -> bool:
    onsets = [event.onset_f for event in events if event.kind == "note"]
    return len(onsets) != len(set(onsets))


def _sounding(events: Iterable[MusicEvent]) -> list[tuple[Fraction, int]]:
    """Where notes start and how they sound, ignoring how holds are tied."""
    found = sorted(
        (event.onset_f, event.pitch.sounding_midi) for event in events
        if event.kind == "note" and event.pitch is not None and event.tie not in ("stop", "continue")
    )
    seen: set[Fraction] = set()
    return [(onset, midi) for onset, midi in found if not (onset in seen or seen.add(onset))]  # type: ignore[func-returns-value]


def _put_marks(song: Song, bars: list[Bar], voice_of: dict[str, Voice]) -> None:
    """The score's markings, each over the pulse it falls in. One written alike in every voice is the choir's."""
    lengths = song.lengths()
    for bar in bars:
        found: dict[tuple[MarkingKind, str, int, int], set[Voice | None]] = {}
        for marking in bar.measure.markings:
            kind, value = marking.kind, marking.value.strip()
            if marking.part_id is not None and marking.part_id not in voice_of:
                continue
            if kind == "dynamic" and value not in DYNAMICS:
                kind = "words"
            index, pulse = bar.index, int(marking.offset_f / bar.unit)
            if pulse >= lengths[index]:  # at the barline: a hairpin ends where the next bar starts
                index, pulse = (index + 1, 0) if value == "stop" else (index, lengths[index] - 1)
            if index >= len(song.bars) or not value:
                continue
            single = kind in ("dynamic", "wedge") or value.lower().startswith(("cresc", "dim", "decresc"))
            voice = voice_of[marking.part_id] if single and marking.part_id is not None else None
            found.setdefault((kind, value[:40], index, pulse), set()).add(voice)
        for (kind, value, index, pulse), voices in found.items():
            shared = None in voices or voices >= set(song.voices)
            for voice in [None] if shared else sorted(voices, key=str):
                try:
                    song.bars[index].marks.append(SongMark(kind=kind, value=value, pulse=pulse, voice=voice))
                except ValueError:
                    continue  # a sign the composer does not know


# --------------------------------------------------------------------------- words


def _lyrics(events: list[MusicEvent], verse: int) -> dict[Fraction, str]:
    """A voice's syllables in one verse by moment, with "-" where the word goes on."""
    found: dict[Fraction, str] = {}
    for event in events:
        if event.kind != "note" or event.tie in ("stop", "continue"):
            continue
        if verse == 1:
            text, syllabic = event.lyric, event.lyric_syllabic
        else:
            line = next((line for line in event.more_lyrics if line.verse == verse), None)
            text, syllabic = (line.text, line.syllabic) if line else (None, None)
        if text and text.strip() and text.strip() != "-":
            joined = "-" if syllabic in ("begin", "middle") else ""
            found.setdefault(event.onset_f, text.strip().replace(" ", "‿") + joined)
    return found


def _line(tokens: Iterable[str]) -> str:
    """Syllables as typed: "Nya-me" for one word, "_" for a note without a syllable."""
    out = ""
    for token in tokens:
        out += token if out.endswith("-") and token != "_" else (" " if out else "") + token
    return out


def _put_words(song: Song, bars: list[Bar], voice_of: dict[str, Voice]) -> None:
    """The words sung together are the bar's main words; a voice singing other words at the
    same moment has words of its own there. Each line is tried as typed, and given "_" for
    the notes it skips only where the composer would place it otherwise."""
    verses = max((1 + len(e.more_lyrics) for b in bars for v in b.voices.values() for e in v if e.lyric), default=0)
    if not verses:
        return
    by_voice = {voice: part_id for part_id, voice in voice_of.items()}
    for bar, song_bar in zip(bars, song.bars, strict=True):
        for verse in range(1, verses + 1):
            sung = {voice: _lyrics(bar.voices.get(part_id, []), verse) for voice, part_id in by_voice.items()}
            main: dict[Fraction, str] = {}
            own: dict[Voice, dict[Fraction, str]] = {}
            for voice in song.voices:
                mine = sung.get(voice, {})
                if voice != song.voices[0] and any(at in main and main[at] != text for at, text in mine.items()):
                    own[voice] = mine
                    continue
                for at, text in mine.items():
                    main.setdefault(at, text)
            while len(song_bar.words) < verse:
                song_bar.words.append("")
            song_bar.words[verse - 1] = _line(main[at] for at in sorted(main))
            for voice, mine in own.items():
                if voice not in song.own_words:
                    song.own_words.append(voice)
                lines = song_bar.part_words.setdefault(voice, [])
                while len(lines) < verse:
                    lines.append("")
                lines[verse - 1] = _line(mine[at] for at in sorted(mine))
            _settle_words(song, bar, song_bar, verse, main, own)
        while song_bar.words and not song_bar.words[-1]:
            song_bar.words.pop()
        for lines in song_bar.part_words.values():
            while lines and not lines[-1]:
                lines.pop()


def _settle_words(
    song: Song, bar: Bar, song_bar: SongBar, verse: int,
    main: dict[Fraction, str], own: dict[Voice, dict[Fraction, str]],
) -> None:
    """Where the composer would put a syllable elsewhere, spell the line out note by note."""
    index = bar.index
    built = build_song(song, "check")
    events = built.score.measures[index].events
    start = built.score.measures[index].start_offset_f
    bar_start = bar.measure.start_offset_f

    def placed(voice: Voice | None) -> dict[Fraction, str]:
        found: dict[Fraction, str] = {}
        for event in events:
            if voice is not None and event.part_id != voice:
                continue
            text = event.lyric if verse == 1 else next(
                (line.text for line in event.more_lyrics if line.verse == verse), None
            )
            if text:
                found.setdefault(event.onset_f - start, text)
        return found

    def plain(words: dict[Fraction, str]) -> dict[Fraction, str]:
        return {at - bar_start: text.rstrip("-").replace("_", " ") for at, text in words.items()}

    if main and placed(None).keys() - {at for v in own for at in plain(own[v])} != plain(main).keys():
        moments = sorted({e.onset_f - start for e in events if e.kind == "note" and _struck_anew(e)
                          and e.part_id not in own})
        wanted = plain(main)
        last = max(wanted)
        song_bar.words[verse - 1] = _line(main[at + bar_start] if at in wanted else "_" for at in moments if at <= last)
    for voice, mine in own.items():
        wanted = plain(mine)
        if wanted and placed(voice).keys() != wanted.keys():
            moments = sorted({e.onset_f - start for e in events
                              if e.part_id == voice and e.kind == "note" and _struck_anew(e)})
            last = max(wanted)
            song_bar.part_words[voice][verse - 1] = _line(
                mine[at + bar_start] if at in wanted else "_" for at in moments if at <= last)


# --------------------------------------------------------------------------- checking


def _compare(
    score: NormalizedScore, song: Song, bars: list[Bar], voice_of: dict[str, Voice], profile_id: str
) -> list[Problem]:
    built = build_song(song, "check", profile_id)
    problems = [p for p in built.problems if "syllables but notes" not in p.message]
    for bar, measure in zip(bars, built.score.measures, strict=True):
        start, again = bar.measure.start_offset_f, measure.start_offset_f
        for part_id, voice in voice_of.items():
            read = [(at - start, midi) for at, midi in _sounding(bar.voices.get(part_id, []))]
            typed = [(at - again, midi) for at, midi in _sounding(e for e in measure.events if e.part_id == voice)]
            if read != typed and not _chord(bar.voices.get(part_id, [])):
                problems.append(Problem(bar=bar.index, voice=voice,
                                        message="This bar could not be written exactly in the grid; "
                                                "check it against the sheet."))
    return problems
