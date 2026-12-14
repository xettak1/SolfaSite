"""Give back the ties the recogniser took for slurs.

An arc between two neighbouring notes of the same pitch is a tie. Audiveris
misses that mostly where the arc runs over the end of a line: it then writes
one slur, sometimes from one voice to the other. Only arcs over a barline are
looked at, because inside a bar it also takes beams for slurs.
"""

from __future__ import annotations

from dataclasses import dataclass
from xml.etree import ElementTree as ET

from music_engine.models.findings import VerificationFinding


@dataclass
class _Head:
    note: ET.Element
    onset: float
    end: float
    voice: str
    staff: str
    pitch: tuple[str, str, str]

    def slurs(self) -> set[str]:
        return {slur.get("type") or "" for slur in self.note.iter("slur")}


def _length(element: ET.Element) -> float:
    try:
        return float(element.findtext("duration") or 0)
    except ValueError:
        return 0.0


def _heads(measure: ET.Element) -> list[_Head]:
    heads: list[_Head] = []
    now = struck = 0.0
    for element in measure:
        if element.tag == "backup":
            now -= _length(element)
        elif element.tag == "forward":
            now += _length(element)
        elif element.tag == "note" and element.find("grace") is None:
            if element.find("chord") is None:
                struck = now
                now += _length(element)
            pitch = element.find("pitch")
            if pitch is not None:
                heads.append(_Head(
                    element, struck, struck + _length(element),
                    (element.findtext("voice") or "1").strip(), (element.findtext("staff") or "1").strip(),
                    (pitch.findtext("step") or "", pitch.findtext("alter") or "0", pitch.findtext("octave") or ""),
                ))
    return heads


def _partner(head: _Head, others: list[_Head]) -> _Head | None:
    same = [other for other in others if other.pitch == head.pitch]
    return next((other for other in same if other.voice == head.voice), same[0] if same else None)


def _tie(head: _Head, kind: str) -> bool:
    if any(tie.get("type") == kind for tie in head.note.findall("tie")):
        return False
    duration = head.note.find("duration")
    if duration is None:
        return False
    head.note.insert(list(head.note).index(duration) + 1, ET.Element("tie", {"type": kind}))
    notations = head.note.find("notations")
    if notations is not None:
        ET.SubElement(notations, "tied", {"type": kind})
    return True


def _repeats_back(measure: ET.Element) -> bool:
    return any(repeat.get("direction") == "backward" for repeat in measure.iter("repeat"))


def correct_ties(root: ET.Element) -> list[VerificationFinding]:
    """Correct a recognised ``score-partwise`` tree in place."""
    tied: list[str] = []
    for part in root.findall("part"):
        measures = part.findall("measure")
        for index, (measure, following) in enumerate(zip(measures, measures[1:], strict=False)):
            if _repeats_back(measure):
                continue
            before, after = _heads(measure), _heads(following)
            stop = max((head.end for head in before), default=0.0)
            for staff in sorted({head.staff for head in before}):
                last = [head for head in before if head.staff == staff and head.end == stop]
                first = [head for head in after if head.staff == staff and head.onset == 0]
                leaving = [head for head in last if "start" in head.slurs()]
                arriving = [head for head in first if "stop" in head.slurs()]
                if not leaving or not arriving:
                    continue
                pairs = [(head, _partner(head, first)) for head in leaving]
                pairs += [(left, head) for head in arriving if (left := _partner(head, last)) is not None]
                for left, right in pairs:
                    if right is not None and any([_tie(left, "start"), _tie(right, "stop")]):
                        tied.append(following.get("number") or str(index + 2))
    if not tied:
        return []
    bars = list(dict.fromkeys(tied))
    return [
        VerificationFinding(
            code="R_OMR_TIES",
            severity="review",
            message=(
                "An arc between two notes of the same pitch was read as a held note (-) at the start of "
                f"bar{'s' if len(bars) > 1 else ''} {', '.join(bars)}. Check that the note is held there."
            ),
            affected=bars,
        )
    ]
