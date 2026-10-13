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
