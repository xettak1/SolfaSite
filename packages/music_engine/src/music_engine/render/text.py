"""Plain-text SATB sol-fa renderer.

Punctuation comes from the convention profile: ``|`` bars, ``:`` beats,
``.`` half-beats, ``-`` held notes, blank cells for rests. The syllables and
octave marks come from the ConversionResult; the renderer only lays them out
on the SATB beat grid. Parts sharing a staff share its beat grid: a beat with
an event in another part on that staff is silent in this part, not an unknown
gap. A beat with no event anywhere on the staff still raises a review finding.
"""

from __future__ import annotations

from fractions import Fraction

from music_engine.models.findings import VerificationFinding
from music_engine.models.score import Measure, MusicEvent, NormalizedScore, TimeSignature
from music_engine.models.solfa import ConversionResult, SolfaResult
from music_engine.solfa.profiles import ConventionProfile
from music_engine.theory.keys import parse_tonic, transpose_tonic

_ROLE_ORDER = ("S", "A", "T", "B")


def beat_length(ts: TimeSignature | None) -> Fraction:
    """The length of one *beat* in quarters for the given time signature.

    Simple meters take the beat from the denominator (2/4 and 4/4 -> quarter,
    2/2 -> half, 3/8 -> eighth). Compound meters - numerator >= 6 and divisible
    by 3 (6/8, 9/8, 12/8, 6/4, 6/16 ...) - take a dotted beat three units long
    (6/8 -> dotted quarter, two beats per bar). An unknown signature falls back
    to a quarter-note beat.
    """
    if ts is None:
        return Fraction(1)
    unit = Fraction(4, ts.denominator)
    if ts.numerator >= 6 and ts.numerator % 3 == 0:
        return unit * 3  # compound meter: dotted beat (e.g. 6/8 -> dotted quarter)
    return unit


def separators(ts: TimeSignature | None, profile: ConventionProfile) -> tuple[str, str]:
    """The ``(beat separator, sub-beat separator)`` for one meter.

    Compound meters (numerator >= 6 and divisible by 3: 6/8, 9/8 ...) print
    three eighth slots per dotted beat: ``:`` between eighths and ``/`` between
    the beat groups, with the measure line wrapped in bars:
    ``| d : r : m / f : s : l |`` for 6/8 (owner format directive).
    Simple meters (2/4, 3/4, 4/4 ...) keep the profile's ':' beat and '.'
    half-beat punctuation.
    """
    if ts is not None and ts.numerator >= 6 and ts.numerator % 3 == 0:
        return " / ", " : "
    return profile.beat_separator, profile.half_beat_separator


def _is_compound_measure(ts: TimeSignature | None) -> bool:
    """True when the meter is a compound meter (6/8, 9/8, 12/8, ...)."""
    return ts is not None and ts.numerator >= 6 and ts.numerator % 3 == 0


def doh_by_measure(score: NormalizedScore, conversion: ConversionResult, profile: ConventionProfile) -> dict[str, str]:
    """measure_id -> the doh in effect there (e.g. "F", "Bb"), following key changes.

    Empty when nothing was converted. A rest result records the doh itself; a
    note result records the key tonic, which for la-based minor is the la.
    """
    if conversion.key_changes:
        doh = conversion.key_changes[0]["old_doh"]
    else:
        first = next(iter(conversion.results), None)
        if first is None:
            return {}
        doh = first.tonic
        if first.trace != "rest" and first.mode == "minor" and profile.minor_basis == "la":
            doh = transpose_tonic(parse_tonic(first.tonic), 2, 3).name()
    changes = {change["measure_id"]: change["new_doh"] for change in conversion.key_changes}
    result: dict[str, str] = {}
    for measure in score.measures:
        doh = changes.get(measure.measure_id, doh)
        result[measure.measure_id] = doh
    return result


def doh_label(doh: str, mode: str, profile: ConventionProfile) -> str:
    """The sol-fa key line: "Doh = F"; a minor key also names its tonic, "Doh = C (A minor)"."""
    if mode != "minor":
        return f"Doh = {doh}"
    tonic = doh if profile.minor_basis == "doh" else transpose_tonic(parse_tonic(doh), -2, -3).name()
    return f"Doh = {doh} ({tonic} minor)"


def results_by_event(conversion: ConversionResult) -> dict[str, SolfaResult]:
    """Index conversion results by event id for repeated per-measure rendering."""
    return {result.event_id: result for result in conversion.results}


def render_measure_cells(
    measure: Measure,
    part_id: str,
    conversion: ConversionResult,
    profile: ConventionProfile,
    ascii_mode: bool,
    shared_staff_part_ids: set[str] | None = None,
    show_octave: bool = True,
    by_event: dict[str, SolfaResult] | None = None,
) -> tuple[list[str], list[VerificationFinding]]:
    """Render one measure for one part into beat cells (with sub-cells dotted in).

    Callers rendering many measures should pass ``by_event`` (see
    :func:`results_by_event`) so the lookup is built once, not per measure.
    """
    if by_event is None:
        by_event = results_by_event(conversion)
    events = [e for e in measure.events if e.part_id == part_id]
    staff_part_ids = shared_staff_part_ids if shared_staff_part_ids is not None else {part_id}
    findings: list[VerificationFinding] = []
    cells: list[str] = []

    start = measure.start_offset_f
    ts = measure.time_signature
    blen = beat_length(ts)
    length = measure.total_length_f
    grid_events = [
        event for event in measure.events if event.part_id in staff_part_ids
    ]
    if grid_events:
        content_extent = max(e.onset_f + e.duration_f for e in grid_events) - start
        if content_extent > 0:
            # Pickup/under-full bars use one shared extent for all parts on a staff.
            length = min(length, content_extent) if length is not None else content_extent
    if length is None:
        return [], findings
    if length <= 0:
        return [], findings

    n_beats = int((length + blen - Fraction(1, 64)) // blen)
    covered_to = start

    for beat_index in range(n_beats):
        beat_start = start + blen * beat_index
        beat_end = beat_start + blen
        window = [e for e in events if e.onset_f < beat_end and e.onset_f + e.duration_f > beat_start]
        if not window:
            shared_staff_has_event = any(
                event.part_id in staff_part_ids
                and event.onset_f < beat_end
                and event.onset_f + event.duration_f > beat_start
                for event in measure.events
            )
            if shared_staff_has_event:
                cells.append("")
                covered_to = max(covered_to, beat_end)
                continue
            cells.append("?")
            findings.append(
                VerificationFinding(
                    code="W_RENDER_GAP",
                    severity="review",
                    message=(
                        f"measure {measure.measure_id!r}: part {part_id!r} has no event "
                        f"covering beat {beat_index + 1}; render shows '?'. Add a rest "
                        "or note in a correction."
                    ),
                    affected=[measure.measure_id, part_id],
                    origin="deterministic",
                )
            )
            covered_to = max(covered_to, beat_end)
            continue

        if len(window) == 1 and window[0].onset_f == beat_start and window[0].duration_f >= blen:
            event = window[0]
            result = by_event.get(event.event_id)
            if result is None:
                cells.append("?")
                continue
            if event.tie in ("stop", "continue"):
                cells.append(profile.hold_symbol)
            else:
                if event.kind == "rest":
                    cells.append(profile.rest_symbol if options_rest(profile) else "")
                else:
                    cells.append(_syl_text(result, profile, ascii_mode, show_octave))
            covered_to = max(covered_to, beat_end)
            continue

        beat_sep, sub_sep = separators(ts, profile)
        if not _is_compound_measure(ts):
            placed = _curwen_pulse(window, beat_start, blen, by_event, profile, ascii_mode, show_octave)
            if placed is not None:
                cells.append(placed)
                covered_to = max(covered_to, beat_end)
                continue

        # Sub-divided beat: lay the smallest common grid out across the window.
        min_dur = min(e.duration_f for e in window if e.duration_f >= 0) or blen
        n_sub = max(1, int(blen / min_dur)) if blen >= min_dur else 1
        n_sub = min(n_sub, 4)
        sub_len = blen / n_sub
        sub_cells: list[str] = []
        for sub in range(n_sub):
            win_start = beat_start + sub_len * sub
            covering = [
                e for e in window if e.onset_f <= win_start and e.onset_f + e.duration_f > win_start
            ]
            if not covering:
                sub_cells.append("")
                continue
            event = min(covering, key=lambda e: e.onset_f)
            if event.kind == "rest":
                # A rest never carries a held mark; a rest is simply silent.
                sub_cells.append(profile.rest_symbol if options_rest(profile) else "")
                continue
            if event.tie in ("stop", "continue"):
                sub_cells.append(profile.hold_symbol)
                continue
            if event.onset_f < win_start:  # sounding on from an earlier slot
                sub_cells.append(profile.hold_symbol)
                continue
            result = by_event.get(event.event_id)
            if result is None or result.syllable is None:
                sub_cells.append("?")
                findings.append(
                    VerificationFinding(
                        code="W_RENDER_NO_RESULT",
                        severity="review",
                        message=(
                            f"event {event.event_id!r} has no sol-fa result to render."
                        ),
                        affected=[event.event_id],
                        origin="deterministic",
                    )
                )
                continue
            sub_cells.append(_syl_text(result, profile, ascii_mode, show_octave))
        cells.append(sub_sep.join(sub_cells))

    del covered_to
    return cells, findings


_QUARTER_PLACES = {Fraction(0), Fraction(1, 4), Fraction(1, 2), Fraction(3, 4)}


def _curwen_pulse(
    window: list[MusicEvent],
    beat_start: Fraction,
    blen: Fraction,
    by_event: dict[str, SolfaResult],
    profile: ConventionProfile,
    ascii_mode: bool,
    show_octave: bool,
) -> str | None:
    """One divided pulse in Curwen punctuation, as printed sol-fa sheets show it.

    ``.`` marks the half pulse, ``,`` a quarter step and ``.,`` the three-quarter
    point; a note held from before the pulse prints ``-`` and a rest is blank:
    ``d .r``, ``d .,r``, ``d ,r .m ,f``, ``- .f ,f``. Returns None when a note
    starts off the quarter grid (triplets, finer values), which the caller
    lays out on an even grid instead.
    """
    places: list[tuple[Fraction, str]] = []
    for event in sorted(window, key=lambda e: e.onset_f):
        place = (event.onset_f - beat_start) / blen
        if place < 0:
            # Sounding into this pulse from before it: held (a rest stays blank).
            places.append((Fraction(0), "" if event.kind == "rest" else profile.hold_symbol))
            continue
        if place not in _QUARTER_PLACES:
            return None
        if event.kind == "rest":
            text = profile.rest_symbol if options_rest(profile) else ""
        elif event.tie in ("stop", "continue"):
            text = profile.hold_symbol
        else:
            result = by_event.get(event.event_id)
            if result is None or result.syllable is None:
                return None
            text = _syl_text(result, profile, ascii_mode, show_octave)
        places.append((place, text))
    if not places or places[0][0] != 0:
        places.insert(0, (Fraction(0), ""))
    half, quarter = profile.half_beat_separator, profile.quarter_beat_separator
    parts: list[str] = []
    previous: Fraction | None = None
    for place, text in places:
        if previous is None:
            parts.append(text)
        elif place == Fraction(1, 2):
            parts.append(half + text)
        elif place == Fraction(3, 4) and previous != Fraction(1, 2):
            parts.append(half + quarter + text)
        else:
            parts.append(quarter + text)
        previous = place
    if parts[0] == "" and len(parts) > 1:
        return " ".join(parts[1:]) if parts[1] else None
    return " ".join(parts)


def _metre_changes_line(score: NormalizedScore) -> str:
    """'metre: 4/4' or 'metre changes: metre 4/4; bar 5: 6/8'."""
    current: tuple[int, int] | None = None
    changes: list[str] = []
    for measure in score.measures:
        ts = measure.time_signature
        if ts is None:
            continue
        pair = (ts.numerator, ts.denominator)
        if current is None:
            current = pair
            changes.append(f"metre {pair[0]}/{pair[1]}")
        elif pair != current:
            current = pair
            changes.append(f"bar {measure.label}: {pair[0]}/{pair[1]}")
    if not changes:
        return ""
    if len(changes) == 1:
        return f"metre: {changes[0].split()[1]}"
    return "metre changes: " + "; ".join(changes)


def _extends(event: MusicEvent, verse: int) -> bool:
    """The melisma of this verse carries on over the note (MusicXML ``<extend/>``)."""
    if verse == 1:
        return event.lyric_extend
    return any(line.verse == verse and line.extend for line in event.more_lyrics)


def verse_count(score: NormalizedScore) -> int:
    """How many lines of words the score carries (0 when it has none)."""
    return max((e.verse_count for m in score.measures for e in m.events), default=0)


def _lyric_cells_by_measure(
    score: NormalizedScore,
    verse: int = 1,
) -> dict[str, dict[str, list[str]]]:
    """part_id -> measure_id -> lyric cell strings on the voice's beat grid (one verse).

    Hyphenation follows MusicXML ``syllabic`` (begin -> ``text-``, middle ->
    ``-text-``, end/single -> ``text``). A note marked ``<extend/>`` renders
    ``_`` and keeps the melisma open until the next note with a real lyric.
    """
    result: dict[str, dict[str, list[str]]] = {}
    for part in score.parts:
        per_measure: dict[str, list[str]] = {}
        melisma_open = False
        for measure in score.measures:
            events = sorted(
                (e for e in measure.events if e.part_id == part.part_id),
                key=lambda e: e.onset_f,
            )
            if not events:
                continue
            blen = beat_length(measure.time_signature)
            start = measure.start_offset_f
            content_extent = max(e.onset_f + e.duration_f for e in events) - start
            length = measure.total_length_f
            if content_extent > 0:
                length = min(length, content_extent) if length is not None else content_extent
            if length is None or length <= 0:
                continue
            n_beats = int((length + blen - Fraction(1, 64)) // blen)
            cells: list[str] = []
            for beat_index in range(n_beats):
                beat_start = start + blen * beat_index
                text = ""
                for event in events:
                    if event.onset_f != beat_start:
                        continue
                    words = event.lyric_for(verse)
                    if words is not None:
                        word, word_syllabic, word_extend = words
                        syllabic = word_syllabic or "single"
                        if syllabic == "begin":
                            text = f"{word}-"
                        elif syllabic == "middle":
                            text = f"-{word}-"
                        else:
                            text = word
                        melisma_open = word_syllabic == "single" and word_extend
                        break
                    if _extends(event, verse) and melisma_open:
                        text = "_"
                        break
                if text == "" and melisma_open:
                    covering = [
                        e
                        for e in events
                        if e.onset_f <= beat_start < e.onset_f + e.duration_f
                        and _extends(e, verse)
                    ]
                    if covering:
                        text = "_"
                cells.append(text)
            per_measure[measure.measure_id] = cells
        result[part.part_id] = per_measure
    return result


def options_rest(profile: ConventionProfile) -> bool:
    del profile
    return False


def _syl_text(result: SolfaResult, profile: ConventionProfile, ascii_mode: bool, show_octave: bool = True) -> str:
    marker = result.octave_marker if show_octave else ""
    if ascii_mode and marker:
        # Markers are rendered at conversion time; fold sub/superscript digits
        # back to the plain-text form (d' / d,) for ASCII-only output.
        marker = "".join(_ASCII_MARKERS.get(char, char) for char in marker)
    text = result.letter or (result.syllable or "")
    _ = profile
    return f"{text}{marker}"


_ASCII_MARKERS = {
    "¹": "'",
    "²": "''",
    "³": "'''",
    "₁": ",",
    "₂": ",,",
    "₃": ",,,",
}


def render_score_text(
    score: NormalizedScore,
    conversion: ConversionResult,
    profile: ConventionProfile,
    ascii_mode: bool = False,
    show_lyrics: bool = True,
    show_octave: bool = True,
) -> tuple[str, list[VerificationFinding]]:
    """Full SATB text layout: one line per voice, measures separated by bars.

    With ``show_lyrics`` a lyrics line follows each voice line, aligned to the
    same beat grid (hyphenated syllables per MusicXML ``syllabic``, ``_`` for
    melisma continuation). Repeat barlines (``|:`` / ``:|``), volta endings
    (``[n]``) and metre changes are annotated.
    """
    findings: list[VerificationFinding] = []
    roles: dict[str, str] = {p.part_id: p.voice_role for p in score.parts}
    parts_by_staff: dict[int, set[str]] = {}
    for part in score.parts:
        parts_by_staff.setdefault(part.staff_index, set()).add(part.part_id)
    lines: list[str] = []
    keys = list(roles)
    keys.sort(key=lambda pid: (_ROLE_ORDER.index(roles[pid]) if roles[pid] in _ROLE_ORDER else 4, pid))

    verses = [
        _lyric_cells_by_measure(score, verse) for verse in range(1, verse_count(score) + 1)
    ] if show_lyrics else []
    by_event = results_by_event(conversion)
    staff_parts_for = {part.part_id: parts_by_staff[part.staff_index] for part in score.parts}

    for part_id in keys:
        measure_texts: list[str] = []
        compound_line = False
        for measure in score.measures:
            cells, cell_findings = render_measure_cells(
                measure,
                part_id,
                conversion,
                profile,
                ascii_mode,
                staff_parts_for.get(part_id),
                show_octave,
                by_event,
            )
            findings.extend(cell_findings)
            beat_sep, _sub_sep = separators(measure.time_signature, profile)
            if _is_compound_measure(measure.time_signature):
                body = f" {beat_sep.join(cells)} "
            else:
                # Printed sol-fa spacing: a space before each pulse mark, "d :r .m :f".
                body = f" {(' ' + beat_sep).join(cells)} "
            left = "|: " if measure.repeat_start else ""
            if measure.repeat_ending is not None:
                left = f"[{measure.repeat_ending}] {left}"
            right = " :|" if measure.repeat_end else ""
            measure_texts.append(f"{left}{body}{right}")
            if _is_compound_measure(measure.time_signature):
                compound_line = True
        role_label = roles[part_id] if roles[part_id] in _ROLE_ORDER else "?"
        # Compound lines get one pair of bars around the whole line, measures
        # still separated inside by '|' -> "| m1 | m2 |" (never "| m1 ||| m2 |").
        joined = "|".join(measure_texts).strip()
        if compound_line:
            joined = f"| {joined} |"
        lines.append(f"{role_label}: {joined}")

        for verse, lyrics_by_part in enumerate(verses, start=1):
            lyric_cells = lyrics_by_part.get(part_id)
            if lyric_cells is None:
                continue
            lyric_texts: list[str] = []
            for measure in score.measures:
                lyric_texts.append(" " + " ".join(lyric_cells.get(measure.measure_id, [])) + " ")
            joined = "|".join(lyric_texts).strip()
            if joined.strip("| :"):
                lines.append(f"{role_label}l{verse if verse > 1 else ''}: {joined}")

    if conversion.key_changes:
        change_texts = [
            f"bar {change['measure_id']}: {change['marker']}"
            for change in conversion.key_changes
        ]
        lines.insert(0, f"key changes: {'; '.join(change_texts)}")

    metre_line = _metre_changes_line(score)
    if metre_line:
        lines.insert(0, metre_line)

    return "\n".join(lines), findings
