"""Compare local Audiveris results with human-verified MusicXML references.

Manifest format is a JSON array of {name, source, reference_musicxml} records.
Paths are relative to the manifest. This measures pitch, onset, and duration
accuracy by SATB role after sequence alignment; it does not certify lyrics or
voice-role inference, which require separate review.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from solfa_omr.recognised import correct_recognised
from solfa_omr.source import recognize_source

from music_engine.importers.musicxml import musicxml_to_score
from music_engine.models.score import NormalizedScore


@dataclass(frozen=True)
class Note:
    pitch: int
    onset: Fraction
    duration: Fraction


def notes_by_role(score: NormalizedScore) -> dict[str, list[Note]]:
    roles: dict[str, str] = {part.part_id: part.voice_role for part in score.parts}
    notes: dict[str, list[Note]] = {}
    for measure in score.measures:
        for event in measure.events:
            if event.kind != "note" or event.pitch is None:
                continue
            role = roles.get(event.part_id, "unknown")
            if role == "unknown":
                role = next((part.label for part in score.parts if part.part_id == event.part_id), role)
            notes.setdefault(role, []).append(
                Note(event.pitch.sounding_midi, Fraction(event.onset), Fraction(event.duration))
            )
    for sequence in notes.values():
        sequence.sort(key=lambda note: (note.onset, note.pitch, note.duration))
    return notes


def align(reference: list[Note], observed: list[Note]) -> tuple[int, int, int, int, int]:
    """Return (pitch-correct, aligned, exact-events, missed, extra) counts."""
    rows, cols = len(reference), len(observed)
    costs = [[0] * (cols + 1) for _ in range(rows + 1)]
    for i in range(rows + 1):
        costs[i][0] = i
    for j in range(cols + 1):
        costs[0][j] = j
    for i in range(1, rows + 1):
        for j in range(1, cols + 1):
            substitution = costs[i - 1][j - 1] + (reference[i - 1].pitch != observed[j - 1].pitch)
            costs[i][j] = min(substitution, costs[i - 1][j] + 1, costs[i][j - 1] + 1)

    correct = aligned = exact = missed = extra = 0
    i, j = rows, cols
    while i or j:
        if i and j:
            same_pitch = reference[i - 1].pitch == observed[j - 1].pitch
            diagonal_cost = costs[i - 1][j - 1] + (not same_pitch)
            if costs[i][j] == diagonal_cost:
                aligned += 1
                if same_pitch:
                    correct += 1
                    if (reference[i - 1].onset, reference[i - 1].duration) == (
                        observed[j - 1].onset,
                        observed[j - 1].duration,
                    ):
                        exact += 1
                i -= 1
                j -= 1
                continue
        if i and costs[i][j] == costs[i - 1][j] + 1:
            missed += 1
            i -= 1
        else:
            extra += 1
            j -= 1
    return correct, aligned, exact, missed, extra


def evaluate_pair(name: str, source: Path, reference_path: Path) -> dict[str, Any]:
    reference_score, _ = musicxml_to_score(reference_path.read_bytes(), origin=reference_path.name)
    pdf = source.read_bytes() if source.suffix.lower() == ".pdf" else None
    recognized_xml, _ = correct_recognised(recognize_source(source.read_bytes(), source.name), pdf)
    recognized_score, _ = musicxml_to_score(recognized_xml, origin=f"Audiveris:{source.name}")
    reference = notes_by_role(reference_score)
    observed = notes_by_role(recognized_score)
    role_results: dict[str, dict[str, int]] = {}
    totals = [0, 0, 0, 0, 0]
    for role in sorted(reference.keys() | observed.keys()):
        counts = align(reference.get(role, []), observed.get(role, []))
        for index, count in enumerate(counts):
            totals[index] += count
        role_results[role] = dict(
            zip(("pitch_correct", "aligned", "exact_events", "missed", "extra"), counts, strict=True)
        )
    correct, aligned, exact, missed, extra = totals
    return {
        "name": name,
        "source": str(source),
        "reference_musicxml": str(reference_path),
        "reference_notes": sum(map(len, reference.values())),
        "recognized_notes": sum(map(len, observed.values())),
        "pitch_accuracy": correct / aligned if aligned else 0.0,
        "reference_note_recall": correct / sum(map(len, reference.values())) if reference else 0.0,
        "exact_event_accuracy": exact / aligned if aligned else 0.0,
        "missed_notes": missed,
        "extra_notes": extra,
        "roles": role_results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="JSON list of source/reference file pairs")
    parser.add_argument("--output", type=Path, help="Write detailed JSON metrics to this path")
    args = parser.parse_args()
    manifest_path = args.manifest.resolve()
    records = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(records, list) or not records:
        parser.error("manifest must be a non-empty JSON array")
    results = []
    for record in records:
        if not isinstance(record, dict) or not all(key in record for key in ("name", "source", "reference_musicxml")):
            parser.error("each record needs name, source, and reference_musicxml")
        source = (manifest_path.parent / record["source"]).resolve()
        reference = (manifest_path.parent / record["reference_musicxml"]).resolve()
        if not source.is_file() or not reference.is_file():
            parser.error(f"sample {record['name']!r} is missing a source or reference file")
        result = evaluate_pair(str(record["name"]), source, reference)
        results.append(result)
        print(
            f"{result['name']}: pitch={result['pitch_accuracy']:.1%}, "
            f"recall={result['reference_note_recall']:.1%}, "
            f"exact-events={result['exact_event_accuracy']:.1%}, "
            f"missed={result['missed_notes']}, extra={result['extra_notes']}"
        )
    report = {"sample_count": len(results), "results": results}
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
