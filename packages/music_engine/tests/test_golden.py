from __future__ import annotations

import json
import pathlib

from music_engine.importers.musicxml import musicxml_to_score
from music_engine.models.score import KeyContext
from music_engine.render.text import render_score_text
from music_engine.solfa.convert import ConversionOptions, convert_score
from music_engine.solfa.profiles import ProfileRegistry

GOLDEN = pathlib.Path(__file__).resolve().parents[3] / "golden"
MANIFEST = json.loads((GOLDEN / "manifest.json").read_text(encoding="utf-8"))


def test_golden_manifest_exists_and_nonempty():
    assert MANIFEST["pieces"], "golden set must not be empty"


def test_golden_set_meets_m4_benchmark_size():
    assert len(MANIFEST["pieces"]) >= 30, "M4 benchmark target is 30 golden pieces"


# metre/metre-changes headers, key-change markers, voice rows and lyric rows.
_RELEVANT_PREFIXES = ("metre", "key changes:", "S:", "A:", "T:", "B:", "Sl:", "Al:", "Tl:", "Bl:")


def _relevance(line: str) -> bool:
    return line.startswith(_RELEVANT_PREFIXES)


def _run_piece(entry: dict) -> tuple[list[str], list[str]]:
    xml_path = GOLDEN / entry["musicxml"]
    score, _ = musicxml_to_score(xml_path.read_bytes(), origin=xml_path.name)
    mode = entry["key"][1]
    tonic = _tonic_from_signature(entry["key"][0], mode)
    context = KeyContext(tonic=tonic, mode=mode, source="user")  # type: ignore[arg-type]
    result = convert_score(score, context, entry["profile"], ConversionOptions(ascii_marks=True))
    text, _findings = render_score_text(
        score, result, ProfileRegistry().get(entry["profile"]), ascii_mode=True
    )
    got = [line for line in text.splitlines() if _relevance(line)]
    want = [line for line in entry_ready_expected(entry)]
    return got, want


def entry_ready_expected(entry: dict) -> list[str]:
    return (GOLDEN / entry["expected_solfa"]).read_text(encoding="utf-8").splitlines()


def _tonic_from_signature(fifths: int, mode: str) -> str:
    from music_engine.theory.keys import tonic_for

    return tonic_for(fifths, mode).name()


def test_golden_pieces_render_expected_rows():
    failures = []
    for entry in MANIFEST["pieces"]:
        got, want = _run_piece(entry)
        if got != want:
            failures.append(
                f"{entry['id']}\n  want: {want}\n  got:  {got}"
            )
    assert not failures, "\n---\n".join(failures)
