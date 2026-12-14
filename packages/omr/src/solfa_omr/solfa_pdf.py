"""Read SolfaSite text notation from PDF and reconstruct a canonical score."""

from __future__ import annotations

import io
import re
import shutil
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Literal, cast

from music_engine.exceptions import MusicEngineError
from music_engine.models.findings import VerificationFinding
from music_engine.models.score import (
    KeyContext,
    KeySignature,
    Measure,
    MusicEvent,
    NormalizedScore,
    Part,
    TimeSignature,
    WrittenPitch,
    format_fraction,
)
from music_engine.solfa.octave import doh_reference_for, part_is_lower_staff
from music_engine.solfa.profiles import DEFAULT_PROFILE_ID, ConventionProfile, ProfileRegistry
from music_engine.theory.keys import (
    STEPS,
    TonicPitch,
    major_tonic_of_fifths,
    minor_tonic_of_fifths,
    parse_tonic,
    signature_alter,
    transpose_tonic,
)
from solfa_omr.source import SourceValidationError, validate_source


class SolfaPDFError(ValueError):
    """The PDF is unreadable or its sol-fa notation cannot be parsed safely."""


@dataclass(frozen=True)
class ParsedSolfaPDF:
    score: NormalizedScore
    context: KeyContext
    findings: list[VerificationFinding]
    used_ocr: bool
    profile_id: str


def extract_pdf_text(data: bytes, filename: str) -> tuple[str, bool]:
    """Extract text page by page; use local Tesseract only for image-only pages."""
    try:
        info = validate_source(data, filename)
    except SourceValidationError as exc:
        raise SolfaPDFError(str(exc)) from exc
    if info.kind != "pdf":
        raise SolfaPDFError("Reverse conversion accepts a PDF file")
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(data)
    pages: list[str] = []
    used_ocr = False
    try:
        for index, page in enumerate(document):
            textpage = page.get_textpage()
            text = textpage.get_text_range().strip()
            if not text:
                text = _ocr_page(page, index + 1)
                used_ocr = True
            pages.append(text)
    finally:
        document.close()
    combined = "\n".join(page for page in pages if page)
    if not combined.strip():
        raise SolfaPDFError("No readable sol-fa text was found in the PDF")
    return combined, used_ocr


def _ocr_page(page: object, page_number: int) -> str:
    executable = shutil.which("tesseract")
    if not executable:
        raise SolfaPDFError(
            f"PDF page {page_number} has no text layer; install Tesseract OCR locally to read scanned sol-fa PDFs"
        )
    try:
        image = page.render(scale=3).to_pil()  # type: ignore[attr-defined]
        stream = io.BytesIO()
        image.save(stream, format="PNG")
        result = subprocess.run(
            [executable, "stdin", "stdout", "--psm", "6"],
            input=stream.getvalue(),
            capture_output=True,
            timeout=45,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SolfaPDFError(f"OCR failed on PDF page {page_number}: {exc}") from exc
    if result.returncode:
        details = result.stderr.decode("utf-8", errors="replace")[-500:]
        raise SolfaPDFError(f"OCR failed on PDF page {page_number}: {details}")
    return result.stdout.decode("utf-8", errors="replace").strip()


def _fifths_for_key(tonic: TonicPitch, mode: str) -> int:
    for fifths in range(-7, 8):
        candidate = major_tonic_of_fifths(fifths) if mode == "major" else minor_tonic_of_fifths(fifths)
        if candidate == tonic:
            return fifths
    raise SolfaPDFError(f"No standard key signature matches {tonic.name()} {mode}")


def _doh_pitch(tonic: TonicPitch, mode: str, profile: ConventionProfile) -> TonicPitch:
    if mode == "minor" and profile.minor_basis == "la":
        return transpose_tonic(tonic, 2, 3)
    return tonic


def _strip_octave_marker(token: str) -> tuple[str, int]:
    match = re.fullmatch(r"(.*?)(['`,¹²³₁₂₃]*)", token)
    if not match:
        raise SolfaPDFError(f"Invalid sol-fa symbol {token!r}")
    symbol, marker = match.groups()
    # A superscript / subscript digit is a count (² = two octaves up), not one mark.
    rank = marker.count("'") + sum(marker.count(mark) * size for size, mark in enumerate("¹²³", start=1))
    rank -= marker.count(",") + marker.count("`")
    rank -= sum(marker.count(mark) * size for size, mark in enumerate("₁₂₃", start=1))
    return symbol, rank


def _symbol_pitch(
    token: str,
    tonic: TonicPitch,
    mode: str,
    fifths: int,
    profile: ConventionProfile,
    dohreference: int,
) -> WrittenPitch:
    symbol, rank = _strip_octave_marker(token)
    doh = _doh_pitch(tonic, mode, profile)
    doh_index = STEPS.index(doh.letter)

    offset: int | None = None
    direction = 0
    if symbol in profile.letters:
        offset = profile.letters.index(symbol)
    else:
        # The profile's own spellings decide: in Curwen "re" is raised ray and
        # "me"/"te" are the plain 3rd and 7th.
        syllable_table = profile.minor_syllables if mode == "minor" else profile.syllables
        if symbol in syllable_table:
            offset = syllable_table.index(symbol)
        elif symbol in profile.syllables:
            offset = profile.syllables.index(symbol)
            direction = 1
    if offset is None:
        for chromatic_direction, chromatic_table in ((1, profile.raise_table), (-1, profile.lower_table)):
            for degree_text, name in chromatic_table.items():
                if name == symbol:
                    offset, direction = int(degree_text), chromatic_direction
                    break
            if offset is not None:
                break
    if offset is None and mode == "minor" and profile.minor_basis == "doh":
        for degree_text, name in profile.minor_raise_overrides.items():
            if name == symbol:
                offset, direction = int(degree_text), 1
                break
        if offset is None:
            for degree_text, name in profile.minor_lower_overrides.items():
                if name == symbol:
                    offset, direction = int(degree_text), -1
                    break
        if offset is None:
            for scale_degree in (5, 6):
                if profile.syllables[scale_degree] == symbol:
                    offset, direction = scale_degree, 1
                    break
    if offset is None and symbol[-1:] in {"^", "v"} and symbol[:-1] in profile.letters:
        offset = profile.letters.index(symbol[:-1])
        direction = 1 if symbol[-1] == "^" else -1
    if offset is None:
        raise SolfaPDFError(f"Unsupported sol-fa symbol {token!r}; use a profile syllable or letter")

    letter_index = doh_index + offset
    step = cast(Literal["C", "D", "E", "F", "G", "A", "B"], STEPS[letter_index % 7])
    octave = (dohreference // 12) - 1 + letter_index // 7 + rank
    alter = signature_alter(step, fifths) + direction
    if not -2 <= alter <= 2:
        raise SolfaPDFError(f"Symbol {token!r} implies an unsupported double accidental")
    return WrittenPitch(step=step, alter=alter, octave=octave)


# One symbol with its octave marks; an ASCII low mark "," is part of the
# symbol unless a note or hold follows it directly ("d,r" = d, then r a
# quarter later; "d," = low d).
_PULSE_TOKEN = re.compile(
    r"(?P<sym>(?:[A-Za-z]+[\^v]?|-)(?:['`¹²³₁₂₃]|,(?![A-Za-z\-]))*)|(?P<sep>\.,|\.|,)"
)

Slot = tuple[str, Fraction]  # symbol ("" = rest, "-" = hold) and its share of the pulse


def _pulse_slots(pulse: str) -> list[Slot]:
    """A pulse in Curwen punctuation -> slots: "." is the half pulse, "," a
    quarter step and ".," the three-quarter point ("d .,r", "- .f ,f").
    Without quarter marks the pulse splits evenly at each "." as before."""
    text = re.sub(r"\s+", "", pulse)
    tokens = [(m.lastgroup, m.group()) for m in _PULSE_TOKEN.finditer(text)]
    if "".join(value for _kind, value in tokens) != text or not any(
        kind == "sep" and "," in value for kind, value in tokens
    ):
        slots = text.split(".")
        return [(slot, Fraction(1, len(slots))) for slot in slots]
    placed: list[tuple[Fraction, str]] = []
    position = Fraction(0)
    pending = ""
    for kind, value in tokens:
        if kind == "sep":
            pending += value
            continue
        if pending:
            if "." in pending and "," in pending:
                position = Fraction(3, 4)
            elif pending.startswith("."):
                position = Fraction(1, 2)
            else:
                position = position + Fraction(len(pending), 4)
            pending = ""
        if placed and position <= placed[-1][0] or position >= 1:
            raise SolfaPDFError(f"Pulse {pulse.strip()!r} has punctuation that does not fit one pulse")
        placed.append((position, value))
    if not placed or placed[0][0] > 0:
        placed.insert(0, (Fraction(0), ""))
    ends = [place for place, _ in placed[1:]] + [Fraction(1)]
    return [(value, end - place) for (place, value), end in zip(placed, ends, strict=True)]


def _measure_groups(text: str, compound: bool) -> list[list[list[Slot]]]:
    bars = [part.strip() for part in text.split("|") if part.strip()]
    result: list[list[list[Slot]]] = []
    for bar in bars:
        beat_groups = bar.split("/") if compound else bar.split(":")
        measure: list[list[Slot]] = []
        for beat in beat_groups:
            if compound:
                slots = beat.split(":")
                measure.append([(re.sub(r"\s+", "", slot), Fraction(1, len(slots))) for slot in slots])
            else:
                measure.append(_pulse_slots(beat))
        result.append(measure)
    return result


def parse_solfa_text(
    text: str,
    *,
    tonic_override: str | None = None,
    mode_override: Literal["major", "minor"] | None = None,
    profile_override: str | None = None,
    source_name: str = "Sol-fa score",
) -> ParsedSolfaPDF:
    """Parse the labeled SolfaSite text layout into a score; refuse ambiguity."""
    tonic_match = re.search(r"(?im)^\s*key:\s*([A-G](?:#{1,2}|b{1,2})?)\s+(major|minor)\b", text)
    tonic_text = tonic_match.group(1) if tonic_match else None
    mode_text = tonic_match.group(2) if tonic_match else None
    # Sol-fa sheets name the key by its doh: "Doh = F", "Doh is Bb major",
    # "Doh = C (A minor)". Doh names the major key; a minor key names its tonic.
    doh_match = re.search(
        r"(?im)^\s*doh\s*(?:=|is)\s*([A-G](?:#{1,2}|b{1,2})?)(?:\s+(major))?"
        r"(?:\s*\(\s*([A-G](?:#{1,2}|b{1,2})?)\s+minor\s*\))?",
        text,
    )
    if tonic_text is None and doh_match:
        if doh_match.group(3):
            tonic_text, mode_text = doh_match.group(3), "minor"
        else:
            tonic_text, mode_text = doh_match.group(1), "major"
    tonic_text = tonic_override or tonic_text
    mode_text = mode_override or mode_text
    if not tonic_text or mode_text not in ("major", "minor"):
        raise SolfaPDFError(
            "The score must declare a key, such as 'Doh = F' or 'key: C major'; otherwise choose the key"
        )
    mode: Literal["major", "minor"] = cast(Literal["major", "minor"], mode_text)
    try:
        tonic = parse_tonic(tonic_text)
    except ValueError as exc:
        raise SolfaPDFError(str(exc)) from exc

    profile_match = re.search(r"(?im)^\s*profile:\s*([A-Za-z0-9_.-]+)\s*$", text)
    profile_id = profile_override or (profile_match.group(1) if profile_match else DEFAULT_PROFILE_ID)
    try:
        profile = ProfileRegistry().get(profile_id)
    except MusicEngineError as exc:
        raise SolfaPDFError(str(exc)) from exc

    if re.search(r"(?im)^\s*(?:metre changes|key changes):", text):
        raise SolfaPDFError("Phase 4 v1 requires one key signature and one time signature throughout")
    if re.search(r"\|:|:\||\[\d+\]", text):
        raise SolfaPDFError("Repeats and alternate endings are not supported in Phase 4 v1")
    metre_match = re.search(r"(?im)^\s*metre:\s*(\d+)\s*/\s*(\d+)\s*$", text)
    if not metre_match:
        raise SolfaPDFError("The score must declare one time signature, for example 'metre: 4/4'")
    signature = TimeSignature(numerator=int(metre_match.group(1)), denominator=int(metre_match.group(2)))
    if signature.numerator > 16 or signature.denominator not in (2, 4, 8, 16):
        raise SolfaPDFError("Supported time signatures use denominator 2, 4, 8, or 16 and at most 16 beats")

    rows: dict[str, list[str]] = {role: [] for role in ("S", "A", "T", "B")}
    title_match = re.search(r"(?m)^\s*==\s*(.+?)\s*$", text)
    for line in text.splitlines():
        if re.match(r"\s*(?:notes?\s*&\s*flags|review findings):", line, re.I):
            break
        match = re.match(r"\s*([SATB])\s*:\s*(.*)$", line, re.I)
        if match:
            rows[match.group(1).upper()].append(match.group(2).strip())
    populated = {role: lines for role, lines in rows.items() if lines}
    if not populated:
        raise SolfaPDFError("No S/A/T/B sol-fa rows were found")

    parts = [
        Part(
            part_id=role,
            label={"S": "Soprano", "A": "Alto", "T": "Tenor", "B": "Bass"}[role],
            voice_role=role,
            voice_role_source="explicit",
            clef="F-4" if role in ("T", "B") else "G-2",
            staff_index=2 if role in ("T", "B") else 1,
        )
        for role in ("S", "A", "T", "B")
        if role in populated
    ]
    compound = signature.numerator >= 6 and signature.numerator % 3 == 0
    grouped: dict[str, list[list[list[Slot]]]] = {
        role: [measure for row in lines for measure in _measure_groups(row, compound)]
        for role, lines in populated.items()
    }
    counts = {len(measures) for measures in grouped.values()}
    if len(counts) != 1:
        raise SolfaPDFError("Voice rows have different measure counts; align all parts and try again")
    measure_count = counts.pop()
    if not 1 <= measure_count <= 500:
        raise SolfaPDFError("The score must contain between 1 and 500 measures")

    fifths = _fifths_for_key(tonic, mode)
    reference_tonic = _doh_pitch(tonic, mode, profile)
    semitones = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
    reference_pc = (semitones[reference_tonic.letter] + reference_tonic.alter) % 12
    # Same unmarked octave as the forward converter; tenor and bass rows are
    # marked relative to the bass-staff doh under the "per_staff" setting.
    role_reference = {
        role: doh_reference_for(
            reference_pc, profile.octave_reference, profile.octave_tie_resolves, part_is_lower_staff(role)
        )
        for role in populated
    }

    measure_length = Fraction(4 * signature.numerator, signature.denominator)
    beat_length = Fraction(12, signature.denominator) if compound else Fraction(4, signature.denominator)
    measures: list[Measure] = []
    role_events: dict[str, list[list[MusicEvent]]] = {role: [] for role in populated}
    expected_groups = signature.numerator // 3 if compound else signature.numerator
    measure_group_counts = [len(grouped[next(iter(populated))][index]) for index in range(measure_count)]
    for m_index, count in enumerate(measure_group_counts):
        if any(len(grouped[role][m_index]) != count for role in populated):
            raise SolfaPDFError(f"Voice rows do not align in measure {m_index + 1}")
        if count != expected_groups:
            raise SolfaPDFError(
                f"Measure {m_index + 1} has {count} beat groups; {signature.numerator}/{signature.denominator} "
                f"requires {expected_groups}. Use explicit rests to fill every measure."
            )
    measure_starts = [measure_length * index for index in range(measure_count)]

    for role, role_measures in grouped.items():
        active: MusicEvent | None = None
        for m_index, beat_groups in enumerate(role_measures):
            current: list[MusicEvent] = []
            offset = Fraction(0)
            total_beats = signature.numerator // 3 if compound else signature.numerator
            if len(beat_groups) > total_beats:
                raise SolfaPDFError(f"{role} measure {m_index + 1} has too many beat groups")
            for beat in beat_groups:
                for symbol, share in beat:
                    slot_length = beat_length * share
                    absolute_onset = measure_starts[m_index] + offset
                    if symbol in ("", "0", "rest", "R"):
                        active = None
                        event = MusicEvent(
                            event_id=f"{role}-m{m_index + 1}-e{len(current) + 1}",
                            part_id=role,
                            measure_id=f"m{m_index + 1}",
                            onset=format_fraction(absolute_onset),
                            duration=format_fraction(slot_length),
                            kind="rest",
                        )
                        current.append(event)
                    elif symbol == "-":
                        if active is None:
                            raise SolfaPDFError(f"{role} measure {m_index + 1} has a hold with no preceding note")
                        if active.measure_id == f"m{m_index + 1}":
                            active.duration = format_fraction(Fraction(active.duration) + slot_length)
                        else:
                            active.tie = "start" if active.tie == "none" else "continue"
                            active = MusicEvent(
                                event_id=f"{role}-m{m_index + 1}-e{len(current) + 1}",
                                part_id=role,
                                measure_id=f"m{m_index + 1}",
                                onset=format_fraction(absolute_onset),
                                duration=format_fraction(slot_length),
                                kind="note",
                                pitch=active.pitch,
                                tie="stop",
                            )
                            current.append(active)
                    else:
                        pitch = _symbol_pitch(symbol, tonic, mode, fifths, profile, role_reference[role])
                        active = MusicEvent(
                            event_id=f"{role}-m{m_index + 1}-e{len(current) + 1}",
                            part_id=role,
                            measure_id=f"m{m_index + 1}",
                            onset=format_fraction(absolute_onset),
                            duration=format_fraction(slot_length),
                            kind="note",
                            pitch=pitch,
                        )
                        current.append(active)
                    offset += slot_length
            if offset > measure_length:
                raise SolfaPDFError(f"{role} measure {m_index + 1} exceeds the declared time signature")
            role_events[role].append(current)

    for m_index in range(measure_count):
        measure_id = f"m{m_index + 1}"
        events = [event for role in populated for event in role_events[role][m_index]]
        measures.append(
            Measure(
                measure_id=measure_id,
                number=m_index + 1,
                label=str(m_index + 1),
                time_signature=signature,
                key_signature=KeySignature(fifths=fifths, mode=mode),
                start_offset=format_fraction(measure_starts[m_index]),
                events=events,
            )
        )
    score = NormalizedScore(
        movement_title=title_match.group(1) if title_match else source_name,
        parts=parts,
        measures=measures,
    )
    context = KeyContext(tonic=tonic.name(), mode=mode, source="user")
    findings: list[VerificationFinding] = []
    if re.search(r"(?m)^\s*[SATB]l\d*\s*:", text, re.I):
        findings.append(
            VerificationFinding(
                code="R_REVERSE_LYRICS_REVIEW",
                severity="review",
                message=(
                    "Lyrics rows were detected but omitted from this reverse-conversion version; "
                    "add lyrics to the staff score manually."
                ),
                affected=["lyrics"],
            )
        )
    return ParsedSolfaPDF(score, context, findings, False, profile_id)


def parse_solfa_pdf(
    data: bytes,
    filename: str,
    *,
    tonic: str | None = None,
    mode: Literal["major", "minor"] | None = None,
    profile_id: str | None = None,
) -> ParsedSolfaPDF:
    text, used_ocr = extract_pdf_text(data, filename)
    if not used_ocr and not re.search(r"(?m)^\s*[SATB]\s*:", text):
        # No labelled "S:" rows (labels are capitals; "s :" is a note): a printed
        # hymnal-style sol-fa table.
        from solfa_omr.tonic_layout import TonicLayoutError, parse_tonic_pdf

        try:
            score, context, layout_findings = parse_tonic_pdf(
                data, source_name=Path(filename).stem, tonic=tonic, mode=mode,
                profile_id=profile_id or DEFAULT_PROFILE_ID,
            )
        except TonicLayoutError as exc:
            raise SolfaPDFError(str(exc)) from exc
        return ParsedSolfaPDF(score, context, layout_findings, False, profile_id or DEFAULT_PROFILE_ID)
    parsed = parse_solfa_text(
        text,
        tonic_override=tonic,
        mode_override=mode,
        profile_override=profile_id,
        source_name=Path(filename).stem,
    )
    findings = list(parsed.findings)
    if used_ocr:
        findings.append(
            VerificationFinding(
                code="R_REVERSE_OCR_REVIEW",
                severity="review",
                message=(
                    "Some PDF pages required local OCR. Check every symbol against the source "
                    "before using the staff score."
                ),
                affected=[filename],
            )
        )
    return ParsedSolfaPDF(parsed.score, parsed.context, findings, used_ocr, parsed.profile_id)
