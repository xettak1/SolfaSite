"""Golden benchmark evaluation (M4 CI gate).

Runs the full import -> convert -> render pipeline over every piece listed in
``golden/manifest.json``, compares the rendered rows against the hand-authored
expected sol-fa, and reports pass rate plus coverage metrics (piece count,
distinct feature labels, convention profiles, major/minor split).

Run: ``uv run python scripts/evaluate_solfa.py``

Exit code 0 when every piece matches AND the set meets the 30-piece target;
1 otherwise, so a CI regression fails the build.
"""

from __future__ import annotations

import json
import pathlib
import sys

from music_engine.importers.musicxml import musicxml_to_score
from music_engine.models.score import KeyContext, NormalizedScore
from music_engine.render.text import render_score_text
from music_engine.solfa.convert import ConversionOptions, convert_score
from music_engine.solfa.profiles import ProfileRegistry
from music_engine.theory.keys import tonic_for

ROOT = pathlib.Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "golden"
TARGET_PIECES = 30

# Rows compared: metre/metre-changes headers, key-change markers, the four
# voice rows and any lyric rows. Must stay in sync with test_golden._relevance.
_RELEVANT_PREFIXES = ("metre", "key changes:", "S:", "A:", "T:", "B:", "Sl:", "Al:", "Tl:", "Bl:")


def _relevant(line: str) -> bool:
    return line.startswith(_RELEVANT_PREFIXES)


def _measure_count(score: NormalizedScore) -> int:
    return len(score.measures)


def run_piece(entry: dict) -> tuple[bool, list[str], list[str], int]:
    """(passed, got_rows, want_rows, measure_count) for one manifest entry."""
    xml_path = GOLDEN / entry["musicxml"]
    score, _import_findings = musicxml_to_score(xml_path.read_bytes(), origin=xml_path.name)
    mode = entry["key"][1]
    tonic = tonic_for(entry["key"][0], mode).name()
    context = KeyContext(tonic=tonic, mode=mode, source="user")
    result = convert_score(score, context, entry["profile"], ConversionOptions(ascii_marks=True))
    text, _render_findings = render_score_text(
        score, result, ProfileRegistry().get(entry["profile"]), ascii_mode=True
    )
    got = [line for line in text.splitlines() if _relevant(line)]
    want = (GOLDEN / entry["expected_solfa"]).read_text(encoding="utf-8").splitlines()
    return got == want, got, want, _measure_count(score)


def main() -> int:
    manifest = json.loads((GOLDEN / "manifest.json").read_text(encoding="utf-8"))
    pieces: list[dict] = manifest["pieces"]
    failures: list[str] = []
    features: set[str] = set()
    profiles: dict[str, int] = {}
    modes: dict[str, int] = {}
    measures_total = 0

    print(f"golden benchmark: {len(pieces)} pieces (target {TARGET_PIECES})")
    for entry in pieces:
        features.update(entry.get("features", []))
        profile_id = entry.get("profile", "curwen_la_minor_v1")
        profiles[profile_id] = profiles.get(profile_id, 0) + 1
        mode = entry["key"][1]
        modes[mode] = modes.get(mode, 0) + 1
        try:
            ok, got, want, measures = run_piece(entry)
        except Exception as exc:  # benchmark reports pipeline errors, it does not crash
            failures.append(f"{entry['id']}: pipeline error: {exc}")
            print(f"FAIL {entry['id']}: pipeline error: {exc}")
            continue
        measures_total += measures
        if ok:
            print(f"PASS {entry['id']}")
        else:
            failures.append(f"{entry['id']}\n  want: {want}\n  got:  {got}")
            print(f"FAIL {entry['id']}")

    passed = len(pieces) - len(failures)
    rate = (100.0 * passed / len(pieces)) if pieces else 0.0
    print("---")
    print(f"pieces:   {len(pieces)} (target {TARGET_PIECES})")
    print(f"passed:   {passed}/{len(pieces)} ({rate:.1f}%)")
    print(f"measures: {measures_total} rendered across passing pieces")
    print("modes:    " + ", ".join(f"{k} {v}" for k, v in sorted(modes.items())))
    print("profiles: " + ", ".join(f"{k} ({v})" for k, v in sorted(profiles.items())))
    print(f"features: {len(features)} distinct labels covered")

    if failures:
        print("---")
        print("failures:")
        for failure in failures:
            print(failure)
    if len(pieces) < TARGET_PIECES:
        print(f"benchmark size below target: {len(pieces)} < {TARGET_PIECES}")
        return 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())