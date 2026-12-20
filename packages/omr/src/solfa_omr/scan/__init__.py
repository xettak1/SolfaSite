"""Read printed tonic sol-fa from pictures: scanned book pages and straight photos.

``page`` finds the lines of music, the bars and the slurs on a page; ``letters`` reads
the sol-fa in each bar; ``reader`` puts the pages together as one song. It all runs on
the processor with a small network of our own (``letters.npz``), trained on made-up
bars and on a few hand-checked lines of printed hymn books. Handwriting is not covered.
"""

from solfa_omr.scan.reader import parse_scan, parse_solfa_sheet

__all__ = ["parse_scan", "parse_solfa_sheet"]
