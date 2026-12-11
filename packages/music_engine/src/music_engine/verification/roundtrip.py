"""Round-trip verification: rebuild pitches from the sol-fa output.

Independent of the forward conversion path: given the stored SolfaResult
(syllable/letter + octave marker), the key context and the profile, it
recomputes letter, alter and sounding octave and compares them with the
source score exactly (spec 8.1 'round trip').
"""

from __future__ import annotations

from typing import Literal, cast

from music_engine.exceptions import MusicEngineError
from music_engine.models.findings import VerificationFinding
from music_engine.models.score import NormalizedScore, WrittenPitch, format_fraction
from music_engine.models.solfa import ConversionResult, SolfaResult
from music_engine.solfa.octave import doh_reference_for, lower_staff_part_ids
from music_engine.solfa.profiles import DEFAULT_PROFILE_ID, ConventionProfile, ProfileRegistry
from music_engine.theory.keys import (
    STEPS,
    TonicPitch,
    major_tonic_of_fifths,
    signature_alter,
    tonic_for,
)

_PC: dict[str, int] = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}

_MARK_VALUES: dict[str, int] = {"₁": 1, "₂": 2, "₃": 3, "¹": 1, "²": 2, "³": 3}


def _marker_rank(marker: str) -> int:
    """Octave *count* from a marker (always positive or zero).

    The sign comes from result.octave_direction, applied by result_to_pitch.
    """
    if not marker:
        return 0
    if all(ch in _MARK_VALUES for ch in marker):
        return sum(_MARK_VALUES[ch] for ch in marker)
    if set(marker) == {"'"}:
        return len(marker)
    if set(marker) == {","}:
        return len(marker)
    return 0


def _doh_for_mode(
    fifths: int, mode: str, profile: ConventionProfile
) -> TonicPitch:
    if profile.minor_basis == "la":
        return major_tonic_of_fifths(fifths)
    return tonic_for(fifths, mode)


def _chromatic_name(
    profile: ConventionProfile, minor: bool, offset: int, diff: int
) -> str | None:
    if diff > 0:
        if minor:
            override = profile.minor_raise_overrides.get(str(offset))
            if override:
                return override
        return profile.raise_table.get(str(offset))
    if minor:
        override = profile.minor_lower_overrides.get(str(offset))
        if override:
            return override
    return profile.lower_table.get(str(offset))


def _name_index(
    name: str, profile: ConventionProfile, minor: bool
) -> tuple[int, int] | None:
    """(offset, alteration diff) for a syllable letter or full name, or None."""
    letters = [profile.diatonic_letter(i) for i in range(7)]
    syllables: list[str] = list(profile.syllables) if not minor else list(profile.minor_syllables)
    if name in letters:
        return letters.index(name), 0
    if name in syllables:
        return syllables.index(name), 0
    for offset in range(7):
        for diff in (1, -1):
            if _chromatic_name(profile, minor, offset, diff) == name:
                return offset, diff
    return None


def result_to_pitch(
    result: SolfaResult,
    fifths: int,
    mode: str,
    profile: ConventionProfile,
    lower_staff: bool = False,
) -> WrittenPitch | None:
    """Rebuild the written pitch implied by a SolfaResult (None if unresolvable)."""
    name = result.letter or result.syllable
    if not name:
        return None
    minor = mode == "minor"
    doh = _doh_for_mode(fifths, mode, profile)
    resolved = _name_index(name, profile, minor)
    parallel_major: tuple[str, int] | None = None
    if (
        resolved is None
        and minor
        and profile.minor_basis == "doh"
        and name in profile.syllables
    ):
        # Doh-based minor, harmonic/melodic form: la/ti are the parallel-major
        # diatonic names for the raised 6th/7th (D12/Q3). Their alter comes from
        # the parallel-major signature, not the minor one.
        offset = profile.syllables.index(name)
        letter = STEPS[(doh.letter_index + offset) % 7]
        parallel_major = (letter, signature_alter(letter, fifths + 3))
    if parallel_major is not None:
        letter, alter = parallel_major
    elif resolved is None:
        return None
    else:
        offset, diff = resolved
        letter = STEPS[(doh.letter_index + offset) % 7]
        alter = signature_alter(letter, fifths) + diff

    rank = _marker_rank(result.octave_marker)
    if result.octave_direction not in ("", "below", "above"):
        return None
    if rank and result.octave_direction == "below":
        rank = -rank
    ref = doh_reference_for(doh.pc, profile.octave_reference, profile.octave_tie_resolves, lower_staff)
    window_start = ref + 12 * rank

    pc = (_PC[letter] + alter) % 12
    octave: int | None = None
    for candidate in range(-2, 12):
        midi = (candidate + 1) * 12 + pc
        if window_start <= midi < window_start + 12:
            octave = candidate
            break
    if octave is None:
        return None
    return WrittenPitch(
        step=cast(Literal["C", "D", "E", "F", "G", "A", "B"], letter),
        alter=alter,
        octave=octave,
    )


def _active_fifths_by_event(score: NormalizedScore, first_fifths: int) -> dict[str, int]:
    """event_id -> key-signature fifths in effect for that event's measure."""
    mapping: dict[str, int] = {}
    current = first_fifths
    for measure in score.measures:
        if measure.key_signature is not None:
            current = measure.key_signature.fifths
        for event in measure.events:
            mapping[event.event_id] = current
    return mapping


def roundtrip_check(
    score: NormalizedScore,
    conversion: ConversionResult,
    fifths: int,
    mode: str,
    profile_id: str = DEFAULT_PROFILE_ID,
) -> list[VerificationFinding]:
    """Every converted note must rebuild to exactly the source written pitch."""
    findings: list[VerificationFinding] = []
    try:
        profile = ProfileRegistry().get(profile_id)
    except MusicEngineError:
        return [
            VerificationFinding(
                code="E_PROFILE_MISSING_RT",
                severity="error",
                message=f"profile {profile_id!r} not available for round-trip verification",
                origin="deterministic",
            )
        ]
    events_by_id = {e.event_id: e for m in score.measures for e in m.events}
    fifths_by_event = _active_fifths_by_event(score, fifths)
    lower_parts = lower_staff_part_ids(score.parts)
    for result in conversion.results:
        event = events_by_id.get(result.event_id)
        if event is None or event.kind == "rest" or event.pitch is None:
            continue
        rebuilt = result_to_pitch(
            result,
            fifths_by_event.get(result.event_id, fifths),
            mode,
            profile,
            event.part_id in lower_parts,
        )
        pitch = event.pitch
        if rebuilt is None:
            findings.append(
                VerificationFinding(
                    code="E_ROUNDTRIP_UNRESOLVED",
                    severity="error",
                    message=(
                        f"event {event.event_id!r}: sol-fa {result.letter or result.syllable!r} "
                        "does not resolve back to a pitch"
                    ),
                    affected=[event.event_id],
                    origin="deterministic",
                )
            )
            continue
        if (
            rebuilt.step != pitch.step
            or rebuilt.alter != pitch.alter
            or rebuilt.sounding_midi != pitch.sounding_midi
        ):
            findings.append(
                VerificationFinding(
                    code="E_ROUNDTRIP_MISMATCH",
                    severity="error",
                    message=(
                        f"event {event.event_id!r}: source {pitch.step}"
                        f"{pitch.alter:+d}{pitch.octave} (sounding {pitch.sounding_midi}) "
                        f"but sol-fa resolves to {rebuilt.step}{rebuilt.alter:+d}"
                        f"{rebuilt.octave} (sounding {rebuilt.sounding_midi})"
                    ),
                    affected=[event.event_id],
                    origin="deterministic",
                )
            )
    return findings


def measure_onsets(score: NormalizedScore) -> dict[str, str]:
    """Helper for tests: measure id -> start offset string."""
    return {m.measure_id: format_fraction(m.start_offset_f) for m in score.measures}
