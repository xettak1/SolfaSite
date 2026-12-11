"""Dependency-free vector staff-PDF renderer for reverse-converted scores."""

from __future__ import annotations

import zlib
from fractions import Fraction
from functools import lru_cache

from music_engine.models.score import Measure, NormalizedScore, Part, WrittenPitch
from music_engine.theory.keys import signature_alter

PAGE_WIDTH = 842
PAGE_HEIGHT = 595
MARGIN_X = 38
MEASURES_PER_SYSTEM = 4


def _pdf_text(value: str) -> str:
    ascii_value = value.encode("ascii", errors="replace").decode("ascii")
    return ascii_value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _text(x: float, y: float, value: str, size: int = 10) -> str:
    return f"BT /F1 {size} Tf {x:.2f} {y:.2f} Td ({_pdf_text(value)}) Tj ET\n"


def _line(x1: float, y1: float, x2: float, y2: float, width: float = 0.8) -> str:
    return f"{width:.2f} w {x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S\n"


def _ellipse(x: float, y: float, rx: float, ry: float, fill: bool) -> str:
    k = 0.55228475
    path = (
        f"{x + rx:.2f} {y:.2f} m "
        f"{x + rx:.2f} {y + k * ry:.2f} {x + k * rx:.2f} {y + ry:.2f} {x:.2f} {y + ry:.2f} c "
        f"{x - k * rx:.2f} {y + ry:.2f} {x - rx:.2f} {y + k * ry:.2f} {x - rx:.2f} {y:.2f} c "
        f"{x - rx:.2f} {y - k * ry:.2f} {x - k * rx:.2f} {y - ry:.2f} {x:.2f} {y - ry:.2f} c "
        f"{x + k * rx:.2f} {y - ry:.2f} {x + rx:.2f} {y - k * ry:.2f} {x + rx:.2f} {y:.2f} c "
        f"{'f' if fill else 'S'}\n"
    )
    return path


@lru_cache(maxsize=256)
def _is_dotted(duration: Fraction) -> bool:
    base = Fraction(1, 64)
    while base * 2 <= duration:
        base *= 2
    return duration / base in {Fraction(3, 2), Fraction(7, 4), Fraction(15, 8)}


def _draw_rest(commands: list[str], x: float, bottom_y: float, duration: Fraction) -> None:
    """Draw simple whole/half/quarter/eighth rest marks with vector paths."""
    if duration >= 2:
        y = bottom_y + (16 if duration >= 4 else 24)
        commands.append(f"{x - 4:.2f} {y:.2f} 8 4 re f\n")
    else:
        commands.append(
            f"{x + 1:.2f} {bottom_y + 29:.2f} m {x - 3:.2f} {bottom_y + 23:.2f} l "
            f"{x + 2:.2f} {bottom_y + 19:.2f} l {x - 2:.2f} {bottom_y + 13:.2f} l S\n"
        )
        flags = 0
        value = duration
        while value < 1 and flags < 4:
            flags += 1
            value *= 2
        for index in range(max(0, flags - 1)):
            y = bottom_y + 19 - index * 4
            commands.append(
                f"{x - 2:.2f} {y:.2f} m {x + 4:.2f} {y - 2:.2f} l {x + 1:.2f} {y - 5:.2f} l S\n"
            )
    if _is_dotted(duration):
        commands.append(_ellipse(x + 7, bottom_y + 20, 1.2, 1.2, True))


def _diatonic_position(pitch: WrittenPitch) -> int:
    return pitch.octave * 7 + "CDEFGAB".index(pitch.step)


def _draw_note(
    commands: list[str],
    pitch: WrittenPitch,
    x: float,
    bottom_y: float,
    bottom_step: str,
    bottom_octave: int,
    duration: Fraction,
    accidental: str | None,
    lyric: str | None,
) -> tuple[float, bool]:
    """Draw one note; returns the head's y and whether its stem points up."""
    bottom_position = bottom_octave * 7 + "CDEFGAB".index(bottom_step)
    position = _diatonic_position(pitch)
    y = bottom_y + (position - bottom_position) * 4
    if accidental:
        commands.append(_text(x - 14 - 5 * (len(accidental) - 1), y - 4, accidental, 12))

    # Draw ledger lines outside the five-line staff.
    if y < bottom_y:
        level = bottom_y - 8
        while level >= y - 0.1:
            commands.append(_line(x - 8, level, x + 8, level, 0.65))
            level -= 8
    elif y > bottom_y + 32:
        level = bottom_y + 40
        while level <= y + 0.1:
            commands.append(_line(x - 8, level, x + 8, level, 0.65))
            level += 8

    open_head = duration >= 2
    commands.append(_ellipse(x, y, 5.8, 3.8, not open_head))
    stem_up = y < bottom_y + 16
    if duration < 4:
        stem_x = x + 5 if stem_up else x - 5
        stem_end = y + 27 if stem_up else y - 27
        commands.append(_line(stem_x, y, stem_x, stem_end, 1.1))
        if duration < 1:
            flag_y = stem_end
            sign = 1 if stem_up else -1
            flags = 0
            value = duration
            while value < 1 and flags < 4:
                flags += 1
                value *= 2
            for index in range(flags):
                start_y = flag_y - sign * index * 5
                commands.append(
                    f"{stem_x:.2f} {start_y:.2f} m {stem_x + 10:.2f} {start_y - sign * 5:.2f} "
                    f"{stem_x + 6:.2f} {start_y - sign * 12:.2f} {stem_x + 2:.2f} "
                    f"{start_y - sign * 14:.2f} c S\n"
                )
    if _is_dotted(duration):
        commands.append(_ellipse(x + 10, y, 1.2, 1.2, True))
    if lyric:
        commands.append(_text(x - 9, bottom_y - 13, lyric, 7))
    return y, stem_up


ACCIDENTAL_GLYPHS = {2: "x", 1: "#", 0: "n", -1: "b", -2: "bb"}
CLEF_LABELS = {"treble": "Treble", "treble-8": "Treble 8", "bass": "Bass"}
SHARP_ORDER = {
    True: (("F", 5), ("C", 5), ("G", 5), ("D", 5), ("A", 4), ("E", 5), ("B", 4)),
    False: (("F", 3), ("C", 3), ("G", 3), ("D", 3), ("A", 2), ("E", 3), ("B", 2)),
}
FLAT_ORDER = {
    True: (("B", 4), ("E", 5), ("A", 4), ("D", 5), ("G", 4), ("C", 5), ("F", 4)),
    False: (("B", 2), ("E", 3), ("A", 2), ("D", 3), ("G", 2), ("C", 3), ("F", 2)),
}


def part_clefs(score: NormalizedScore) -> dict[str, str]:
    """Pick, per part id, the clef that keeps most of its notes on the staff.

    One pass over the whole score (so a part's clef is the same on every
    page): a median written pitch of middle C or above reads in treble, lower
    in bass. A part written an octave above sounding (tenor) is ``treble-8``.
    A stated octave-down treble clef is kept; a stated bass clef is kept
    while the part's median is at most two steps above middle C.
    Parts with no pitched notes fall back to the voice role.
    """
    positions: dict[str, list[int]] = {part.part_id: [] for part in score.parts}
    octave_down: set[str] = set()
    for measure in score.measures:
        for event in measure.events:
            if event.pitch is not None and event.part_id in positions:
                positions[event.part_id].append(_diatonic_position(event.pitch))
                if event.pitch.sounding_octave_shift == -1:
                    octave_down.add(event.part_id)
    middle_c = 4 * 7
    clefs: dict[str, str] = {}
    for part in score.parts:
        values = sorted(positions[part.part_id])
        median = values[len(values) // 2] if values else None
        if part.clef.startswith("G") and "oct -1" in part.clef:
            clefs[part.part_id] = "treble-8"
            continue
        # A stated bass clef is kept while the part sits near it (a tenor
        # around middle C); a part centred well above middle C reads in treble.
        if part.clef.startswith("F") and (median is None or median <= middle_c + 2):
            clefs[part.part_id] = "bass"
            continue
        treble = median >= middle_c if median is not None else part.voice_role not in ("T", "B")
        if not treble:
            clefs[part.part_id] = "bass"
        else:
            clefs[part.part_id] = "treble-8" if part.part_id in octave_down else "treble"
    return clefs


def _draw_key_signature(
    commands: list[str], x: float, bottom_y: float, treble: bool, fifths: int, previous: int | None
) -> float:
    """Draw a key signature (cancelling naturals first on a change); returns its width."""
    glyphs: list[tuple[str, str, int]] = []
    if previous is not None and previous != 0:
        old_order = SHARP_ORDER[treble] if previous > 0 else FLAT_ORDER[treble]
        keep = min(abs(fifths), abs(previous)) if (fifths > 0) == (previous > 0) else 0
        glyphs += [("n", step, octave) for step, octave in old_order[keep : abs(previous)]]
    order = SHARP_ORDER[treble] if fifths > 0 else FLAT_ORDER[treble]
    glyphs += [("#" if fifths > 0 else "b", step, octave) for step, octave in order[: min(abs(fifths), 7)]]
    bottom_position = 4 * 7 + 2 if treble else 2 * 7 + 4
    for index, (glyph, step, octave) in enumerate(glyphs):
        y = bottom_y + (octave * 7 + "CDEFGAB".index(step) - bottom_position) * 4
        commands.append(_text(x + index * 8, y - 3, glyph, 9))
    return len(glyphs) * 8


def _draw_ties(commands: list[str], placed: list[tuple], right_edge: float, page_end: Fraction) -> None:
    """Draw tie arcs between placed notes of one staff.

    A tie joins a note to the note of the same pitch that starts exactly where
    it ends. When that note is on the next page the arc runs to the staff's
    edge; when the score has no such note (malformed tie) only a short stub is
    drawn, so a bad tie is visible but never joins the wrong notes.
    """
    by_onset: dict[tuple[Fraction, str, int, int], tuple[float, float]] = {}
    for event, x, y, _ in placed:
        pitch = event.pitch
        by_onset[(event.onset_f, pitch.step, pitch.octave, pitch.alter)] = (x, y)
    for event, x, y, stem_up in placed:
        if event.tie not in ("start", "continue"):
            continue
        pitch = event.pitch
        end = event.onset_f + event.duration_f
        target = by_onset.get((end, pitch.step, pitch.octave, pitch.alter))
        x1 = x + 6
        if target is not None:
            x2 = target[0] - 6
        elif end >= page_end:
            x2 = right_edge - 2
        else:
            x2 = x1 + 14
        sign = -1 if stem_up else 1  # curve away from the stem
        y0 = y + sign * 5
        commands.append(
            f"0.90 w {x1:.2f} {y0:.2f} m {x1 + (x2 - x1) * 0.25:.2f} {y0 + sign * 5:.2f} "
            f"{x1 + (x2 - x1) * 0.75:.2f} {y0 + sign * 5:.2f} {x2:.2f} {y0:.2f} c S\n"
        )


def _draw_measure(
    commands: list[str],
    part: Part,
    measure: Measure,
    measure_index: int,
    x: float,
    width: float,
    bottom_y: float,
    measure_count: int,
    clef: str | None = None,
    previous: Measure | None = None,
    placed: list[tuple] | None = None,
) -> None:
    """Draw one measure of one part.

    ``previous`` is the measure before this one in the score: a key or meter
    change against it is shown even mid-system. Accidentals follow the usual
    rule (an accidental lasts to the barline at that staff position), and
    ``placed`` collects (event, x, y, stem_up) for :func:`_draw_ties`.
    """
    if clef is None:
        clef = "bass" if part.voice_role in ("T", "B") else "treble"
    treble = clef != "bass"
    commands.append(_line(x, bottom_y, x, bottom_y + 32))
    if not measure.is_pickup:  # a pickup bar is not numbered
        number = measure.number if measure.number is not None else measure_index + 1
        commands.append(_text(x + 3, bottom_y + 49, str(number), 7))
    first_in_system = measure_index % MEASURES_PER_SYSTEM == 0
    fifths = measure.key_signature.fifths if measure.key_signature else 0
    ts = measure.time_signature
    prev_ts = previous.time_signature if previous is not None else None
    prev_fifths = previous.key_signature.fifths if previous is not None and previous.key_signature else 0
    meter_text: str | None = None
    if ts is not None and (
        first_in_system or prev_ts is None or (prev_ts.numerator, prev_ts.denominator) != (ts.numerator, ts.denominator)
    ):
        meter_text = f"{ts.numerator}/{ts.denominator}"
    first_note_offset: float = 10
    if first_in_system:
        commands.append(_text(x + 3, bottom_y + 39, CLEF_LABELS[clef], 7))
        if meter_text:
            commands.append(_text(x + 38, bottom_y + 39, meter_text, 7))
        first_note_offset = 64 + _draw_key_signature(commands, x + 58, bottom_y, treble, fifths, None)
    else:
        if meter_text:
            commands.append(_text(x + 6, bottom_y + 39, meter_text, 7))
        if fifths != prev_fifths:
            first_note_offset = 16 + _draw_key_signature(commands, x + 8, bottom_y, treble, fifths, prev_fifths)
    carried: dict[tuple[str, int], int] = {}
    length = measure.total_length_f or Fraction(4)
    events = sorted(
        (event for event in measure.events if event.part_id == part.part_id),
        key=lambda event: Fraction(event.onset),
    )
    for event in events:
        offset = Fraction(event.onset) - Fraction(measure.start_offset)
        event_x = x + first_note_offset + float(offset / length) * max(1, width - first_note_offset - 12)
        if event.kind == "rest":
            _draw_rest(commands, event_x, bottom_y, Fraction(event.duration))
        elif event.pitch is not None:
            bottom_step, bottom_octave = ("E", 4) if treble else ("G", 2)
            pitch = event.pitch
            slot = (pitch.step, pitch.octave)
            current = carried.get(slot, signature_alter(pitch.step, fifths))
            accidental = ACCIDENTAL_GLYPHS[pitch.alter] if pitch.alter != current else None
            carried[slot] = pitch.alter
            y, stem_up = _draw_note(
                commands,
                pitch,
                event_x,
                bottom_y,
                bottom_step,
                bottom_octave,
                Fraction(event.duration),
                accidental,
                event.lyric,
            )
            if placed is not None:
                placed.append((event, event_x, y, stem_up))
    commands.append(_line(x + width, bottom_y, x + width, bottom_y + 32))
    if measure_index == measure_count - 1:
        commands.append(_line(x + width + 2, bottom_y, x + width + 2, bottom_y + 32, 1.4))


def _page_stream(
    score: NormalizedScore,
    start: int,
    stop: int,
    page_index: int,
    page_count: int,
    clefs: dict[str, str],
) -> bytes:
    commands = ["q\n0 G 0 g\n"]
    title = score.movement_title or "SolfaSite staff score"
    commands.append(_text(MARGIN_X, 560, title, 15))
    # No key caption: staff notation shows the key by its signature, and the
    # movable-doh "Doh = F" label belongs only to sol-fa output.
    commands.append(_text(PAGE_WIDTH - 90, 560, f"{page_index + 1}/{page_count}", 9))

    measure_count = stop - start
    available_width = PAGE_WIDTH - 2 * MARGIN_X - 26
    measure_width = available_width / measure_count
    row_step = 98
    top_bottom = 485
    for part_index, part in enumerate(score.parts):
        bottom_y = top_bottom - part_index * row_step
        placed: list[tuple] = []
        commands.append(_text(MARGIN_X, bottom_y + 12, part.voice_role, 10))
        for line_index in range(5):
            y = bottom_y + line_index * 8
            commands.append(_line(MARGIN_X + 26, y, PAGE_WIDTH - MARGIN_X, y, 0.65))
        for measure_index in range(start, stop):
            x = MARGIN_X + 26 + (measure_index - start) * measure_width
            width = measure_width
            _draw_measure(
                commands,
                part,
                score.measures[measure_index],
                measure_index,
                x,
                width,
                bottom_y,
                len(score.measures),
                clefs[part.part_id],
                score.measures[measure_index - 1] if measure_index > 0 else None,
                placed,
            )
        last = score.measures[stop - 1]
        _draw_ties(commands, placed, PAGE_WIDTH - MARGIN_X, last.start_offset_f + (last.total_length_f or 0))
    commands.append("Q\n")
    return "".join(commands).encode("ascii")


def with_inherited_signatures(score: NormalizedScore) -> NormalizedScore:
    """A copy where every measure states the key and meter in effect.

    A measure without its own key or time signature keeps the previous one;
    drawing code reads both per measure.
    """
    if all(m.key_signature is not None and m.time_signature is not None for m in score.measures):
        return score
    key = time = None
    measures = []
    for measure in score.measures:
        key = measure.key_signature or key
        time = measure.time_signature or time
        measures.append(measure.model_copy(update={"key_signature": key, "time_signature": time}))
    return score.model_copy(update={"measures": measures})


def render_staff_pdf(score: NormalizedScore) -> bytes:
    """Draw a legible vector staff PDF without a native notation dependency."""
    if not score.parts or not score.measures:
        raise ValueError("a score needs at least one part and one measure")
    score = with_inherited_signatures(score)
    page_ranges = [
        (start, min(start + MEASURES_PER_SYSTEM, len(score.measures)))
        for start in range(0, len(score.measures), MEASURES_PER_SYSTEM)
    ]
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog_id = add(b"")
    pages_id = add(b"")
    font_id = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_ids: list[int] = []
    clefs = part_clefs(score)
    for page_index, (start, stop) in enumerate(page_ranges):
        stream = _page_stream(score, start, stop, page_index, len(page_ranges), clefs)
        packed = zlib.compress(stream, 6)
        content_id = add(
            b"<< /Length "
            + str(len(packed)).encode("ascii")
            + b" /Filter /FlateDecode >>\nstream\n"
            + packed
            + b"\nendstream"
        )
        page_id = add(
            (
                f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] "
                f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>"
            ).encode("ascii")
        )
        page_ids.append(page_id)
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode("ascii"))
        output.extend(body)
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(
        f"trailer\n<< /Size {len(offsets)} /Root {catalog_id} 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(output)
