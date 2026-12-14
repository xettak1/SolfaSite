"""Correct where in the bar the recogniser put some notes and rests.

Audiveris groups symbols into moments. It sometimes joins two moments that are
printed well apart (a rest and the note after it), and everything after them
then comes too early and the bar is short. Where a bar is short by exactly what
it takes to pull the two apart again, they are pulled apart.

It also reads small marks beside a note (the end of an "sf", a repeat dot) as a
rest of its own. A rest that two sounding voices of the same staff leave no
room for is dropped.
"""

from __future__ import annotations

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


def correct_timing(root: ET.Element) -> list[VerificationFinding]:
    """Correct a recognised ``score-partwise`` tree in place."""
    moved: list[str] = []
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
            if apart or dropped:
                moved.append(measure.get("number") or str(index + 1))
    if not moved:
        return []
    bars = list(dict.fromkeys(moved))
    return [
        VerificationFinding(
            code="R_OMR_TIMING",
            severity="review",
            message=(
                "Some notes or rests were recognised at the wrong place in the bar and were put back "
                f"where they are printed. Check the rhythm of bar{'s' if len(bars) > 1 else ''} {', '.join(bars)}."
            ),
            affected=bars,
        )
    ]
