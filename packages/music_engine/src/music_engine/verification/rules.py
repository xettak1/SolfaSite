"""Deterministic structural rules (spec 8.1) shared by the API and CLI."""

from __future__ import annotations

from music_engine.models.findings import VerificationFinding
from music_engine.models.score import NormalizedScore
from music_engine.verification.bars import check_measure_sums, check_ties

_VOICE_RANGES = {
    "S": (60, 81),  # C4..A5
    "A": (53, 74),  # F3..D5
    "T": (48, 69),  # C3..A4
    "B": (40, 60),  # E2..C4
}


def run_all_checks(score: NormalizedScore) -> list[VerificationFinding]:
    findings: list[VerificationFinding] = []
    findings.extend(_check_duplicate_ids(score))
    findings.extend(_check_parts_exist(score))
    findings.extend(_check_roles(score))
    findings.extend(_check_voice_ranges(score))
    findings.extend(check_ties(score))
    findings.extend(check_measure_sums(score))
    return findings


def _check_duplicate_ids(score: NormalizedScore) -> list[VerificationFinding]:
    seen: set[str] = set()
    dupes: list[str] = []
    for measure in score.measures:
        for event in measure.events:
            if event.event_id in seen:
                dupes.append(event.event_id)
            seen.add(event.event_id)
    if dupes:
        return [
            VerificationFinding(
                code="E_DUPLICATE_EVENT_IDS",
                severity="error",
                message=f"duplicate event ids: {dupes[:10]}",
                affected=dupes[:10],
                origin="deterministic",
            )
        ]
    return []


def _check_parts_exist(score: NormalizedScore) -> list[VerificationFinding]:
    part_ids = {p.part_id for p in score.parts}
    orphans = sorted(
        {
            e.part_id
            for m in score.measures
            for e in m.events
            if e.part_id not in part_ids
        }
    )
    if orphans:
        return [
            VerificationFinding(
                code="E_EVENT_UNKNOWN_PART",
                severity="error",
                message=f"events reference parts that do not exist: {orphans}",
                affected=orphans,
                origin="deterministic",
            )
        ]
    return []


def _check_roles(score: NormalizedScore) -> list[VerificationFinding]:
    roles = {p.voice_role for p in score.parts}
    missing = [r for r in ("S", "A", "T", "B") if r not in roles]
    if score.parts and missing:
        return [
            VerificationFinding(
                code="R_MISSING_ROLES",
                severity="review",
                message=f"voice roles not assigned yet: {missing}; confirm in the UI.",
                affected=missing,
                origin="deterministic",
            )
        ]
    return []


def _check_voice_ranges(score: NormalizedScore) -> list[VerificationFinding]:
    role_by_part = {p.part_id: p.voice_role for p in score.parts}
    findings: list[VerificationFinding] = []
    for measure in score.measures:
        for event in measure.events:
            role = role_by_part.get(event.part_id)
            if role not in _VOICE_RANGES or event.pitch is None:
                continue
            low, high = _VOICE_RANGES[role]
            sounding = event.pitch.sounding_midi
            if sounding < low or sounding > high:
                findings.append(
                    VerificationFinding(
                        code="R_VOICE_RANGE",
                        severity="review",
                        message=(
                            f"event {event.event_id!r}: {event.pitch.step}"
                            f"{event.pitch.alter:+d}{event.pitch.octave} is outside the "
                            f"typical {role} range; an octave may have been misread."
                        ),
                        affected=[event.event_id],
                        origin="deterministic",
                    )
                )
    return findings
