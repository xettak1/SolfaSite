from __future__ import annotations

import pytest

from music_engine.exceptions import ProfileError
from music_engine.solfa.profiles import ProfileRegistry


def test_bundled_profiles_load():
    registry = ProfileRegistry()
    assert "curwen_la_minor_v1" in registry.ids()
    assert "movable_do_doh_minor_v1" in registry.ids()


def test_la_minor_default_values():
    profile = ProfileRegistry().get("curwen_la_minor_v1")
    assert profile.minor_basis == "la"
    # Curwen spellings: doh ray me fah soh lah te; de re fe se le / ra ma ba lo ta.
    assert profile.diatonic_syllable(0, minor=False) == "doh"
    assert profile.diatonic_letter(4) == "s"
    assert profile.raise_table["3"] == "fe"
    assert profile.raise_table["4"] == "se"
    assert profile.lower_table["4"] == "ba"
    assert profile.lower_table["6"] == "ta"


def test_doh_minor_tables():
    profile = ProfileRegistry().get("movable_do_doh_minor_v1")
    assert profile.minor_basis == "doh"
    assert profile.diatonic_syllable(2, minor=True) == "me"
    assert profile.diatonic_syllable(5, minor=True) == "le"


def test_unknown_profile_raises():
    with pytest.raises(ProfileError):
        ProfileRegistry().get("nope_v0")


def test_invalid_profile_is_rejected():
    registry = ProfileRegistry()
    base = registry.get("curwen_la_minor_v1").model_dump()
    base["id"] = "broken_v1"
    base["raise_table"] = dict(base["raise_table"])
    base["lower_table"] = dict(base["lower_table"])
    base["raise_table"]["3"] = "se"  # collide with the lower table
    with pytest.raises(ProfileError):
        registry.register(base, origin="test")


def test_unsupported_octave_reference_rejected():
    registry = ProfileRegistry()
    base = registry.get("curwen_la_minor_v1").model_dump()
    base["id"] = "broken_oct_v1"
    base["octave_reference"] = "tonic_e4"
    with pytest.raises(ProfileError):
        registry.register(base, origin="test")
