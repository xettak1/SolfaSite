"""Checks for the paired-score OMR evaluation metrics."""

from fractions import Fraction

from scripts.evaluate_omr import Note, align


def test_alignment_counts_correct_notes_and_insertions() -> None:
    reference = [Note(60, Fraction(0), Fraction(1)), Note(62, Fraction(1), Fraction(1))]
    observed = [
        Note(60, Fraction(0), Fraction(1)),
        Note(61, Fraction(1, 2), Fraction(1, 2)),
        Note(62, Fraction(1), Fraction(1)),
    ]
    assert align(reference, observed) == (2, 2, 2, 0, 1)


def test_alignment_separates_pitch_and_timing_errors() -> None:
    reference = [Note(60, Fraction(0), Fraction(1)), Note(62, Fraction(1), Fraction(1))]
    observed = [Note(60, Fraction(0), Fraction(1, 2)), Note(63, Fraction(1), Fraction(1))]
    assert align(reference, observed) == (1, 2, 0, 0, 0)


def test_alignment_counts_deleted_reference_notes() -> None:
    reference = [Note(60, Fraction(0), Fraction(1)), Note(62, Fraction(1), Fraction(1))]
    assert align(reference, [reference[0]]) == (1, 1, 1, 1, 0)
