"""Combined staff-notation + tonic sol-fa vector PDF renderer.

Each landscape page shows one staff system (up to ``MEASURES_PER_SYSTEM``
measures, one staff per voice) with the matching tonic sol-fa lines printed
underneath, so a singer can read either notation for the same bars.

Staff drawing is shared with :mod:`solfa_omr.staff_pdf`; the sol-fa block is
the text layout from :func:`music_engine.render.text.render_score_text`
set in Courier so the beat columns of every voice line up, with octave marks
drawn as small raised or lowered digits as on printed sol-fa sheets.
"""

from __future__ import annotations

import zlib

from music_engine.models.score import Measure, NormalizedScore, TimeSignature
from music_engine.models.solfa import ConversionResult, SolfaResult
from music_engine.render.text import doh_by_measure, doh_label, render_score_text, results_by_event
from music_engine.solfa.profiles import ConventionProfile
from solfa_omr.staff_pdf import (
    MARGIN_X,
    MEASURES_PER_SYSTEM,
    PAGE_HEIGHT,
    PAGE_WIDTH,
    _draw_measure,
    _draw_ties,
    _line,
    _pdf_text,
    _text,
    part_clefs,
    with_inherited_signatures,
)

ALLOWED_METERS = {(2, 4), (3, 4), (4, 4), (6, 8)}

STAFF_LEFT = MARGIN_X + 26
# Measure numbers sit 49pt above a staff's bottom line; keep them clear of the
# key line printed at y=543.
FIRST_STAFF_BOTTOM = 478
MAX_ROW_STEP = 98
MIN_ROW_STEP = 56
STAFF_REGION_BOTTOM = 250
SOLFA_FONT_SIZE = 9.0
SOLFA_MIN_FONT_SIZE = 5.0
COURIER_ADVANCE = 0.6  # Courier glyph width as a fraction of the font size
SOLFA_BOTTOM_LIMIT = 36


def _mono_text(x: float, y: float, value: str, size: float) -> str:
    return f"BT /F2 {size:.2f} Tf {x:.2f} {y:.2f} Td ({_pdf_text(value)}) Tj ET\n"


_RAISED = {"¹": "1", "²": "2", "³": "3"}
_LOWERED = {"₁": "1", "₂": "2", "₃": "3"}
MARK_SCALE = 0.7  # octave-mark digits are set smaller, raised or lowered


def _solfa_text(x: float, y: float, value: str, size: float) -> str:
    """One sol-fa row in Courier, octave marks drawn as small raised or lowered
    digits (d¹, s₁) the way printed sol-fa shows them.

    Each mark still takes one full column (a TJ kern makes up the narrower
    digit), so the pulses of every voice stay aligned.
    """
    if not any(char in _RAISED or char in _LOWERED for char in value):
        return _mono_text(x, y, value, size)
    small = size * MARK_SCALE
    kern = -(COURIER_ADVANCE * (size - small)) / small * 1000
    parts = [f"BT /F2 {size:.2f} Tf {x:.2f} {y:.2f} Td"]
    run = ""
    for char in value:
        digit = _RAISED.get(char) or _LOWERED.get(char)
        if digit is None:
            run += char
            continue
        if run:
            parts.append(f"({_pdf_text(run)}) Tj")
            run = ""
        rise = size * 0.45 if char in _RAISED else -size * 0.25
        parts.append(f"/F2 {small:.2f} Tf {rise:.2f} Ts [({digit}) {kern:.1f}] TJ /F2 {size:.2f} Tf 0 Ts")
    if run:
        parts.append(f"({_pdf_text(run)}) Tj")
    parts.append("ET\n")
    return " ".join(parts)


def _supported_measures(score: NormalizedScore) -> list[Measure]:
    """Measures whose effective meter is one the combined layout supports.

    A measure without its own time signature inherits the last one seen, so a
    run of bars after an unsupported meter change is skipped with it.
    """
    current: TimeSignature | None = None
    kept: list[Measure] = []
    for measure in score.measures:
        if measure.time_signature is not None:
            current = measure.time_signature
        if current is None or (current.numerator, current.denominator) in ALLOWED_METERS:
            kept.append(measure)
    return kept


def _row_step(part_count: int) -> float:
    if part_count <= 1:
        return MAX_ROW_STEP
    fitted = (FIRST_STAFF_BOTTOM - STAFF_REGION_BOTTOM) / (part_count - 1)
    return max(MIN_ROW_STEP, min(MAX_ROW_STEP, fitted))


def _build_page_stream(
    score: NormalizedScore,
    measures: list[Measure],
    start: int,
    stop: int,
    page_index: int,
    page_count: int,
    conversion: ConversionResult,
    by_event: dict[str, SolfaResult],
    clefs: dict[str, str],
    profile: ConventionProfile,
    show_octave: bool,
    dohs: dict[str, str],
    mode: str,
) -> bytes:
    page_measures = measures[start:stop]
    commands: list[str] = ["q\n0 G 0 g\n"]
    title = score.movement_title or "SolfaSite staff + sol-fa score"
    commands.append(_text(MARGIN_X, 560, title, 15))
    # The movable-doh key line labels the sol-fa; the staff shows its key signature.
    doh = dohs.get(page_measures[0].measure_id)
    if doh is not None:
        commands.append(_text(MARGIN_X, 543, doh_label(doh, mode, profile), 9))
    commands.append(_text(PAGE_WIDTH - 90, 560, f"{page_index + 1}/{page_count}", 9))

    # Staff system.
    measure_width = (PAGE_WIDTH - MARGIN_X - STAFF_LEFT) / len(page_measures)
    row_step = _row_step(len(score.parts))
    lowest_bottom: float = FIRST_STAFF_BOTTOM
    for part_index, part in enumerate(score.parts):
        placed: list[tuple] = []
        bottom_y = FIRST_STAFF_BOTTOM - part_index * row_step
        lowest_bottom = bottom_y
        commands.append(_text(MARGIN_X, bottom_y + 12, part.voice_role, 10))
        for line_index in range(5):
            y = bottom_y + line_index * 8
            commands.append(_line(STAFF_LEFT, y, PAGE_WIDTH - MARGIN_X, y, 0.65))
        for offset, measure in enumerate(page_measures):
            _draw_measure(
                commands,
                part,
                measure,
                start + offset,
                STAFF_LEFT + offset * measure_width,
                measure_width,
                bottom_y,
                len(measures),
                clefs[part.part_id],
                measures[start + offset - 1] if start + offset > 0 else None,
                placed,
            )
        last = page_measures[-1]
        _draw_ties(commands, placed, PAGE_WIDTH - MARGIN_X, last.start_offset_f + (last.total_length_f or 0))

    # Sol-fa block for the same measures. The standard PDF fonts only cover
    # Latin-1, so the sol-fa is always rendered in its ASCII form.
    # Hand the renderer only this page's results so its per-call lookup stays
    # page-sized instead of re-indexing the whole score on every page.
    page_score = score.model_copy(update={"measures": page_measures})
    page_conversion = conversion.model_copy(
        update={
            "results": [
                by_event[event.event_id]
                for measure in page_measures
                for event in measure.events
                if event.event_id in by_event
            ]
        }
    )
    solfa_text, _ = render_score_text(
        page_score,
        page_conversion,
        profile,
        ascii_mode=False,
        show_lyrics=False,
        show_octave=show_octave,
    )
    solfa_lines = [line.rstrip() for line in solfa_text.splitlines()]
    while solfa_lines and not solfa_lines[-1]:
        solfa_lines.pop()

    heading_y = min(lowest_bottom - 34, 232)
    commands.append(_line(MARGIN_X, heading_y + 14, PAGE_WIDTH - MARGIN_X, heading_y + 14, 0.4))
    commands.append(_text(MARGIN_X, heading_y, "Tonic Sol-fa", 10))
    longest = max((len(line) for line in solfa_lines), default=0)
    available = PAGE_WIDTH - 2 * MARGIN_X
    size = SOLFA_FONT_SIZE
    if longest:
        size = max(SOLFA_MIN_FONT_SIZE, min(SOLFA_FONT_SIZE, available / (longest * COURIER_ADVANCE)))
    line_height = size * 1.6
    y = heading_y - 18
    for line in solfa_lines:
        if y < SOLFA_BOTTOM_LIMIT:
            commands.append(_text(MARGIN_X, y, "... (sol-fa continues; see the text export)", 7))
            break
        if line.strip():
            commands.append(_solfa_text(MARGIN_X, y, line, size))
        y -= line_height

    commands.append("Q\n")
    return "".join(commands).encode("latin-1", errors="replace")


def render_staff_and_solfa_pdf(
    score: NormalizedScore,
    conversion: ConversionResult,
    profile: ConventionProfile,
    show_octave: bool = True,
) -> bytes:
    """Draw a vector PDF with staff notation and tonic sol-fa on every page.

    Only meters 2/4, 3/4, 4/4 and 6/8 are laid out; measures in any other
    meter are left out. Raises ``ValueError`` when nothing can be drawn.
    """
    if not score.parts or not score.measures:
        raise ValueError("a score needs at least one part and one measure")
    score = with_inherited_signatures(score)
    measures = _supported_measures(score)
    if not measures:
        raise ValueError("no measures in a supported meter (2/4, 3/4, 4/4, 6/8)")

    page_ranges = [
        (start, min(start + MEASURES_PER_SYSTEM, len(measures)))
        for start in range(0, len(measures), MEASURES_PER_SYSTEM)
    ]
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog_id = add(b"")
    pages_id = add(b"")
    font_id = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    mono_id = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>")
    page_ids: list[int] = []
    by_event = results_by_event(conversion)
    clefs = part_clefs(score)
    dohs = doh_by_measure(score, conversion, profile)
    mode = conversion.results[0].mode if conversion.results else "major"
    for page_index, (start, stop) in enumerate(page_ranges):
        stream = _build_page_stream(
            score,
            measures,
            start,
            stop,
            page_index,
            len(page_ranges),
            conversion,
            by_event,
            clefs,
            profile,
            show_octave,
            dohs,
            mode,
        )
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
                f"/Resources << /Font << /F1 {font_id} 0 R /F2 {mono_id} 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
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
