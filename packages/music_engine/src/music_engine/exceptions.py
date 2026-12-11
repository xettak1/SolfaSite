"""The engine raises loud, contextual exceptions. No silent fallbacks."""


class MusicEngineError(Exception):
    """Base class for all music_engine errors."""


class ImportError_(MusicEngineError):
    """Raised when an input file cannot be imported. Carries context (location, reason)."""


class ProfileError(MusicEngineError):
    """Raised when a convention profile is missing or invalid."""


class UnsupportedTheoryError(MusicEngineError):
    """Raised for music theory the engine cannot support deterministically.

    The message identifies what is unsupported and, where possible, which
    score location triggered it.
    """


class ConversionError(MusicEngineError):
    """Raised when a score cannot be converted (e.g. ambiguous tonic with no user choice)."""


class EditError(MusicEngineError):
    """Raised when a requested score edit (meter override, note/measure operation)
    cannot be applied. The message names the operation and the offending id."""
