"""Corrections to what the music recogniser (Audiveris) read, before import.

Each correction needs evidence in the recognised page itself, changes only what
that evidence covers, and leaves a review finding. MusicXML uploaded by the
user never comes through here.
"""

from __future__ import annotations

import io
import zipfile
from xml.etree import ElementTree as ET

from defusedxml import ElementTree as DefusedET
from defusedxml.common import DefusedXmlException

from music_engine.models.findings import VerificationFinding
from music_engine.models.score import NormalizedScore
from solfa_omr.clefs import correct_octave_clefs
from solfa_omr.staff_words import bar_places, place_printed_credits, place_printed_words, place_scanned_words
from solfa_omr.ties import correct_ties
from solfa_omr.timing import correct_timing


def _score_xml(data: bytes) -> bytes | None:
    if data[:2] != b"PK":
        return data
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for name in archive.namelist():
                if not name.startswith("META-INF/") and name.lower().endswith((".xml", ".musicxml")):
                    return archive.read(name)
    except (zipfile.BadZipFile, KeyError):
        pass
    return None


def correct_recognised(
    data: bytes, pdf: bytes | None = None, picture: bytes | None = None
) -> tuple[bytes, list[VerificationFinding]]:
    """Return recogniser output (MusicXML or MXL) with known misreadings undone.

    ``pdf`` is the sheet it was read from, when that was a PDF: its own text is
    a better source for the words than character recognition. A PDF without text, or a
    ``picture``, has its words read from the print. Data that needs no
    correction, or that cannot be read here, comes back unchanged; the importer
    reports unreadable files.
    """
    xml = _score_xml(data)
    if xml is None:
        return data, []
    try:
        root = DefusedET.fromstring(xml)
    except (ET.ParseError, DefusedXmlException):
        return data, []
    if root.tag != "score-partwise":
        return data, []
    findings = correct_octave_clefs(root)
    findings += correct_timing(root)
    findings += correct_ties(root)  # before the words: a held note takes no new syllable
    credited = False
    if pdf is not None:
        findings += place_printed_words(root, pdf) or place_scanned_words(root, pdf, is_pdf=True)
        credited = place_printed_credits(root, pdf)
    elif picture is not None:
        findings += place_scanned_words(root, picture, is_pdf=False)
    if not findings and not credited:
        return data, []
    return ET.tostring(root, encoding="utf-8", xml_declaration=True), findings


def mark_places(score: NormalizedScore, data: bytes) -> None:
    """Note on every bar where it stands on the sheet, for showing the two side by side."""
    xml = _score_xml(data)
    if xml is None:
        return
    places = bar_places(DefusedET.fromstring(xml))
    if len(places) == len(score.measures):
        for measure, place in zip(score.measures, places, strict=True):
            measure.sheet = [place] if place else []


def fold_stray_parts(score: NormalizedScore) -> list[VerificationFinding]:
    """The reader sometimes gives one system to parts of its own ("Voice"), leaving the choir's
    four parts silent there. Bar by bar, such a part's notes go back to the silent part
    nearest in pitch; the four parts with the most notes are the choir."""
    notes: dict[str, list[int]] = {}
    for measure in score.measures:
        for event in measure.events:
            if event.kind == "note" and event.pitch is not None:
                notes.setdefault(event.part_id, []).append(event.pitch.sounding_midi)
    if len(notes) <= 4:
        return []
    ranked = sorted(notes, key=lambda part_id: -len(notes[part_id]))
    main, strays = ranked[:4], ranked[4:]
    if len(notes[main[-1]]) <= max(len(notes[part_id]) for part_id in strays):
        return []
    average = {part_id: sum(pitches) / len(pitches) for part_id, pitches in notes.items()}
    voice_of = {
        part_id: next((e.voice_id for m in score.measures for e in m.events if e.part_id == part_id), None)
        for part_id in main
    }
    shift_of = {
        part_id: next(e.pitch.sounding_octave_shift for m in score.measures for e in m.events
                      if e.part_id == part_id and e.pitch is not None)
        for part_id in main
    }
    moved = dropped = 0
    for measure in score.measures:
        sounding = {e.part_id for e in measure.events if e.kind == "note"}
        free = [part_id for part_id in main if part_id not in sounding]
        here = [part_id for part_id in strays if part_id in sounding]
        here.sort(key=lambda part_id: -sum(e.kind == "note" for e in measure.events if e.part_id == part_id))
        for stray in here:
            events = [e for e in measure.events if e.part_id == stray]
            if not free:
                measure.events = [e for e in measure.events if e.part_id != stray]
                dropped += sum(e.kind == "note" for e in events)
                continue
            target = min(free, key=lambda part_id: abs(average[part_id] - average[stray]))
            free.remove(target)
            measure.events = [e for e in measure.events if e.part_id != target]
            for event in events:
                if event.pitch is not None:
                    sounding_octave = event.pitch.octave + event.pitch.sounding_octave_shift
                    event.pitch = event.pitch.model_copy(update={
                        "octave": sounding_octave - shift_of[target], "sounding_octave_shift": shift_of[target],
                    })
                event.part_id, event.voice_id = target, voice_of[target]
            moved += sum(e.kind == "note" for e in events)
    if not moved:
        return []
    message = f"{moved} notes the reader put in extra parts were given back to the choir's four parts"
    if dropped:
        message += f"; {dropped} more had no free part left and were left out"
    return [VerificationFinding(code="R_OMR_STRAY_PARTS", severity="review", message=message + ". Check those bars.",
                                affected=strays, origin="deterministic")]


def drop_empty_parts(score: NormalizedScore) -> list[VerificationFinding]:
    """Parts the reader made up with not one note in them (a stray "Voice" staff, an unused
    voice of a split part) would print as lines of rests; they go."""
    sounding = {event.part_id for measure in score.measures for event in measure.events if event.kind == "note"}
    empty = [part for part in score.parts if part.part_id not in sounding]
    if not empty or len(empty) == len(score.parts):
        return []
    gone = {part.part_id for part in empty}
    score.parts = [part for part in score.parts if part.part_id not in gone]
    for measure in score.measures:
        measure.events = [event for event in measure.events if event.part_id not in gone]
    return [
        VerificationFinding(
            code="R_OMR_EMPTY_PARTS",
            severity="warning",
            message=f"{len(empty)} part{'s' if len(empty) > 1 else ''} with no notes "
            f"({', '.join(part.label or part.part_id for part in empty)}) were left out.",
            affected=sorted(gone),
            origin="deterministic",
        )
    ]
