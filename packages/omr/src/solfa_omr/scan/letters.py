"""The small network that reads one voice of one bar, and the choice of a reading the
four voices agree on."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

# "1" and "2" are one and two octaves down, "^" one up; "/" is the half-bar stroke.
LETTERS = "drmfsltea12^:/.,-"
_INDEX = {letter: number + 1 for number, letter in enumerate(LETTERS)}  # 0 is "nothing here"
HEIGHT = 48
PAD = 5  # empty columns before the strip; one column is two pixels
_WINDOW = tuple(range(-7, 7))
_NEAR = (-6, -4, -2, 0, 2, 4, 6)
_FAR = (-3, 0, 3)
_NOTES = "drmfslt"
_CHROMATIC = {"d": "e", "r": "ea", "m": "a", "f": "e", "s": "e", "l": "ea", "t": "a"}
_SEPARATORS = ":/.,"
NOTE = r"[drmfslt][ea]?[12^]?"
_ONE_DOT = 0.1  # how far one mark alone speaks against ":", whose other dot may be worn away
_HEARD = 0.3  # the least say the ink has, however sure the network is
_AHEAD = 28  # pixels
_WHITE = 225
_MOST_LOST = 16.0  # how much less likely (in logs, over four voices) a shorter bar may be
_BEAT = re.compile(r"^(|X|X\.|\.X|X\.X|X\.,X|X,X\.X|X\.X,X|X,X\.X,X|\.,X|\.X,X|,X\.X)$")


@dataclass(frozen=True)
class Reading:
    text: str
    confidence: float
    columns: tuple[int, ...] = ()  # where on the strip each letter of ``text`` was seen


@lru_cache(maxsize=1)
def _weights() -> list[np.ndarray]:
    with np.load(Path(__file__).with_name("letters.npz")) as stored:
        return [stored[name].astype(np.float32) for name in stored.files]


def _shifted(x: np.ndarray, by: int) -> np.ndarray:
    out = np.zeros_like(x)
    if by > 0:
        out[:, :-by] = x[:, by:]
    elif by < 0:
        out[:, -by:] = x[:, :by]
    else:
        out[:] = x
    return out


def run_network(strips: list[np.ndarray], layers: list[np.ndarray]) -> list[np.ndarray]:
    """Per strip (grey, 0 black to 255 white): the chance of each letter at each column."""
    columns = max(strip.shape[1] for strip in strips) // 2 + 2 * PAD
    x = np.zeros((len(strips), columns, HEIGHT), np.float32)
    lengths = []
    for number, strip in enumerate(strips):
        ink = 1 - strip.astype(np.float32) / 255
        ink = ink[:, : ink.shape[1] // 2 * 2]
        ink = (ink[:, ::2] + ink[:, 1::2]) / 2
        x[number, PAD : PAD + ink.shape[1]] = ink.T
        lengths.append(min(columns, ink.shape[1] + 2 * PAD))
    for step, reach in enumerate((_WINDOW, _NEAR, _FAR)):
        seen = np.concatenate([_shifted(x, by) for by in reach], axis=2)
        x = np.maximum(seen @ layers[2 * step] + layers[2 * step + 1], 0)
    score = x @ layers[6] + layers[7]
    score = np.exp(score - score.max(2, keepdims=True)).astype(np.float64)
    score /= score.sum(2, keepdims=True)
    return [score[number, : lengths[number]] for number in range(len(strips))]


def _probabilities(strips: list[np.ndarray]) -> list[np.ndarray]:
    """Per strip of one voice of a bar: columns x letters."""
    return [_dotted(strip, score) for strip, score in zip(strips, run_network(strips, _weights()), strict=True)]


def _dotted(strip: np.ndarray, score: np.ndarray) -> np.ndarray:
    """The chances of "." and ":" weighed by the ink: one mark there, or two over each other.
    The network tells them by the width of the gaps too, and calls many a "." a ":" where short
    notes stand wide apart. It names a mark as it comes near, so the mark stands a little ahead."""
    point, colon = _INDEX["."], _INDEX[":"]
    count, _, boxes, middles = cv2.connectedComponentsWithStats((strip < 150).astype(np.uint8))
    dots = [
        middles[n] for n in range(1, count)
        if 2 <= boxes[n][2] <= 8 and 2 <= boxes[n][3] <= 9 and boxes[n][4] >= 5 and 7 < middles[n][1] < 36
    ]
    score = score.copy()

    def alone(across: float, low: float) -> bool:
        """No trace of a second dot over this one."""
        over = strip[max(int(low) - 17, 0) : int(low) - 7, max(int(across) - 4, 0) : int(across) + 5]
        return low >= 20 and over.min() >= _WHITE

    for column in np.nonzero(score[:, point] + score[:, colon] > 0.02)[0]:
        x = 2 * (column - PAD) + 1
        ahead = [at for at, _ in dots if -6 <= at - x <= _AHEAD]
        if not ahead:
            continue
        stack = [y for at, y in dots if abs(at - min(ahead)) <= 5]
        pair = 8 <= max(stack) - min(stack) <= 18
        if not pair and not alone(min(ahead), max(stack)):
            continue  # one dot of ":" is worn faint, so the ink does not say
        both = score[column, point] + score[column, colon]
        weight = np.maximum(score[column, [point, colon]], _HEARD * both)
        weight *= (_ONE_DOT, 1.0) if pair else (1.0, _ONE_DOT)
        score[column, [point, colon]] = both * weight / weight.sum()

    # A "-" is wide and stands at the middle of the letters: where the network is unsure, a round
    # mark at their feet is a dot.
    dash = _INDEX["-"]
    marks = [(middles[n], boxes[n][2], boxes[n][3]) for n in range(1, count) if boxes[n][4] >= 5]
    for column in np.nonzero(score[:, dash] > 0.02)[0]:
        x = 2 * (column - PAD) + 1
        under = [(y, wide, high) for (at, y), wide, high in marks if abs(at - x) <= 8 + wide / 2]
        unsure = score[column, dash] < 0.9
        if x < -2 or (unsure and under and all(y >= 22 and wide <= high + 1 and high <= 9 for y, wide, high in under)):
            score[column, 0] += 0.95 * score[column, dash]
            score[column, dash] *= 0.05
    return score


def _may_follow(before: str, letter: str) -> bool:
    if letter in _NOTES + "-":
        return before == "" or before in _SEPARATORS
    if letter in "ea":
        return before != "" and letter in _CHROMATIC.get(before, "")
    if letter in "12^":
        return before != "" and before in _NOTES + "ea"
    if letter == ".":
        return before not in (".", ",")
    if letter == ",":
        return before not in (",", ":", "/", "")
    return True


_NEXT = {before: frozenset(c for c in LETTERS if _may_follow(before, c)) for before in ["", *LETTERS]}


def _possible(text: str) -> bool:
    return bool(text) and all(_BEAT.match(re.sub(NOTE + "|-", "X", beat)) for beat in re.split("[:/]", text))


def _candidates(
    columns: np.ndarray, most: int | None = None, width: int = 14, keep: int = 24
) -> list[tuple[str, float]]:
    """The likeliest texts that are possible sol-fa (with at most ``most`` beat marks), by a beam search."""
    if len(columns) >= 260:
        width = 8
    beam: dict[str, tuple[float, float]] = {"": (1.0, 0.0)}  # text -> ends on nothing, ends on its letter
    for chance in columns:
        if chance[0] > 0.9995:
            beam = {text: ((blank + letter) * chance[0], 0.0) for text, (blank, letter) in beam.items()}
            continue
        likely = [c for c in LETTERS if chance[_INDEX[c]] > 1e-4]
        grown: dict[str, tuple[float, float]] = {}
        for text, (blank, letter) in beam.items():
            last = text[-1:]
            full = most is not None and len(beats(text)) >= most
            was = grown.get(text, (0.0, 0.0))
            grown[text] = (
                was[0] + (blank + letter) * chance[0], was[1] + (letter * chance[_INDEX[last]] if last else 0.0)
            )
            for c in likely:
                if c in _NEXT[last] and not (full and c in ":/"):
                    was = grown.get(text + c, (0.0, 0.0))
                    grown[text + c] = (was[0], was[1] + chance[_INDEX[c]] * (blank if c == last else blank + letter))
        beam = dict(sorted(grown.items(), key=lambda item: -sum(item[1]))[:width])
    ranked = sorted(beam.items(), key=lambda item: -sum(item[1]))[:keep]
    return [(text, sum(chance)) for text, chance in ranked if _possible(text)]


def _places(columns: np.ndarray, text: str) -> tuple[int, ...]:
    """The column each letter of ``text`` stands at, by the best path through the strip."""
    states = [0]
    for letter in text:
        states += [_INDEX[letter], 0]
    chance = np.log(columns[:, states] + 1e-12)
    count, size = chance.shape
    best = np.full(size, -np.inf)
    best[:2] = chance[0, :2]
    came = np.zeros((count, size), int)
    for t in range(1, count):
        options = np.stack([best, np.r_[-np.inf, best[:-1]], np.r_[-np.inf, -np.inf, best[:-2]]])
        for s in range(size):  # only over a gap, and never between two like letters
            if s < 2 or states[s] == 0 or states[s] == states[s - 2]:
                options[2, s] = -np.inf
        came[t] = options.argmax(0)
        best = options.max(0) + chance[t]
    state = size - 1 if best[-1] >= best[-2] else size - 2
    seen: list[list[int]] = [[] for _ in text]
    for t in range(count - 1, -1, -1):
        if state % 2:
            seen[state // 2].append(t)
        state -= came[t, state]
    return tuple(sum(at) // len(at) if at else 0 for at in seen)


def beats(text: str) -> str:
    """The beat marks of a bar alone: every voice of a bar has the same."""
    return re.sub(r"[^:/]", "", text)


def _read_bar(voices: list[np.ndarray], found: list[list[tuple[str, float]]]) -> list[Reading]:
    """Four voices of one bar, read on the pattern of beats they support together."""
    patterns = {beats(text) for candidates in found for text, _ in candidates}
    if not patterns:
        return [Reading("", 0.0)] * len(voices)
    support = {
        pattern: sum(
            np.log(max((chance for text, chance in candidates if beats(text) == pattern), default=0.0) + 1e-5)
            for candidates in found
        )
        for pattern in sorted(patterns)
    }
    chosen = max(support, key=lambda pattern: support[pattern])
    readings = []
    for columns, candidates in zip(voices, found, strict=True):
        fitting = [c for c in candidates if beats(c[0]) == chosen] or candidates
        if not fitting:
            readings.append(Reading("", 0.0))
            continue
        total = sum(chance for _, chance in candidates)
        text, chance = fitting[0]
        confidence = float(chance / max(total, 1e-9)) * min(1.0, total**0.25)
        readings.append(Reading(text, confidence, _places(columns, text)))
    return readings


def _shortened(voices: list[np.ndarray], readings: list[Reading], most: int) -> list[Reading]:
    """A bar read again with at most ``most`` beat marks: a faint "." looks like ":". Where the
    ink clearly says otherwise (a page may hold tunes in two times) the first reading stays."""
    found = [_candidates(columns, most) for columns in voices]
    if not all(found):
        return readings
    free = [max((chance for _, chance in _candidates(columns)), default=0.0) for columns in voices]
    lost = sum(np.log(was + 1e-12) - np.log(now[0][1] + 1e-12) for was, now in zip(free, found, strict=True))
    dropped = max(len(beats(reading.text)) for reading in readings) - most
    if lost > _MOST_LOST * max(dropped, 1):
        return readings
    again = _read_bar(voices, found)
    # The ink said something else first, so a voice that had to change is never called certain.
    return [
        new if new.text == old.text else replace(new, confidence=min(new.confidence, 0.5))
        for old, new in zip(readings, again, strict=True)
    ]


def usual_beats(lines: list[list[list[Reading]]]) -> int | None:
    """How many beat marks most bars of a page have, when the page says so clearly."""
    lengths = Counter(len(beats(bar[0].text)) for bars in lines for bar in bars)
    usual, count = lengths.most_common(1)[0] if lengths else (0, 0)
    return usual if count >= 4 and 5 * count >= 2 * sum(lengths.values()) else None


def read_page(lines: list[list[list[np.ndarray]]], usual: int | None = None) -> list[list[list[Reading]]]:
    """The lines of music of one page, each as bars of four voice strips -> their readings.
    ``usual`` is the number of beat marks in a bar, when the rest of the page has told it."""
    voices = []
    for bars in lines:
        columns = _probabilities([strip for bar in bars for strip in bar])
        voices += [columns[at : at + 4] for at in range(0, len(columns), 4)]
    read = [_read_bar(bar, [_candidates(columns) for columns in bar]) for bar in voices]

    def longest(at: int) -> int:
        return max(len(beats(reading.text)) for reading in read[at])

    if usual is None:
        usual = usual_beats([read])
    if usual is not None:  # else the page does not say how long its bars are
        for at in range(len(read)):
            if longest(at) > usual:
                read[at] = _shortened(voices[at], read[at], usual)
        # A bar cut in two by the end of a line or a double line: its halves make one full bar,
        # so when they are too long together the less certain one is read again.
        for at in range(len(read) - 1):
            halves = (longest(at), longest(at + 1))
            if max(halves) < usual < sum(halves) + 1:
                side = min((0, 1), key=lambda s: sum(reading.confidence for reading in read[at + s]))
                read[at + side] = _shortened(voices[at + side], read[at + side], usual - 1 - halves[1 - side])
    rest = iter(read)
    return [[next(rest) for _ in bars] for bars in lines]
