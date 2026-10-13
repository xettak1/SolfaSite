"""Octave marking relative to the "doh closest to middle C" reference.

Setting (provisional, Appendix E Q4): the unmarked octave contains the doh
nearest to middle C. A tie in distance resolves upward (the higher pitch) by
default; this is configurable via profiles in principle but fixed here for M2.
"""

from __future__ import annotations

MIDDLE_C_MIDI = 60


def doh_reference_midi(doh_pc: int, tie_resolves: str = "upward") -> int:
    """MIDI pitch of the doh (given pitch class) nearest to middle C (C4 = 60)."""
    if not 0 <= doh_pc < 12:
        raise ValueError(f"pitch class out of range: {doh_pc}")
    best: int | None = None
    best_dist = -1
    for octave in range(0, 10):
        midi = (octave + 1) * 12 + doh_pc
        dist = abs(midi - MIDDLE_C_MIDI)
        if best is None or dist < best_dist:
            best, best_dist = midi, dist
        elif dist == best_dist:
            # Equidistant candidates are exactly one octave apart; pick per policy.
            if tie_resolves == "upward":
                best = max(best, midi)
            elif tie_resolves == "downward":
                best = min(best, midi)
            else:
                raise ValueError(f"unsupported tie resolution {tie_resolves!r}")
    assert best is not None
    return best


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
