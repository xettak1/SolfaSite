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
    return (
        f"<note>{tie_bits}{pitch}<duration>{int(dur)}</duration>"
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
        for m_index, m in enumerate(part["measures"], start=1):
            implicit = ' implicit="yes"' if m.get("pickup") else ''
            out.append(f"<measure number=\"{m_index}\"{implicit}>")
            if key_change and m_index == key_change["measure"]:
                kc = key_change
                out.append(
                    f"<attributes><key><fifths>{kc['fifths']}</fifths>"
                    f"<mode>{kc['mode']}</mode></key></attributes>"
                )
            if m_index == 1:
                attrs = [f"<divisions>{spec.get('divisions', 1)}</divisions>"]
                key = spec.get("key", [0, "major"])
                attrs.append(
                    f"<key><fifths>{key[0]}</fifths><mode>{key[1]}</mode></key>"
                )
                time = spec.get("time", [4, 4])
                attrs.append(
                    f"<time><beats>{time[0]}</beats><beat-type>{time[1]}</beat-type></time>"
                )
                for staff, sign, line, oct_ in part.get("clefs", [(1, "G", 2, 0)]):
                    oct_bit = f"<clef-octave-change>{oct_}</clef-octave-change>" if oct_ else ""
                    staff_bit = f' number="{staff}"' if staff != 1 else ""
                    attrs.append(
                        f"<clef{staff_bit}><sign>{sign}</sign><line>{line}</line>{oct_bit}</clef>"
                    )
                out.append("<attributes>" + "".join(attrs) + "</attributes>")
            out.extend(m["notes"])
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
) -> str:
    return _note(step, octave, dur, alter=alter, tie=tie, voice=voice, staff=staff)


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
            "S: d':r':m':f' | s':l':t':d''",
            "A: s:l:t:d' | r':m':f':s'",
            "T: m:f:s:l | t:d':r':m'",
            "B: d,:s,,:d,:m, | d,:s,,:d,:d,",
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
            "S: d':r':m':f' | s':l':t':d''",
            "A: s:l:t:d' | r':m':f':s'",
            "T: m:f:s:l | t:d':t:d'",
            "B: d,:l,,:s,:d, | d,:f,:s,:m,",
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
            "S: l:t:d':r' | m':f':si':l'",
            "A: m:f:s:l | s:f:m:r",
            "T: d:m:r:d | t,:d:r:d",
            "B: l,,:l,,:m,,:l,, | l,,:si,,:l,,:l,,",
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
            "S: di':di':ra':ra' | d':r':m':f'",
            "A: ra':ra':di':di' | s:l:t:d'",
            "T: m:r:d:r | d:d:r:r",
            "B: d,:s,,:d,:s,, | d,:s,,:d,:d,",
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
            "key changes: bar 2: d = s",
            "S: d':r':m':f' | d'':r'':m'':d''",
            "A: s:l:t:d' | s':l':m':s'",
            "T: m:f:s:l | t:d':t:d'",
            "B: d,:s,,:d,:s,, | d,:s,:d,:m,",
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
            "S: s | d':r':t:d'",
            "A: m | s:l:s:s",
            "T: d | m:f:s:m",
            "B: s,, | d,:d,:s,,:d,",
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
            "S: d':-::r' | -:r':m':s'",
            "A: :s:l:- | -:t:d':-",
            "T: m:m:f:m | d:-:m:-",
            "B: ::: | d,:-:s,,:-",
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
            "S: d':r':m':f'",
            "A: s:s:s:s",
            "T: m:f:s:l",
            "B: d,:s,,:d,:s,,",
        ],
    },
    {
        "id": "g09_compound_6_8",
        "title": "Golden 09 - compound meter, eighths subdivided with '.'",
        "features": ["6/8 meter", "dotted-quarter beats", "eighth subdivision"],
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
            "S: d'.r'.m':f'.s'.l'",
            "A: s.s.d':l.s.s",
            "T: m.s.s:d.s.s",
            "B: d,.s,,.d,:d,.s,,.d,",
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
            "S: d':r':m':f' | s':l':t':d''",
            "A: s:l:t:d' | r':m':f':s'",
            "T: m,:f,:s,:l, | t,:d:r:m",
            "B: d,:-:s,,:- | d,:-:-:-",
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
                "profile": "curwen_la_minor_v1",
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
