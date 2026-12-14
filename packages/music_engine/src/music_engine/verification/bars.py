"""Exact-rhythm verification: measure sums, part alignment, tie balance."""

from __future__ import annotations

from fractions import Fraction

from music_engine.models.findings import VerificationFinding
from music_engine.models.score import Measure, NormalizedScore


def _silence(measure: Measure, part_id: str, length: Fraction) -> Fraction:
    """How much of the bar neither sounds nor rests in this part.

    A part may be written as several voices taking turns, and two voices on one
    staff often share a single printed rest. Neither is a fault.
    """
    staff, split, _ = part_id.rpartition("-")
    shares = split and "-staff" in staff
    spans = sorted(
        (event.onset_f - measure.start_offset_f, event.onset_f - measure.start_offset_f + event.duration_f)
        for event in measure.events
        if event.part_id == part_id
        or (shares and event.kind == "rest" and event.part_id.rpartition("-")[0] == staff)
    )
    silent = now = Fraction(0)
    for start, end in spans:
        silent += max(Fraction(0), min(start, length) - now)
        now = max(now, min(end, length))
    return silent + length - now


def check_measure_sums(score: NormalizedScore) -> list[VerificationFinding]:
    """No voice may exceed the time signature, and no part may leave a gap in a bar.

    Pickup and final incomplete bars are allowed to be shorter (warning at
    most); exceeding the time signature is an error. Chord members sharing an
    onset are counted once.
    """
    findings: list[VerificationFinding] = []
    part_count = len(score.parts)
    for measure in score.measures:
        length = measure.total_length_f
        if length is None:
            continue
        by_stream: dict[tuple[str, str | None], Fraction] = {}
        seen_pairs: set[tuple[tuple[str, str | None], str]] = set()
        for event in measure.events:
            stream = (event.part_id, event.voice_id)
            key = (stream, str(event.onset_f))
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            by_stream[stream] = by_stream.get(stream, Fraction(0)) + event.duration_f
        for stream, total in sorted(by_stream.items(), key=lambda item: (item[0][0], item[0][1] or "")):
            part_id, voice = stream
            label = f"{part_id}(voice {voice})" if voice else part_id
            if total > length:
                findings.append(
                    VerificationFinding(
                        code="E_MEASURE_OVERFULL",
                        severity="error",
                        message=(
                            f"measure {measure.measure_id!r}: {label} holds {total} "
                            f"quarters but the bar is {length} quarters"
                        ),
                        affected=[measure.measure_id, part_id],
                        origin="deterministic",
                    )
                )
        if measure.is_pickup:
            continue  # anacrusis is expected to be short
        for part_id in sorted({event.part_id for event in measure.events}):
            total = length - _silence(measure, part_id, length)
            if total < length:
                is_last = measure is score.measures[-1]
                if is_last:
                    findings.append(
                        VerificationFinding(
                            code="W_FINAL_BAR_SHORT",
                            severity="warning",
                            message=(
                                f"final measure {measure.measure_id!r}: {part_id} sums to "
                                f"{total} of {length} quarters"
                            ),
                            affected=[measure.measure_id, part_id],
                            origin="deterministic",
                        )
                    )
                else:
                    findings.append(
                        VerificationFinding(
                            code="W_MEASURE_UNDERFULL",
                            severity="warning",
                            message=(
                                f"measure {measure.measure_id!r}: {part_id} sums to "
                                f"{total} of {length} quarters"
                            ),
                            affected=[measure.measure_id, part_id],
                            origin="deterministic",
                        )
                    )
        expected_streams = (
            len({(e.part_id, e.voice_id) for e in score.measures[0].events}) if score.measures else part_count
        )  # informational only in M2
        _ = expected_streams
    return findings


def check_ties(score: NormalizedScore) -> list[VerificationFinding]:
    """Every tie 'start' needs a matching 'stop' in the same part."""
    findings: list[VerificationFinding] = []
    open_ties: dict[str, list[tuple[str, str]]] = {}
    for measure in score.measures:
        for event in measure.events:
            if event.tie in ("start", "continue"):
                open_ties.setdefault(event.part_id, []).append(
                    (event.event_id, measure.measure_id)
                )
            if event.tie in ("stop", "continue"):
                queue = open_ties.get(event.part_id, [])
                if not queue:
                    findings.append(
                        VerificationFinding(
                            code="W_TIE_ORPHAN_STOP",
                            severity="warning",
                            message=(
                                f"event {event.event_id!r} (measure {measure.measure_id!r}) "
                                f"stops a tie that never started in part {event.part_id!r}"
                            ),
                            affected=[event.event_id],
                            origin="deterministic",
                        )
                    )
                else:
                    queue.pop(0)
    for part_id, remaining in open_ties.items():
        if remaining:
            findings.append(
                VerificationFinding(
                    code="W_TIE_UNCLOSED",
                    severity="warning",
                    message=(
                        f"part {part_id!r} starts ties that never stop: "
                        + ", ".join(f"{eid} (bar {mid})" for eid, mid in remaining)
                    ),
                    affected=[part_id],
                    origin="deterministic",
                )
            )
    return findings
