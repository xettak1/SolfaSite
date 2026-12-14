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
from solfa_omr.clefs import correct_octave_clefs
from solfa_omr.staff_words import place_printed_credits, place_printed_words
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


def correct_recognised(data: bytes, pdf: bytes | None = None) -> tuple[bytes, list[VerificationFinding]]:
    """Return recogniser output (MusicXML or MXL) with known misreadings undone.

    ``pdf`` is the sheet it was read from, when that was a PDF: its own text is
    a better source for the words than character recognition. Data that needs no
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
        findings += place_printed_words(root, pdf)
        credited = place_printed_credits(root, pdf)
    if not findings and not credited:
        return data, []
    return ET.tostring(root, encoding="utf-8", xml_declaration=True), findings
