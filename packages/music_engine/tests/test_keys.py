from __future__ import annotations

import pytest

from music_engine.exceptions import MusicEngineError
from music_engine.theory.keys import (
    major_tonic_of_fifths,
    minor_tonic_of_fifths,
    parse_tonic,
    signature_alter,
    tonic_for,
)


def test_signature_alter():
    assert signature_alter("F", 1) == 1
    assert signature_alter("C", 1) == 0
    assert signature_alter("B", -1) == -1
    assert signature_alter("E", 2) == 0
    assert signature_alter("F", 0) == 0


def test_tonics_by_fifths():
    assert major_tonic_of_fifths(0).name() == "C"
    assert major_tonic_of_fifths(1).name() == "G"
    assert major_tonic_of_fifths(-1).name() == "F"
    assert major_tonic_of_fifths(6).name() == "F#"
    assert minor_tonic_of_fifths(0).name() == "A"
    assert minor_tonic_of_fifths(2).name() == "B"
    assert tonic_for(1, "minor").name() == "E"


def test_parse_tonic():
    assert parse_tonic("C").name() == "C"
    assert parse_tonic("f#").alter == 1
    assert parse_tonic("Bb").alter == -1
    with pytest.raises(ValueError):
        parse_tonic("X")
    assert parse_tonic("C##").alter == 2  # a double-sharp tonic is accepted; C### is not
    with pytest.raises(ValueError):
        parse_tonic("C###")


def test_unsupported_mode_fails_loud():
    with pytest.raises(MusicEngineError):
        tonic_for(0, "dorian")


@pytest.mark.parametrize(
    "minor_tonic, doh",
    [("A", "C"), ("E", "G"), ("B", "D"), ("F#", "A"), ("C#", "E"), ("G#", "B"),
     ("D", "F"), ("G", "Bb"), ("C", "Eb"), ("F", "Ab"), ("Bb", "Db"), ("Eb", "Gb")],
)
def test_relative_major_doh_is_spelled_from_the_pitch(minor_tonic: str, doh: str) -> None:
    from music_engine.theory.keys import transpose_tonic

    assert transpose_tonic(parse_tonic(minor_tonic), 2, 3).name() == doh
    assert transpose_tonic(parse_tonic(doh), -2, -3).name() == minor_tonic
