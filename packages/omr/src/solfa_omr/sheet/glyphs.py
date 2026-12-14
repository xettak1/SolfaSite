"""Music signs drawn as vector shapes.

Every function takes the canvas, a position and the staff space ``s`` (the
distance between two staff lines); shapes are described in staff spaces.
"""

from __future__ import annotations

from collections.abc import Sequence

from solfa_omr.sheet.canvas import Canvas, Point

HEAD_WIDTH = 1.2
STEM = 0.12


def _ribbon(
    canvas: Canvas, x: float, y: float, s: float, spine: Sequence[tuple[float, float, float]], steps: int = 8
) -> None:
    """A pen stroke through ``(x, y, pen width)`` points, drawn smooth (Catmull-Rom)."""
    points = [spine[0], *spine, spine[-1]]
    samples: list[tuple[float, float, float]] = []
    for a, b, c, d in zip(points, points[1:], points[2:], points[3:], strict=False):
        for step in range(steps):
            t = step / steps
            samples.append((
                _spline(a[0], b[0], c[0], d[0], t),
                _spline(a[1], b[1], c[1], d[1], t),
                b[2] + (c[2] - b[2]) * t,
            ))
    samples.append(spine[-1])
    left: list[Point] = []
    right: list[Point] = []
    for index, (px, py, width) in enumerate(samples):
        before, after = samples[max(0, index - 1)], samples[min(len(samples) - 1, index + 1)]
        dx, dy = after[0] - before[0], after[1] - before[1]
        length = (dx * dx + dy * dy) ** 0.5 or 1.0
        nx, ny = -dy / length * width / 2, dx / length * width / 2
        left.append((x + (px + nx) * s, y + (py + ny) * s))
        right.append((x + (px - nx) * s, y + (py - ny) * s))
    canvas.polygon(left + right[::-1])


def _spline(a: float, b: float, c: float, d: float, t: float) -> float:
    return 0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t**2 + (3 * b - a - 3 * c + d) * t**3)


def _curves(
    canvas: Canvas, x: float, y: float, s: float, start: Point, curves: Sequence[tuple[Point, Point, Point]]
) -> None:
    def at(point: Point) -> Point:
        return x + point[0] * s, y + point[1] * s

    canvas.path(at(start), [(at(a), at(b), at(c)) for a, b, c in curves])


def treble_clef(canvas: Canvas, x: float, g_line: float, s: float) -> None:
    _ribbon(canvas, x, g_line, s, [
        (1.42, -0.42, 0.08), (1.02, -0.20, 0.14), (0.95, 0.30, 0.20), (1.35, 0.66, 0.26), (1.95, 0.50, 0.30),
        (2.28, -0.08, 0.30), (2.05, -0.72, 0.20), (1.40, -0.98, 0.14), (0.62, -0.80, 0.26), (0.12, -0.10, 0.36),
        (0.22, 0.80, 0.36), (0.78, 1.60, 0.28), (1.42, 2.30, 0.28), (1.86, 3.10, 0.30), (1.82, 3.95, 0.20),
        (1.56, 4.35, 0.10), (1.22, 3.95, 0.12), (1.04, 3.10, 0.14), (1.14, 2.10, 0.14), (1.42, 0.60, 0.14),
        (1.70, -0.90, 0.14), (1.80, -1.75, 0.14), (1.56, -2.35, 0.14), (1.10, -2.50, 0.14), (0.80, -2.25, 0.12),
    ])
    canvas.ellipse(x + 0.92 * s, g_line - 2.02 * s, 0.32 * s, 0.32 * s)


def bass_clef(canvas: Canvas, x: float, f_line: float, s: float) -> None:
    _ribbon(canvas, x, f_line, s, [
        (0.14, 0.10, 0.10), (0.36, 0.72, 0.12), (1.00, 0.96, 0.16), (1.62, 0.70, 0.34), (1.86, 0.00, 0.42),
        (1.66, -0.90, 0.32), (1.05, -1.72, 0.18), (0.05, -2.45, 0.04),
    ])
    canvas.ellipse(x + 0.42 * s, f_line - 0.02 * s, 0.34 * s, 0.34 * s)
    for side in (0.5, -0.5):
        canvas.ellipse(x + 2.5 * s, f_line + side * s, 0.18 * s, 0.18 * s)


def note_head(canvas: Canvas, x: float, y: float, s: float, kind: str) -> None:
    """``x`` is the head's left edge. Kinds: "black", "half", "whole", "breve"."""
    centre = x + HEAD_WIDTH / 2 * s
    if kind == "black":
        canvas.ellipse(centre, y, 0.62 * s, 0.40 * s, tilt=0.32)
    elif kind == "half":
        canvas.ellipse(centre, y, 0.62 * s, 0.42 * s, tilt=0.32, hole=0.62)
    else:
        canvas.ellipse(centre, y, 0.78 * s, 0.46 * s, hole=0.58)
        if kind == "breve":
            for side in (-0.95, 0.95):
                canvas.line(centre + side * s, y - 0.6 * s, centre + side * s, y + 0.6 * s, 0.14 * s)


def dot(canvas: Canvas, x: float, y: float, s: float) -> None:
    canvas.ellipse(x, y, 0.19 * s, 0.19 * s)


def flags(canvas: Canvas, x: float, stem_end: float, s: float, count: int, up: bool) -> None:
    sign = 1 if up else -1
    for index in range(count):
        top = stem_end - sign * index * 0.8 * s
        shape: list[tuple[Point, Point, Point]] = [
            ((0.05, -0.75), (1.05, -1.05), (1.05, -2.00)),
            ((1.05, -2.40), (0.95, -2.70), (0.80, -3.00)),
            ((0.98, -2.20), (0.75, -1.45), (0.00, -1.05)),
        ]
        if count > 1:  # shorter flags when they are stacked
            shape = [((ax, ay * 0.8), (bx, by * 0.8), (cx, cy * 0.8)) for (ax, ay), (bx, by), (cx, cy) in shape]
        turned = [((ax, sign * ay), (bx, sign * by), (cx, sign * cy)) for (ax, ay), (bx, by), (cx, cy) in shape]
        _curves(canvas, x, top, s, (0.0, 0.0), turned)


def _sharp(canvas: Canvas, x: float, y: float, s: float) -> None:
    for offset, low, high in ((0.32, -1.40, 1.25), (0.68, -1.25, 1.40)):
        canvas.line(x + offset * s, y + low * s, x + offset * s, y + high * s, 0.11 * s)
    for level in (-0.5, 0.5):
        canvas.polygon([(x + px * s, y + (level + py) * s)
                        for px, py in ((0.02, -0.28), (0.98, 0.02), (0.98, 0.28), (0.02, -0.02))])


def _flat(canvas: Canvas, x: float, y: float, s: float) -> None:
    canvas.line(x + 0.08 * s, y - 0.68 * s, x + 0.08 * s, y + 1.75 * s, 0.12 * s)
    _curves(canvas, x, y, s, (0.08, 0.28), [
        ((0.45, 0.70), (0.95, 0.55), (0.85, 0.08)), ((0.75, -0.30), (0.35, -0.50), (0.08, -0.72)),
        ((0.08, -0.65), (0.08, -0.55), (0.08, -0.48)), ((0.35, -0.30), (0.55, -0.05), (0.55, 0.15)),
        ((0.55, 0.42), (0.28, 0.38), (0.08, 0.10)),
    ])


def _natural(canvas: Canvas, x: float, y: float, s: float) -> None:
    canvas.line(x + 0.10 * s, y - 0.70 * s, x + 0.10 * s, y + 1.40 * s, 0.11 * s)
    canvas.line(x + 0.62 * s, y - 1.40 * s, x + 0.62 * s, y + 0.70 * s, 0.11 * s)
    for level in (-0.5, 0.5):
        canvas.polygon([(x + px * s, y + (level + py) * s)
                        for px, py in ((0.05, -0.24), (0.67, -0.04), (0.67, 0.22), (0.05, 0.02))])


def _double_sharp(canvas: Canvas, x: float, y: float, s: float) -> None:
    for sign in (1, -1):
        canvas.line(x + 0.1 * s, y - 0.4 * sign * s, x + 0.9 * s, y + 0.4 * sign * s, 0.2 * s)


ACCIDENTAL_WIDTHS = {-2: 1.6, -1: 0.9, 0: 0.72, 1: 1.0, 2: 1.0}


def accidental(canvas: Canvas, x: float, y: float, s: float, alter: int) -> None:
    """``x`` is the sign's left edge, ``y`` the line or space it stands for."""
    if alter == -2:
        _flat(canvas, x, y, s)
        _flat(canvas, x + 0.72 * s, y, s)
    else:
        {-1: _flat, 0: _natural, 1: _sharp, 2: _double_sharp}[alter](canvas, x, y, s)


def rest(canvas: Canvas, x: float, middle: float, s: float, value: int) -> None:
    """A rest on the middle line; ``value`` is 1 (whole), 2, 4, 8, 16 or 32. ``x`` is its left edge."""
    if value <= 1:
        canvas.box(x, middle + 0.5 * s, 1.2 * s, 0.5 * s)
    elif value == 2:
        canvas.box(x, middle, 1.2 * s, 0.5 * s)
    elif value == 4:
        _ribbon(canvas, x, middle, s, [(0.28, 1.50, 0.06), (0.60, 1.10, 0.16), (0.82, 0.72, 0.30)], 4)
        _ribbon(canvas, x, middle, s, [(0.86, 0.80, 0.20), (0.46, 0.22, 0.42), (0.62, -0.20, 0.30),
                                       (1.02, -0.78, 0.06)], 6)
        _ribbon(canvas, x, middle, s, [(1.00, -0.72, 0.08), (0.58, -0.56, 0.26), (0.30, -0.84, 0.24),
                                       (0.40, -1.22, 0.12), (0.72, -1.52, 0.04)], 6)
    else:
        hooks = {8: 1, 16: 2, 32: 3}.get(value, 4)
        top = 0.5 + 0.5 * (hooks - 1) if hooks > 2 else 0.5
        foot = top - 1.5 - 0.95 * (hooks - 1)
        lean = 0.36 / 1.5
        canvas.line(x + (0.98 + 0.06) * s, middle + (top + 0.22) * s,
                    x + (0.98 - lean * (top - foot)) * s, middle + foot * s, 0.13 * s)
        for index in range(hooks):
            level = top - index * 0.95
            right = 0.98 - lean * (top - level)
            canvas.ellipse(x + (right - 0.72) * s, middle + (level + 0.08) * s, 0.23 * s, 0.23 * s)
            _ribbon(canvas, x, middle, s, [(right - 0.78, level - 0.06, 0.14), (right - 0.38, level - 0.12, 0.14),
                                           (right + 0.04, level + 0.20, 0.10)], 5)


REST_WIDTH = 1.1


def brace(canvas: Canvas, right: float, bottom: float, top: float, width: float, mirrored: bool = False) -> None:
    """A curly brace whose arms touch ``right`` and whose point sits ``width`` to the left."""
    middle, half = (top + bottom) / 2, (top - bottom) / 2
    way = 1 if mirrored else -1
    for sign in (1, -1):
        def at(out: float, up: float, _sign: int = sign) -> Point:
            return right + way * out * width, middle + _sign * up * half

        canvas.path(at(0.0, 1.0), [
            (at(0.75, 0.86), at(0.55, 0.62), at(0.48, 0.42)),
            (at(0.42, 0.22), at(0.50, 0.06), at(1.0, 0.0)),
            (at(0.62, 0.06), at(0.66, 0.26), at(0.72, 0.44)),
            (at(0.80, 0.66), at(0.72, 0.90), at(0.0, 1.0)),
        ])


def fermata(canvas: Canvas, centre: float, y: float, s: float, below: bool = False) -> None:
    sign = -1 if below else 1
    _curves(canvas, centre, y, s, (-1.25, 0.0), [
        ((-1.15, sign * 1.65), (1.15, sign * 1.65), (1.25, 0.0)),
        ((0.95, sign * 1.25), (-0.95, sign * 1.25), (-1.25, 0.0)),
    ])
    canvas.ellipse(centre, y + sign * 0.22 * s, 0.2 * s, 0.2 * s)


def segno(canvas: Canvas, centre: float, y: float, s: float) -> None:
    """Centred on (centre, y), about three staff spaces tall."""
    _ribbon(canvas, centre, y, s, [
        (0.62, 0.62, 0.10), (0.72, 1.05, 0.14), (0.22, 1.30, 0.18), (-0.40, 1.05, 0.24), (-0.30, 0.45, 0.34),
        (0.30, -0.42, 0.34), (0.40, -1.05, 0.24), (-0.22, -1.30, 0.18), (-0.72, -1.05, 0.14), (-0.62, -0.62, 0.10),
    ])
    canvas.line(centre - 0.95 * s, y - 1.35 * s, centre + 0.95 * s, y + 1.35 * s, 0.13 * s)
    for side in (1, -1):
        canvas.ellipse(centre - side * 0.85 * s, y + side * -0.05 * s, 0.19 * s, 0.19 * s)


def coda(canvas: Canvas, centre: float, y: float, s: float) -> None:
    canvas.ellipse(centre, y, 0.85 * s, 1.1 * s, hole=0.72)
    canvas.line(centre - 1.4 * s, y, centre + 1.4 * s, y, 0.13 * s)
    canvas.line(centre, y - 1.6 * s, centre, y + 1.6 * s, 0.13 * s)
