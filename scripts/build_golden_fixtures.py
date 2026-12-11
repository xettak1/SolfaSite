"""Generate the M2 golden fixture set.

Expected sol-fa strings below are *hand-derived* from the convention tables
(Appendix A/B of AGENTS.md), NOT produced by running the engine. They are
agent-authored and must be reviewed by a human before any accuracy claim
(see golden/manifest.json and docs/OPEN_QUESTIONS.md Q10).

Run: ``uv run python scripts/build_golden_fixtures.py``
"""

from __future__ import annotations

import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "golden"


def _note(
    step: str,
    octave: int,
    dur: float,
    alter: int = 0,
    tie: str | None = None,
    voice: int = 1,
    staff: int = 1,
    lyric: tuple[str | None, str, bool] | None = None,
) -> str:
    pitch = f"<pitch><step>{step}</step>"
    if alter:
        pitch += f"<alter>{alter}</alter>"
    pitch += f"<octave>{octave}</octave></pitch>"
    tie_bits = ""
    if tie:
        types = []
        if tie in ("start", "continue"):
            types.append("start")
        if tie in ("stop", "continue"):
            types.append("stop")
        tie_bits = "".join(f'<tie type="{t}"/>' for t in types)
    lyric_bits = ""
    if lyric is not None:
        syllabic, text, extend = lyric
        inner = ""
        if syllabic is not None:
            inner += f"<syllabic>{syllabic}</syllabic>"
        if extend:
            inner += "<extend/>"
        if text:
            inner += f"<text>{text}</text>"
        lyric_bits = f"<lyric>{inner}</lyric>"
    return (
        f"<note>{tie_bits}{pitch}{lyric_bits}<duration>{int(dur)}</duration>"
        f"<voice>{voice}</voice><staff>{staff}</staff></note>"
    )


def _rest(dur: float, voice: int = 1, staff: int = 1) -> str:
    return (
        f"<note><rest/><duration>{int(dur)}</duration>"
        f"<voice>{voice}</voice><staff>{staff}</staff></note>"
    )


def _backup(dur: int) -> str:
    return f"<backup><duration>{int(dur)}</duration></backup>"


def build_xml(spec: dict) -> str:
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<score-partwise version="4.0">']
    out.append(f"<movement-title>{spec['title']}</movement-title>")
    out.append("<part-list>")
    for i, part in enumerate(spec["parts"], start=1):
        out.append(f'<score-part id="P{i}"><part-name>{part["name"]}</part-name></score-part>')
    out.append("</part-list>")
    for i, part in enumerate(spec["parts"], start=1):
        out.append(f'<part id="P{i}">')
        key_change = spec.get("key_change")
        time_change = spec.get("time_change")
        for m_index, m in enumerate(part["measures"], start=1):
            implicit = ' implicit="yes"' if m.get("pickup") else ''
            out.append(f"<measure number=\"{m_index}\"{implicit}>")
            attr_bits: list[str] = []
            if key_change and m_index == key_change["measure"]:
                kc = key_change
                attr_bits.append(
                    f"<key><fifths>{kc['fifths']}</fifths>"
                    f"<mode>{kc['mode']}</mode></key>"
                )
            if time_change and m_index == time_change["measure"]:
                tc = time_change
                attr_bits.append(
                    f"<time><beats>{tc['time'][0]}</beats>"
                    f"<beat-type>{tc['time'][1]}</beat-type></time>"
                )
            if m_index == 1:
                attr_bits.append(f"<divisions>{spec.get('divisions', 1)}</divisions>")
                key = spec.get("key", [0, "major"])
                attr_bits.append(
                    f"<key><fifths>{key[0]}</fifths><mode>{key[1]}</mode></key>"
                )
                time = spec.get("time", [4, 4])
                attr_bits.append(
                    f"<time><beats>{time[0]}</beats><beat-type>{time[1]}</beat-type></time>"
                )
                for staff, sign, line, oct_ in part.get("clefs", [(1, "G", 2, 0)]):
                    oct_bit = f"<clef-octave-change>{oct_}</clef-octave-change>" if oct_ else ""
                    staff_bit = f' number="{staff}"' if staff != 1 else ""
                    attr_bits.append(
                        f"<clef{staff_bit}><sign>{sign}</sign><line>{line}</line>{oct_bit}</clef>"
                    )
            if attr_bits:
                out.append("<attributes>" + "".join(attr_bits) + "</attributes>")
            ending = m.get("ending")
            if m.get("repeat_start"):
                out.append('<barline location="left"><repeat direction="forward"/></barline>')
            if ending is not None:
                out.append(
                    f'<barline location="left"><ending number="{ending}" type="start"/></barline>'
                )
            out.extend(m["notes"])
            if ending is not None:
                out.append(
                    f'<barline location="right"><ending number="{ending}" type="stop"/></barline>'
                )
            if m.get("repeat_end"):
                out.append('<barline location="right"><repeat direction="backward"/></barline>')
            out.append("</measure>")
        out.append("</part>")
    out.append("</score-partwise>")
    return "\n".join(out)


def N(
    step: str,
    octave: int,
    dur: float,
    alter: int = 0,
    tie: str | None = None,
    voice: int = 1,
    staff: int = 1,
    lyric: tuple[str | None, str, bool] | None = None,
) -> str:
    return _note(step, octave, dur, alter=alter, tie=tie, voice=voice, staff=staff, lyric=lyric)


PIECES: list[dict] = [
    {
        "id": "g01_c_major_scale_satb",
        "title": "Golden 01 - C major scale, SATB",
        "features": ["major key", "diatonic scale", "octave marks above/below reference"],
        "key": [0, "major"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "clefs": [(1, "G", 2, 0)], "measures": [
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("E", 5, 1), N("F", 5, 1)]},
                {"notes": [N("G", 5, 1), N("A", 5, 1), N("B", 5, 1), N("C", 6, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("G", 4, 1), N("A", 4, 1), N("B", 4, 1), N("C", 5, 1)]},
                {"notes": [N("D", 5, 1), N("E", 5, 1), N("F", 5, 1), N("G", 5, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("E", 4, 1), N("F", 4, 1), N("G", 4, 1), N("A", 4, 1)]},
                {"notes": [N("B", 4, 1), N("C", 5, 1), N("D", 5, 1), N("E", 5, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 1), N("G", 2, 1), N("C", 3, 1), N("E", 3, 1)]},
                {"notes": [N("C", 3, 1), N("G", 2, 1), N("C", 3, 1), N("C", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d' :r' :m' :f' | s' :l' :t' :d''",
            "A: s :l :t :d' | r' :m' :f' :s'",
            "T: m' :f' :s' :l' | t' :d'' :r'' :m''",
            "B: d :s, :d :m | d :s, :d :d",
        ],
    },
    {
        "id": "g02_g_major_key_signature",
        "title": "Golden 02 - G major: F# is ti, not a chromatic",
        "features": ["1-sharp key signature read as scale notes"],
        "key": [1, "major"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("G", 4, 1), N("A", 4, 1), N("B", 4, 1), N("C", 5, 1)]},
                {"notes": [N("D", 5, 1), N("E", 5, 1), N("F", 5, 1, alter=1), N("G", 5, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("D", 4, 1), N("E", 4, 1), N("F", 4, 1, alter=1), N("G", 4, 1)]},
                {"notes": [N("A", 4, 1), N("B", 4, 1), N("C", 5, 1), N("D", 5, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("B", 3, 1), N("C", 4, 1), N("D", 4, 1), N("E", 4, 1)]},
                {"notes": [N("F", 4, 1, alter=1), N("G", 4, 1), N("F", 4, 1, alter=1), N("G", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("G", 2, 1), N("E", 2, 1), N("D", 3, 1), N("G", 2, 1)]},
                {"notes": [N("G", 2, 1), N("C", 3, 1), N("D", 3, 1), N("B", 2, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d :r :m :f | s :l :t :d'",
            "A: s, :l, :t, :d | r :m :f :s",
            "T: m :f :s :l | t :d' :t :d'",
            "B: d, :l,, :s, :d, | d, :f, :s, :m,",
        ],
    },
    {
        "id": "g03_a_minor_raised_seventh",
        "title": "Golden 03 - A minor (la-based) with written G#",
        "features": ["natural minor", "la-based syllables", "raised leading tone -> si"],
        "key": [0, "minor"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("A", 4, 1), N("B", 4, 1), N("C", 5, 1), N("D", 5, 1)]},
                {"notes": [N("E", 5, 1), N("F", 5, 1), N("G", 5, 1, alter=1), N("A", 5, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("E", 4, 1), N("F", 4, 1), N("G", 4, 1), N("A", 4, 1)]},
                {"notes": [N("G", 4, 1), N("F", 4, 1), N("E", 4, 1), N("D", 4, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("C", 4, 1), N("E", 4, 1), N("D", 4, 1), N("C", 4, 1)]},
                {"notes": [N("B", 3, 1), N("C", 4, 1), N("D", 4, 1), N("C", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("A", 2, 1), N("A", 2, 1), N("E", 2, 1), N("A", 2, 1)]},
                {"notes": [N("A", 2, 1), N("G", 2, 1, alter=1), N("A", 2, 1), N("A", 2, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: l :t :d' :r' | m' :f' :se' :l'",
            "A: m :f :s :l | s :f :m :r",
            "T: d' :m' :r' :d' | t :d' :r' :d'",
            "B: l, :l, :m, :l, | l, :se, :l, :l,",
        ],
    },
    {
        "id": "g04_enharmonic_pair",
        "title": "Golden 04 - C# vs Db preserved as di vs ra",
        "features": ["enharmonic spellings kept distinct", "chromatic syllables di/ra"],
        "key": [0, "major"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [
                    N("C", 5, 1, alter=1), N("C", 5, 1, alter=1),
                    N("D", 5, 1, alter=-1), N("D", 5, 1, alter=-1),
                ]},
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("E", 5, 1), N("F", 5, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [
                    N("D", 5, 1, alter=-1), N("D", 5, 1, alter=-1),
                    N("C", 5, 1, alter=1), N("C", 5, 1, alter=1),
                ]},
                {"notes": [N("G", 4, 1), N("A", 4, 1), N("B", 4, 1), N("C", 5, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("E", 4, 1), N("D", 4, 1), N("C", 4, 1), N("D", 4, 1)]},
                {"notes": [N("C", 4, 1), N("C", 4, 1), N("D", 4, 1), N("D", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 1), N("G", 2, 1), N("C", 3, 1), N("G", 2, 1)]},
                {"notes": [N("C", 3, 1), N("G", 2, 1), N("C", 3, 1), N("C", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: de' :de' :ra' :ra' | d' :r' :m' :f'",
            "A: ra' :ra' :de' :de' | s :l :t :d'",
            "T: m' :r' :d' :r' | d' :d' :r' :r'",
            "B: d :s, :d :s, | d :s, :d :d",
        ],
    },
    {
        "id": "g05_modulation_c_to_g",
        "title": "Golden 05 - modulation C major to G major at bar 2",
        "features": ["key-signature change", "key-change marker d = s"],
        "key": [0, "major"],
        "key_change": {"measure": 2, "fifths": 1, "mode": "major"},
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("E", 5, 1), N("F", 5, 1)]},
                {"notes": [N("G", 5, 1), N("A", 5, 1), N("B", 5, 1), N("G", 5, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("G", 4, 1), N("A", 4, 1), N("B", 4, 1), N("C", 5, 1)]},
                {"notes": [N("D", 5, 1), N("E", 5, 1), N("B", 4, 1), N("D", 5, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("E", 4, 1), N("F", 4, 1), N("G", 4, 1), N("A", 4, 1)]},
                {"notes": [N("F", 4, 1, alter=1), N("G", 4, 1), N("F", 4, 1, alter=1), N("G", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 1), N("G", 2, 1), N("C", 3, 1), N("G", 2, 1)]},
                {"notes": [N("G", 2, 1), N("D", 3, 1), N("G", 2, 1), N("B", 2, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "key changes: bar 2: d = s",
            "S: d' :r' :m' :f' | d' :r' :m' :d'",
            "A: s :l :t :d' | s :l :m :s",
            "T: m' :f' :s' :l' | t :d' :t :d'",
            "B: d :s, :d :s, | d, :s, :d, :m,",
        ],
    },
    {
        "id": "g06_pickup_bar",
        "title": "Golden 06 - anacrusis (upbeat quarter) into a full bar",
        "features": ["pickup measure", "short first bar accepted"],
        "key": [0, "major"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("G", 4, 1)], "pickup": True},
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("B", 4, 1), N("C", 5, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("E", 4, 1)], "pickup": True},
                {"notes": [N("G", 4, 1), N("A", 4, 1), N("G", 4, 1), N("G", 4, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("C", 4, 1)], "pickup": True},
                {"notes": [N("E", 4, 1), N("F", 4, 1), N("G", 4, 1), N("E", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("G", 2, 1)], "pickup": True},
                {"notes": [N("C", 3, 1), N("C", 3, 1), N("G", 2, 1), N("C", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: s | d' :r' :t :d'",
            "A: m | s :l :s :s",
            "T: d' | m' :f' :s' :m'",
            "B: s, | d :d :s, :d",
        ],
    },
    {
        "id": "g07_ties_and_rests",
        "title": "Golden 07 - ties within/across bars, rests",
        "features": ["held notes -> -", "tied note across barline", "whole and quarter rests"],
        "key": [0, "major"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("C", 5, 2, tie="start"), _rest(1), N("D", 5, 1)]},
                {"notes": [N("C", 5, 1, tie="stop"), N("D", 5, 1), N("E", 5, 1), N("G", 5, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [_rest(1), N("G", 4, 1, tie="start"), N("A", 4, 2, tie="start")]},
                {"notes": [N("A", 4, 1, tie="stop"), N("B", 4, 1), N("C", 5, 2)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("E", 4, 1), N("E", 4, 1), N("F", 4, 1), N("E", 4, 1)]},
                {"notes": [N("C", 4, 2), N("E", 4, 2)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [_rest(4)]},
                {"notes": [N("C", 3, 2), N("G", 2, 2)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d' :- : :r' | - :r' :m' :s'",
            "A: :s :l :- | - :t :d' :-",
            "T: m' :m' :f' :m' | d' :- :m' :-",
            "B: : : : | d :- :s, :-",
        ],
    },
    {
        "id": "g08_two_staff_piano_satb",
        "title": "Golden 08 - two-staff piano-style SATB split by voices",
        "features": ["2-staff layout", "4 voices in one part", "staff/voice auto-separation"],
        "key": [0, "major"],
        "time": [4, 4],
        "parts": [
            {"name": "Keyboard", "clefs": [(1, "G", 2, 0), (2, "F", 4, 0)], "measures": [
                {                "notes":
                    [N("C", 5, 1, voice=1, staff=1), N("D", 5, 1, voice=1, staff=1),
                     N("E", 5, 1, voice=1, staff=1), N("F", 5, 1, voice=1, staff=1)]
                    + [_backup(4)]
                    + [N("G", 4, 1, voice=2, staff=1), N("G", 4, 1, voice=2, staff=1),
                       N("G", 4, 1, voice=2, staff=1), N("G", 4, 1, voice=2, staff=1)]
                    + [_backup(4)]
                    + [N("E", 4, 1, voice=3, staff=2), N("F", 4, 1, voice=3, staff=2),
                       N("G", 4, 1, voice=3, staff=2), N("A", 4, 1, voice=3, staff=2)]
                    + [_backup(4)]
                    + [N("C", 3, 1, voice=4, staff=2), N("G", 2, 1, voice=4, staff=2),
                       N("C", 3, 1, voice=4, staff=2), N("G", 2, 1, voice=4, staff=2)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d' :r' :m' :f'",
            "A: s :s :s :s",
            "T: m' :f' :s' :l'",
            "B: d :s, :d :s,",
        ],
    },
    {
        "id": "g09_compound_6_8",
        "title": "Golden 09 - 6/8 compound meter; eighths separated by ':', beats by '/'",
        "features": ["6/8 meter", "dotted-quarter beats", "eighth subdivision", "compound grouping"],
        "key": [0, "major"],
        "time": [6, 8],
        "divisions": 2,
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("E", 5, 1),
                           N("F", 5, 1), N("G", 5, 1), N("A", 5, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("G", 4, 1), N("G", 4, 1), N("C", 5, 1),
                           N("A", 4, 1), N("G", 4, 1), N("G", 4, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("E", 4, 1), N("G", 4, 1), N("G", 4, 1),
                           N("C", 4, 1), N("G", 4, 1), N("G", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 1), N("G", 2, 1), N("C", 3, 1),
                           N("C", 3, 1), N("G", 2, 1), N("C", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 6/8",
            "S: | d' : r' : m' / f' : s' : l' |",
            "A: | s : s : d' / l : s : s |",
            "T: | m' : s' : s' / d' : s' : s' |",
            "B: | d : s, : d / d : s, : d |",
        ],
    },
    {
        "id": "g10_tenor_clef_transposition",
        "title": "Golden 10 - treble-8 tenor clef sounds an octave lower",
        "features": ["octave-transposing clef", "sounding pitch governs octave marks", "holds"],
        "key": [0, "major"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("E", 5, 1), N("F", 5, 1)]},
                {"notes": [N("G", 5, 1), N("A", 5, 1), N("B", 5, 1), N("C", 6, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("G", 4, 1), N("A", 4, 1), N("B", 4, 1), N("C", 5, 1)]},
                {"notes": [N("D", 5, 1), N("E", 5, 1), N("F", 5, 1), N("G", 5, 1)]},
            ]},
            {"name": "Tenor", "clefs": [(1, "G", 2, -1)], "measures": [
                {"notes": [N("E", 4, 1), N("F", 4, 1), N("G", 4, 1), N("A", 4, 1)]},
                {"notes": [N("B", 4, 1), N("C", 5, 1), N("D", 5, 1), N("E", 5, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 2), N("G", 2, 2)]},
                {"notes": [N("C", 3, 4)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d' :r' :m' :f' | s' :l' :t' :d''",
            "A: s :l :t :d' | r' :m' :f' :s'",
            "T: m :f :s :l | t :d' :r' :m'",
            "B: d :- :s, :- | d :- :- :-",
        ],
    },
    {
        "id": "g11_b_flat_major_satb",
        "title": "Golden 11 - B-flat major, flat-side key signature",
        "features": ["2-flat key signature", "flat keys read as diatonic"],
        "key": [-2, "major"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("B", 4, 1, alter=-1), N("C", 5, 1), N("D", 5, 1), N("E", 5, 1, alter=-1)]},
                {"notes": [N("F", 5, 1), N("G", 5, 1), N("A", 5, 1), N("B", 5, 1, alter=-1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("F", 4, 1), N("G", 4, 1), N("A", 4, 1), N("B", 4, 1, alter=-1)]},
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("C", 5, 1), N("B", 4, 1, alter=-1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("D", 4, 1), N("E", 4, 1, alter=-1), N("F", 4, 1), N("G", 4, 1)]},
                {"notes": [N("F", 4, 1), N("E", 4, 1, alter=-1), N("D", 4, 1), N("C", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("B", 2, 1, alter=-1), N("F", 2, 1), N("B", 2, 1, alter=-1), N("D", 3, 1)]},
                {"notes": [N("E", 3, 1, alter=-1), N("D", 3, 1), N("C", 3, 1), N("B", 2, 1, alter=-1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d :r :m :f | s :l :t :d'",
            "A: s, :l, :t, :d | r :m :r :d",
            "T: m :f :s :l | s :f :m :r",
            "B: d, :s,, :d, :m, | f, :m, :r, :d,",
        ],
    },
    {
        "id": "g12_e_flat_major_satb",
        "title": "Golden 12 - E-flat major, three flats diatonic",
        "features": ["3-flat key signature", "flat keys read as diatonic"],
        "key": [-3, "major"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("E", 5, 1, alter=-1), N("F", 5, 1), N("G", 5, 1), N("A", 5, 1, alter=-1)]},
                {"notes": [N("B", 5, 1, alter=-1), N("C", 6, 1), N("A", 5, 1, alter=-1), N("F", 5, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("B", 4, 1, alter=-1), N("C", 5, 1), N("D", 5, 1), N("E", 5, 1, alter=-1)]},
                {"notes": [N("D", 5, 1), N("C", 5, 1), N("B", 4, 1, alter=-1), N("A", 4, 1, alter=-1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("G", 4, 1), N("A", 4, 1, alter=-1), N("B", 4, 1, alter=-1), N("C", 5, 1)]},
                {"notes": [N("B", 4, 1, alter=-1), N("A", 4, 1, alter=-1), N("G", 4, 1), N("F", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("E", 3, 1, alter=-1), N("B", 2, 1, alter=-1), N("E", 3, 1, alter=-1), N("G", 3, 1)]},
                {"notes": [N("A", 3, 1, alter=-1), N("B", 3, 1, alter=-1),
                           N("A", 3, 1, alter=-1), N("E", 3, 1, alter=-1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d' :r' :m' :f' | s' :l' :f' :r'",
            "A: s :l :t :d' | t :l :s :f",
            "T: m' :f' :s' :l' | s' :f' :m' :r'",
            "B: d :s, :d :m | f :s :f :d",
        ],
    },
    {
        "id": "g13_waltz_3_4",
        "title": "Golden 13 - simple triple metre (3/4 waltz)",
        "features": ["3/4 time", "three beats per bar", "whole-bar holds"],
        "key": [0, "major"],
        "time": [3, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("E", 5, 1)]},
                {"notes": [N("F", 5, 1), N("E", 5, 1), N("D", 5, 1)]},
                {"notes": [N("E", 5, 1), N("F", 5, 1), N("G", 5, 1)]},
                {"notes": [N("C", 5, 3)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("G", 4, 1), N("G", 4, 1), N("G", 4, 1)]},
                {"notes": [N("A", 4, 1), N("G", 4, 1), N("F", 4, 1)]},
                {"notes": [N("G", 4, 1), N("A", 4, 1), N("B", 4, 1)]},
                {"notes": [N("E", 4, 3)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("E", 4, 1), N("E", 4, 1), N("E", 4, 1)]},
                {"notes": [N("F", 4, 1), N("E", 4, 1), N("D", 4, 1)]},
                {"notes": [N("E", 4, 1), N("D", 4, 1), N("E", 4, 1)]},
                {"notes": [N("C", 4, 3)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 1), N("G", 2, 1), N("C", 3, 1)]},
                {"notes": [N("F", 3, 1), N("G", 2, 1), N("G", 2, 1)]},
                {"notes": [N("C", 3, 1), N("G", 2, 1), N("G", 2, 1)]},
                {"notes": [N("C", 3, 3)]},
            ]},
        ],
        "expected": [
            "metre: 3/4",
            "S: d' :r' :m' | f' :m' :r' | m' :f' :s' | d' :- :-",
            "A: s :s :s | l :s :f | s :l :t | m :- :-",
            "T: m' :m' :m' | f' :m' :r' | m' :r' :m' | d' :- :-",
            "B: d :s, :d | f :s, :s, | d :s, :s, | d :- :-",
        ],
    },
    {
        "id": "g14_dotted_rhythms",
        "title": "Golden 14 - dotted-quarter plus eighth figures across the beat",
        "features": ["dotted rhythm", "half-beat subdivision with -", "divisions=2"],
        "key": [0, "major"],
        "time": [4, 4],
        "divisions": 2,
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("C", 5, 3), N("E", 5, 1), N("F", 5, 3), N("G", 5, 1)]},
                {"notes": [N("A", 5, 3), N("F", 5, 1), N("E", 5, 3), N("D", 5, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("G", 4, 3), N("F", 4, 1), N("E", 4, 3), N("D", 4, 1)]},
                {"notes": [N("C", 5, 3), N("A", 4, 1), N("G", 4, 3), N("F", 4, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("C", 4, 3), N("D", 4, 1), N("E", 4, 3), N("F", 4, 1)]},
                {"notes": [N("E", 4, 3), N("F", 4, 1), N("E", 4, 3), N("D", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 4), N("G", 2, 4)]},
                {"notes": [N("C", 3, 4), N("G", 2, 4)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d' :- .m' :f' :- .s' | l' :- .f' :m' :- .r'",
            "A: s :- .f :m :- .r | d' :- .l :s :- .f",
            "T: d' :- .r' :m' :- .f' | m' :- .f' :m' :- .r'",
            "B: d :- :s, :- | d :- :s, :-",
        ],
    },
    {
        "id": "g15_d_minor_melodic_la_based",
        "title": "Golden 15 - D minor (la-based), melodic ascent fi/si",
        "features": ["minor with flat signature", "raised 6th -> fi", "raised 7th -> si"],
        "key": [-1, "minor"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("D", 5, 1), N("E", 5, 1), N("F", 5, 1), N("G", 5, 1)]},
                {"notes": [N("A", 5, 1), N("B", 5, 1), N("C", 6, 1, alter=1), N("D", 6, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("F", 4, 1), N("G", 4, 1), N("A", 4, 1), N("B", 4, 1, alter=-1)]},
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("C", 5, 1), N("A", 4, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("A", 3, 1), N("B", 3, 1, alter=-1), N("C", 4, 1), N("D", 4, 1)]},
                {"notes": [N("E", 4, 1), N("D", 4, 1), N("C", 4, 1), N("B", 3, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("D", 3, 1), N("E", 3, 1), N("F", 3, 1), N("G", 3, 1)]},
                {"notes": [N("A", 3, 1), N("G", 3, 1), N("F", 3, 1), N("E", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: l :t :d' :r' | m' :fe' :se' :l'",
            "A: d :r :m :f | s :l :s :m",
            "T: m :f :s :l | t :l :s :fe",
            "B: l, :t, :d :r | m :r :d :t,",
        ],
    },
    {
        "id": "g16_lyrics_hyphenation",
        "title": "Golden 16 - lyric rows with syllabic hyphenation",
        "features": ["lyrics", "syllabic begin/end hyphenation", "lyric row under voice"],
        "key": [0, "major"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [
                    N("C", 5, 1, lyric=("begin", "Glo", False)),
                    N("D", 5, 1, lyric=("end", "ry", False)),
                    N("E", 5, 1, lyric=("begin", "ho", False)),
                    N("F", 5, 1, lyric=("end", "ly", False)),
                ]},
                {"notes": [
                    N("G", 5, 1, lyric=("begin", "sing", False)),
                    N("A", 5, 1, lyric=("end", "ing", False)),
                    N("G", 5, 1, lyric=("single", "praise", False)),
                    N("F", 5, 1, lyric=("single", "now", False)),
                ]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("E", 4, 1), N("F", 4, 1), N("G", 4, 1), N("A", 4, 1)]},
                {"notes": [N("G", 4, 1), N("F", 4, 1), N("E", 4, 1), N("D", 4, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("C", 4, 1), N("D", 4, 1), N("E", 4, 1), N("F", 4, 1)]},
                {"notes": [N("E", 4, 1), N("D", 4, 1), N("C", 4, 1), N("B", 3, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 1), N("G", 2, 1), N("C", 3, 1), N("G", 2, 1)]},
                {"notes": [N("C", 3, 1), N("F", 3, 1), N("G", 2, 1), N("C", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d' :r' :m' :f' | s' :l' :s' :f'",
            "Sl: Glo- ry ho- ly | sing- ing praise now",
            "A: m :f :s :l | s :f :m :r",
            "T: d' :r' :m' :f' | m' :r' :d' :t",
            "B: d :s, :d :s, | d :f :s, :d",
        ],
    },
    {
        "id": "g17_lyrics_melisma_extend",
        "title": "Golden 17 - melisma via lyric <extend/> rendered as _",
        "features": ["melisma", "extend continuation _", "lyric row"],
        "key": [0, "major"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [
                    N("C", 5, 1, lyric=("begin", "Be", False)),
                    N("D", 5, 1, lyric=("end", "hold", False)),
                    N("E", 5, 1, lyric=("single", "the", True)),
                    N("F", 5, 1, lyric=(None, "", True)),
                ]},
                {"notes": [
                    N("G", 5, 1, lyric=("single", "Lamb", False)),
                    N("A", 5, 1), N("B", 5, 1), N("C", 6, 1),
                ]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("E", 4, 1), N("F", 4, 1), N("G", 4, 1), N("A", 4, 1)]},
                {"notes": [N("G", 4, 1), N("F", 4, 1), N("E", 4, 1), N("D", 4, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("C", 4, 1), N("D", 4, 1), N("E", 4, 1), N("F", 4, 1)]},
                {"notes": [N("E", 4, 1), N("D", 4, 1), N("C", 4, 1), N("B", 3, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 1), N("G", 2, 1), N("C", 3, 1), N("G", 2, 1)]},
                {"notes": [N("C", 3, 1), N("F", 3, 1), N("G", 2, 1), N("C", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d' :r' :m' :f' | s' :l' :t' :d''",
            "Sl: Be- hold the _ | Lamb",
            "A: m :f :s :l | s :f :m :r",
            "T: d' :r' :m' :f' | m' :r' :d' :t",
            "B: d :s, :d :s, | d :f :s, :d",
        ],
    },
    {
        "id": "g18_compound_9_8",
        "title": "Golden 18 - 9/8 compound meter, three dotted-quarter beats",
        "features": ["9/8 meter", "three beats per bar", "eighth subdivision", "compound grouping"],
        "key": [0, "major"],
        "time": [9, 8],
        "divisions": 2,
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("E", 5, 1), N("F", 5, 1),
                           N("G", 5, 1), N("F", 5, 1), N("E", 5, 1), N("D", 5, 1), N("C", 5, 1)]},
                {"notes": [N("G", 4, 1), N("A", 4, 1), N("B", 4, 1), N("C", 5, 1),
                           N("D", 5, 1), N("C", 5, 1), N("B", 4, 1), N("A", 4, 1), N("G", 4, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("E", 4, 1), N("F", 4, 1), N("G", 4, 1), N("A", 4, 1),
                           N("G", 4, 1), N("F", 4, 1), N("E", 4, 1), N("F", 4, 1), N("G", 4, 1)]},
                {"notes": [N("C", 5, 1), N("B", 4, 1), N("A", 4, 1), N("G", 4, 1),
                           N("F", 4, 1), N("G", 4, 1), N("A", 4, 1), N("B", 4, 1), N("C", 5, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("C", 4, 1), N("D", 4, 1), N("E", 4, 1), N("F", 4, 1),
                           N("E", 4, 1), N("D", 4, 1), N("C", 4, 1), N("D", 4, 1), N("E", 4, 1)]},
                {"notes": [N("E", 4, 1), N("D", 4, 1), N("C", 4, 1), N("B", 3, 1),
                           N("C", 4, 1), N("D", 4, 1), N("E", 4, 1), N("D", 4, 1), N("C", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 1), N("G", 2, 1), N("C", 3, 1), N("G", 2, 1),
                           N("C", 3, 1), N("G", 2, 1), N("C", 3, 1), N("G", 2, 1), N("C", 3, 1)]},
                {"notes": [N("C", 3, 1), N("G", 2, 1), N("C", 3, 1), N("E", 3, 1),
                           N("F", 3, 1), N("E", 3, 1), N("D", 3, 1), N("G", 2, 1), N("C", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 9/8",
            "S: | d' : r' : m' / f' : s' : f' / m' : r' : d' | s : l : t / d' : r' : d' / t : l : s |",
            "A: | m : f : s / l : s : f / m : f : s | d' : t : l / s : f : s / l : t : d' |",
            "T: | d' : r' : m' / f' : m' : r' / d' : r' : m' | m' : r' : d' / t : d' : r' / m' : r' : d' |",
            "B: | d : s, : d / s, : d : s, / d : s, : d | d : s, : d / m : f : m / r : s, : d |",
        ],
    },
    {
        "id": "g19_time_change_3_4_to_4_4",
        "title": "Golden 19 - mid-score time-signature change 3/4 to 4/4",
        "features": ["time-signature change", "metre changes header", "bar 3: 4/4"],
        "key": [0, "major"],
        "time": [3, 4],
        "time_change": {"measure": 3, "time": [4, 4]},
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("E", 5, 1)]},
                {"notes": [N("F", 5, 1), N("G", 5, 1), N("A", 5, 1)]},
                {"notes": [N("B", 5, 1), N("G", 5, 1), N("E", 5, 1), N("C", 5, 1)]},
                {"notes": [N("C", 5, 4)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("G", 4, 1), N("A", 4, 1), N("B", 4, 1)]},
                {"notes": [N("C", 5, 1), N("B", 4, 1), N("A", 4, 1)]},
                {"notes": [N("G", 4, 1), N("E", 4, 1), N("C", 4, 1), N("E", 4, 1)]},
                {"notes": [N("E", 4, 4)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("E", 4, 1), N("F", 4, 1), N("G", 4, 1)]},
                {"notes": [N("E", 4, 1), N("D", 4, 1), N("C", 4, 1)]},
                {"notes": [N("D", 4, 1), N("C", 4, 1), N("G", 3, 1), N("C", 4, 1)]},
                {"notes": [N("C", 4, 4)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 1), N("G", 2, 1), N("C", 3, 1)]},
                {"notes": [N("F", 3, 1), N("E", 3, 1), N("D", 3, 1)]},
                {"notes": [N("G", 3, 1), N("C", 3, 1), N("G", 2, 1), N("C", 3, 1)]},
                {"notes": [N("C", 3, 4)]},
            ]},
        ],
        "expected": [
            "metre changes: metre 3/4; bar 3: 4/4",
            "S: d' :r' :m' | f' :s' :l' | t' :s' :m' :d' | d' :- :- :-",
            "A: s :l :t | d' :t :l | s :m :d :m | m :- :- :-",
            "T: m' :f' :s' | m' :r' :d' | r' :d' :s :d' | d' :- :- :-",
            "B: d :s, :d | f :m :r | s :d :s, :d | d :- :- :-",
        ],
    },
    {
        "id": "g20_repeat_endings",
        "title": "Golden 20 - repeat with first and second endings",
        "features": ["repeat forward/backward", "ending 1", "ending 2"],
        "key": [0, "major"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("E", 5, 1), N("F", 5, 1)], "repeat_start": True},
                {"notes": [N("G", 5, 1), N("E", 5, 1), N("C", 5, 1), N("G", 4, 1)]},
                {"notes": [N("E", 5, 1), N("F", 5, 1), N("G", 5, 1), N("A", 5, 1)],
                 "ending": 1, "repeat_end": True},
                {"notes": [N("G", 4, 1), N("A", 4, 1), N("B", 4, 1), N("C", 5, 1)], "ending": 2},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("G", 4, 1), N("A", 4, 1), N("B", 4, 1), N("C", 5, 1)], "repeat_start": True},
                {"notes": [N("E", 5, 1), N("D", 5, 1), N("C", 5, 1), N("B", 4, 1)]},
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("E", 5, 1), N("D", 5, 1)],
                 "ending": 1, "repeat_end": True},
                {"notes": [N("C", 5, 1), N("B", 4, 1), N("A", 4, 1), N("G", 4, 1)], "ending": 2},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("E", 4, 1), N("F", 4, 1), N("G", 4, 1), N("A", 4, 1)], "repeat_start": True},
                {"notes": [N("G", 4, 1), N("F", 4, 1), N("E", 4, 1), N("D", 4, 1)]},
                {"notes": [N("E", 4, 1), N("F", 4, 1), N("G", 4, 1), N("F", 4, 1)],
                 "ending": 1, "repeat_end": True},
                {"notes": [N("E", 4, 1), N("D", 4, 1), N("C", 4, 1), N("E", 4, 1)], "ending": 2},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 1), N("G", 2, 1), N("C", 3, 1), N("E", 3, 1)], "repeat_start": True},
                {"notes": [N("C", 3, 1), N("D", 3, 1), N("E", 3, 1), N("F", 3, 1)]},
                {"notes": [N("G", 3, 1), N("F", 3, 1), N("E", 3, 1), N("D", 3, 1)],
                 "ending": 1, "repeat_end": True},
                {"notes": [N("C", 3, 1), N("C", 3, 1), N("G", 2, 1), N("C", 3, 1)], "ending": 2},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: |:  d' :r' :m' :f' | s' :m' :d' :s |[1]  m' :f' :s' :l'  :||[2]  s :l :t :d'",
            "A: |:  s :l :t :d' | m' :r' :d' :t |[1]  d' :r' :m' :r'  :||[2]  d' :t :l :s",
            "T: |:  m' :f' :s' :l' | s' :f' :m' :r' |[1]  m' :f' :s' :f'  :||[2]  m' :r' :d' :m'",
            "B: |:  d :s, :d :m | d :r :m :f |[1]  s :f :m :r  :||[2]  d :d :s, :d",
        ],
    },
    {
        "id": "g21_a_minor_chromatic",
        "title": "Golden 21 - A minor chromatic ascent fi/si plus bass si",
        "features": ["chromatic in la-based minor", "fi and si", "bass leading tone"],
        "key": [0, "minor"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("A", 4, 1), N("B", 4, 1), N("C", 5, 1), N("D", 5, 1)]},
                {"notes": [N("E", 5, 1), N("F", 5, 1, alter=1), N("G", 5, 1, alter=1), N("A", 5, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("E", 4, 1), N("F", 4, 1), N("G", 4, 1), N("A", 4, 1)]},
                {"notes": [N("G", 4, 1), N("F", 4, 1), N("E", 4, 1), N("D", 4, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("C", 4, 1), N("D", 4, 1), N("E", 4, 1), N("F", 4, 1)]},
                {"notes": [N("E", 4, 1), N("D", 4, 1), N("C", 4, 1), N("B", 3, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("A", 2, 1), N("E", 3, 1), N("A", 2, 1), N("C", 3, 1)]},
                {"notes": [N("E", 3, 1), N("A", 3, 1), N("G", 3, 1, alter=1), N("A", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: l :t :d' :r' | m' :fe' :se' :l'",
            "A: m :f :s :l | s :f :m :r",
            "T: d' :r' :m' :f' | m' :r' :d' :t",
            "B: l, :m :l, :d | m :l :se :l",
        ],
    },
    {
        "id": "g22_raised_chromatics_c_major",
        "title": "Golden 22 - raised chromatic colours di/ri/fi/si/li in C major",
        "features": ["raise table coverage", "di ri fi si li"],
        "key": [0, "major"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("C", 5, 1), N("C", 5, 1, alter=1), N("D", 5, 1), N("D", 5, 1, alter=1)]},
                {"notes": [N("E", 5, 1), N("F", 5, 1), N("F", 5, 1, alter=1), N("G", 5, 1, alter=1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("G", 4, 1), N("A", 4, 1), N("G", 4, 1), N("F", 4, 1)]},
                {"notes": [N("A", 4, 1), N("A", 4, 1, alter=1), N("B", 4, 1), N("C", 5, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("E", 4, 1), N("E", 4, 1), N("D", 4, 1), N("D", 4, 1)]},
                {"notes": [N("F", 4, 1), N("F", 4, 1), N("F", 4, 1), N("E", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 1), N("E", 3, 1), N("G", 2, 1), N("G", 2, 1)]},
                {"notes": [N("F", 3, 1), N("F", 3, 1), N("G", 2, 1), N("C", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d' :de' :r' :re' | m' :f' :fe' :se'",
            "A: s :l :s :f | l :le :t :d'",
            "T: m' :m' :r' :r' | f' :f' :f' :m'",
            "B: d :m :s, :s, | f :f :s, :d",
        ],
    },
    {
        "id": "g23_lowered_chromatics_c_major",
        "title": "Golden 23 - lowered chromatic colours te le se me ra in C major",
        "features": ["lower table coverage", "descending chromatic line"],
        "key": [0, "major"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("C", 5, 1), N("B", 4, 1), N("B", 4, 1, alter=-1), N("A", 4, 1)]},
                {"notes": [N("A", 4, 1, alter=-1), N("G", 4, 1), N("G", 4, 1, alter=-1), N("F", 4, 1)]},
                {"notes": [N("E", 4, 1, alter=-1), N("D", 4, 1, alter=-1), N("C", 4, 1), N("C", 4, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("E", 4, 1), N("E", 4, 1), N("D", 4, 1), N("D", 4, 1)]},
                {"notes": [N("C", 4, 1), N("C", 4, 1), N("C", 4, 1), N("C", 4, 1)]},
                {"notes": [N("G", 3, 1), N("A", 3, 1), N("B", 3, 1), N("C", 4, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("G", 4, 1), N("G", 4, 1), N("F", 4, 1), N("F", 4, 1)]},
                {"notes": [N("E", 4, 1), N("E", 4, 1), N("D", 4, 1), N("D", 4, 1)]},
                {"notes": [N("C", 4, 1), N("C", 4, 1), N("D", 4, 1), N("E", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 1), N("C", 3, 1), N("G", 2, 1), N("G", 2, 1)]},
                {"notes": [N("A", 2, 1), N("A", 2, 1), N("D", 3, 1), N("D", 3, 1)]},
                {"notes": [N("G", 2, 1), N("G", 2, 1), N("G", 2, 1), N("C", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d' :t :ta :l | lo :s :ba :f | ma :ra :d :d",
            "A: m :m :r :r | d :d :d :d | s, :l, :t, :d",
            "T: s' :s' :f' :f' | m' :m' :r' :r' | d' :d' :r' :m'",
            "B: d :d :s, :s, | l, :l, :r :r | s, :s, :s, :d",
        ],
    },
    {
        "id": "g24_d_minor_doh_natural",
        "title": "Golden 24 - D minor natural, doh-based profile (le/te)",
        "features": ["doh-based minor", "profile movable_do_doh_minor_v1", "natural minor"],
        "key": [-1, "minor"],
        "time": [4, 4],
        "profile": "movable_do_doh_minor_v1",
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("D", 5, 1), N("E", 5, 1), N("F", 5, 1), N("G", 5, 1)]},
                {"notes": [N("A", 5, 1), N("B", 5, 1, alter=-1), N("C", 6, 1), N("D", 6, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("A", 4, 1), N("B", 4, 1, alter=-1), N("A", 4, 1), N("G", 4, 1)]},
                {"notes": [N("F", 4, 1), N("G", 4, 1), N("A", 4, 1), N("F", 4, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("D", 4, 1), N("E", 4, 1), N("F", 4, 1), N("G", 4, 1)]},
                {"notes": [N("F", 4, 1), N("E", 4, 1), N("D", 4, 1), N("C", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("D", 3, 1), N("A", 2, 1), N("D", 3, 1), N("F", 3, 1)]},
                {"notes": [N("G", 3, 1), N("F", 3, 1), N("E", 3, 1), N("D", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d' :r' :m' :f' | s' :l' :t' :d''",
            "A: s :l :s :f | m :f :s :m",
            "T: d' :r' :m' :f' | m' :r' :d' :t",
            "B: d :s, :d :m | f :m :r :d",
        ],
    },
    {
        "id": "g25_d_minor_doh_melodic",
        "title": "Golden 25 - D minor melodic, doh-based raised 6th/7th = la/ti (D12)",
        "features": ["doh-based minor melodic", "raised 6th -> la", "raised 7th -> ti", "descending natural"],
        "key": [-1, "minor"],
        "time": [4, 4],
        "profile": "movable_do_doh_minor_v1",
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("D", 5, 1), N("E", 5, 1), N("F", 5, 1), N("G", 5, 1)]},
                {"notes": [N("A", 5, 1), N("B", 5, 1), N("C", 6, 1, alter=1), N("D", 6, 1)]},
                {"notes": [N("D", 6, 1), N("C", 6, 1), N("B", 5, 1, alter=-1), N("A", 5, 1)]},
                {"notes": [N("G", 5, 1), N("F", 5, 1), N("E", 5, 1), N("D", 5, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("F", 4, 1), N("G", 4, 1), N("A", 4, 1), N("B", 4, 1, alter=-1)]},
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("C", 5, 1), N("A", 4, 1)]},
                {"notes": [N("B", 4, 1, alter=-1), N("A", 4, 1), N("G", 4, 1), N("F", 4, 1)]},
                {"notes": [N("E", 4, 1), N("D", 4, 1), N("C", 4, 1), N("D", 4, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("A", 3, 1), N("B", 3, 1, alter=-1), N("C", 4, 1), N("D", 4, 1)]},
                {"notes": [N("E", 4, 1), N("F", 4, 1), N("E", 4, 1), N("D", 4, 1)]},
                {"notes": [N("D", 4, 1), N("C", 4, 1), N("B", 3, 1, alter=-1), N("A", 3, 1)]},
                {"notes": [N("G", 3, 1), N("A", 3, 1), N("B", 3, 1, alter=-1), N("C", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("D", 3, 1), N("E", 3, 1), N("F", 3, 1), N("G", 3, 1)]},
                {"notes": [N("A", 3, 1), N("G", 3, 1), N("F", 3, 1), N("E", 3, 1)]},
                {"notes": [N("D", 3, 1), N("C", 3, 1), N("B", 2, 1, alter=-1), N("A", 2, 1)]},
                {"notes": [N("B", 2, 1, alter=-1), N("C", 3, 1), N("D", 3, 1), N("D", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d' :r' :m' :f' | s' :la' :ti' :d'' | d'' :t' :l' :s' | f' :m' :r' :d'",
            "A: m :f :s :l | t :d' :t :s | l :s :f :m | r :d :t, :d",
            "T: s :l :t :d' | r' :m' :r' :d' | d' :t :l :s | f :s :l :t",
            "B: d :r :m :f | s :f :m :r | d :t, :l, :s, | l, :t, :d :d",
        ],
    },
    {
        "id": "g26_c_minor_doh_harmonic",
        "title": "Golden 26 - C minor harmonic, doh-based raised 7th = ti",
        "features": ["doh-based minor harmonic", "raised 7th -> ti", "3-flat signature"],
        "key": [-3, "minor"],
        "time": [4, 4],
        "profile": "movable_do_doh_minor_v1",
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("E", 5, 1, alter=-1), N("F", 5, 1)]},
                {"notes": [N("G", 5, 1), N("A", 5, 1, alter=-1), N("B", 5, 1), N("C", 6, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("E", 4, 1, alter=-1), N("F", 4, 1), N("G", 4, 1), N("A", 4, 1, alter=-1)]},
                {"notes": [N("B", 4, 1, alter=-1), N("C", 5, 1), N("B", 4, 1, alter=-1), N("G", 4, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("G", 3, 1), N("A", 3, 1, alter=-1), N("B", 3, 1, alter=-1), N("C", 4, 1)]},
                {"notes": [N("D", 4, 1), N("E", 4, 1, alter=-1), N("F", 4, 1), N("E", 4, 1, alter=-1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 1), N("E", 3, 1, alter=-1), N("G", 2, 1), N("C", 3, 1)]},
                {"notes": [N("A", 2, 1, alter=-1), N("B", 2, 1, alter=-1), N("C", 3, 1), N("C", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d' :r' :m' :f' | s' :l' :ti' :d''",
            "A: m :f :s :l | t :d' :t :s",
            "T: s :l :t :d' | r' :m' :f' :m'",
            "B: d :m :s, :d | l, :t, :d :d",
        ],
    },
    {
        "id": "g27_e_minor_la_harmonic",
        "title": "Golden 27 - E minor harmonic (la-based), raised 7th D# -> si",
        "features": ["1-sharp minor", "harmonic minor si", "la-based diatonic"],
        "key": [1, "minor"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("G", 4, 1), N("A", 4, 1), N("B", 4, 1), N("C", 5, 1)]},
                {"notes": [N("D", 5, 1), N("D", 5, 1, alter=1), N("E", 5, 1), N("D", 5, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("D", 4, 1), N("E", 4, 1), N("F", 4, 1, alter=1), N("G", 4, 1)]},
                {"notes": [N("A", 4, 1), N("G", 4, 1), N("F", 4, 1, alter=1), N("E", 4, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("B", 3, 1), N("C", 4, 1), N("D", 4, 1), N("E", 4, 1)]},
                {"notes": [N("F", 4, 1, alter=1), N("E", 4, 1), N("D", 4, 1), N("C", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("E", 3, 1), N("B", 2, 1), N("E", 3, 1), N("G", 3, 1)]},
                {"notes": [N("A", 3, 1), N("G", 3, 1), N("F", 3, 1, alter=1), N("E", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d :r :m :f | s :se :l :s",
            "A: s, :l, :t, :d | r :d :t, :l,",
            "T: m :f :s :l | t :l :s :f",
            "B: l, :m, :l, :d | r :d :t, :l,",
        ],
    },
    {
        "id": "g28_modulation_c_to_f",
        "title": "Golden 28 - modulation C major to F major at bar 2 (d = f)",
        "features": ["flat-side modulation", "key-change marker d = f", "post-change doh shift"],
        "key": [0, "major"],
        "key_change": {"measure": 2, "fifths": -1, "mode": "major"},
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("E", 5, 1), N("F", 5, 1)]},
                {"notes": [N("G", 5, 1), N("A", 5, 1), N("B", 5, 1, alter=-1), N("F", 5, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("G", 4, 1), N("A", 4, 1), N("B", 4, 1), N("C", 5, 1)]},
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("C", 5, 1), N("A", 4, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("E", 4, 1), N("F", 4, 1), N("G", 4, 1), N("A", 4, 1)]},
                {"notes": [N("A", 4, 1), N("B", 4, 1, alter=-1), N("A", 4, 1), N("G", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 1), N("G", 2, 1), N("C", 3, 1), N("G", 2, 1)]},
                {"notes": [N("F", 2, 1), N("C", 3, 1), N("F", 3, 1), N("F", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "key changes: bar 2: d = f",
            "S: d' :r' :m' :f' | r' :m' :f' :d'",
            "A: s :l :t :d' | s :l :s :m",
            "T: m' :f' :s' :l' | m' :f' :m' :r'",
            "B: d :s, :d :s, | d, :s, :d :d",
        ],
    },
    {
        "id": "g29_d_major_2_sharps",
        "title": "Golden 29 - D major, two-sharp key signature diatonic",
        "features": ["2-sharp key signature", "sharp keys read as diatonic"],
        "key": [2, "major"],
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("D", 5, 1), N("E", 5, 1), N("F", 5, 1, alter=1), N("G", 5, 1)]},
                {"notes": [N("A", 5, 1), N("B", 5, 1), N("C", 6, 1, alter=1), N("D", 6, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("A", 4, 1), N("B", 4, 1), N("C", 5, 1, alter=1), N("D", 5, 1)]},
                {"notes": [N("C", 5, 1, alter=1), N("B", 4, 1), N("A", 4, 1), N("G", 4, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("F", 4, 1, alter=1), N("G", 4, 1), N("A", 4, 1), N("B", 4, 1)]},
                {"notes": [N("A", 4, 1), N("G", 4, 1), N("F", 4, 1, alter=1), N("E", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("D", 3, 1), N("A", 2, 1), N("D", 3, 1), N("F", 3, 1, alter=1)]},
                {"notes": [N("G", 3, 1), N("F", 3, 1, alter=1), N("E", 3, 1), N("D", 3, 1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "S: d' :r' :m' :f' | s' :l' :t' :d''",
            "A: s :l :t :d' | t :l :s :f",
            "T: m' :f' :s' :l' | s' :f' :m' :r'",
            "B: d :s, :d :m | f :m :r :d",
        ],
    },
    {
        "id": "g30_modulation_c_to_e_flat",
        "title": "Golden 30 - modulation C major to E-flat major at bar 2 (d = m)",
        "features": ["flat-side modulation", "key-change marker d = m", "3-flat post-change"],
        "key": [0, "major"],
        "key_change": {"measure": 2, "fifths": -3, "mode": "major"},
        "time": [4, 4],
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("C", 5, 1), N("D", 5, 1), N("E", 5, 1), N("G", 5, 1)]},
                {"notes": [N("A", 5, 1, alter=-1), N("G", 5, 1), N("F", 5, 1), N("E", 5, 1, alter=-1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("G", 4, 1), N("A", 4, 1), N("B", 4, 1), N("C", 5, 1)]},
                {"notes": [N("C", 5, 1), N("B", 4, 1, alter=-1), N("A", 4, 1, alter=-1), N("G", 4, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("C", 4, 1), N("D", 4, 1), N("E", 4, 1), N("F", 4, 1)]},
                {"notes": [N("E", 4, 1, alter=-1), N("F", 4, 1), N("G", 4, 1), N("E", 4, 1, alter=-1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 1), N("G", 2, 1), N("C", 3, 1), N("E", 3, 1)]},
                {"notes": [N("E", 3, 1, alter=-1), N("B", 2, 1, alter=-1),
                           N("E", 3, 1, alter=-1), N("E", 3, 1, alter=-1)]},
            ]},
        ],
        "expected": [
            "metre: 4/4",
            "key changes: bar 2: d = m",
            "S: d' :r' :m' :s' | f' :m' :r' :d'",
            "A: s :l :t :d' | l :s :f :m",
            "T: d' :r' :m' :f' | d' :r' :m' :d'",
            "B: d :s, :d :m | d :s, :d :d",
        ],
    },
    {
        "id": "g31_simple_2_4",
        "title": "Golden 31 - simple duple metre (2/4) for the standard meter set",
        "features": ["2/4 time", "quarter-note beats"],
        "key": [0, "major"],
        "time": [2, 4],
        "divisions": 1,
        "parts": [
            {"name": "Soprano", "measures": [
                {"notes": [N("C", 5, 1), N("D", 5, 1)]},
                {"notes": [N("E", 5, 1), N("F", 5, 1)]},
            ]},
            {"name": "Alto", "measures": [
                {"notes": [N("G", 4, 1), N("A", 4, 1)]},
                {"notes": [N("B", 4, 1), N("C", 5, 1)]},
            ]},
            {"name": "Tenor", "measures": [
                {"notes": [N("E", 4, 1), N("F", 4, 1)]},
                {"notes": [N("G", 4, 1), N("A", 4, 1)]},
            ]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [
                {"notes": [N("C", 3, 1), N("G", 2, 1)]},
                {"notes": [N("C", 3, 1), N("G", 2, 1)]},
            ]},
        ],
        "expected": [
            "metre: 2/4",
            "S: d' :r' | m' :f'",
            "A: s :l | t :d'",
            "T: m' :f' | s' :l'",
            "B: d :s, | d :s,",
        ],
    },
]


def main() -> int:
    musicxml_dir = GOLDEN / "musicxml"
    expected_dir = GOLDEN / "expected_solfa"
    musicxml_dir.mkdir(parents=True, exist_ok=True)
    expected_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict = {
        "schema_version": "1",
        "note": (
            "Expected sol-fa values are agent-authored from the convention tables "
            "(AGENTS.md Appendix A/B) and PENDING HUMAN REVIEW. Do not cite these "
            "as measured accuracy until a choirmaster/teacher has reviewed them "
            "(OPEN_QUESTIONS Q10). MusicXML inputs are synthetic, composed for "
            "this test set; not transcriptions of copyrighted works."
        ),
        "pieces": [],
    }
    for piece in PIECES:
        xml = build_xml(piece)
        xml_path = musicxml_dir / f"{piece['id']}.musicxml"
        xml_path.write_text(xml + "\n", encoding="utf-8")
        expected_path = expected_dir / f"{piece['id']}.txt"
        expected_path.write_text("\n".join(piece["expected"]) + "\n", encoding="utf-8")
        manifest["pieces"].append(
            {
                "id": piece["id"],
                "title": piece["title"],
                "musicxml": xml_path.relative_to(GOLDEN).as_posix(),
                "expected_solfa": expected_path.relative_to(GOLDEN).as_posix(),
                "features": piece["features"],
                "key": piece.get("key", [0, "major"]),
                "time": piece.get("time", [4, 4]),
                "profile": piece.get("profile", "curwen_la_minor_v1"),
                "review_status": "agent-authored-pending-human-review",
            }
        )
    (GOLDEN / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {len(PIECES)} pieces to {GOLDEN}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
