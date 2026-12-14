from __future__ import annotations

import pytest
from conftest import measure, score_xml
from pydantic import ValidationError

from music_engine.exceptions import UnsupportedTheoryError
from music_engine.models.score import KeyContext, KeySignature, Measure, NormalizedScore
from music_engine.solfa.convert import ConversionOptions, convert_score


def q2(step, octave, dur=1, **kw):
    from conftest import note

    return note(step, octave, dur, **kw)


def _convert(xml: str, tonic: str, mode: str, profile_id="curwen_la_minor_v1", ascii=True):
    score, _ = _import(xml)
    context = KeyContext(tonic=tonic, mode=mode, source="user")
    result = convert_score(score, context, profile_id, ConversionOptions(ascii_marks=ascii))
    return score, result


def _import(xml: str):
    from music_engine.importers.musicxml import musicxml_to_score

    return musicxml_to_score(xml.encode("utf-8"))


def _rows(result, score_part_id="P1"):
    letters = {r.event_id: r for r in result.results}
    order = sorted(letters, key=lambda e: int(e.split("-e")[1].split("-")[0]))
    _ = score_part_id
    return order, letters


C_SCALE = score_xml(
    "C Scale",
    [{"name": "Soprano", "measures": [
        measure([q2("C", 5), q2("D", 5), q2("E", 5), q2("F", 5)]),
        measure([q2("G", 5), q2("A", 5), q2("B", 5), q2("C", 6)]),
    ]}],
)


def test_c_major_diatonic_map():
    score, result = _convert(C_SCALE, "C", "major")
    order, by_id = _rows(result)
    got = [by_id[e].letter for e in order]
    assert got == ["d", "r", "m", "f", "s", "l", "t", "d"]
    assert [by_id[e].octave_marker for e in order] == ["'", "'", "'", "'", "'", "'", "'", "''"]
    assert result.findings == [] or not any(
        f.severity == "error" for f in result.findings
    )


def test_trace_explains_each_note():
    score, result = _convert(SCORE_G_MAJOR_MARKER, "G", "major") if False else _convert(
        C_SCALE, "C", "major"
    )
    traces = [r.trace for r in result.results]
    assert all("->" in t for t in traces)
    assert "diatonic" in traces[0]


SCORE_G = score_xml(
    "G Major",
    [{"name": "Soprano", "measures": [
        measure([q2("G", 4), q2("A", 4), q2("B", 4), q2("C", 5)]),
        measure([q2("D", 5), q2("F", 5, alter=1), q2("G", 5)]),
    ]}],
    key=(1, "major"),
)
SCORE_G_MAJOR_MARKER = SCORE_G


def test_g_major_key_signature_not_a_chromatic():
    _, result = _convert(SCORE_G, "G", "major")
    letters = [r.letter for r in result.results]
    # G is the tonic: G A B C | D F# G -> d r m f | s t d'
    assert letters[:4] == ["d", "r", "m", "f"]
    assert letters[4:] == ["s", "t", "d"]
    # Doh is G4 (the octave starting at middle C): D5 is in doh's octave, G5 is d'.
    assert [r.octave_marker for r in result.results][4] == ""
    assert [r.octave_marker for r in result.results][6] == "'"
    assert not any(f.code in ("E_DOUBLE_ACCIDENTAL", "E_NO_SYLLABLE") for f in result.findings)

def test_lowered_leading_tone_in_g_major_is_ta():
    xml = score_xml(
        "F Natural in G",
        [{"name": "Soprano", "measures": [
            measure([q2("G", 4), q2("F", 4)]),
        ]}],
        key=(1, "major"),
    )
    _, result = _convert(xml, "G", "major")
    assert [r.letter for r in result.results] == ["d", "ta"]


def test_enharmonics_csharp_vs_dflat_in_c_major():
    xml = score_xml(
        "Enharmonic",
        [{"name": "Soprano", "measures": [
            measure([q2("C", 5, alter=1), q2("D", 5, alter=-1), q2("E", 5)]),
        ]}],
    )
    _, result = _convert(xml, "C", "major")
    letters = [r.letter for r in result.results]
    assert letters == ["de", "ra", "m"]
    traces = [r.trace for r in result.results]
    assert "raised" in traces[0] and "lowered" in traces[1]


A_MINOR = score_xml(
    "A Minor",
    [{"name": "Soprano", "measures": [
        measure([q2("A", 4), q2("B", 4), q2("C", 5), q2("D", 5)]),
        measure([q2("E", 5), q2("F", 5), q2("G", 5, alter=1), q2("A", 5)]),
    ]}],
    key=(0, "minor"),
)


def test_a_minor_la_based_with_raised_seventh():
    _, result = _convert(A_MINOR, "A", "minor")
    letters = [r.letter for r in result.results]
    assert letters == ["l", "t", "d", "r", "m", "f", "se", "l"]
    # doh = C: A4/B4 are in the unmarked window; C5 and above carry marks.
    assert [r.octave_marker for r in result.results][:4] == ["", "", "'", "'"]


def test_a_minor_doh_based_profile_uses_me():
    _, result = _convert(A_MINOR, "A", "minor", profile_id="movable_do_doh_minor_v1")
    syllables = [r.syllable for r in result.results]
    # Doh-based minor: the tonic is do; natural minor degrees are me/le/te.
    assert syllables[:6] == ["do", "re", "me", "fa", "so", "le"]
    # The raised 7th (G#) coincides with the parallel-major scale tone: it is
    # named ti (D12/Q3 decision: A.2 names, harmonic minor supported in M3).
    assert syllables[6] == "ti"
    assert not any(f.code == "E_NO_SYLLABLE" for f in result.findings)


def test_inferred_context_emits_review_finding():
    from music_engine.importers.musicxml import infer_key_context

    score, _ = _import(A_MINOR)
    context, _findings = infer_key_context(score)
    assert context.source in ("explicit", "inferred")
    result = convert_score(score, context)
    if context.source == "inferred":
        assert any(f.code == "R_KEY_INFERRED" for f in result.findings)


@pytest.mark.parametrize(
    ("fifths", "mode", "expected_tonic", "expected_mode"),
    [
        (1, None, "G", "major"),
        (4, None, "E", "major"),
        (-1, None, "F", "major"),
        (-2, None, "Bb", "major"),
        (-3, None, "Eb", "major"),
        (0, None, "C", "major"),
        (1, "minor", "E", "minor"),
        (-2, "minor", "G", "minor"),
    ],
)
def test_signature_without_a_mode_names_its_major_key(fifths, mode, expected_tonic, expected_mode):
    from music_engine.importers.musicxml import infer_key_context

    score = NormalizedScore(
        measures=[
            Measure(
                measure_id="m1",
                number=1,
                start_offset="0",
                key_signature=KeySignature(fifths=fifths, mode=mode),
            )
        ]
    )
    context, findings = infer_key_context(score)
    assert (context.tonic, context.mode) == (expected_tonic, expected_mode)
    assert not findings


MODULATION = score_xml(
    "Modulation",
    [{"name": "Soprano", "measures": [
        measure([q2("C", 5), q2("D", 5), q2("E", 5), q2("F", 5)]),
        # measure 2 changes to one sharp: restate attributes is illegal mid-piece
        # in our importer layout, so the key change is carried by a new measure set:
        measure([q2("G", 5), q2("A", 5), q2("B", 5), q2("G", 5)]),
    ]}],
)


def test_determinism_same_output_twice():
    score, one = _convert(SCORE_G, "G", "major")
    repeat = convert_score(score, KeyContext(tonic="G", mode="major", source="user"),
                           "curwen_la_minor_v1", ConversionOptions(ascii_marks=True))
    assert one.model_dump_json() == repeat.model_dump_json()


def test_unsupported_mode_blocked_at_model_layer():
    with pytest.raises(ValidationError):
        KeyContext(tonic="C", mode="lydian", source="user")  # type: ignore[arg-type]


def test_empty_score_raises():
    from music_engine.models.score import Measure, NormalizedScore

    score = NormalizedScore()
    with pytest.raises(UnsupportedTheoryError):
        convert_score(score, KeyContext(tonic="C", mode="major", source="user"))
    del Measure


def test_tenor_and_bass_octaves_count_from_the_bass_staff_doh():
    # S/A count octaves from the doh nearest middle C (C4); T/B, and an unnamed
    # bass-clef part, from the bass-staff doh an octave lower (C3).
    four_c = [q2("C", 4), q2("C", 3), q2("C", 5), q2("C", 2)]
    xml = score_xml(
        "Per-staff octaves",
        [
            {"name": "Soprano", "measures": [measure(four_c)]},
            {"name": "Tenor", "clefs": [(1, "G", 2, -1)], "measures": [measure(four_c)]},
            {"name": "Bass", "clefs": [(1, "F", 4, 0)], "measures": [measure(four_c)]},
            {"name": "Left hand", "clefs": [(1, "F", 4, 0)], "measures": [measure(four_c)]},
        ],
    )
    score, result = _convert(xml, "C", "major")
    marks: dict[str, list[str]] = {}
    for measure_ in score.measures:
        for event in measure_.events:
            marks.setdefault(event.part_id, []).append(
                next(r.octave_marker for r in result.results if r.event_id == event.event_id)
            )
    # The treble-8 tenor sounds an octave below what is written.
    assert marks == {
        "P1": ["", ",", "'", ",,"],
        "P2": ["", ",", "'", ",,"],  # written C4 sounds C3: the unmarked doh
        "P3": ["'", "", "''", ","],
        "P4": ["'", "", "''", ","],
    }


def test_g_minor_la_based_takes_doh_b_flat_without_a_false_mismatch():
    xml = score_xml(
        "G minor",
        [{"name": "Soprano", "measures": [
            measure([q2("G", 4), q2("B", 4, alter=-1), q2("D", 5), q2("B", 3, alter=-1)]),
        ]}],
    ).replace("<fifths>0</fifths>", "<fifths>-2</fifths>")
    _score, result = _convert(xml, "G", "minor")
    assert [r.syllable for r in result.results] == ["lah", "doh", "me", "doh"]
    # Doh is B flat 4 (the octave starting at middle C): G4 is the lah below it.
    assert [r.octave_marker for r in result.results] == [",", "", "", ","]
    assert "R_TONIC_SIG_MISMATCH" not in {f.code for f in result.findings}
