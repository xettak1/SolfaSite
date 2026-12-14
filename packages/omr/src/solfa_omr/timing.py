"""Correct where in the bar the recogniser put some notes and rests.

Audiveris groups symbols into moments. It sometimes joins two moments that are
printed well apart (a rest and the note after it), and everything after them
then comes too early and the bar is short. Where a bar is short by exactly what
it takes to pull the two apart again, they are pulled apart.

It also reads small marks beside a note (the end of an "sf", a repeat dot) as a
rest of its own. A rest that two sounding voices of the same staff leave no
room for is dropped.

Where two voices of a staff meet on one note, the sheet prints a single head
with a stem up and a stem down. The recogniser gives that note to one voice and
leaves a hole in the other. The hole is filled with the note both voices sing.

A flag that was missed makes a note too long, so that it still sounds when the
next note of its voice starts. Such a note ends where the next one begins.
"""

from __future__ import annotations

import copy
from collections import defaultdict
from dataclasses import dataclass
from xml.etree import ElementTree as ET

from music_engine.models.findings import VerificationFinding

_APART = 24.0  # tenths; the two notes of a second are about 13 apart


@dataclass
class _Symbol:
    note: ET.Element
    stream: int  # run of notes between two <backup>s
    onset: int
    duration: int
    x: float
    voice: str
    staff: str
    rest: bool


def _number(element: ET.Element, path: str) -> int:
    text = (element.findtext(path) or "0").strip()
    try:
        return round(float(text))
    except ValueError:
        return 0


def _symbols(measure: ET.Element) -> list[_Symbol]:
    symbols: list[_Symbol] = []
    now = stream = 0
    for element in measure:
        if element.tag == "backup":
            now -= _number(element, "duration")
            stream += 1
        elif element.tag == "forward":
            now += _number(element, "duration")
        elif element.tag == "note":
            if element.find("chord") is not None or element.find("grace") is not None:
                continue
            try:
                x = float(element.get("default-x") or "nan")
            except ValueError:
                x = float("nan")
            duration = _number(element, "duration")
            symbols.append(
                _Symbol(
                    element, stream, now, duration, x,
                    (element.findtext("voice") or "1").strip(), (element.findtext("staff") or "1").strip(),
                    element.find("rest") is not None,
                )
            )
            now += duration
    return symbols


def _pull_apart(measure: ET.Element, length: int) -> bool:
    symbols = _symbols(measure)
    if not symbols or any(s.x != s.x for s in symbols):
        return False
    short = length - max(s.onset + s.duration for s in symbols)
    if short <= 0:
        return False
    moments: dict[int, list[_Symbol]] = defaultdict(list)
    for symbol in symbols:
        moments[symbol.onset].append(symbol)
    for onset, together in sorted(moments.items()):
        together.sort(key=lambda s: s.x)
        for left, right in zip(together, together[1:], strict=False):
            if right.x - left.x < _APART:
                continue
            first = [s for s in together if s.x <= left.x]
            shift = min(s.duration for s in first)
            late = [s for s in symbols if s.onset >= onset and s.x >= right.x - 1]
            early = [s for s in symbols if s not in late]
            # Later moments printed left of the split would contradict it.
            if shift <= 0 or any(s.onset > onset for s in early):
                continue
            end = max([s.onset + s.duration + shift for s in late] + [s.onset + s.duration for s in early])
            if end != length:
                continue
            _move(measure, late, shift)
            return True
    return False


def _move(measure: ET.Element, late: list[_Symbol], shift: int) -> None:
    """Start ``late`` later by ``shift``: a gap before the first of each run of
    notes, and as much more to go back at the end of that run."""
    first: dict[int, ET.Element] = {}
    for symbol in late:
        first.setdefault(symbol.stream, symbol.note)
    stream = 0
    rebuilt: list[ET.Element] = []
    for element in list(measure):
        if element.tag == "backup":
            if stream in first:
                duration = element.find("duration")
                if duration is not None:
                    duration.text = str(_number(element, "duration") + shift)
            stream += 1
        elif first.get(stream) is element:
            gap = ET.Element("forward")
            ET.SubElement(gap, "duration").text = str(shift)
            ET.SubElement(gap, "voice").text = element.findtext("voice") or "1"
            staff = element.findtext("staff")
            if staff:
                ET.SubElement(gap, "staff").text = staff
            rebuilt.append(gap)
        rebuilt.append(element)
    measure[:] = rebuilt


def _drop_stray_rests(measure: ET.Element) -> bool:
    symbols = _symbols(measure)
    dropped = False
    for rest in (s for s in symbols if s.rest and s.duration > 0):
        if any(s.voice == rest.voice and s.staff == rest.staff and not s.rest for s in symbols):
            continue
        end = rest.onset + rest.duration
        sounding = {
            s.voice for s in symbols
            if not s.rest and s.staff == rest.staff and s.onset <= rest.onset and s.onset + s.duration >= end
        }
        if len(sounding) < 2:
            continue
        # Leave the time it took, so that everything around it keeps its place.
        position = list(measure).index(rest.note)
        gap = ET.Element("forward")
        ET.SubElement(gap, "duration").text = str(rest.duration)
        measure.remove(rest.note)
        measure.insert(position, gap)
        dropped = True
    return dropped


def _end_before_next(measure: ET.Element) -> bool:
    """Shorten notes that run into the next note of their own voice.

    On a staff with two voices the stems say whose note it is: up for the
    higher voice, down for the lower.
    """
    notes = [s for s in _symbols(measure) if not s.rest and s.duration > 0]
    shortened = False
    for staff in {s.staff for s in notes}:
        here = [(s, (s.note.findtext("stem") or "").strip()) for s in notes if s.staff == staff]
        if {"up", "down"} - {stem for _, stem in here}:
            continue
        for note, stem in here:
            later = [s.onset for s, other in here if other == stem and s.onset > note.onset]
            over = note.onset + note.duration - min(later, default=note.onset + note.duration)
            if over <= 0 or stem not in ("up", "down"):
                continue
            place = list(measure).index(note.note)
            chord = []
            for element in list(measure)[place + 1:]:
                if element.tag != "note" or element.find("chord") is None:
                    break
                chord.append(element)
            for element in (note.note, *chord):
                duration = element.find("duration")
                if duration is not None:
                    duration.text = str(note.duration - over)
            gap = ET.Element("forward")
            ET.SubElement(gap, "duration").text = str(over)
            measure.insert(place + 1 + len(chord), gap)
            shortened = True
    return shortened


def _share_unisons(measure: ET.Element, length: int) -> bool:
    """Give a note that two voices share to the voice that was left without it."""
    symbols = _symbols(measure)
    notes = [s for s in symbols if not s.rest and s.duration > 0]
    chords = {
        id(element) for element, after in zip(list(measure), list(measure)[1:], strict=False)
        if element.tag == "note" and after.tag == "note" and after.find("chord") is not None
    }
    added: list[tuple[_Symbol, str]] = []
    for staff in {s.staff for s in notes}:
        here = [s for s in notes if s.staff == staff]
        voices = {s.voice for s in here}
        # One voice is sometimes numbered as two that take turns: those never sound together.
        together = any(
            one.voice != other.voice and one.onset < other.onset + other.duration
            and other.onset < one.onset + one.duration
            for one in here for other in here
        )
        if len(voices) != 2 or not together:
            continue
        for voice in voices:
            own = [s for s in symbols if s.voice == voice and s.staff == staff]
            for note in (s for s in here if s.voice != voice):
                end = note.onset + note.duration
                if end > length or id(note.note) in chords:
                    continue
                if any(s.onset < end and s.onset + s.duration > note.onset for s in own):
                    continue
                # A printed rest there means the other voice really is silent.
                if any(s.rest and s.staff == staff and s.onset < end and s.onset + s.duration > note.onset
                       for s in symbols):
                    continue
                added.append((note, voice))
    if not added:
        return False
    now = 0
    for element in measure:
        if element.tag == "backup":
            now -= _number(element, "duration")
        elif element.tag == "forward" or (element.tag == "note" and element.find("chord") is None):
            now += _number(element, "duration")

    def step(tag: str, ticks: int) -> None:
        if ticks > 0:
            ET.SubElement(ET.SubElement(measure, tag), "duration").text = str(ticks)

    for note, voice in added:
        twin = copy.deepcopy(note.note)
        for child in list(twin):
            if child.tag in ("lyric", "beam", "tie", "notations"):
                twin.remove(child)
            elif child.tag == "voice":
                child.text = voice
            elif child.tag == "stem":
                child.text = {"up": "down", "down": "up"}.get((child.text or "").strip(), child.text)
        step("backup" if now > note.onset else "forward", abs(now - note.onset))
        measure.append(twin)
        step("forward", now - note.onset - note.duration)
        now = max(now, note.onset + note.duration)
    return True


def correct_timing(root: ET.Element) -> list[VerificationFinding]:
    """Correct a recognised ``score-partwise`` tree in place."""
    moved: list[str] = []
    shared: list[str] = []
    for part in root.findall("part"):
        divisions, beats, beat_type = 1, 0, 4
        for index, measure in enumerate(part.findall("measure")):
            for attributes in measure.findall("attributes"):
                divisions = _number(attributes, "divisions") or divisions
                time = attributes.find("time")
                if time is not None:
                    beats, beat_type = _number(time, "beats"), _number(time, "beat-type") or 4
            length = divisions * 4 * beats // beat_type
            # The stray rest goes last: pulling apart may show that it has a place.
            apart = length > 0 and _pull_apart(measure, length)
            dropped = _drop_stray_rests(measure)
            shortened = _end_before_next(measure)
            if apart or dropped or shortened:
                moved.append(measure.get("number") or str(index + 1))
            if length > 0 and _share_unisons(measure, length):
                shared.append(measure.get("number") or str(index + 1))
    findings: list[VerificationFinding] = []
    if shared:
        bars = list(dict.fromkeys(shared))
        findings.append(
            VerificationFinding(
                code="R_OMR_SHARED_NOTE",
                severity="review",
                message=(
                    "Two voices meet on one printed note, so it was given to both. "
                    f"Check bar{'s' if len(bars) > 1 else ''} {', '.join(bars)}."
                ),
                affected=bars,
            )
        )
    if not moved:
        return findings
    bars = list(dict.fromkeys(moved))
    findings.append(
        VerificationFinding(
            code="R_OMR_TIMING",
            severity="review",
            message=(
                "Some notes or rests were recognised at the wrong place in the bar and were put back "
                f"where they are printed. Check the rhythm of bar{'s' if len(bars) > 1 else ''} {', '.join(bars)}."
            ),
            affected=bars,
        )
    )
    return findings
