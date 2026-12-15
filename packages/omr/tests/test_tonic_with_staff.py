"""Sol-fa printed with the staff: strokes for octaves, typed barlines, tight words."""

from __future__ import annotations

from solfa_omr.tonic_layout import Glyph, TextLine, _strip_staff_bars, _syllables, _text_lines, _tokens


def _glyph(text: str, x: float, height: float, bottom: float = 100.0) -> Glyph:
    return Glyph(text, x, x + (1.0 if text in "|:" else 5.0), bottom, bottom + height)


def test_a_short_stroke_after_a_note_is_a_low_octave_and_the_tall_one_a_barline() -> None:
    glyphs = [
        _glyph("|", 0, 19, 96), _glyph("s", 5, 5.7), _glyph("|", 11, 4.8, 99), _glyph(":", 14, 5.7),
        _glyph("d", 20, 8.3), _glyph("|", 27, 10.9, 98), _glyph("m", 31, 5.5), _glyph(":", 37, 5.7),
        _glyph("|", 39, 4.8, 99), _glyph("-", 42, 0.9, 102.4), _glyph("t", 48, 7.2), _glyph("l", 53, 8.3),
    ]
    line = _text_lines(glyphs)[0]
    _strip_staff_bars(line)
    tokens = [(t.kind, t.text, t.rank) for t in _tokens(line.glyphs, [])]
    assert tokens == [
        ("note", "s", -1), ("sep", ":", 0), ("note", "d", 0), ("sep", "|", 0),
        ("note", "m", -1), ("sep", ":", 0), ("hold", "-", 0), ("note", "t", -1),
    ]


def test_words_under_a_staff_split_at_small_gaps() -> None:
    letters = [("M", 0.0), ("o", 5.0), ("m", 11.5), ("b", 16.5), ("e", 21.5), ("t", 28.0), ("s", 33.0), ("O", 40.0)]
    line = TextLine(100.0, [Glyph(text, x, x + 4.5, 100.0, 105.0) for text, x in letters], tight=True)
    assert [s.text for s in _syllables(line)] == ["Mo", "mbe", "ts", "O"]
