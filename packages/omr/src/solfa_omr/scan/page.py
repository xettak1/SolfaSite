"""Where the music stands on a page: lines of music, bars, the four voices, and slurs."""

from __future__ import annotations

import io
from dataclasses import dataclass, replace

import cv2
import numpy as np

from music_engine.models.score import SheetPlace
from solfa_omr.scan.letters import HEIGHT, PAD

# Every page is brought to the size of type the reader knows: about this far from voice to voice.
VOICE_GAP = 58.0
_PDF_WIDTH = 2500  # pixels a PDF page is drawn at before it is brought to the reader's size
_WIDTHS = (1800, 2500, 1300, 3400)  # tried in turn; the first suits a page of one column


@dataclass
class BarLine:
    x: float
    top: float
    bottom: float
    right: float  # the second stroke of a double line; else ``x``


@dataclass
class BarBox:
    left: float
    right: float
    baselines: np.ndarray  # of the four voices, at the middle of the bar
    slope: float

    def baseline(self, voice: int, x: float) -> float:
        return float(self.baselines[voice] + self.slope * (x - (self.left + self.right) / 2))


@dataclass
class System:
    """One line of music: four voices, with its bars from left to right."""

    top: float
    bottom: float
    bars: list[BarBox]


@dataclass
class Page:
    paper: np.ndarray  # 1 is paper, 0 is ink, with the shade of the page taken out
    ink: np.ndarray
    feet: np.ndarray  # middle and foot of every letter-sized mark
    systems: list[System]
    tilt: float = 0.0  # how far the picture was turned, in degrees, before it was read

    def place(self, number: int, box: BarBox) -> SheetPlace | None:
        """Where a bar stands on the picture as it was uploaded; ``number`` is the page's."""
        height, width = self.paper.shape
        corners = np.array([
            [x, box.baseline(voice, x) + beyond]
            for x in (box.left, box.right) for voice, beyond in ((0, -0.8 * VOICE_GAP), (3, 0.5 * VOICE_GAP))
        ])
        if self.tilt:
            turn = cv2.getRotationMatrix2D((width / 2, height / 2), -self.tilt, 1)
            corners = corners @ turn[:, :2].T + turn[:, 2]
        (left, top), (right, bottom) = corners.min(0), corners.max(0)
        return SheetPlace.of(number, left / width, top / height, right / width, bottom / height)


def pictures(data: bytes, is_pdf: bool) -> list[np.ndarray]:
    """Every page in grey."""
    from PIL import Image, ImageOps

    if not is_pdf:
        with Image.open(io.BytesIO(data)) as image:
            return [np.asarray(ImageOps.exif_transpose(image).convert("L"))]
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(data)
    try:
        return [
            np.asarray(page.render(scale=_PDF_WIDTH / page.get_size()[0]).to_pil().convert("L")) for page in document
        ]
    finally:
        document.close()


def _clean(grey: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Judge every point against the paper around it, so shadows and yellowing drop out."""
    small = np.pad(grey[::6, ::6], 7, mode="symmetric")
    around = np.lib.stride_tricks.sliding_window_view(small, (15, 15))
    light = np.empty(around.shape[:2], np.float32)
    for row in range(len(light)):
        light[row] = np.partition(around[row].reshape(around.shape[1], -1), 179, axis=1)[:, 179]
    light = cv2.GaussianBlur(light, (0, 0), 3)
    light = cv2.resize(light, (grey.shape[1], grey.shape[0]), interpolation=cv2.INTER_LINEAR)
    paper = np.clip(cv2.GaussianBlur(grey, (5, 5), 0.6) / np.maximum(light, 40), 0, 1.1)
    return paper, paper < 0.72


def _bar_lines(ink: np.ndarray) -> list[BarLine]:
    solid = cv2.dilate(ink.astype(np.uint8), np.ones((1, 5), np.uint8))  # a line may lean
    solid = cv2.morphologyEx(solid, cv2.MORPH_CLOSE, np.ones((9, 1), np.uint8))
    solid = cv2.morphologyEx(solid, cv2.MORPH_OPEN, np.ones((75, 1), np.uint8))
    solid = cv2.dilate(solid, np.ones((15, 1), np.uint8))
    count, _, boxes, _ = cv2.connectedComponentsWithStats(solid)
    lines = []
    for number in range(1, count):
        x, y, width, height, _ = (int(value) for value in boxes[number])
        if 140 < height < 420 and width < 45:
            middle = x + width / 2
            lines.append(BarLine(middle, y + 7, y + height - 7, middle))
    return sorted(lines, key=lambda line: line.x)


def _chains(lines: list[BarLine], page_width: int) -> list[list[BarLine]]:
    """Bar lines of like height, followed from left to right, make a line of music."""
    chains: list[list[BarLine]] = []
    for line in lines:
        middle = (line.top + line.bottom) / 2
        best: tuple[float, list[BarLine]] | None = None
        for chain in chains:
            last = chain[-1]
            off = abs((last.top + last.bottom) / 2 - middle)
            like = abs((last.bottom - last.top) - (line.bottom - line.top)) < 75
            if like and off < 45 + 0.05 * (line.x - last.x) and (best is None or off < best[0]):
                best = (off, chain)
        if best is None:
            chains.append([line])
        else:
            best[1].append(line)
    found = []
    for chain in chains:
        merged: list[BarLine] = []
        for line in chain:
            if merged and line.x - merged[-1].x < 40:
                merged[-1].right = line.x
            else:
                merged.append(line)
        if len(merged) >= 2 and merged[-1].x - merged[0].x > 0.3 * page_width:
            found.append(merged)
    return sorted(found, key=lambda chain: chain[0].top)


def _smooth(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """A gentle curve through the tops of the bar lines, deaf to a stray one."""
    weight, at = np.ones(len(x)), (x - x.mean()) / (np.ptp(x) + 1)
    curve = y
    for _ in range(4):
        curve = np.polyval(np.polyfit(at, y, 1 if len(x) < 5 else 2, w=weight), at)
        weight = 1 / (1 + (np.abs(y - curve) / 6) ** 2)
    return curve


_GAPS = np.arange(46, 70, 1.0)
_OFFSETS = np.arange(-24, 25, 2.0)


def _grid_votes(level: np.ndarray, first: float) -> np.ndarray:
    """How well the feet of the letters stand on four baselines, per gap and offset."""
    votes = np.zeros((len(_GAPS), len(_OFFSETS)))
    if len(level):
        for row, gap in enumerate(_GAPS):
            off = np.abs(level[:, None, None] - (first + _OFFSETS[None, :, None] + gap * np.arange(4)[None, None]))
            votes[row] = np.minimum(np.exp(-((off / 6) ** 2)).sum(0), 5).sum(1)
    return votes


_USUAL_SLOPE = 0.06


def _bars(chain: list[BarLine], feet: np.ndarray) -> list[BarBox]:
    """The four baselines of every bar. The whole line of music votes on the grid (the first
    baseline stands about 32 under the top of the bar lines); each bar then settles its own."""
    tops = _smooth(np.array([line.x for line in chain]), np.array([line.top for line in chain], float))
    steep = np.diff(tops) / np.array([b.x - a.right + 1 for a, b in zip(chain, chain[1:], strict=False)])
    steep = np.clip(steep, -0.16, 0.16)
    slopes = np.clip(steep, -_USUAL_SLOPE, _USUAL_SLOPE)
    # Steeper than usual: a page held crooked, or a stray mark among the bar lines. The letters tell.
    fit = np.zeros(2)
    for number in np.nonzero(steep != slopes)[0]:
        left, right = chain[number].right, chain[number + 1].x
        inside = feet[(feet[:, 0] > left + 4) & (feet[:, 0] < right - 4)]
        for way, slope in enumerate((slopes[number], steep[number])):
            level = inside[:, 1] - slope * (inside[:, 0] - (left + right) / 2)
            fit[way] += _grid_votes(level, (tops[number] + tops[number + 1]) / 2 + 32).max()
    if fit[1] > 1.05 * fit[0]:
        slopes = steep
    spans = []
    for number in range(len(chain) - 1):
        left, right = chain[number].right, chain[number + 1].x
        inside = feet[(feet[:, 0] > left + 4) & (feet[:, 0] < right - 4)]
        guesses = [(float(slopes[number]), (tops[number] + tops[number + 1]) / 2 + 32)]
        if number == 0 and len(slopes) > 2:
            # The tip of the brace runs past the first line, so also try the lie of the next bars.
            lie = float(np.median(slopes[1:4]))
            guesses.append((lie, tops[1] - lie * (right - left) / 2 + 32))
        best = None
        for slope, first in guesses:
            level = inside[:, 1] - slope * (inside[:, 0] - (left + right) / 2)
            votes = _grid_votes(level, first)
            if best is None or votes.max() > 1.05 * best[5].max():
                best = (left, right, first, slope, level, votes)
        assert best is not None
        spans.append(best)
    total = sum(span[5] for span in spans) - 0.35 * (_OFFSETS[None] / 10) ** 2 * len(spans)
    row, column = np.unravel_index(total.argmax(), total.shape)
    bars = []
    for left, right, first, slope, level, votes in spans:
        settled = votes + 0.5 * total / len(spans) - 0.04 * (_GAPS[:, None] - _GAPS[row]) ** 2 \
            - 0.02 * (_OFFSETS[None] - _OFFSETS[column]) ** 2
        gap, offset = np.unravel_index(settled.argmax(), settled.shape)
        baselines = first + _OFFSETS[offset] + _GAPS[gap] * np.arange(4)
        for voice in range(4):
            near = level[np.abs(level - baselines[voice]) < 9]
            if len(near) >= 2:
                baselines[voice] = np.median(near)
        bars.append(BarBox(left, right, baselines, slope))
    return bars


def moved(page: Page, system: System, rows: tuple[int, int, int, int]) -> System:
    """The same line of music with each voice sought so many rows lower: where the bar lines
    reach up beside the words of the line before, the first row found can be those words, and
    where voices sing words of their own, a row of words stands between the voices."""
    bars = []
    for bar in system.bars:
        baselines = bar.baselines + np.array(rows) * float(np.diff(bar.baselines).mean())
        middle = (bar.left + bar.right) / 2
        inside = page.feet[(page.feet[:, 0] > bar.left + 4) & (page.feet[:, 0] < bar.right - 4)]
        level = inside[:, 1] - bar.slope * (inside[:, 0] - middle)
        for voice in range(4):
            near = level[np.abs(level - baselines[voice]) < 12]
            if len(near) >= 2:
                baselines[voice] = np.median(near)
        bars.append(replace(bar, baselines=baselines))
    return replace(system, bars=bars)


def cleaned(grey: np.ndarray) -> Page:
    """A page with its shade taken out and its letters found, but no music sought."""
    paper, ink = _clean(grey)
    _, _, boxes, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8))
    feet = np.array(
        [(x + w / 2, y + h) for x, y, w, h, area in boxes[1:] if 14 <= h <= 42 and 5 <= w <= 42 and area > 50]
    ).reshape(-1, 2)
    return Page(paper, ink, feet, [])


def _find(grey: np.ndarray) -> Page:
    page = cleaned(grey)
    page.systems = [
        System(min(line.top for line in chain), max(line.bottom for line in chain), _bars(chain, page.feet))
        for chain in _chains(_bar_lines(page.ink), grey.shape[1])
    ]
    return page


def _voice_gap(page: Page) -> float:
    return float(np.median([np.diff(bar.baselines).mean() for system in page.systems for bar in system.bars]))


def _tilt(grey: np.ndarray) -> float:
    """How far the lines of print lean, in degrees: levelled, rows of print and the gaps
    between them stand out most sharply."""
    small = resized(grey, 700)
    shade = cv2.GaussianBlur(small, (0, 0), 12)
    ink = (small < 0.8 * shade).astype(np.float32)
    ink[:, :35] = ink[:, -35:] = 0  # the dark edges of a page say nothing of its print
    middle = (ink.shape[1] / 2, ink.shape[0] / 2)

    def sharpness(angle: float) -> float:
        turned = cv2.warpAffine(ink, cv2.getRotationMatrix2D(middle, angle, 1), (ink.shape[1], ink.shape[0]))
        return float((np.diff(turned.sum(1)) ** 2).sum())

    rough = max(np.arange(-8, 8.1, 0.5), key=sharpness)
    return float(max(np.arange(rough - 0.4, rough + 0.41, 0.1), key=sharpness))


def levelled(grey: np.ndarray) -> tuple[np.ndarray, float] | None:
    """A crooked photo turned straight, and by how many degrees; nothing when it leans less than
    a degree or so."""
    angle = _tilt(grey)
    if abs(angle) < 1.2:
        return None
    height, width = grey.shape
    turn = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1)
    edge = float(np.median(grey))
    return cv2.warpAffine(grey, turn, (width, height), flags=cv2.INTER_LINEAR, borderValue=edge), angle


def find_music(grey: np.ndarray) -> Page:
    """The music on a page picture (grey, 0 black to 255 white) of any size."""
    page = Page(grey, grey < 0, np.zeros((0, 2)), [])
    for width in _WIDTHS:
        page = _find(resized(grey, width))
        if page.systems:
            gap = _voice_gap(page)
            if abs(gap / VOICE_GAP - 1) > 0.08:  # a smaller or larger print than the reader learned
                again = _find(resized(grey, round(width * VOICE_GAP / gap)))
                if sum(len(s.bars) for s in again.systems) >= sum(len(s.bars) for s in page.systems):
                    page = again
            break
    _rub_out_strokes(page)
    return page


def bars_at_a_glance(grey: np.ndarray) -> int:
    """About how many bars of sol-fa stand on a picture, from one look and no reading."""
    return sum(len(system.bars) for system in _find(resized(grey, _WIDTHS[0])).systems)


def resized(grey: np.ndarray, width: int) -> np.ndarray:
    scale = width / grey.shape[1]
    way = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
    size = (width, max(1, round(grey.shape[0] * scale)))
    return np.clip(cv2.resize(grey, size, interpolation=way), 0, 255).astype(np.float32)


def _rub_out_strokes(page: Page) -> None:
    """Take the bar lines and braces off the paper: beside a narrow first bar they read as letters."""
    tall = cv2.morphologyEx(page.ink.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 1), np.uint8))
    tall = cv2.morphologyEx(tall, cv2.MORPH_OPEN, np.ones((62, 1), np.uint8))
    page.paper[cv2.dilate(tall, np.ones((9, 7), np.uint8)) > 0] = 1.0


def _without_words(page: Page, bar: BarBox, voice: int) -> tuple[np.ndarray, int, int]:
    """The paper around one voice of a bar without the marks of the rows above and below it:
    words squeezed in between the voices reach into the row. With its left and top edge."""
    top = max(int(min(bar.baseline(voice, bar.left), bar.baseline(voice, bar.right))) - 60, 0)
    bottom = int(max(bar.baseline(voice, bar.left), bar.baseline(voice, bar.right))) + 45
    left, right = max(int(bar.left), 0), int(bar.right) + 1
    paper = page.paper[top:bottom, left:right].astype(np.float32)
    count, marks, boxes, middles = cv2.connectedComponentsWithStats(page.ink[top:bottom, left:right].astype(np.uint8))
    across = middles[:, 0] + left
    level = middles[:, 1] + top - np.array([bar.baseline(voice, x) for x in across])
    stray = (level > 13) | (level < -33)
    stray[0] = False
    tall = boxes[:, cv2.CC_STAT_HEIGHT] > 60
    wiped = cv2.dilate((stray & ~tall)[marks].astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    kept = cv2.dilate((~stray)[marks].astype(np.uint8) * (marks > 0), np.ones((3, 3), np.uint8)) > 0
    paper[wiped & ~kept] = 1.0
    return paper, left, top


_MARGIN = 7
_SCALE = HEIGHT / VOICE_GAP


def strips(page: Page, bar: BarBox, crowded: bool = False) -> list[np.ndarray]:
    """The four voices of a bar, each levelled on its baseline. In a ``crowded`` line of music
    the marks of the rows beside each voice are taken out first."""
    left, right = bar.left + _MARGIN, bar.right - _MARGIN
    width = max(int((right - left) * _SCALE), 8)
    found = []
    for voice in range(4):
        base = bar.baselines[voice] - 33 / _SCALE - bar.slope * (right - left) / 2
        paper, x0, y0 = _without_words(page, bar, voice) if crowded else (page.paper.astype(np.float32), 0, 0)
        move = np.array([[1 / _SCALE, 0, left - x0], [bar.slope / _SCALE, 1 / _SCALE, base - y0]], np.float32)
        strip = cv2.warpAffine(
            paper, move, (width, HEIGHT),
            flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_CONSTANT, borderValue=1.0,
        )
        found.append((255 * strip.clip(0, 1)).astype(np.uint8))
    return found


def place_of(bar: BarBox, column: int) -> float:
    """The place across the page of a column of a bar's strip."""
    return bar.left + _MARGIN + (2 * (column - PAD) + 1) / _SCALE


def slurs(page: Page, system: System) -> list[list[tuple[float, float]]]:
    """Per voice, the lines drawn under its notes, from left to right: the notes over one
    line are sung on one syllable."""
    found: list[list[tuple[float, float]]] = [[] for _ in range(4)]
    top, bottom = max(int(system.top) - 20, 0), int(system.bottom) + 40
    area = page.ink[top:bottom].astype(np.uint8)
    # Long level runs only, longer than the foot of a letter; a leaning line steps down a row at a time.
    area = cv2.morphologyEx(cv2.dilate(area, np.ones((3, 1), np.uint8)), cv2.MORPH_OPEN, np.ones((1, 22), np.uint8))
    area = cv2.morphologyEx(area, cv2.MORPH_CLOSE, np.ones((3, 21), np.uint8))
    count, _, boxes, _ = cv2.connectedComponentsWithStats(area)
    for x, y, width, height, _ in boxes[1:count]:
        left, right = float(x), float(x + width)
        if width < 34 or height > 12 + 0.07 * width:
            continue
        middle, level = (left + right) / 2, top + y + height / 2
        bar = min(system.bars, key=lambda b: max(b.left - middle, middle - b.right, 0.0))
        under = [level - bar.baseline(voice, middle) for voice in range(4)]
        voice = min(range(4), key=lambda v: abs(under[v] - 6))
        if -3 <= under[voice] <= 20:
            found[voice].append((left, right))
    return [sorted(lines) for lines in found]
