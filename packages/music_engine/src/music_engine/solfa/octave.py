"""Octave marking relative to the "doh closest to middle C" reference.

Setting (provisional, Appendix E Q4): the unmarked octave contains the doh
nearest to middle C. A tie in distance resolves upward (the higher pitch) by
default; this is configurable via profiles in principle but fixed here for M2.
"""

from __future__ import annotations

from collections.abc import Iterable

from music_engine.models.score import Part

MIDDLE_C_MIDI = 60


def doh_reference_midi(doh_pc: int, tie_resolves: str = "upward") -> int:
    """MIDI pitch of the doh (given pitch class) nearest to middle C (C4 = 60)."""
    if not 0 <= doh_pc < 12:
        raise ValueError(f"pitch class out of range: {doh_pc}")
    if tie_resolves not in ("upward", "downward"):
        raise ValueError(f"unsupported tie resolution {tie_resolves!r}")
    best: int | None = None
    best_dist = -1
    for octave in range(0, 10):
        midi = (octave + 1) * 12 + doh_pc
        dist = abs(midi - MIDDLE_C_MIDI)
        if best is None or dist < best_dist:
            best, best_dist = midi, dist
        elif dist == best_dist:
            # Equidistant candidates are exactly one octave apart; pick per policy.
            best = max(best, midi) if tie_resolves == "upward" else min(best, midi)
    assert best is not None
    return best


# Voices sung from the bass staff. Under the "per_staff" octave reference the
# treble voices' unmarked doh is the one in the octave that starts at middle C
# (C4..B4) and tenor and bass use the doh an octave below (C3..B3), as printed
# SATB sol-fa does: with doh B flat, soprano d is B flat 4 and bass d is B flat 3.
LOWER_STAFF_ROLES = frozenset({"T", "B"})


def part_is_lower_staff(voice_role: str, clef: str = "") -> bool:
    """True for tenor/bass, or, when the role is unknown, a bass-clef or octave-down treble part."""
    if voice_role in LOWER_STAFF_ROLES:
        return True
    if voice_role in ("S", "A"):
        return False
    return clef.startswith("F") or "oct -1" in clef


def lower_staff_part_ids(parts: Iterable[Part]) -> frozenset[str]:
    """part_ids of the parts written relative to the bass-staff doh."""
    return frozenset(part.part_id for part in parts if part_is_lower_staff(part.voice_role, part.clef))


def doh_reference_for(doh_pc: int, octave_reference: str, tie_resolves: str, lower_staff: bool) -> int:
    """MIDI pitch of the unmarked doh for a voice under the given profile setting."""
    if octave_reference == "per_staff":
        return MIDDLE_C_MIDI + doh_pc - (12 if lower_staff else 0)
    return doh_reference_midi(doh_pc, tie_resolves)


def octave_rank(sounding_midi: int, reference_midi: int) -> int:
    """-1 and below = octave(s) below the reference, 0 = the reference octave."""
    # Python floor division already gives the wanted rank for negative values:
    # ((57 - 60) // 12) == -1.
    return (sounding_midi - reference_midi) // 12


def marker_for_rank(rank: int, ascii_mode: bool) -> str:
    """The mark appended after a syllable/letter for the given octave rank."""
    if rank > 0:
        if ascii_mode:
            return "'" * rank
        supers = "¹²³"
        return supers[rank - 1] if rank <= 3 else "'" * rank
    if rank < 0:
        count = -rank
        if ascii_mode:
            return "," * count
        subs = "₁₂₃"
        return subs[count - 1] if count <= 3 else "," * count
    return ""
