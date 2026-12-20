"""The words of a scanned sheet: rows of print read by a small network that knows the
Ghanaian letters, taken apart into syllables with their places."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

import cv2
import numpy as np

from solfa_omr.scan.letters import PAD, run_network
from solfa_omr.scan.page import VOICE_GAP, Page, System
from solfa_omr.scan.rows import Where, WordRow, word_rows
from solfa_omr.tonic_layout import Syllable

LETTERS = " abcdefghijklmnopqrstuvwxyzɛɔŋABCDEFGHIJKLMNOPQRSTUVWXYZƐƆ0123456789-.,;:!?'()"
_DIGITS = [LETTERS.index(digit) + 1 for digit in "0123456789"]
_INK = 150  # darker than this is ink
_GAP = 10  # so many white columns part two words; letters of one stand closer
_SURE = 0.75  # a row read less certainly than this is dirt, a line of notes, or too faint to use
_NEXT_VERSE = 1.45 * VOICE_GAP  # rows further apart than this are not verses of one line of music
_REFERENCE = re.compile(r"\d\s*[:.]\s*\d|^\W*\d+\s*[.,]|\bD[o0]h\b|\bKey\b")  # "Mat. 2:1", "2. Yesu", "Doh = G"


@dataclass
class ReadRow:
    where: Where
    syllables: list[Syllable]  # with their places on the page
    confidence: float
    text: str
    level: float


@lru_cache(maxsize=1)
def _weights() -> list[np.ndarray]:
    with np.load(Path(__file__).with_name("words.npz")) as stored:
        return [stored[name].astype(np.float32) for name in stored.files]


def _letters(chances: np.ndarray) -> tuple[str, list[int], float]:
    """The likeliest text of a row, the column each letter was seen at, and how certain it is."""
    best = chances.argmax(1)
    text, columns, sure = "", [], []
    for column, number in enumerate(best):
        if number and (column == 0 or number != best[column - 1]):
            text += LETTERS[number - 1]
            columns.append(column)
            sure.append(float(chances[column, number]))
        elif number:
            sure[-1] = max(sure[-1], float(chances[column, number]))
    heard = [chance for letter, chance in zip(text, sure, strict=True) if letter not in " -"]
    return text, columns, float(np.mean(heard)) if heard else 0.0


def _settled(strip: np.ndarray, text: str, columns: list[int]) -> tuple[str, list[int]]:
    """The text with the hyphens and wide gaps that the network passed over, as the ink shows them."""
    ink = (strip < _INK).astype(np.uint8)
    white = ink.sum(0) == 0
    _, _, boxes, middles = cv2.connectedComponentsWithStats(ink)
    # A hyphen is a short level mark, half as high as a small letter.
    hyphens = [
        float(middles[n][0]) for n in range(1, len(boxes))
        if 5 <= boxes[n][2] <= 24 and boxes[n][3] <= 6 and boxes[n][2] >= 1.5 * boxes[n][3]
        and 19 <= middles[n][1] <= 30
    ]
    said, places = "", []
    letters = [number for number, letter in enumerate(text) if letter not in " -"]
    for number, after in zip(letters, [*letters[1:], None], strict=True):
        said += text[number]
        places.append(columns[number])
        start = max(2 * (columns[number] - PAD), 0)
        end = max(2 * (columns[after] - PAD) + 2, 0) if after is not None else start + 60
        between = text[number + 1 : after]
        hyphen = next((x for x in hyphens if start < x < end), None)
        run = longest = 0
        for blank in white[start:end]:
            run = run + 1 if blank else 0
            longest = max(longest, run)
        if "-" in between or hyphen is not None:
            said += "-"
            places.append(columns[number])
        elif after is not None and (between or longest >= _GAP):
            said += " "
            places.append(columns[number])
    return said, places


def syllables_of(text: str, places: list[float], *, centred: bool = False) -> list[Syllable]:
    """A row of words -> its syllables: those of one word are joined by a hyphen. Each stands
    where its first letter does, or when ``centred`` its middle."""
    pieces: list[tuple[str, float, bool]] = []  # text, place, joined to the one before
    piece, place, last, joined = "", 0.0, 0.0, False
    for letter, x in [*zip(text, places, strict=True), (" ", 0.0)]:
        if letter not in " -":
            if not any(c.isalpha() for c in piece):
                place = x
            last = x if letter.isalpha() else last
            piece += letter
            continue
        if any(c.isalpha() for c in piece):
            pieces.append((piece, (place + last) / 2 if centred else place, joined))
            joined = False
        elif piece and pieces:  # a comma that stands apart from its word
            pieces[-1] = (pieces[-1][0] + piece, *pieces[-1][1:])
        piece = ""
        joined = joined or (letter == "-" and bool(pieces))
    syllables = []
    for number, (said, x, before) in enumerate(pieces):
        after = pieces[number + 1][2] if number + 1 < len(pieces) else joined
        syllabic: Literal["single", "begin", "middle", "end"] = (
            "middle" if before and after else "end" if before else "begin" if after else "single"
        )
        syllables.append(Syllable(said, x, syllabic))
    return syllables


def _is_words(row: ReadRow) -> bool:
    """Not a line of notes taken for a row, a reference to a text, or a heading."""
    if row.confidence < _SURE or not row.syllables or _REFERENCE.search(row.text):
        return False
    if len(row.syllables) >= 3 and sum(len(s.text) == 1 and s.text in "drmfslt" for s in row.syllables) * 2 > len(
        row.syllables
    ):
        return False
    letters = [c for c in row.text if c.isalpha()]
    return len(letters) >= 4 and sum(c.isupper() for c in letters) < 0.6 * len(letters)


def read_words(page: Page, system: System, below: System | None) -> list[ReadRow]:
    """The words of one line of music, from the top row down."""
    return read_rows(word_rows(page, system, below))


def read_rows(rows: list[WordRow], *, staff: bool = False) -> list[ReadRow]:
    """The rows that are words. Under the music, only rows set close under each other are
    kept: further down stand the verses, a text or the next heading. Under a ``staff`` a row
    may be notes hanging low, with the words below it."""
    if not rows:
        return []
    chances = run_network([row.strip for row in rows], _weights())
    found: list[ReadRow] = []
    last_level = None if staff else 0.0
    for row, chance in zip(rows, chances, strict=True):
        text, _, _ = _letters(chance)
        if _REFERENCE.search(text):
            if row.where == "under":
                break
            continue
        # These are sung, so what looks like a digit is a letter: "1" an l, "0" an o.
        sung = chance.copy()
        sung[:, _DIGITS] = 0
        text, columns, confidence = _letters(sung)
        text, columns = _settled(row.strip, text, columns)
        places = [row.place(column) for column in columns]
        read = ReadRow(row.where, syllables_of(text, places, centred=staff), confidence, text, row.level)
        far = last_level is not None and row.level - last_level > _NEXT_VERSE
        if not _is_words(read) or (row.where == "under" and far):
            if row.where == "under" and (far or not staff):
                break
            continue
        if row.where == "under":
            last_level = row.level
        found.append(read)
    return found
