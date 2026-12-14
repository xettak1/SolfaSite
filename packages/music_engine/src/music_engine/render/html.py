"""HTML SATB sol-fa renderer (spec Part 4.5).

Lays the converted score out as one table per system (a fixed number of
measures per system), with four aligned voice rows and a lyrics row under
each voice. Repeat barlines, volta endings, metre changes and key changes are
annotated like the text renderer. All score text is HTML-escaped.
"""

from __future__ import annotations

import html

from music_engine.models.findings import VerificationFinding
from music_engine.models.score import Measure, NormalizedScore
from music_engine.models.solfa import ConversionResult
from music_engine.render.text import (
    _lyric_cells_by_measure,
    render_measure_cells,
    render_score_text,
    results_by_event,
    verse_count,
)
from music_engine.solfa.profiles import ConventionProfile

_MEASURES_PER_SYSTEM = 4


def render_score_html(
    score: NormalizedScore,
    conversion: ConversionResult,
    profile: ConventionProfile,
    ascii_mode: bool = False,
    show_lyrics: bool = True,
    show_octave: bool = True,
) -> tuple[str, list[VerificationFinding]]:
    """Render the full SATB layout as a self-contained HTML document."""
    _text, findings = render_score_text(
        score, conversion, profile, ascii_mode=ascii_mode, show_lyrics=show_lyrics, show_octave=show_octave
    )

    by_event = results_by_event(conversion)
    # Voices sharing a staff fill each other's beats (as in the text layout),
    # so a resting second voice is a blank cell, not a '?' gap.
    staff_members: dict[int, set[str]] = {}
    for part in score.parts:
        staff_members.setdefault(part.staff_index, set()).add(part.part_id)
    staff_parts_for = {part.part_id: staff_members[part.staff_index] for part in score.parts}
    roles: dict[str, str] = {p.part_id: p.voice_role for p in score.parts}
    order = ("S", "A", "T", "B")
    part_ids = sorted(
        roles,
        key=lambda pid: (order.index(roles[pid]) if roles[pid] in order else 4, pid),
    )

    systems: list[list[Measure]] = [
        score.measures[i : i + _MEASURES_PER_SYSTEM]
        for i in range(0, len(score.measures), _MEASURES_PER_SYSTEM)
    ]

    verse_rows = [
        _lyric_cells_by_measure(score, verse) for verse in range(1, verse_count(score) + 1)
    ] if show_lyrics else []

    esc = html.escape
    out: list[str] = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">']
    out.append(
        "<style>body{font-family:serif;margin:2rem}table{border-collapse:collapse;"
        "margin-bottom:.4rem}td{border:1px solid #999;padding:0 .4em;font-family:"
        "monospace;white-space:pre}.role{font-weight:bold;background:#eee}"
        ".lyric{color:#555;font-family:serif}.mark{color:#b00}</style>"
    )
    title = esc(score.movement_title or "Untitled")
    out.append(f"<title>{title} — tonic sol-fa</title></head><body>")
    out.append(f"<h1>{title}</h1>")
    out.append(f"<p>profile: {esc(profile.id)} v{profile.version}</p>")
    if conversion.key_changes:
        change_texts = ", ".join(
            f"bar {esc(str(c['measure_id']))}: {esc(str(c['marker']))}"
            for c in conversion.key_changes
        )
        out.append(f'<p class="mark">key changes: {change_texts}</p>')

    prev_ts: tuple[int, int] | None = None
    for system in systems:
        if not system:
            continue
        out.append("<table>")
        out.append("<tr><td class='role'></td>")
        for measure in system:
            marks: list[str] = []
            if measure.repeat_start:
                marks.append("|:")
            if measure.repeat_ending is not None:
                marks.append(f"[{measure.repeat_ending}]")
            if measure.repeat_end:
                marks.append(":|")
            label = esc(str(measure.label))
            mark_text = " ".join(marks)
            out.append(
                f"<td class='mark'>{label}{(' ' + esc(mark_text)) if mark_text else ''}</td>"
            )
        out.append("</tr>")
        metre_cells: list[str] = []
        for measure in system:
            ts = measure.time_signature
            pair = (ts.numerator, ts.denominator) if ts else None
            metre_cells.append(f"{pair[0]}/{pair[1]}" if pair and pair != prev_ts else "")
            prev_ts = pair or prev_ts
        if any(metre_cells):
            out.append("<tr><td class='role'></td>")
            for cell in metre_cells:
                out.append(f"<td class='mark'>{esc(cell)}</td>")
            out.append("</tr>")
        for part_id in part_ids:
            role = roles[part_id] if roles[part_id] in order else "?"
            out.append("<tr>")
            out.append(f"<td class='role'>{esc(role)}</td>")
            for measure in system:
                cells, _ = render_measure_cells(
                    measure,
                    part_id,
                    conversion,
                    profile,
                    ascii_mode,
                    staff_parts_for.get(part_id),
                    show_octave=show_octave,
                    by_event=by_event,
                )
                out.append(f"<td>{esc(' '.join(cells))}</td>")
            out.append("</tr>")
            for lyric_rows in verse_rows:
                cells_by_measure = lyric_rows.get(part_id, {})
                if not any(any(cells_by_measure.get(m.measure_id, [])) for m in system):
                    continue
                out.append("<tr>")
                out.append("<td class='role lyric'></td>")
                for measure in system:
                    row = cells_by_measure.get(measure.measure_id, [])
                    out.append(f"<td class='lyric'>{esc(' '.join(row).strip())}</td>")
                out.append("</tr>")
        out.append("</table>")
        out.append(
            f"<p><small>bars {esc(str(system[0].label))}–{esc(str(system[-1].label))}</small></p>"
        )

    out.append("</body></html>")
    return "\n".join(out), findings