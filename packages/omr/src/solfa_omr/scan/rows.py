"""Where the rows of words stand on a page: under a line of music, or between its voices."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import cv2
import numpy as np

from solfa_omr.scan.letters import HEIGHT, PAD
from solfa_omr.scan.page import VOICE_GAP, Page, System

_SCALE = HEIGHT / VOICE_GAP
_FOOT = 33 / _SCALE  # how far the letters' feet stand under the top of a strip
_LETTERS = 4  # a row has at least so many letters
_TILTS = np.arange(-24, 25, 3.0)  # how far a row may drift from the music, from one side to the other
_MOST_ROWS = 6

Where = Literal["top", "middle", "low", "under"]
_BETWEEN: tuple[Where, Where, Where] = ("top", "middle", "low")  # under soprano, under alto, under tenor


@dataclass
class WordRow:
    where: Where
    strip: np.ndarray  # grey, 0 black to 255 white, with the feet of the letters on one level
    left: float  # where the strip begins on the page
    level: float  # how far under the voice above it the row stands

    def place(self, column: int) -> float:
        """The place across the page of a column of the strip."""
        return self.left + (2 * (column - PAD) + 1) / _SCALE


def _voice_level(system: System, voice: int, across: np.ndarray) -> np.ndarray:
    """The height of a voice's baseline at every place across the page."""
    middles = [(bar.left + bar.right) / 2 for bar in system.bars]
    level = np.interp(across, middles, [bar.baselines[voice] for bar in system.bars])
    first, last = system.bars[0], system.bars[-1]
    level = np.where(across < middles[0], first.baselines[voice] + first.slope * (across - middles[0]), level)
    return np.where(across > middles[-1], last.baselines[voice] + last.slope * (across - middles[-1]), level)


def _row(feet: np.ndarray, across: np.ndarray, low: float, high: float) -> tuple[float, np.ndarray] | None:
    """The first level, between ``low`` and ``high``, that a row of letters stands on:
    ``feet`` are (across, down). Gives the level in the middle, and at each place ``across``."""
    inside = feet[(feet[:, 1] > low - 14) & (feet[:, 1] < high + 14)]
    if len(inside) < _LETTERS:
        return None
    middle, reach = (across[0] + across[-1]) / 2, (across[-1] - across[0]) / 2
    at = (inside[:, 0] - middle) / reach
    levels = np.arange(low, high + 1, 2.0)
    off = np.abs(inside[:, 1][:, None, None] - levels[None, :, None] - _TILTS[None, None, :] / 2 * at[:, None, None])
    votes = np.exp(-((off / 4) ** 2)).sum(0) - 0.02 * np.abs(_TILTS)[None]
    best = votes.max(1)
    if best.max() < _LETTERS - 0.5:
        return None
    # The first good row from the top, not the fullest: the lines of a verse below may be longer.
    good = np.nonzero(best > max(0.45 * best.max(), _LETTERS - 0.5))[0]
    near = good[levels[good] < levels[good[0]] + 18]
    level = int(near[best[near].argmax()])
    curve = levels[level] + _TILTS[votes[level].argmax()] / 2 * at
    weights = np.zeros(3)
    for width in (12, 9, 7):
        close = np.abs(inside[:, 1] - curve) < width
        if close.sum() < _LETTERS:
            return None
        # A row may bend with the page; a pull towards a straight one keeps its ends in place.
        powers = np.stack([np.ones(len(at)), at, at**2], axis=1)
        chosen, down = powers[close], inside[close, 1]
        weights = np.linalg.solve(chosen.T @ chosen + np.diag([0, 0.3, 1.0]), chosen.T @ down)
        curve = powers @ weights
    if (np.abs(inside[:, 1] - curve) < 7).sum() < _LETTERS:
        return None
    place = (across - middle) / reach
    return float(weights[0]), weights[0] + weights[1] * place + weights[2] * place**2


def _strip(page: Page, floor: np.ndarray, left: int, right: int) -> np.ndarray:
    """The row of letters whose feet stand at ``floor``, levelled, without the marks of other rows."""
    top = max(int(floor.min()) - 62, 0)
    bottom = min(int(floor.max()) + 46, page.paper.shape[0])
    paper = page.paper[top:bottom, left:right].astype(np.float32)
    count, marks, boxes, _ = cv2.connectedComponentsWithStats(page.ink[top:bottom, left:right].astype(np.uint8))
    middles = np.clip((boxes[:, cv2.CC_STAT_LEFT] + boxes[:, cv2.CC_STAT_WIDTH] // 2), 0, right - left - 1)
    ground = floor[middles] - top
    foot = boxes[:, cv2.CC_STAT_TOP] + boxes[:, cv2.CC_STAT_HEIGHT] - ground
    head = boxes[:, cv2.CC_STAT_TOP] - ground
    # Letters reach from about 33 over their feet to 13 under them; commas hang a little lower.
    stray = (foot < -14) & (head < -34) | (head > 6) | (foot < -31) | (head < -44) | (foot > 24)
    stray[0] = False
    wiped = cv2.dilate(stray[marks].astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    kept = cv2.dilate((~stray)[marks].astype(np.uint8) * (marks > 0), np.ones((3, 3), np.uint8)) > 0
    paper[wiped & ~kept] = 1.0
    width = max(int((right - left) * _SCALE), 8)
    columns = (np.arange(width, dtype=np.float32) + 0.5) / _SCALE - 0.5
    ground = np.interp(columns, np.arange(right - left), floor - top)
    rows = np.arange(HEIGHT, dtype=np.float32)[:, None] / _SCALE - _FOOT + ground[None]
    level = cv2.remap(
        paper, np.broadcast_to(columns, rows.shape).astype(np.float32), rows.astype(np.float32),
        cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=1.0,
    )
    return (255 * level.clip(0, 1)).astype(np.uint8)


def rows_under(
    page: Page, ground: np.ndarray, left: int, right: int, start: float, room: float, *, far: bool = False
) -> list[WordRow]:
    """The rows of letters from ``start`` to ``room`` under a line across the page, top first.
    They end at the first wide gap, unless ``far``: under a staff the words may stand low.
    ``ground`` is the height of that line at every place from ``left`` to ``right``."""
    across = np.arange(left, right, dtype=np.float64)
    feet = page.feet[(page.feet[:, 0] > left) & (page.feet[:, 0] < right)]
    under = np.stack([feet[:, 0], feet[:, 1] - np.interp(feet[:, 0], across, ground)], axis=1)
    found: list[WordRow] = []
    while len(found) < _MOST_ROWS and start < room:
        row = _row(under, across, start, min(start + 75, room))
        if row is None:
            if not far:
                break
            start += 50
            continue
        found.append(WordRow("under", _strip(page, ground + row[1], left, right), left, row[0]))
        start = row[0] + 26
    return found


def word_rows(page: Page, system: System, below: System | None) -> list[WordRow]:
    """The rows of letters between the voices of a line of music, and those under it, from the
    top down, as far as the next line of music. Whether they are words, their reading tells."""
    left = max(int(system.bars[0].left) - 45, 0)
    right = min(int(system.bars[-1].right) + 25, page.paper.shape[1])
    across = np.arange(left, right, dtype=np.float64)
    feet = page.feet[(page.feet[:, 0] > left) & (page.feet[:, 0] < right)]
    found = []
    for voice in range(3):
        ground = _voice_level(system, voice, across)
        under = np.stack([feet[:, 0], feet[:, 1] - np.interp(feet[:, 0], across, ground)], axis=1)
        gap = float(np.median(_voice_level(system, voice + 1, across) - ground))
        row = _row(under, across, 22, gap - 24) if gap > 60 else None
        if row is not None:
            found.append(WordRow(_BETWEEN[voice], _strip(page, ground + row[1], left, right), left, row[0]))
    ground = _voice_level(system, 3, across)
    room = 250.0
    if below is not None:
        room = float(np.median(_voice_level(below, 0, across) - ground)) - 36
    return found + rows_under(page, ground, left, right, 34.0, room)
