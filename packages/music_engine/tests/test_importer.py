from __future__ import annotations

import io
import zipfile

import pytest
from conftest import measure, rests, score_xml

from music_engine.exceptions import ImportError_
from music_engine.importers.musicxml import musicxml_to_score


def q2(step, octave, dur=1, **kw):
    from conftest import note

    return note(step, octave, dur, **kw)


SATB_C_MAJOR = score_xml(
    "SATB Test",
    [
        {"name": "Soprano", "clefs": [(1, "G", 2, 0)],
         "measures": [measure([q2("C", 5)])]},
        {"name": "Alto", "measures": [measure([q2("G", 4)])]},
        {"name": "Tenor", "clefs": [(1, "G", 2, -1)], "measures": [measure([q2("E", 4)])]},
        {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [measure([q2("C", 3)])]},
    ],
)


def test_satb_roles_from_part_names(imports):
    score, findings = imports(SATB_C_MAJOR)
    roles = {p.label: p.voice_role for p in score.parts}
    assert roles == {"Soprano": "S", "Alto": "A", "Tenor": "T", "Bass": "B"}
    assert not any(f.code == "R_VOICE_UNASSIGNED" for f in findings)


def test_ties_and_rests_and_lyrics(imports):
    xml = score_xml(
        "Ties",
        [{"name": "Part", "measures": [
            measure([
                q2("C", 5, 2, tie="start"),
                rests(1),
                q2("D", 5),
            ]),
            measure([
                q2("C", 5, 1, tie="stop"),
                q2("D", 5, 1),
                q2("E", 5, 2),
            ]),
        ]}],
    )
    score, _ = imports(xml)
    events = {e.event_id: e for m in score.measures for e in m.events}
    ties = [e.tie for e in events.values()]
    assert "start" in ties and "stop" in ties
    rests_seen = [e for e in events.values() if e.kind == "rest"]
    assert len(rests_seen) == 1


def test_pickup_and_offset_round_trip(imports):
    xml = score_xml(
        "Pickup",
        [{"name": "Part", "measures": [
            measure([q2("G", 4)], implicit=True),
            measure([q2("C", 5), q2("D", 5), q2("E", 5), q2("F", 5)]),
        ]}],
    )
    score, _ = imports(xml)
    assert score.measures[0].is_pickup
    assert score.measures[1].start_offset == "1"
    from music_engine.models.score import parse_fraction

    onset = parse_fraction(score.measures[1].events[0].onset)
    assert onset == 1


def test_two_staff_piano_split_into_satb(imports):
    xml = score_xml(
        "Piano",
        [{"name": "Keyboard", "clefs": [(1, "G", 2, 0), (2, "F", 4, 0)],
          "measures": [measure([
              q2("C", 5, voice=1, staff=1), q2("D", 5, voice=1, staff=1),
              q2("E", 5, voice=1, staff=1), q2("F", 5, voice=1, staff=1),
          ] + ["<backup><duration>4</duration></backup>"]
             + [q2("G", 4, voice=2, staff=1), q2("G", 4, voice=2, staff=1),
                q2("G", 4, voice=2, staff=1), q2("G", 4, voice=2, staff=1)]
             + ["<backup><duration>4</duration></backup>"]
             + [q2("E", 4, voice=3, staff=2), q2("F", 4, voice=3, staff=2),
                q2("G", 4, voice=3, staff=2), q2("A", 4, voice=3, staff=2)]
             + ["<backup><duration>4</duration></backup>"]
             + [q2("C", 3, voice=4, staff=2), q2("G", 2, voice=4, staff=2),
                q2("C", 3, voice=4, staff=2), q2("G", 2, voice=4, staff=2)]
          )]}],
    )
    score, findings = imports(xml)
    roles = sorted((p.label, p.voice_role) for p in score.parts)
    assert len(score.parts) >= 4
    got = {role for _name, role in roles}
    assert {"S", "A", "T", "B"} <= got


def test_two_staff_same_voice_chords_split_by_register(imports):
    treble = []
    bass = []
    for high_step, high_octave, low_step, low_octave in (
        ("C", 5, "G", 4), ("D", 5, "A", 4), ("E", 5, "B", 4), ("F", 5, "C", 4)
    ):
        treble.append(q2(high_step, high_octave, voice=1, staff=1))
        treble.append(q2(low_step, low_octave, voice=1, staff=1).replace("<note>", "<note><chord/>", 1))
    for high_step, high_octave, low_step, low_octave in (
        ("E", 4, "C", 3), ("F", 4, "G", 2), ("G", 4, "C", 3), ("A", 4, "G", 2)
    ):
        bass.append(q2(high_step, high_octave, voice=1, staff=2))
        bass.append(q2(low_step, low_octave, voice=1, staff=2).replace("<note>", "<note><chord/>", 1))
    xml = score_xml(
        "Register split",
        [
            {
                "name": "Piano",
                "clefs": [(1, "G", 2, 0), (2, "F", 4, 0)],
                "measures": [measure(treble + ["<backup><duration>4</duration></backup>"] + bass)],
            }
        ],
    )
    score, findings = imports(xml)
    roles = {part.voice_role: part.part_id for part in score.parts}
    by_role = {
        role: [event.pitch.midi for measure_ in score.measures for event in measure_.events if event.part_id == part_id]
        for role, part_id in roles.items()
    }
    assert by_role["S"] == [72, 74, 76, 77]
    assert by_role["A"] == [67, 69, 71, 60]
    assert by_role["T"] == [64, 65, 67, 69]
    assert by_role["B"] == [48, 43, 48, 43]
    assert any(item.code == "R_VOICE_REGISTER_ASSIGNMENT" for item in findings)


def test_mxl_compressed_import(imports, tmp_path):
    xml = SATB_C_MAJOR.encode("utf-8")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("score.musicxml", xml)
    score, _ = musicxml_to_score(buf.getvalue())
    assert len(score.parts) == 4


def test_mxl_container_rootfile_import(imports):
    xml = SATB_C_MAJOR.encode("utf-8")
    container = (
        b'<?xml version="1.0"?><container><rootfiles>'
        b'<rootfile full-path="nested/score.musicxml" '
        b'media-type="application/vnd.recordare.musicxml+xml"/>'
        b'</rootfiles></container>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("META-INF/container.xml", container)
        zf.writestr("nested/score.musicxml", xml)
    score, _ = musicxml_to_score(buf.getvalue())
    assert len(score.parts) == 4


def test_wrong_root_rejected(imports):
    with pytest.raises(ImportError_):
        imports("<timewise><part/></timewise>")


def test_dtd_entities_rejected(imports):
    evil = (
        '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        "<score-partwise><part-list/></score-partwise>"
    )
    with pytest.raises(ImportError_):
        imports(evil)


def test_zip_bomb_rejected(imports):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("score.musicxml", b"0" * (150 * 1024 * 1024))
    with pytest.raises(ImportError_):
        musicxml_to_score(buf.getvalue())


def test_mid_measure_key_change_rejected(imports):
    xml = score_xml(
        "Bad",
        [{"name": "Part", "measures": [measure([
            q2("C", 4),
            "<attributes><key><fifths>2</fifths></key></attributes>",
            q2("D", 4),
        ])]}],
    )
    with pytest.raises(ImportError_):
        imports(xml)


def test_composite_time_signature_sums_to_exact_bar(imports):
    """2/4 + 3/8 = 7/8: grouped beats combine into one exact bar."""
    from fractions import Fraction

    from music_engine.models.score import TimeSignature

    xml = score_xml(
        "Composite",
        [{"name": "Soprano", "measures": [measure([
            q2("C", 5, 1), q2("D", 5, 1), q2("E", 5, 1),
            q2("F", 5, 1), q2("G", 5, 1), q2("A", 5, 1), q2("B", 5, 1),
        ])]}],
        divisions=2,
    )
    xml = xml.replace(
        "<time><beats>4</beats><beat-type>4</beat-type></time>",
        "<time><beats>2</beats><beat-type>4</beat-type>"
        "<beats>3</beats><beat-type>8</beat-type></time>",
    )
    score, findings = imports(xml)
    assert len(score.measures) == 1
    # bar length is exact: 2/4 + 3/8 = 7/8 = 3.5 quarters
    assert score.measures[0].time_signature == TimeSignature(numerator=7, denominator=8)
    assert score.measures[0].total_length_f == Fraction(7, 2)
    assert not score.measures[0].is_pickup  # full bar, not an anacrusis
    assert any(f.code == "W_COMPOSITE_TIME" for f in findings)


def test_additive_beats_numeral_sums_to_exact_bar(imports):
    """3+2/8 additive numeral imports as 5/8 with an exact bar."""
    from music_engine.models.score import TimeSignature

    xml = score_xml(
        "Additive",
        [{"name": "Soprano", "measures": [measure([
            q2("C", 5, 1), q2("D", 5, 1), q2("E", 5, 1),
            q2("F", 5, 1), q2("G", 5, 1),
        ])]}],
        time=(5, 8),
        divisions=2,
    )
    xml = xml.replace("<beats>5</beats>", "<beats>3+2</beats>")
    score, findings = imports(xml)
    assert len(score.measures) == 1
    assert score.measures[0].time_signature == TimeSignature(numerator=5, denominator=8)
    assert not score.measures[0].is_pickup
    assert any(f.code == "W_COMPOSITE_TIME" for f in findings)


def test_senza_misura_imports_as_free_time(imports):
    xml = score_xml(
        "Free",
        [{"name": "Part", "measures": [measure([q2("C", 4), q2("D", 4)])]}],
        time=(4, 4),
    )
    # overwrite the time signature with a free-time symbol
    xml = xml.replace(
        "<time><beats>4</beats><beat-type>4</beat-type></time>",
        "<time><senza-misura/></time>",
    )
    score, findings = imports(xml)
    assert score.measures[0].time_signature is None
    # no bar-length error is generated for free time
    assert not any(f.code == "W_MEASURE_UNDERFULL" for f in findings)
    assert any(f.code == "W_FREE_TIME_METER" for f in findings)


def test_measure_count_mismatch_rejected(imports):
    xml = score_xml(
        "Bad",
        [{"name": "Soprano", "measures": [measure([q2("C", 5)]), measure([q2("D", 5)])]},
         {"name": "Bass", "measures": [measure([q2("C", 3)])]}],
    )
    with pytest.raises(ImportError_):
        imports(xml)


def test_invalid_divisions_rejected(imports):
    from music_engine.exceptions import ImportError_ as IErr

    xml_parts = score_xml(
        "Bad divisions",
        [{"name": "Part", "measures": [measure([q2("C", 4)])]}],
    )
    broken = xml_parts.replace("<divisions>1</divisions>", "<divisions>banana</divisions>")
    with pytest.raises(IErr):
        imports(broken)


def _four_four(*steps: tuple[str, int]) -> list[str]:
    return [q2(step, octave) for step, octave in steps]


def test_control_characters_do_not_make_a_file_unreadable(imports):
    # Sibelius writes the control codes of its text fonts straight into the file.
    xml = score_xml("Codes", [{"name": "Part", "measures": [measure([q2("C", 5)])]}])
    raw = xml.encode()
    spoiled = raw.replace(b"Codes", b"Co\x13d&#19;e&#x1F;s&#65;")
    score, _ = musicxml_to_score(spoiled)
    assert score.movement_title == "CodesA"
    assert [e.pitch.step for e in score.measures[0].events] == ["C"]


def test_a_file_broken_in_another_way_is_still_refused():
    with pytest.raises(ImportError_):
        musicxml_to_score(b"<score-partwise>\x13<part></score-partwise>")


def test_bars_that_share_a_number_keep_their_own_notes(imports):
    bars = [measure(_four_four((step, 4), (step, 4), (step, 4), (step, 4))) for step in "CDEF"]
    xml = score_xml("Twice", [{"name": "Part", "measures": bars}])
    raw = xml.encode()
    for old, new in ((b'number="2"', b'number="X"'), (b'number="4"', b'number="X"')):
        assert raw.count(b"<measure " + old) == 1
        raw = raw.replace(b"<measure " + old, b"<measure " + new)
    score, _ = musicxml_to_score(raw)
    assert [{e.pitch.step for e in m.events} for m in score.measures] == [{"C"}, {"D"}, {"E"}, {"F"}]
    assert [m.label for m in score.measures] == ["1", "X", "3", "X"]
    assert len({m.measure_id for m in score.measures}) == 4


def test_a_short_bar_in_one_part_does_not_move_its_later_bars(imports):
    full = _four_four(("C", 5), ("D", 5), ("E", 5), ("F", 5))
    xml = score_xml(
        "Short",
        [
            {"name": "Soprano", "measures": [measure(full), measure(full), measure(full)]},
            {"name": "Bass", "measures": [measure(full), measure(full[:3]), measure(full)]},
        ],
    )
    score, findings = imports(xml)
    assert [m.start_offset for m in score.measures] == ["0", "4", "8"]
    last = score.measures[2]
    for part in score.parts:
        assert [e.onset for e in last.events if e.part_id == part.part_id] == ["8", "9", "10", "11"]
    # The fault is reported once, for the bar it is in.
    assert [f.affected[0] for f in findings if f.code == "E_MEASURE_GRID_MISMATCH"] == ["2"]


def test_a_first_bar_one_part_fills_is_no_pickup(imports):
    full = _four_four(("C", 5), ("D", 5), ("E", 5), ("F", 5))
    xml = score_xml(
        "First",
        [
            {"name": "Soprano", "measures": [measure(full), measure(full)]},
            {"name": "Bass", "measures": [measure(full[:3]), measure(full)]},
        ],
    )
    score, _ = imports(xml)
    assert not score.measures[0].is_pickup
    assert score.measures[1].start_offset == "4"
