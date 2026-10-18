"""Dependency-free vector staff-PDF renderer for reverse-converted scores."""

from __future__ import annotations

from fractions import Fraction

from music_engine.models.score import Measure, NormalizedScore, Part, WrittenPitch
from music_engine.theory.keys import major_tonic_of_fifths, minor_tonic_of_fifths, signature_alter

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
    fifths: int,
    lyric: str | None,
) -> None:
    bottom_position = bottom_octave * 7 + "CDEFGAB".index(bottom_step)
    position = _diatonic_position(pitch)
    y = bottom_y + (position - bottom_position) * 4
    if pitch.alter != signature_alter(pitch.step, fifths):
        accidental = "#" if pitch.alter > 0 else "b" if pitch.alter < 0 else "n"
        commands.append(_text(x - 14, y - 4, accidental, 12))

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
    if duration < 4:
        stem_up = y < bottom_y + 16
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


def _draw_measure(
    commands: list[str],
    part: Part,
    measure: Measure,
    measure_index: int,
    x: float,
    width: float,
    bottom_y: float,
    measure_count: int,
) -> None:
    commands.append(_line(x, bottom_y, x, bottom_y + 32))
    commands.append(_text(x + 3, bottom_y + 49, str(measure.number or measure_index + 1), 7))
    first_in_system = measure_index % MEASURES_PER_SYSTEM == 0
    first_note_offset = 10
    if first_in_system:
        treble = part.voice_role not in ("T", "B")
        commands.append(_text(x + 3, bottom_y + 39, "Treble" if treble else "Bass", 7))
        if measure.time_signature:
            commands.append(
                _text(
                    x + 38,
                    bottom_y + 39,
                    f"{measure.time_signature.numerator}/{measure.time_signature.denominator}",
                    7,
                )
            )
        fifths = measure.key_signature.fifths if measure.key_signature else 0
        sharp_order = (("F", 5), ("C", 5), ("G", 5), ("D", 5), ("A", 4), ("E", 5), ("B", 4))
        flat_order = (("B", 4), ("E", 5), ("A", 4), ("D", 5), ("G", 4), ("C", 5), ("F", 4))
        if not treble:
            sharp_order = (("F", 3), ("C", 3), ("G", 3), ("D", 3), ("A", 2), ("E", 3), ("B", 2))
            flat_order = (("B", 2), ("E", 3), ("A", 2), ("D", 3), ("G", 2), ("C", 3), ("F", 2))
        count = min(abs(fifths), 7)
        order = sharp_order if fifths > 0 else flat_order
        accidental = "#" if fifths > 0 else "b"
        first_note_offset = 64 + count * 8
        for index, (step, octave) in enumerate(order[:count]):
            position = octave * 7 + "CDEFGAB".index(step)
            bottom_step, bottom_octave = ("E", 4) if treble else ("G", 2)
            bottom_position = bottom_octave * 7 + "CDEFGAB".index(bottom_step)
            y = bottom_y + (position - bottom_position) * 4
            commands.append(_text(x + 58 + index * 8, y - 3, accidental, 9))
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
            bottom_step, bottom_octave = ("G", 2) if part.voice_role in ("T", "B") else ("E", 4)
            fifths = measure.key_signature.fifths if measure.key_signature else 0
            _draw_note(
                commands,
                event.pitch,
                event_x,
                bottom_y,
                bottom_step,
                bottom_octave,
                Fraction(event.duration),
                fifths,
                event.lyric,
            )
    commands.append(_line(x + width, bottom_y, x + width, bottom_y + 32))
    if measure_index == measure_count - 1:
        commands.append(_line(x + width + 2, bottom_y, x + width + 2, bottom_y + 32, 1.4))


def _page_stream(score: NormalizedScore, start: int, stop: int, page_index: int, page_count: int) -> bytes:
    commands = ["q\n0 G 0 g\n"]
    title = score.movement_title or "SolfaSite staff score"
    commands.append(_text(MARGIN_X, 560, title, 15))
    first = score.measures[start]
    if first.key_signature is not None:
        mode = first.key_signature.mode or ""
        fifths = first.key_signature.fifths
        tonic = minor_tonic_of_fifths(fifths) if mode == "minor" else major_tonic_of_fifths(fifths)
        commands.append(_text(MARGIN_X, 543, f"Key: {tonic.name()} {mode} ({fifths} fifths)", 9))
    commands.append(_text(PAGE_WIDTH - 90, 560, f"{page_index + 1}/{page_count}", 9))

    measure_count = stop - start
    available_width = PAGE_WIDTH - 2 * MARGIN_X - 26
    measure_width = available_width / measure_count
    row_step = 98
    top_bottom = 485
    for part_index, part in enumerate(score.parts):
        bottom_y = top_bottom - part_index * row_step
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
            )
    commands.append("Q\n")
    return "".join(commands).encode("ascii")


def render_staff_pdf(score: NormalizedScore) -> bytes:
    """Draw a legible vector staff PDF without a native notation dependency."""
    if not score.parts or not score.measures:
        raise ValueError("a score needs at least one part and one measure")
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
    for page_index, (start, stop) in enumerate(page_ranges):
        stream = _page_stream(score, start, stop, page_index, len(page_ranges))
        content_id = add(
            b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"endstream"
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
