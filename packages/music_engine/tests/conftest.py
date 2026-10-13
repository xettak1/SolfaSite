from __future__ import annotations

import pytest


def note(
    step: str,
    octave: int,
    dur: float | int,
    alter: int = 0,
    tie: str | None = None,
    voice: int = 1,
    staff: int = 1,
) -> str:
    bit = f"<pitch><step>{step}</step>"
    if alter:
        bit += f"<alter>{alter}</alter>"
    bit += f"<octave>{octave}</octave></pitch>"
    tie_bits = ""
    if tie:
        types = []
        if tie in ("start", "continue"):
            types.append("start")
        if tie in ("stop", "continue"):
            types.append("stop")
        tie_bits = "".join(f'<tie type="{t}"/>' for t in types)
    return (
        f"<note>{tie_bits}{bit}<duration>{int(dur)}</duration>"
        f"<voice>{voice}</voice><staff>{staff}</staff></note>"
    )


def rests(dur: float | int, voice: int = 1, staff: int = 1) -> str:
    return (
        f"<note><rest/><duration>{int(dur)}</duration>"
        f"<voice>{voice}</voice><staff>{staff}</staff></note>"
    )


def score_xml(
    title: str,
    parts: list[dict],
    key: tuple[int, str] = (0, "major"),
    time: tuple[int, int] = (4, 4),
    divisions: int = 1,
    include_mode: bool = True,
    with_key: bool = True,
) -> str:
    """parts: list of dicts {name, clefs: [(staff, sign, line, oct)], measures: [[note-xml strings]]}
    The first measure of every part gets the full attributes block."""
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<score-partwise version="4.0">']
    if title:
        out.append(f"<movement-title>{title}</movement-title>")
    out.append("<part-list>")
    for i, part in enumerate(parts, start=1):
        out.append(f'<score-part id="P{i}"><part-name>{part["name"]}</part-name></score-part>')
    out.append("</part-list>")
    fifths, mode = key
    for i, part in enumerate(parts, start=1):
        out.append(f'<part id="P{i}">')
        for m_index, measure in enumerate(part["measures"], start=1):
            implicit = ' implicit="yes"' if measure.get("implicit") else ""
            out.append(f'<measure number="{m_index}"{implicit}>')
            if m_index == 1:
                attrs = [f"<divisions>{divisions}</divisions>"]
                if with_key:
                    mode_bit = f"<mode>{mode}</mode>" if include_mode else ""
                    attrs.append(f"<key><fifths>{fifths}</fifths>{mode_bit}</key>")
                attrs.append(
                    f"<time><beats>{time[0]}</beats><beat-type>{time[1]}</beat-type></time>"
                )
                for staff, sign, line, oct_ in part.get("clefs", [(1, "G", 2, 0)]):
                    oct_bit = f"<clef-octave-change>{oct_}</clef-octave-change>" if oct_ else ""
                    staff_bit = f' number="{staff}"' if staff != 1 else ""
                    attrs.append(
                        f'<clef{staff_bit}><sign>{sign}</sign><line>{line}</line>{oct_bit}</clef>'
                    )
                out.append("<attributes>" + "".join(attrs) + "</attributes>")
            out.extend(measure["notes"])
            out.append("</measure>")
        out.append("</part>")
    out.append("</score-partwise>")
    return "\n".join(out)


def measure(notes_xml: list[str], implicit: bool = False) -> dict:
    return {"notes": list(notes_xml), "implicit": implicit}


def q(step: str, octave: int, dur: int | None = None, **kw) -> str:
    return note(step, octave, dur if dur is not None else 1, **kw)


@pytest.fixture()
def imports():
    from music_engine.importers.musicxml import musicxml_to_score

    def go_text(xml: str):
        return musicxml_to_score(xml.encode("utf-8"))

    return go_text
