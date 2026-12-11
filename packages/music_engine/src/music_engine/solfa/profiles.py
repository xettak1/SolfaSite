"""Convention profile loading.

Profiles are data (JSON files in ``music_engine/conventions/``). Syllable
names, chromatic tables, octave style and rhythm punctuation are never
hard-coded in the engine; every score revision records the profile id and
version it used.
"""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

from pydantic import BaseModel, Field, model_validator

from music_engine.exceptions import ProfileError

PROFILES_PACKAGE = "music_engine.conventions"
DEFAULT_PROFILE_ID = "curwen_la_minor_v1"
SUPPORTED_OCTAVE_REFERENCES = {"nearest_middle_c", "per_staff"}


class ConventionProfile(BaseModel):
    schema_version: str
    id: str
    version: int
    description: str = ""
    minor_basis: str  # "la" or "doh"
    letters: list[str] = Field(min_length=7, max_length=7)
    syllables: list[str] = Field(min_length=7, max_length=7)
    minor_syllables: list[str] = Field(min_length=7, max_length=7)
    raise_table: dict[str, str | None]
    lower_table: dict[str, str | None]
    minor_raise_overrides: dict[str, str] = Field(default_factory=dict)
    minor_lower_overrides: dict[str, str] = Field(default_factory=dict)
    octave_reference: str
    octave_tie_resolves: str = "upward"
    beat_separator: str
    half_beat_separator: str
    quarter_beat_separator: str = ","
    hold_symbol: str
    rest_symbol: str = ""
    bar_symbol: str = "|"
    secondary_accent_symbol: str = "!"
    use_secondary_accent: bool = False

    @model_validator(mode="after")
    def _validate(self) -> ConventionProfile:
        if self.octave_reference not in SUPPORTED_OCTAVE_REFERENCES:
            raise ValueError(
                f"unsupported octave_reference {self.octave_reference!r} in profile {self.id!r}; "
                f"supported: {sorted(SUPPORTED_OCTAVE_REFERENCES)}"
            )
        if self.minor_basis not in {"la", "doh"}:
            raise ValueError(f"unsupported minor_basis {self.minor_basis!r} in profile {self.id!r}")
        # Diatonic tables must not repeat within themselves; doh-based minor
        # legitimately shares me/le/te between minor_syllables and the lower table.
        if len(set(self.syllables)) != 7 or len(set(self.minor_syllables)) != 7:
            raise ValueError(f"profile {self.id!r} has duplicate diatonic syllable names")
        names: list[str] = []
        for v in [self.raise_table, self.lower_table]:
            names.extend(x for x in v.values() if x)
        names.extend(self.minor_raise_overrides.values())
        names.extend(self.minor_lower_overrides.values())
        dupes = {n for n in names if names.count(n) > 1}
        if dupes:
            raise ValueError(f"profile {self.id!r} reuses chromatic names: {sorted(dupes)}")
        return self

    def diatonic_syllable(self, degree_index: int, minor: bool) -> str:
        table = self.minor_syllables if minor else self.syllables
        return table[degree_index]

    def diatonic_letter(self, degree_index: int) -> str:
        return self.letters[degree_index]


def _load_profile_from_dict(data: dict[str, Any], origin: str) -> ConventionProfile:
    # Accept JSON key names used in the files.
    data = dict(data)
    data.setdefault("raise_table", data.pop("raise", None))
    data.setdefault("lower_table", data.pop("lower", None))
    if "raise_table" not in data or data["raise_table"] is None:
        raise ProfileError(f"profile file {origin!r} is missing the 'raise' table")
    if "lower_table" not in data or data["lower_table"] is None:
        raise ProfileError(f"profile file {origin!r} is missing the 'lower' table")
    try:
        return ConventionProfile.model_validate(data)
    except Exception as exc:  # pydantic ValidationError -> loud ProfileError
        raise ProfileError(f"invalid convention profile in {origin!r}: {exc}") from exc


class ProfileRegistry:
    """Loads and caches convention profiles. Sync, deterministic, no network."""

    def __init__(self) -> None:
        self._profiles: dict[str, ConventionProfile] = {}
        self.reload_bundled()

    def reload_bundled(self) -> None:
        self._profiles.clear()
        pkg = resources.files(PROFILES_PACKAGE)
        for entry in pkg.iterdir():
            name = entry.name
            if name.startswith("__") or not name.endswith(".json"):
                continue
            try:
                data = json.loads(entry.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ProfileError(f"cannot read bundled profile {name!r}: {exc}") from exc
            profile = _load_profile_from_dict(data, name)
            self._profiles[profile.id] = profile

    def register(self, data: dict[str, Any], origin: str = "<dict>") -> ConventionProfile:
        profile = _load_profile_from_dict(data, origin)
        self._profiles[profile.id] = profile
        return profile

    def get(self, profile_id: str) -> ConventionProfile:
        try:
            return self._profiles[profile_id]
        except KeyError as exc:
            raise ProfileError(
                f"unknown convention profile {profile_id!r}; "
                f"available: {sorted(self._profiles)}"
            ) from exc

    def ids(self) -> list[str]:
        return sorted(self._profiles)
