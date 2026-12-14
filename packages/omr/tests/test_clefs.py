"""A stray octave clef on one system is undone; intended octave clefs stay."""

from __future__ import annotations

import io
import zipfile

from solfa_omr.recognised import correct_recognised

from music_engine.importers.musicxml import musicxml_to_score


def _score(clefs: list[str | None]) -> bytes:
    """One system per entry, two bars each; None means no clef is written there."""
    bars = []
    for system, clef in enumerate(clefs):
        for bar in range(2):
            number = system * 2 + bar + 1
            head = '<print new-system="yes"/>' if bar == 0 and system else ""
            attributes = ""
            if number == 1:
                attributes += "<divisions>1</divisions><key><fifths>0</fifths></key>"
                attributes += "<time><beats>4</beats><beat-type>4</beat-type></time>"
            if bar == 0 and clef is not None:
                change = "" if clef == "0" else f"<clef-octave-change>{clef}</clef-octave-change>"
                attributes += f'<clef number="1"><sign>G</sign><line>2</line>{change}</clef>'
            octave = 6 if clef == "1" else 5
            bars.append(
                f'<measure number="{number}">{head}<attributes>{attributes}</attributes>'
                f"<note><pitch><step>C</step><octave>{octave}</octave></pitch>"
                "<duration>4</duration><voice>1</voice><type>whole</type><staff>1</staff></note></measure>"
            )
    return (
        '<?xml version="1.0"?><score-partwise version="4.0"><part-list><score-part id="P1">'
        f'<part-name>Voice</part-name></score-part></part-list><part id="P1">{"".join(bars)}</part></score-partwise>'
    ).encode()


def _octaves(data: bytes) -> list[int]:
    score, _ = musicxml_to_score(data)
    return [e.pitch.octave for m in score.measures for e in m.events if e.pitch]


def test_octave_clef_on_one_system_is_undone() -> None:
    fixed, findings = correct_recognised(_score(["0", "1", "0", None]))
    assert _octaves(fixed) == [5] * 8
    assert [f.code for f in findings] == ["R_OMR_CLEF_OCTAVE"]
    assert {"3", "4"} <= set(findings[0].affected)


def test_octave_clef_throughout_is_kept() -> None:
    data = _score(["-1", None, None])
    assert correct_recognised(data) == (data, [])


def test_no_clear_majority_is_left_alone() -> None:
    data = _score(["0", "1"])
    assert correct_recognised(data) == (data, [])


def test_compressed_recogniser_output() -> None:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("META-INF/container.xml", "<container/>")
        archive.writestr("score.xml", _score(["0", None, "1", "0"]))
    fixed, findings = correct_recognised(stream.getvalue())
    assert len(findings) == 1
    assert _octaves(fixed) == [5] * 8


def test_unreadable_data_is_passed_through() -> None:
    assert correct_recognised(b"not xml") == (b"not xml", [])
