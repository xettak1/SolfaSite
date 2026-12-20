"""What a sheet shows: staff notation, tonic sol-fa, or both.

A staff is five thin lines with equal gaps. Looked at down a column of the picture that holds for
a page that leans or curls too, so photos need no straightening. Sol-fa is found by its text in a
typed PDF, and by its rows of four voices between bar lines in a picture.
"""

from __future__ import annotations

import io
import re
from typing import Literal

import numpy as np

from solfa_omr.tonic_layout import _page_glyphs, _text_lines, is_notation_line

Notation = Literal["staff", "solfa", "both"]

_WIDE = 1600  # pixels a page is looked at in
_PAGES = 3  # a cover page may come first
_COLUMNS = 240  # columns looked down
_STAFF = 0.2  # the share of columns that cross a staff on a page of staff notation
_SOLFA_LINES = 4  # typed lines of sol-fa that make a sheet of it: one line of music in four voices
_BARS = 6  # bars between bar lines that make a picture a sheet of sol-fa


def staff_share(grey: np.ndarray) -> float:
    """The share of the page's columns that run over five thin lines with equal gaps."""
    import cv2

    from solfa_omr.scan.page import resized

    small = resized(grey, _WIDE)
    ink = small < 0.82 * cv2.GaussianBlur(small, (0, 0), 25)  # the shade of a photo taken out
    edge = _WIDE // 12
    crossed = 0
    for column in np.linspace(edge, _WIDE - edge, _COLUMNS).astype(int):
        steps = np.flatnonzero(np.diff(np.concatenate(([0], ink[:, column].astype(np.int8), [0]))))
        starts, ends = steps[::2], steps[1::2]
        if len(starts) < 5:
            continue
        thin = (ends - starts) <= 6
        pitch = np.diff((starts + ends) / 2)
        for first in range(len(starts) - 4):
            gaps = pitch[first : first + 4]
            even = 7 <= gaps.mean() <= 34 and np.ptp(gaps) <= max(2.0, 0.16 * gaps.mean())
            if even and thin[first : first + 5].all():
                crossed += 1
                break
    return crossed / _COLUMNS


def _sings(text: str) -> bool:
    """A typed line of sol-fa; a music font's letters ("l" for its bar lines) use only a few."""
    return is_notation_line(text) and len(set(re.findall(r"[drmfslt]", text))) >= 3


def detect_notation(data: bytes, *, is_pdf: bool) -> Notation | None:
    """What the first pages show, or nothing when it is not clear: then the user is asked."""
    if not is_pdf:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(data)) as image:
            pictures = [np.asarray(ImageOps.exif_transpose(image).convert("L"))]
        staff, sol_fa = staff_share(pictures[0]) >= _STAFF, 0
    else:
        import pypdfium2 as pdfium

        pictures, staff, sol_fa = [], False, 0
        document = pdfium.PdfDocument(data)
        try:
            for number in range(min(len(document), _PAGES)):
                page = document[number]
                grey = np.asarray(page.render(scale=_WIDE / page.get_size()[0]).to_pil().convert("L"))
                staff = staff or staff_share(grey) >= _STAFF
                if page.get_textpage().count_chars() < 60:
                    pictures.append(grey)
                else:
                    sol_fa += sum(_sings(line.notation()) for line in _text_lines(_page_glyphs(page)))
        finally:
            document.close()
    if sol_fa >= _SOLFA_LINES:
        return "both" if staff else "solfa"
    if staff:  # before the pictures: a decorated cover can look like rows and bars
        return "staff"
    from solfa_omr.scan.page import bars_at_a_glance

    return "solfa" if any(bars_at_a_glance(grey) >= _BARS for grey in pictures) else None
