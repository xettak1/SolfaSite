"""Serialize the canonical score model as deterministic MusicXML."""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from fractions import Fraction
from functools import reduce
from typing import cast

from music_engine.models.score import NormalizedScore, Part

_CLEF_TEXT = re.compile(r"^([GFC])-(\d)(?:\(oct ([+-]?\d)\))?")


def _clef_of(part: Part) -> tuple[str, int, int]:
    """(sign, line, octave change) from the part's clef text, e.g. "G-2(oct -1)".

    Parts without a readable clef fall back to bass clef for tenor and bass.
    """
    match = _CLEF_TEXT.match(part.clef or "")
    if match:
        return match.group(1), int(match.group(2)), int(match.group(3) or 0)
    return ("F", 4, 0) if part.voice_role in ("T", "B") else ("G", 2, 0)

def _element(parent: ET.Element, name: str, value: str | int | None = None) -> ET.Element:
    child = ET.SubElement(parent, name)
    if value is not None:
        child.text = str(value)
    return child


def _ticks(value: Fraction, divisions: int) -> int:
    ticks = value * divisions
    if ticks.denominator != 1:
        raise ValueError(f"duration {value} cannot be represented by divisions {divisions}")
    return ticks.numerator


def _note_type(duration: Fraction) -> tuple[str, int]:
    base = Fraction(1)
    note_type = "quarter"
    for candidate, name in (
        (Fraction(8), "breve"),
        (Fraction(4), "whole"),
        (Fraction(2), "half"),
        (Fraction(1), "quarter"),
        (Fraction(1, 2), "eighth"),
        (Fraction(1, 4), "16th"),
        (Fraction(1, 8), "32nd"),
        (Fraction(1, 16), "64th"),
    ):
        if candidate <= duration:
            base, note_type = candidate, name
            break
    ratio = duration / base
    dots = {Fraction(1): 0, Fraction(3, 2): 1, Fraction(7, 4): 2, Fraction(15, 8): 3}.get(ratio, 0)
    return note_type, dots


def score_to_musicxml(score: NormalizedScore) -> bytes:
    """Write a compact MusicXML 4.0 partwise document from a normalized score."""
    if not score.parts or not score.measures:
        raise ValueError("a score needs at least one part and one measure")

    denominators = [1]
    for measure in score.measures:
        denominators.append(Fraction(measure.start_offset).denominator)
        denominators.extend(Fraction(event.onset).denominator for event in measure.events)
        denominators.extend(Fraction(event.duration).denominator for event in measure.events)
    divisions = reduce(math.lcm, denominators, 1)
    if divisions > 16384:
        raise ValueError("score timing is too fine to serialize safely")

    root = ET.Element("score-partwise", version="4.0")
    if score.movement_title:
        work = _element(root, "work")
        _element(work, "work-title", score.movement_title)
    part_list = _element(root, "part-list")
    for part in score.parts:
        score_part = _element(part_list, "score-part", None)
        score_part.set("id", part.part_id)
        _element(score_part, "part-name", part.label)

    for part in score.parts:
        part_node = _element(root, "part")
        part_node.set("id", part.part_id)
        for index, measure in enumerate(score.measures):
            measure_node = _element(part_node, "measure")
            measure_node.set("number", str(measure.label or measure.number or index + 1))
            attributes = _element(measure_node, "attributes")
            _element(attributes, "divisions", divisions)
            if measure.key_signature is not None:
                key = _element(attributes, "key")
                _element(key, "fifths", measure.key_signature.fifths)
                if measure.key_signature.mode:
                    _element(key, "mode", measure.key_signature.mode)
            if measure.time_signature is not None:
                time = _element(attributes, "time")
                _element(time, "beats", measure.time_signature.numerator)
                _element(time, "beat-type", measure.time_signature.denominator)
            clef = _element(attributes, "clef")
            clef.set("number", str(part.staff_index))
            sign, line, octave_change = _clef_of(part)
            _element(clef, "sign", sign)
            _element(clef, "line", line)
            if octave_change:
                # Treble-8 tenor: written an octave above its sounding pitch.
                _element(clef, "clef-octave-change", octave_change)

            cursor = Fraction(0)
            events = sorted(
                (event for event in measure.events if event.part_id == part.part_id),
                key=lambda event: (Fraction(event.onset), event.event_id),
            )
            for event in events:
                offset = Fraction(event.onset) - Fraction(measure.start_offset)
                if offset < cursor:
                    raise ValueError(f"overlapping events in part {part.part_id!r}, measure {measure.measure_id!r}")
                if offset > cursor:
                    forward = _element(measure_node, "forward")
                    _element(forward, "duration", _ticks(offset - cursor, divisions))
                note = _element(measure_node, "note")
                if event.kind == "rest":
                    _element(note, "rest")
                elif event.pitch is not None:
                    pitch = _element(note, "pitch")
                    _element(pitch, "step", event.pitch.step)
                    if event.pitch.alter:
                        _element(pitch, "alter", event.pitch.alter)
                    _element(pitch, "octave", event.pitch.octave)
                else:
                    raise ValueError(f"note event {event.event_id!r} has no pitch")
                duration = Fraction(event.duration)
                _element(note, "duration", _ticks(duration, divisions))
                note_type, dots = _note_type(duration)
                _element(note, "type", note_type)
                for _ in range(dots):
                    _element(note, "dot")
                _element(note, "voice", part.voice_role)
                _element(note, "staff", part.staff_index)
                if event.tie in ("start", "continue"):
                    tie = _element(note, "tie")
                    tie.set("type", "start")
                if event.tie in ("stop", "continue"):
                    tie = _element(note, "tie")
                    tie.set("type", "stop")
                if event.lyric:
                    lyric = _element(note, "lyric")
                    if event.lyric_syllabic:
                        _element(lyric, "syllabic", event.lyric_syllabic)
                    _element(lyric, "text", event.lyric)
                    if event.lyric_extend:
                        extend = _element(lyric, "extend")
                        extend.set("type", "start")
                cursor = offset + duration

    ET.indent(root, space="  ")
    return cast(bytes, ET.tostring(root, encoding="utf-8", xml_declaration=True))
