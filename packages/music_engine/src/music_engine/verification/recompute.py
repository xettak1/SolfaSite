"""Independent recomputation verifier (spec M3 item 7).

A second, deliberately separate implementation of the conversion algorithm:
instead of reusing ``solfa.convert`` it derives every expected syllable from
an explicit scale-interval table (major/minor scale semitone steps), computes
degrees and chromatic colours from first principles, and compares the outcome
with the :class:`~music_engine.models.solfa.SolfaResult` objects produced by
the forward converter. Any disagreement is a finding - the converter and the
verifier must never silently diverge.
"""

from __future__ import annotations

from music_engine.models.findings import VerificationFinding
from music_engine.models.score import NormalizedScore
from music_engine.models.solfa import ConversionResult
from music_engine.solfa.octave import doh_reference_for, lower_staff_part_ids, octave_rank
from music_engine.solfa.profiles import (
    DEFAULT_PROFILE_ID,
    ConventionProfile,
    ProfileRegistry,
)
from music_engine.theory.keys import (
    STEP_TO_SEMITONE,
    STEPS,
    TonicPitch,
    major_tonic_of_fifths,
    tonic_for,
)

# Semitone steps of the diatonic scales, indexed by degree offset from doh.
_MAJOR_STEPS = (0, 2, 4, 5, 7, 9, 11)
_NATURAL_MINOR_STEPS = (0, 2, 3, 5, 7, 8, 10)


def _doh(fifths: int, mode: str, profile: ConventionProfile) -> TonicPitch:
    if profile.minor_basis == "la":
        return major_tonic_of_fifths(fifths)
    return tonic_for(fifths, mode)


def _scale_steps(mode: str, minor_basis: str) -> tuple[int, ...]:
    """Semitone offsets from the doh for each of the seven scale degrees."""
    if mode == "major" or minor_basis == "la":
        return _MAJOR_STEPS
    return _NATURAL_MINOR_STEPS


def _expected_note(
    step: str,
    alter: int,
    doh: TonicPitch,
    scale_steps: tuple[int, ...],
    profile: ConventionProfile,
    minor: bool,
) -> tuple[str | None, str | None, int, str]:
    """(letter, syllable, diff, trace) for one written pitch, independently."""
    offset = (STEPS.index(step) - doh.letter_index) % 7
    letter_pc = STEP_TO_SEMITONE[step]
    raw = (doh.pc + scale_steps[offset] - letter_pc) % 12
    expected_alter: int | None
    if raw <= 2:
        expected_alter = raw
    elif raw >= 10:
        expected_alter = raw - 12
    else:
        expected_alter = None  # spelled letter cannot sit near this scale degree
    if expected_alter is None:
        return None, None, 3, "letter cannot be spelled against this scale degree"
    diff = alter - expected_alter
    if diff == 0:
        return (
            profile.diatonic_letter(offset),
            profile.diatonic_syllable(offset, minor),
            0,
            f"diatonic degree {offset + 1}",
        )
    if abs(diff) >= 2:
        return None, None, diff, f"double alteration ({diff:+d})"
    if diff > 0:
        override = profile.minor_raise_overrides.get(str(offset)) if minor else None
        if override:
            return override, override, diff, "minor raised colour"
        name = profile.raise_table.get(str(offset))
        if name is None and profile.minor_basis == "doh" and offset in (5, 6):
            # Harmonic/melodic minor: raised 6th/7th of a doh-based minor
            # key are the parallel-major diatonic tones (D12/Q3).
            name = profile.syllables[offset]
            return name, name, diff, "parallel-major tone (harmonic/melodic minor)"
        if name is None:
            return None, None, diff, "no conventional raised name"
        return name, name, diff, "raised colour"
    override = profile.minor_lower_overrides.get(str(offset)) if minor else None
    if override:
        return override, override, diff, "minor lowered colour"
    name = profile.lower_table.get(str(offset))
    if name is None:
        return None, None, diff, "no conventional lowered name"
    return name, name, diff, "lowered colour"


def recompute_check(
    score: NormalizedScore,
    conversion: ConversionResult,
    fifths: int,
    mode: str,
    profile_id: str = DEFAULT_PROFILE_ID,
) -> list[VerificationFinding]:
    """Recompute every result from raw pitch + key; report any divergence."""
    findings: list[VerificationFinding] = []
    profile = ProfileRegistry().get(profile_id)
    results_by_id = {r.event_id: r for r in conversion.results}
    minor = mode == "minor"
    scale_steps = _scale_steps(mode, profile.minor_basis)
    lower_parts = lower_staff_part_ids(score.parts)

    current_fifths = fifths
    for measure in score.measures:
        if measure.key_signature is not None:
            current_fifths = measure.key_signature.fifths
        doh = _doh(current_fifths, mode, profile)
        for event in measure.events:
            if event.kind != "note" or event.pitch is None:
                continue
            result = results_by_id.get(event.event_id)
            if result is None:
                findings.append(
                    VerificationFinding(
                        code="E_RECOMPUTE_MISSING",
                        severity="error",
                        message=(
                            f"event {event.event_id!r} has no conversion result "
                            "to compare against"
                        ),
                        affected=[event.event_id],
                        origin="deterministic",
                    )
                )
                continue
            letter, syllable, diff, _trace = _expected_note(
                event.pitch.step, event.pitch.alter, doh, scale_steps, profile, minor
            )
            got_name = result.letter or result.syllable
            offset = (STEPS.index(event.pitch.step) - doh.letter_index) % 7
            fallback_names = {
                f"{profile.diatonic_syllable(offset, minor)}{arrow}" for arrow in ("^", "v")
            }
            agrees = got_name in {letter, syllable} or (
                syllable is None and got_name in fallback_names
            )
            if not agrees:
                findings.append(
                    VerificationFinding(
                        code="E_RECOMPUTE_MISMATCH",
                        severity="error",
                        message=(
                            f"event {event.event_id!r}: forward converter gave "
                            f"{got_name!r} but independent recomputation gives "
                            f"{syllable!r} ({letter!r})"
                        ),
                        affected=[event.event_id],
                        origin="deterministic",
                    )
                )
            if result.chromatic_alteration != diff:
                findings.append(
                    VerificationFinding(
                        code="E_RECOMPUTE_ALTERATION",
                        severity="error",
                        message=(
                            f"event {event.event_id!r}: converter recorded alteration "
                            f"{result.chromatic_alteration:+d} but recomputation "
                            f"gives {diff:+d}"
                        ),
                        affected=[event.event_id],
                        origin="deterministic",
                    )
                )
            rank = octave_rank(
                event.pitch.sounding_midi,
                doh_reference_for(
                    doh.pc,
                    profile.octave_reference,
                    profile.octave_tie_resolves,
                    event.part_id in lower_parts,
                ),
            )
            got_rank = _marker_rank(result.octave_marker)
            if result.octave_direction == "below":
                got_rank = -got_rank
            if got_rank != rank:
                findings.append(
                    VerificationFinding(
                        code="E_RECOMPUTE_OCTAVE",
                        severity="error",
                        message=(
                            f"event {event.event_id!r}: converter octave rank "
                            f"{got_rank:+d} but recomputation gives {rank:+d}"
                        ),
                        affected=[event.event_id],
                        origin="deterministic",
                    )
                )
    return findings


_MARK_VALUES: dict[str, int] = {"₁": 1, "₂": 2, "₃": 3, "¹": 1, "²": 2, "³": 3}


def _marker_rank(marker: str) -> int:
    if not marker:
        return 0
    if all(ch in _MARK_VALUES for ch in marker):
        return sum(_MARK_VALUES[ch] for ch in marker)
    if set(marker) == {"'"} or set(marker) == {","}:
        return len(marker)
    return 0