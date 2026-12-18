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


def test_where_each_staff_has_its_own_barlines_the_tallest_typed_bars_divide_the_music() -> None:
    from solfa_omr.tonic_layout import Rule, _text_barlines

    def line(baseline: float, notes: list[float], bars: list[float], halves: list[float]) -> TextLine:
        glyphs = [Glyph("d", x, x + 4, baseline, baseline + 6) for x in notes]
        glyphs += [Glyph("|", x, x + 0.8, baseline - 2, baseline + 16) for x in bars]  # the bar lines
        glyphs += [Glyph("|", x, x + 0.8, baseline - 2, baseline + 8) for x in halves]  # half-bar marks
        return TextLine(baseline, sorted(glyphs, key=lambda g: g.x0))

    # A repeat sign stands before the first bar; one voice misses a barline, and one prints a half bar twice.
    lines = [
        line(300, [110, 130, 160, 180], [100, 150, 200], [120, 170]),
        line(250, [110, 130, 160, 180], [100, 200], [120, 170, 172.5]),
        line(200, [110, 130, 160, 180], [100, 150, 200], [120, 170]),
        line(150, [110, 130, 160, 180], [100, 150.5, 200], [120, 170]),
    ]
    lines[0].glyphs.insert(0, Glyph(":", 85, 86, 300, 305))
    cuts = [rule.x for rule in _text_barlines(lines, [Rule(80, 140, 310, False)], 140, 310)]
    assert [round(x) for x in cuts[::2]] == [100, 200] and 150 < cuts[1] < 151.5
    _strip_staff_bars(lines[1])
    assert sum(g.text == "|" for g in lines[1].glyphs) == 2  # the doubled half bar is one mark


def test_a_large_type_keeps_its_wide_letter_gaps_inside_a_syllable() -> None:
    # "mmo bro su": letters up to 1.9 apart, syllables 5.5 or more, in a type 6.4 points high.
    spaced = [("m", 0.0), ("m", 6.0), ("o", 12.4), ("b", 22.4), ("r", 27.7), ("o", 33.2), ("s", 43.7), ("u", 49.4)]
    line = TextLine(100.0, [Glyph(text, x, x + 4.5, 100.0, 106.4) for text, x in spaced], tight=True)
    assert [s.text for s in _syllables(line)] == ["mmo", "bro", "su"]


def test_tone_marks_ligatures_and_commas_in_the_words() -> None:
    glyphs = [("k", 0), ("w", 5), ("⁻", 4), ("a", 10), (",", 15), ("t", 25), ("i", 30)]
    line = TextLine(100.0, [Glyph(text, x, x + 4.5, 100.0, 105.0) for text, x in glyphs], tight=True)
    syllables = _syllables(line)
    assert [s.text for s in syllables] == ["kwā,", "ti"]
    assert syllables[1].syllabic == "single"  # a comma ends the word, so "ti" starts a new one


def test_a_key_written_doh_is_d_without_spaces_is_read() -> None:
    from solfa_omr.tonic_layout import _KEY_LINE

    match = _KEY_LINE.search("DohisD")
    assert match is not None and match.group(1) == "D"


def test_a_dot_with_nothing_after_it_is_half_a_beat_of_rest() -> None:
    from fractions import Fraction

    from solfa_omr.tonic_layout import Token, _pulse_items

    items, problems = _pulse_items([Token("note", "m", 0.0), Token("sub", ".", 5.0)], Fraction(0), Fraction(1))
    assert not problems
    assert [(i.kind, i.start, i.end) for i in items] == [("note", 0, Fraction(1, 2)), ("rest", Fraction(1, 2), 1)]


def test_a_stroke_as_tall_as_the_letters_touching_its_note_is_a_low_octave() -> None:
    # "d .t|:d" with the stroke set as tall as the letters; "d|d" is a half bar set close.
    glyphs = [_glyph("d", 0, 7.5), _glyph(".", 8, 1.2), _glyph("t", 12, 6.4), _glyph("|", 17.5, 7.5),
              _glyph(":", 22, 4.7), _glyph("d", 27, 7.5), _glyph("|", 33.5, 7.5), _glyph("d", 37, 7.5)]
    line = TextLine(100.0, glyphs)
    _strip_staff_bars(line)
    tokens = [(t.kind, t.text, t.rank) for t in _tokens(line.glyphs, [])]
    assert tokens == [("note", "d", 0), ("sub", ".", 0), ("note", "t", -1), ("sep", ":", 0),
                      ("note", "d", 0), ("sep", "|", 0), ("note", "d", 0)]
