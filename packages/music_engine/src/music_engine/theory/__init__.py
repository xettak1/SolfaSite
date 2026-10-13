"""Pure-logic and key-signature helpers."""

from music_engine.theory.keys import (
    FLAT_ORDER,
    SHARP_ORDER,
    TonicPitch,
    major_tonic_of_fifths,
    minor_tonic_of_fifths,
    parse_tonic,
    signature_alter,
    tonic_for,
)

__all__ = [
    "FLAT_ORDER",
    "SHARP_ORDER",
    "TonicPitch",
    "major_tonic_of_fifths",
    "minor_tonic_of_fifths",
    "parse_tonic",
    "signature_alter",
    "tonic_for",
]
