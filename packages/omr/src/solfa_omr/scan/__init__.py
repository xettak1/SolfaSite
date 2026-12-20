"""Read printed tonic sol-fa from pictures: scanned book pages and straight photos.

``page`` finds the lines of music, the bars and the slurs on a page; ``letters`` reads
the sol-fa in each bar; ``rows`` finds the words between and under the voices and ``words``
reads them; ``reader`` puts the pages together as one song. It all runs on the processor
with two small networks of our own, trained on made-up print and on a few hand-checked
lines of printed hymn books: ``letters.npz`` for sol-fa, and ``words.npz``, which knows the
Ghanaian letters. Handwriting is not covered.
"""

from solfa_omr.scan.reader import parse_scan, parse_solfa_sheet

__all__ = ["parse_scan", "parse_solfa_sheet"]
