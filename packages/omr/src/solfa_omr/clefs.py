"""Correct octave clefs the recogniser saw on a few systems only.

Audiveris sometimes reads a mark near a plain clef (a bar number, a slur end)
as the small 8 of an octave clef. Every note on that staff is then written an
octave too high or too low until the next clef. A staff keeps its clef from
system to system, so a clef that differs from the rest of the piece only by
its octave mark is a misreading.

This is for recogniser output only: a MusicXML file from the user states its
clefs on purpose.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

from music_engine.models.findings import VerificationFinding

_Shape = tuple[str, str]


@dataclass
class _Run:
    """One staff from a clef to the next clef."""

    shape: _Shape
    octave: int
    clef: ET.Element
    bars: list[str] = field(default_factory=list)
    systems: int = 0
    notes: list[ET.Element] = field(default_factory=list)


def _clef_run(clef: ET.Element) -> _Run:
    octave = (clef.findtext("clef-octave-change") or "0").strip()
    return _Run(
        shape=((clef.findtext("sign") or "").strip(), (clef.findtext("line") or "").strip()),
        octave=int(octave) if octave.lstrip("+-").isdigit() else 0,
        clef=clef,
    )


def _runs(part: ET.Element) -> dict[str, list[_Run]]:
    runs: dict[str, list[_Run]] = {}
    for index, measure in enumerate(part.findall("measure")):
        starts_system = index == 0 or any(
            p.get("new-system") == "yes" or p.get("new-page") == "yes" for p in measure.findall("print")
        )
        bar = measure.get("number") or str(index + 1)
        counted: set[str] = set()
        for element in measure:
            if element.tag == "attributes":
                for clef in element.findall("clef"):
                    runs.setdefault(clef.get("number") or "1", []).append(_clef_run(clef))
            elif element.tag == "note":
                staff = (element.findtext("staff") or "1").strip()
                if staff not in runs:
                    continue
                run = runs[staff][-1]
                run.notes.append(element)
                if bar not in run.bars:
                    run.bars.append(bar)
                if starts_system and staff not in counted:
                    run.systems += 1
                    counted.add(staff)
    return runs


def _shift(note: ET.Element, octaves: int) -> None:
    for path in ("pitch/octave", "unpitched/display-octave", "rest/display-octave"):
        element = note.find(path)
        if element is not None and element.text:
            element.text = str(int(element.text) + octaves)


def correct_octave_clefs(root: ET.Element) -> list[VerificationFinding]:
    """Undo stray octave clefs in a recognised ``score-partwise`` tree, in place."""
    findings: list[VerificationFinding] = []
    for part in root.findall("part"):
        part_id = part.get("id") or ""
        for staff, runs in _runs(part).items():
            for shape in {run.shape for run in runs}:
                alike = [run for run in runs if run.shape == shape]
                systems: Counter[int] = Counter()
                for run in alike:
                    systems[run.octave] += run.systems
                ranked = systems.most_common(2)
                # Act only on a clear majority: two systems to one at least.
                if len(ranked) < 2 or ranked[0][1] < 2 * max(ranked[1][1], 1):
                    continue
                usual = ranked[0][0]
                for run in alike:
                    if run.octave == usual or not run.notes:
                        continue
                    for note in run.notes:
                        _shift(note, usual - run.octave)
                    mark = run.clef.find("clef-octave-change")
                    if usual == 0 and mark is not None:
                        run.clef.remove(mark)
                    elif usual != 0:
                        if mark is None:
                            mark = ET.SubElement(run.clef, "clef-octave-change")
                        mark.text = str(usual)
                    where = run.bars[0] if len(run.bars) == 1 else f"{run.bars[0]}–{run.bars[-1]}"
                    findings.append(
                        VerificationFinding(
                            code="R_OMR_CLEF_OCTAVE",
                            severity="review",
                            message=(
                                f"Bars {where}, staff {staff}: the clef was recognised with a different octave "
                                "mark from the rest of the piece. The usual clef was used and the notes were "
                                "moved by an octave. Check them against the sheet."
                            ),
                            affected=[f"part:{part_id}", *run.bars],
                            origin="deterministic",
                        )
                    )
    return findings
