"""Deterministic movable-do sol-fa conversion engine (spec Part 6).

Pure function. Same inputs -> identical output. No I/O, clock, randomness,
network, framework, database, OMR or AI. Syllables come from a data-driven
convention profile; nothing is hard-coded here.

Design notes (also in docs/DECISIONS.md):
- The **doh** is the anchor for degree and octave computation. For a major key
  the doh is the tonic; for la-based minor the doh is the relative-major tonic
  (C major for A minor). Degrees use the *spelled step offset* from the doh
  letter, never semitones alone, so C# and Db stay distinct.
- Chromatic selection is spelling-in-context: the difference between the
  note's actual alter and the scale's expected alter for its letter determines
  raised vs lowered, then the profile table (with minor overrides) picks the
  syllable.
- Rests convert to an empty cell; their SolfaResult carries no syllable.
- Unsupported theory (double accidentals, unstated chromatic names) yields an
  error/review finding that names the event - never a silent approximation.
"""

from __future__ import annotations

from pydantic import BaseModel

from music_engine.exceptions import UnsupportedTheoryError
from music_engine.models.findings import VerificationFinding
from music_engine.models.score import (
    KeyContext,
    Measure,
    MusicEvent,
    NormalizedScore,
    WrittenPitch,
)
from music_engine.models.solfa import ConversionResult, SolfaResult
from music_engine.solfa.octave import doh_reference_for, lower_staff_part_ids, marker_for_rank, octave_rank
from music_engine.solfa.profiles import (
    DEFAULT_PROFILE_ID,
    ConventionProfile,
    ProfileRegistry,
)
from music_engine.theory.keys import (
    STEPS,
    TonicPitch,
    major_tonic_of_fifths,
    parse_tonic,
    signature_alter,
    tonic_for,
    transpose_tonic,
)

_ORDER_SUFFIX = ("th", "st", "nd", "rd", "th", "th", "th")


class ConversionOptions(BaseModel):
    """Knobs exposed for tests and future UI; defaults are the spec defaults."""

    ascii_marks: bool = False  # plain-text fallback: d, and d' instead of sub/super marks
    show_rest_symbol: bool = False  # blank cells by default


def _doh_tonic(fifths: int, mode: str, profile: ConventionProfile) -> TonicPitch:
    if profile.minor_basis == "la":
        # la-based minor shares the relative major's doh.
        return major_tonic_of_fifths(fifths)
    return tonic_for(fifths, mode)


def _expected_alter(
    step: str, fifths: int, mode: str, offset: int, profile: ConventionProfile
) -> int:
    """The alteration the *scale* prescribes for the (doh + offset)-th letter.

    The key signature already carries the accidentals the mode needs (A minor
    with fifths=0 prescribes naturals); the profile's ``minor_syllables`` table
    then names the degree (do re *me* fa so *le* te for doh-based minor).
    """
    del mode, offset, profile
    return signature_alter(step, fifths)


def _chromatic_name(
    profile: ConventionProfile,
    minor: bool,
    offset: int,
    direction: int,
) -> str | None:
    """Profile lookup for a raised (direction=+1) or lowered (-1) colour."""
    if direction > 0:
        if minor:
            override = profile.minor_raise_overrides.get(str(offset))
            if override:
                return override
        return profile.raise_table.get(str(offset))
    if minor:
        override = profile.minor_lower_overrides.get(str(offset))
        if override:
            return override
    return profile.lower_table.get(str(offset))


def _degree_text(offset: int) -> str:
    return f"{offset + 1}{_ORDER_SUFFIX[offset]}"


def _active_fifths(measure: Measure, fallback: int) -> int:
    if measure.key_signature is not None:
        return measure.key_signature.fifths
    return fallback


def _mode_of(measure: Measure, context: KeyContext) -> str:
    """The operative mode for a measure.

    The requested context mode always governs; a file-declared mode that
    contradicts it only surfaces later as the R_MODE_CONFLICT review finding
    (M2 keeps one mode per conversion run; mode changes are an M3 feature).
    """
    return context.mode


def _relative_major(tonic: TonicPitch) -> TonicPitch:
    """The doh for a la-based minor key with the given (minor) tonic."""
    return transpose_tonic(tonic, 2, 3)


def _key_tonic(doh: TonicPitch, mode: str, profile: ConventionProfile) -> TonicPitch:
    """The musical tonic (the 'home' scale note) implied by the doh and mode."""
    if mode == "major" or profile.minor_basis == "doh":
        return doh
    return transpose_tonic(doh, -2, -3)


def _convert_note(
    event: MusicEvent,
    doh: TonicPitch,
    key_tonic: TonicPitch,
    mode: str,
    fifths: int,
    profile: ConventionProfile,
    options: ConversionOptions,
    lower_staff: bool = False,
) -> SolfaResult:
    """Convert one note event into a SolfaResult (never raises for theory)."""
    pitch: WrittenPitch | None = event.pitch
    assert pitch is not None, "converter handles rest events upstream"
    offset = (STEPS.index(pitch.step) - doh.letter_index) % 7
    minor = mode == "minor"

    effective = pitch.alter
    expected = _expected_alter(pitch.step, fifths, mode, offset, profile)
    diff = effective - expected

    trace_parts: list[str] = []

    if diff == 0:
        syllable = profile.diatonic_syllable(offset, minor)
        letter = profile.diatonic_letter(offset)
        trace_parts.append(f"diatonic {_degree_text(offset)} ({syllable})")
    elif abs(diff) >= 2:
        # Double accidental against the scale: no conventional sol-fa name.
        syllable = None
        letter = None
        trace_parts.append(f"double alteration ({'+' if diff > 0 else '-'}2): unsupported")
    else:
        name = None
        if (
            minor
            and profile.minor_basis == "doh"
            and diff > 0
            and offset in (5, 6)
            and signature_alter(pitch.step, fifths + 3) == pitch.alter
        ):
            # Harmonic/melodic minor (doh-based): the raised 6th/7th coincide
            # with the parallel-major diatonic tones (C minor: A natural -> la,
            # B natural -> ti), so they take the major-table name before any
            # chromatic colour. La-based minor resolves its 6th/7th through the
            # raise table instead. Q3 decision (D12): A.2 names, no overrides.
            name = profile.syllables[offset]
            trace_parts.append(
                f"raised to the parallel-major scale tone ({name}); "
                "harmonic/melodic minor"
            )
        if name is None:
            name = _chromatic_name(profile, minor, offset, diff)
        if name is None:
            base = profile.diatonic_syllable(offset, minor)
            arrow = "raised" if diff > 0 else "lowered"
            letter = None
            syllable = f"{base}{'^' if diff > 0 else 'v'}"
            trace_parts.append(f"no conventional name for {arrow} {base}; using {syllable!r}")
        else:
            syllable = name
            letter = name  # chromatic letters keep their full name
            trace_parts.append(f"{'raised' if diff > 0 else 'lowered'} colour of "
                               f"{_degree_text(offset)} ({name})")

    sounding = pitch.sounding_midi
    ref = doh_reference_for(doh.pc, profile.octave_reference, profile.octave_tie_resolves, lower_staff)
    rank = octave_rank(sounding, ref)
    direction = "" if rank == 0 else ("above" if rank > 0 else "below")
    marker = marker_for_rank(rank, options.ascii_marks)

    result = SolfaResult(
        event_id=event.event_id,
        tonic=key_tonic.name(),
        mode=mode,
        diatonic_degree=_degree_text(offset),
        chromatic_alteration=diff,
        syllable=syllable,
        letter=letter,
        octave_marker=marker,
        octave_direction=direction,
        profile_id=profile.id,
        profile_version=profile.version,
    )
    return result


def _trace_text(
    event: MusicEvent,
    doh: TonicPitch,
    mode: str,
    result: SolfaResult,
    rank: int,
) -> str:
    if event.kind == "rest":
        return "rest"
    pitch = event.pitch
    assert pitch is not None
    key_name = "major" if mode == "major" else "minor (la-based)"
    syllable_text = result.syllable or "(no syllable)"
    colour = "diatonic" if result.chromatic_alteration == 0 else (
        "raised" if result.chromatic_alteration > 0 else "lowered"
    )
    octave_text = "unmarked" if rank == 0 else (
        "above reference" if rank > 0 else "below reference"
    )
    return (
        f"{pitch.step}{pitch.alter:+d}{pitch.octave} in {doh.name()} {key_name} -> "
        f"{colour} {result.diatonic_degree}, alteration {result.chromatic_alteration:+d} -> "
        f"{syllable_text!r}, octave: {octave_text}"
    )


def convert_score(
    score: NormalizedScore,
    key_context: KeyContext,
    profile_id: str = DEFAULT_PROFILE_ID,
    options: ConversionOptions | None = None,
) -> ConversionResult:
    """Convert a normalized SATB score to movable-do sol-fa.

    Pure: identical inputs give byte-identical outputs. Raises
    :class:`UnsupportedTheoryError` for a key/mode the model cannot express;
    per-note theory problems become findings so the rest of the score
    still converts and the UI can show exactly what needs a human.
    """
    opts = options or ConversionOptions()
    registry = ProfileRegistry()
    profile = registry.get(profile_id)

    if key_context.mode not in ("major", "minor"):
        raise UnsupportedTheoryError(
            f"mode {key_context.mode!r} is unsupported (supported: major, minor)"
        )

    try:
        context_tonic = parse_tonic(key_context.tonic)
    except ValueError as exc:
        raise UnsupportedTheoryError(f"cannot parse tonic {key_context.tonic!r}: {exc}") from exc

    findings: list[VerificationFinding] = []
    results: list[SolfaResult] = []
    key_changes: list[dict[str, str]] = []

    measures = score.measures
    if not measures:
        raise UnsupportedTheoryError("the score contains no measures to convert")

    # First key signature governs until a measure states another one.
    first_fifths = (
        measures[0].key_signature.fifths if measures[0].key_signature is not None else 0
    )
    if (
        measures[0].key_signature is not None
        and measures[0].key_signature.mode in ("major", "minor")
        and measures[0].key_signature.mode != key_context.mode
    ):
        findings.append(
            VerificationFinding(
                code="R_MODE_CONFLICT",
                severity="review",
                message=(
                    f"The file declares mode {measures[0].key_signature.mode!r} but the "
                    f"requested conversion mode is {key_context.mode!r}; the requested "
                    "mode governs this run. Confirm in the interpretation panel."
                ),
                origin="deterministic",
            )
        )

    lower_parts = lower_staff_part_ids(score.parts)
    prev_fifths: int | None = None
    prev_doh: TonicPitch | None = None
    first_mode = (
        _mode_of(measures[0], key_context)
        if measures[0].key_signature is not None
        else key_context.mode
    )
    doh = _doh_tonic(first_fifths, first_mode, profile)

    # The doh from the signature must agree with the requested tonic; otherwise
    # the requested tonic governs (user override) and we say so.
    expected_doh = context_tonic
    if key_context.mode == "minor" and profile.minor_basis == "la":
        expected_doh = _relative_major(context_tonic)
    if key_context.source in ("user", "explicit") and doh.name() != expected_doh.name():
        findings.append(
            VerificationFinding(
                code="R_TONIC_SIG_MISMATCH",
                severity="review",
                message=(
                    f"Key signature suggests doh {doh.name()} but the requested tonic is "
                    f"{context_tonic.name()}; the requested tonic governs. Verify the reading."
                ),
                origin="deterministic",
            )
        )
        doh = expected_doh

    for measure in measures:
        fifths = _active_fifths(measure, first_fifths)
        mode_here = _mode_of(measure, key_context)
        if prev_fifths is not None and fifths != prev_fifths:
            new_doh = _doh_tonic(fifths, mode_here, profile)
            assert prev_doh is not None
            marker_letter_offset = (new_doh.letter_index - prev_doh.letter_index) % 7
            marker_letter = profile.diatonic_letter(marker_letter_offset)
            key_changes.append(
                {
                    "measure_id": measure.measure_id,
                    "marker": f"d = {marker_letter}",
                    "old_doh": prev_doh.name(),
                    "new_doh": new_doh.name(),
                }
            )
            findings.append(
                VerificationFinding(
                    code="R_KEY_CHANGED",
                    severity="review",
                    message=(
                        f"Key signature changes to {fifths} fifths at measure "
                        f"{measure.measure_id!r}; new doh {new_doh.name()} "
                        f"(marker: d = {marker_letter}). Confirm the reading."
                    ),
                    affected=[measure.measure_id],
                    origin="deterministic",
                )
            )
            doh = new_doh
        prev_fifths = fifths
        prev_doh = doh

        for event in measure.events:
            if event.kind == "rest":
                results.append(
                    SolfaResult(
                        event_id=event.event_id,
                        tonic=doh.name(),
                        mode=mode_here,
                        syllable=None,
                        letter=None,
                        profile_id=profile.id,
                        profile_version=profile.version,
                        trace="rest",
                    )
                )
                continue
            if event.kind != "note" or event.pitch is None:
                continue
            if abs(event.pitch.alter) > 2:
                findings.append(
                    VerificationFinding(
                        code="E_ALIAS_TOO_FAR",
                        severity="error",
                        message=(
                            f"event {event.event_id!r} carries alteration "
                            f"{event.pitch.alter:+d}; sol-fa has no name for it"
                        ),
                        affected=[event.event_id],
                        origin="deterministic",
                    )
                )
                continue
            lower = event.part_id in lower_parts
            result = _convert_note(
                event, doh, _key_tonic(doh, mode_here, profile), mode_here, fifths, profile, opts, lower
            )
            rank = octave_rank(
                event.pitch.sounding_midi,
                doh_reference_for(doh.pc, profile.octave_reference, profile.octave_tie_resolves, lower),
            )
            result.trace = _trace_text(event, doh, mode_here, result, rank)
            if result.syllable is None or result.letter is None:
                double = abs(result.chromatic_alteration) >= 2
                findings.append(
                    VerificationFinding(
                        code="E_DOUBLE_ACCIDENTAL" if double else "E_NO_SYLLABLE",
                        severity="error" if double else "review",
                        message=(
                            f"event {event.event_id!r}: "
                            + (
                                "double accidental relative to the scale; sol-fa has no "
                                "conventional name"
                                if double
                                else f"no conventional sol-fa name in profile {profile.id!r}"
                            )
                            + f" ({result.trace}); confirm the intended reading."
                        ),
                        affected=[event.event_id, measure.measure_id],
                        origin="deterministic",
                    )
                )
            results.append(result)

    if key_context.source == "inferred":
        findings.append(
            VerificationFinding(
                code="R_KEY_INFERRED",
                severity="review",
                message=(
                    f"Tonic/mode were inferred ({key_context.tonic} {key_context.mode}); "
                    "confirm them in the interpretation panel."
                ),
                origin="deterministic",
            )
        )

    return ConversionResult(
        profile_id=profile.id,
        profile_version=profile.version,
        results=results,
        findings=findings,
        key_changes=key_changes,
    )
