"""Golden-corpus accuracy check: read the generated PDFs back as notation.

Every golden piece is drawn as a staff PDF and as a staff + sol-fa PDF; the
drawing is decoded and read the way a musician would (clef + head position,
accidentals carried through the bar over the displayed key signature, head /
stem / flags / dot for note values, ties, meter and key changes). Any reading
that differs from the score is a failure, as is a sol-fa row that differs
from the reviewed expected row.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pdf_notation_reader import VOICE, check_pdf, norm_cells, solfa_rows_from_pdf
from solfa_omr.combined_pdf import _supported_measures, render_staff_and_solfa_pdf
from solfa_omr.staff_pdf import MEASURES_PER_SYSTEM, render_staff_pdf

from music_engine.importers.musicxml import musicxml_to_score
from music_engine.models.score import KeyContext
from music_engine.solfa.convert import convert_score
from music_engine.solfa.profiles import ProfileRegistry
from music_engine.theory.keys import tonic_for

GOLDEN = Path(__file__).resolve().parents[3] / "golden"
PIECES = json.loads((GOLDEN / "manifest.json").read_text(encoding="utf-8"))["pieces"]


def _pages(measures: list) -> list[list]:
    return [measures[i : i + MEASURES_PER_SYSTEM] for i in range(0, len(measures), MEASURES_PER_SYSTEM)]


def _load(entry: dict):
    score, _ = musicxml_to_score((GOLDEN / entry["musicxml"]).read_bytes(), origin=entry["id"])
    mode = entry["key"][1]
    context = KeyContext(tonic=tonic_for(entry["key"][0], mode).name(), mode=mode, source="user")
    conversion = convert_score(score, context, entry["profile"])
    return score, conversion, ProfileRegistry().get(entry["profile"])


@pytest.mark.parametrize("entry", PIECES, ids=[p["id"] for p in PIECES])
def test_staff_pdf_reads_back_as_the_score(entry: dict) -> None:
    score, _, _ = _load(entry)
    issues = check_pdf(render_staff_pdf(score), score, _pages(score.measures))
    assert not issues, "\n".join(f"[{kind}] {detail}" for kind, detail in issues)


@pytest.mark.parametrize("entry", PIECES, ids=[p["id"] for p in PIECES])
def test_combined_pdf_reads_back_as_the_score_and_solfa(entry: dict) -> None:
    score, conversion, profile = _load(entry)
    kept = _supported_measures(score)
    if not kept:
        with pytest.raises(ValueError, match="supported meter"):
            render_staff_and_solfa_pdf(score, conversion, profile)
        return
    pdf = render_staff_and_solfa_pdf(score, conversion, profile)
    issues = check_pdf(pdf, score, _pages(kept))
    assert not issues, "\n".join(f"[{kind}] {detail}" for kind, detail in issues)
    if len(kept) != len(score.measures):
        return
    got_rows = solfa_rows_from_pdf(pdf)
    for row in (GOLDEN / entry["expected_solfa"]).read_text(encoding="utf-8").splitlines():
        if match := VOICE.match(row):
            voice = match.group(1)
            got = [cell for chunk in got_rows.get(voice, []) for cell in norm_cells(chunk)]
            assert got == norm_cells(match.group(2)), f"{voice} row differs"
