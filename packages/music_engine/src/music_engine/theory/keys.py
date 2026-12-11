"""Key-signature and spelling helpers. Pure functions, no I/O."""

from __future__ import annotations

from dataclasses import dataclass

from music_engine.exceptions import MusicEngineError

STEPS: tuple[str, ...] = ("C", "D", "E", "F", "G", "A", "B")
STEP_TO_SEMITONE: dict[str, int] = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}

SHARP_ORDER: tuple[str, ...] = ("F", "C", "G", "D", "A", "E", "B")
FLAT_ORDER: tuple[str, ...] = ("B", "E", "A", "D", "G", "C", "F")

# Major tonic (letter, alter) for each number of fifths, indexed from -7..7.
_MAJOR_TONICS: dict[int, tuple[str, int]] = {
    -7: ("C", -1),
    -6: ("G", -1),
    -5: ("D", -1),
    -4: ("A", -1),
    -3: ("E", -1),
    -2: ("B", -1),
    -1: ("F", 0),
    0: ("C", 0),
    1: ("G", 0),
    2: ("D", 0),
    3: ("A", 0),
    4: ("E", 0),
    5: ("B", 0),
    6: ("F", 1),
    7: ("C", 1),
}


@dataclass(frozen=True)
class TonicPitch:
    letter: str
    alter: int

    @property
    def pc(self) -> int:
        return (STEP_TO_SEMITONE[self.letter] + self.alter) % 12

    @property
    def letter_index(self) -> int:
        return STEPS.index(self.letter)

    def name(self) -> str:
        suffix = "#" * self.alter if self.alter > 0 else "b" * (-self.alter)
        return f"{self.letter}{suffix}"


def transpose_tonic(tonic: TonicPitch, steps: int, semitones: int) -> TonicPitch:
    """The note `steps` letter names and `semitones` semitones away, correctly spelled.

    Relative keys: the doh of A minor is transpose_tonic(A, 2, 3) = C, and of
    G minor is B flat (not B); the la of doh E is transpose_tonic(E, -2, -3) = C#.
    """
    letter = STEPS[(tonic.letter_index + steps) % 7]
    target = (tonic.pc + semitones) % 12
    alter = (target - STEP_TO_SEMITONE[letter] + 6) % 12 - 6
    return TonicPitch(letter, alter)


def parse_tonic(text: str) -> TonicPitch:
    """Parse a tonic string like "C", "F#" or "Bb" (ASCII b = flat, # = sharp)."""
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("empty tonic")
    letter = cleaned[0].upper()
    if letter not in STEPS:
        raise ValueError(f"tonic must start with a natural letter name: {text!r}")
    suffix = cleaned[1:].lower().replace("♭", "b").replace("♯", "#")
    alter: int
    if suffix in ("", ""):
        alter = 0
    elif set(suffix) == {"#"}:
        alter = len(suffix)
    elif set(suffix) == {"b"}:
        alter = -len(suffix)
    else:
        raise ValueError(f"unrecognised tonic accidental suffix: {text!r}")
    if abs(alter) > 2:
        raise ValueError(f"tonic accidental too far from natural: {text!r}")
    return TonicPitch(letter=letter, alter=alter)


def signature_alter(step: str, fifths: int) -> int:
    """The alteration the key signature prescribes for a natural step name."""
    if fifths > 0:
        return 1 if step in SHARP_ORDER[:fifths] else 0
    if fifths < 0:
        return -1 if step in FLAT_ORDER[:-fifths] else 0
    return 0


def major_tonic_of_fifths(fifths: int) -> TonicPitch:
    try:
        letter, alter = _MAJOR_TONICS[fifths]
    except KeyError as exc:
        raise ValueError(f"fifths out of range: {fifths}") from exc
    return TonicPitch(letter=letter, alter=alter)


def minor_tonic_of_fifths(fifths: int) -> TonicPitch:
    """The relative-minor tonic: two letters below the major tonic.

    The accidental is recomputed so the pitch class sits a minor third below
    the major tonic (Eb major -> C minor, not 'Cb' minor).
    """
    major = major_tonic_of_fifths(fifths)
    letter = STEPS[(STEPS.index(major.letter) - 2) % 7]
    needed_pc = (major.pc - 3) % 12
    raw = (needed_pc - STEP_TO_SEMITONE[letter]) % 12
    alter = raw if raw <= 2 else raw - 12
    if not -2 <= alter <= 2:
        raise MusicEngineError(f"no spellable minor tonic for fifths {fifths}")
    return TonicPitch(letter=letter, alter=alter)


def tonic_for(fifths: int, mode: str) -> TonicPitch:
    """Resolve the key tonic for a signature under 'major' or 'minor' mode."""
    if mode == "major":
        return major_tonic_of_fifths(fifths)
    if mode == "minor":
        return minor_tonic_of_fifths(fifths)
    raise MusicEngineError(f"unsupported mode: {mode!r}")
