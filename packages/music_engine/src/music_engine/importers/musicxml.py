"""Hardened MusicXML importer.

Security (spec 7.1):
- Parsing uses ``defusedxml`` (DOCTYPE/entity expansion and external entities rejected).
- Content is validated by bytes, not extension.
- Raw size, decompressed size, archive member count are capped (practical DoS
  protection; see docs/DECISIONS.md on the element-cap note).

Scope (M2): partwise scores; multiple parts/staves/voices; clefs including
octave-transposing; key/time signatures fixed at the measure level; rests,
ties, chords, lyrics; pickup bars; backup/forward. Compressed .mxl works.
Grace notes are skipped with a warning. Transposing parts import at written
pitch and are flagged (no concert-pitch rewriting).
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from fractions import Fraction
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version
from typing import Literal, cast
from xml.etree.ElementTree import Element, ParseError

from defusedxml import ElementTree as DefusedET
from defusedxml.common import (
    DTDForbidden,
    EntitiesForbidden,
    ExternalReferenceForbidden,
)

from music_engine.exceptions import ImportError_
from music_engine.models.findings import VerificationFinding
from music_engine.models.score import (
    KeyContext,
    KeySignature,
    LyricVerse,
    Marking,
    Measure,
    MusicEvent,
    NormalizedScore,
    Part,
    TimeSignature,
    WrittenPitch,
    format_fraction,
)
from music_engine.theory.keys import STEPS

try:  # keep a stable provenance string for whatever install state we are in
    _ENGINE_VERSION = _pkg_version("music-engine")
except PackageNotFoundError:  # pragma: no cover
    _ENGINE_VERSION = "0.0.0+"

IMPORTER_ID = f"musicxml@{_ENGINE_VERSION}"

LiteralStep = Literal["C", "D", "E", "F", "G", "A", "B"]
LiteralTie = Literal["none", "start", "stop", "continue"]
MAX_XML_BYTES = 25 * 1024 * 1024
MAX_MXL_MEMBERS = 64
MAX_DECOMPRESSED_BYTES = 100 * 1024 * 1024

# Characters XML has no place for, raw or as a reference (&#19;). Sibelius writes
# them where a text font keeps a music sign on a control code.
_CONTROL_BYTES = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_CHARACTER_REFERENCE = re.compile(rb"&#(x[0-9a-fA-F]{1,8}|[0-9]{1,10});")

_ACCIDENTAL_ALTER: dict[str, int] = {
    "sharp": 1,
    "natural": 0,
    "flat": -1,
    "double-sharp": 2,
    "sharp-sharp": 2,
    "flat-flat": -2,
    "natural-sharp": 1,
    "natural-flat": -1,
}

# Role assignment by part label for straightforward 4-part scores.
_ROLE_KEYWORDS: list[tuple[str, str]] = [
    ("soprano", "S"),
    ("alto", "A"),
    ("coro alto", "A"),
    ("tenor", "T"),
    ("bass", "B"),
    ("basso", "B"),
]


@dataclass
class _AttrState:
    divisions: Fraction = Fraction(1, 1)
    key_signature: KeySignature | None = None
    time_signature: TimeSignature | None = None
    clef_by_staff: dict[int, str] = field(default_factory=dict)
    octave_shift_by_staff: dict[int, int] = field(default_factory=dict)


@dataclass
class _MeasureRecord:
    label: str
    start: Fraction
    length: Fraction
    is_pickup: bool
    key_signature: KeySignature | None
    time_signature: TimeSignature | None
    repeat_start: bool = False  # <repeat direction="forward"/>
    repeat_end: bool = False  # <repeat direction="backward"/>
    ending: int | None = None  # first volta number of an <ending> bracket


def _text(el: Element, path: str) -> str:
    child = el.find(path)
    return (child.text or "").strip() if child is not None else ""


def _int(el: Element, path: str, default: int | None = None) -> int:
    child = el.find(path)
    if child is None or (child.text or "").strip() == "":
        if default is None:
            raise ImportError_(f"missing required integer element <{path}>")
        return default
    try:
        return int((child.text or "").strip())
    except ValueError as exc:
        raise ImportError_(f"non-integer content for <{path}>: {(child.text or '').strip()!r}") from exc


def _time_signature(time_el: Element, origin: str) -> tuple[TimeSignature | None, tuple[str, str] | None]:
    """Parse a MusicXML ``<time>`` element.

    Returns ``(signature, finding)``. ``signature`` is None for senza misura
    (free meter). ``finding`` is a ``(code, message)`` pair explaining meters
    whose printed beat grouping cannot be preserved exactly: additive numerals
    in one ``<beats>`` (3+2/8) and multi-pair composites (2/4 + 3/8). For those,
    bar length stays exact as one combined fraction; the renderer's beat grid
    follows the combined meter, and the caller surfaces the finding so the
    grouping difference is reviewed rather than silently approximated.
    """
    if time_el.find("senza-misura") is not None:
        return None, (
            "W_FREE_TIME_METER",
            "free meter (<senza-misura>): no declared bar length; the render "
            "grid follows the notated content",
        )
    beats_els = time_el.findall("beats")
    type_els = time_el.findall("beat-type")
    if not beats_els or len(beats_els) != len(type_els):
        raise ImportError_(
            f"{origin}: <time> must carry matching <beats>/<beat-type> pairs or <senza-misura>"
        )
    pairs: list[tuple[int, int]] = []
    raw_labels: list[str] = []
    additive = False
    for beats_el, type_el in zip(beats_els, type_els, strict=True):
        beats_text = (beats_el.text or "").strip()
        try:
            parts = [int(tok) for tok in beats_text.split("+")]
        except ValueError as exc:
            raise ImportError_(f"{origin}: non-integer content for <beats>: {beats_text!r}") from exc
        if any(p <= 0 for p in parts):
            raise ImportError_(f"{origin}: <beats> values must be positive: {beats_text!r}")
        if len(parts) > 1:
            additive = True
        type_text = (type_el.text or "").strip()
        try:
            beat_type = int(type_text)
        except ValueError as exc:
            raise ImportError_(f"{origin}: non-integer content for <beat-type>: {type_text!r}") from exc
        if beat_type <= 0:
            raise ImportError_(f"{origin}: <beat-type> must be positive: {type_text!r}")
        pairs.append((sum(parts), beat_type))
        raw_labels.append(f"{beats_text}/{type_text}")
    if len(pairs) == 1 and not additive:
        beats, beat_type = pairs[0]
        return TimeSignature(numerator=beats, denominator=beat_type), None
    total_quarters = sum((Fraction(4 * n, d) for n, d in pairs), Fraction(0))
    combined = total_quarters / 4
    signature = TimeSignature(numerator=combined.numerator, denominator=combined.denominator)
    note = (
        "W_COMPOSITE_TIME",
        f"composite time {'+'.join(raw_labels)} imports as "
        f"{combined.numerator}/{combined.denominator}; bar length is exact but "
        "the beat grid follows the combined meter",
    )
    return signature, note


def _without_control_characters(raw: bytes) -> bytes:
    """``raw`` without the control characters that make a whole file unreadable."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw  # UTF-16: zero bytes are part of ordinary letters

    def keep(match: re.Match[bytes]) -> bytes:
        digits = match.group(1)
        code = int(digits[1:], 16) if digits[:1] == b"x" else int(digits)
        return b"" if code < 32 and code not in (9, 10, 13) else match.group(0)

    return _CHARACTER_REFERENCE.sub(keep, _CONTROL_BYTES.sub(b"", raw))


def _parse_xml_root(raw: bytes, origin: str, *, require_score_partwise: bool = True) -> Element:
    if len(raw) > MAX_XML_BYTES:
        raise ImportError_(f"{origin}: file exceeds the {MAX_XML_BYTES // (1024 * 1024)} MB cap")
    try:
        try:
            root = cast(Element, DefusedET.parse(io.BytesIO(raw)).getroot())
        except ParseError:
            cleaned = _without_control_characters(raw)
            if cleaned == raw:
                raise
            root = cast(Element, DefusedET.parse(io.BytesIO(cleaned)).getroot())
    except ParseError as exc:
        raise ImportError_(f"{origin}: invalid XML: {exc}") from exc
    except (DTDForbidden, EntitiesForbidden, ExternalReferenceForbidden) as exc:
        raise ImportError_(
            f"{origin}: rejected hardened-XML parse ({type(exc).__name__}): "
            "DOCTYPEs and external entities are not allowed"
        ) from exc
    if require_score_partwise and root.tag != "score-partwise":
        raise ImportError_(
            f"{origin}: unsupported root element <{root.tag}>; only "
            "<score-partwise> MusicXML is supported in M2"
        )
    return root


def _extract_mxl(raw: bytes, origin: str) -> bytes:
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except (zipfile.BadZipFile, zipfile.LargeZipFile) as exc:
        raise ImportError_(f"{origin}: cannot open compressed .mxl: {exc}") from exc
    members = zf.infolist()
    if len(members) > MAX_MXL_MEMBERS:
        raise ImportError_(f"{origin}: .mxl has too many members ({len(members)})")
    total = sum(m.file_size for m in members if not m.is_dir())
    if total > MAX_DECOMPRESSED_BYTES:
        raise ImportError_(
            f"{origin}: .mxl total decompressed size {total} exceeds the cap "
            f"({MAX_DECOMPRESSED_BYTES} bytes); possible zip bomb"
        )
    rootfile: str | None = None
    container = zf.read("META-INF/container.xml") if "META-INF/container.xml" in zf.namelist() else None
    if container is not None:
        croot = _parse_xml_root(
            container,
            f"{origin}/META-INF/container.xml",
            require_score_partwise=False,
        )
        for rf in croot.iter("rootfile"):
            ph = rf.get("full-path")
            if ph:
                rootfile = ph
                break
    if rootfile is None:
        candidates = [
            m
            for m in members
            if not m.is_dir()
            and not m.filename.lower().startswith("meta-inf/")
            and m.filename.lower().endswith((".xml", ".musicxml"))
        ]
        rootfile = max(candidates, key=lambda m: m.file_size).filename if candidates else None
    if rootfile is None:
        raise ImportError_(f"{origin}: .mxl contains no MusicXML part")
    return zf.read(rootfile)


def _clef_string(sign: str, line: str, octave_change: int) -> str:
    base = f"{sign}-{line}" if line else sign
    if octave_change:
        return f"{base}(oct {octave_change:+d})"
    return base


def _apply_attributes(attributes_el: Element, state: _AttrState, origin: str) -> list[tuple[str, str]]:
    """Apply one ``<attributes>`` element to the state.

    Returns ``(code, message)`` notes for meters that need reviewer attention
    (free time, composite/additive groupings).
    """
    notes: list[tuple[str, str]] = []
    for child in attributes_el:
        if child.tag == "divisions":
            text = (child.text or "").strip()
            try:
                value = Fraction(int(text), 1)
            except (ValueError, ZeroDivisionError) as exc:
                raise ImportError_(f"{origin}: invalid divisions {text!r}") from exc
            if value <= 0:
                raise ImportError_(f"{origin}: divisions must be positive, got {text!r}")
            state.divisions = value
        elif child.tag == "key":
            fifths = _int(child, "fifths", default=0)
            mode_text = _text(child, "mode") or None
            state.key_signature = KeySignature(fifths=fifths, mode=mode_text)
        elif child.tag == "time":
            signature, note = _time_signature(child, origin)
            state.time_signature = signature
            if note is not None:
                notes.append(note)
        elif child.tag == "clef":
            staff_num = int(child.get("number") or 1)
            sign = _text(child, "sign")
            line = _text(child, "line")
            try:
                oct_change = _int(child, "clef-octave-change", default=0)
            except ImportError_:
                oct_change = 0
            state.clef_by_staff[staff_num] = _clef_string(sign, line, oct_change)
            state.octave_shift_by_staff[staff_num] = oct_change if oct_change in (-1, 1) else 0
        elif child.tag == "transpose":
            pass  # handled by the caller (part-level warning)
    return notes


def _transpose_total(attributes_el: Element) -> int:
    child = attributes_el.find("transpose")
    if child is None:
        return 0
    try:
        return _int(child, "chromatic", default=0)
    except ImportError_:
        return 0


def _tie_state(note_el: Element) -> str:
    ties = {t.get("type") for t in note_el.findall("tie")}
    if ties == {"start", "stop"}:
        return "continue"
    if "start" in ties:
        return "start"
    if "stop" in ties:
        return "stop"
    return "none"


def _slur_state(note_el: Element) -> str:
    """Where a note stands in a slur, as marked on it: MusicXML marks only the ends."""
    kinds = {slur.get("type") for slur in note_el.findall("notations/slur")}
    if {"start", "stop"} <= kinds:
        return "continue"
    if "start" in kinds:
        return "start"
    if "stop" in kinds:
        return "stop"
    return "none"


def _carry_slurs(events_by_measure: dict[int, list[MusicEvent]]) -> None:
    """The notes between a slur's ends are under it too (per voice); an end with no
    other end is dropped."""
    by_voice: dict[str | None, list[MusicEvent]] = {}
    for index in sorted(events_by_measure):
        for event in events_by_measure[index]:
            if event.kind == "note":
                by_voice.setdefault(event.voice_id, []).append(event)
    for events in by_voice.values():
        opened: list[MusicEvent] = []
        for event in sorted(events, key=lambda e: e.onset_f):
            if event.slur == "start" or (event.slur == "continue" and not opened):
                if opened:
                    opened.append(event)
                    event.slur = "continue"
                    continue
                event.slur = "start"
                opened = [event]
            elif opened:
                opened.append(event)
                if event.slur != "stop":
                    event.slur = "continue"
                else:
                    opened = []
            else:
                event.slur = "none"
        if len(opened) == 1:
            opened[0].slur = "none"
        elif opened:
            opened[-1].slur = "stop"


def _numbered_lyrics(note_el: Element) -> list[tuple[int, Element]]:
    """A note's <lyric> elements with their verse numbers (``number``, else their order)."""
    numbered: list[tuple[int, Element]] = []
    for index, lyric in enumerate(note_el.findall("lyric"), start=1):
        number = lyric.get("number", "")
        verse = int(number) if number.isdigit() and int(number) >= 1 else index
        if all(verse != seen for seen, _ in numbered):
            numbered.append((verse, lyric))
    return sorted(numbered, key=lambda pair: pair[0])


def _lyric(note_el: Element) -> tuple[str | None, str | None, bool]:
    """(text, syllabic, extends) of verse 1 on a note; extends = melisma <extend/>."""
    for verse, lyric in _numbered_lyrics(note_el):
        if verse == 1:
            return _lyric_parts(lyric)
    return None, None, False


def _more_lyrics(note_el: Element) -> list[LyricVerse]:
    """Verses 2 and on."""
    verses: list[LyricVerse] = []
    for verse, lyric in _numbered_lyrics(note_el):
        text, syllabic, extends = _lyric_parts(lyric)
        if verse >= 2 and text:
            verses.append(
                LyricVerse(verse=verse, text=text, syllabic=syllabic, extend=extends)  # type: ignore[arg-type]
            )
    return verses


def _lyric_parts(lyric: Element) -> tuple[str | None, str | None, bool]:
    text_el = lyric.find("text")
    text = (text_el.text or "").strip() if text_el is not None else ""
    syllabic_el = lyric.find("syllabic")
    syllabic = (syllabic_el.text or "").strip() if syllabic_el is not None else None
    if syllabic not in ("single", "begin", "middle", "end"):
        syllabic = None
    extends = lyric.find("extend") is not None
    return (text or None), syllabic, extends


def jump_of_text(text: str) -> str | None:
    """The playback instruction printed words stand for, if any."""
    t = " ".join(text.lower().replace(".", ". ").split())
    if t.startswith(("d. c.", "dc ", "da capo")) or t == "dc":
        return "dacapo"
    if t.startswith(("d. s.", "ds ", "dal segno")) or t == "ds":
        return "dalsegno"
    if t.startswith(("to coda", "al coda")):
        return "tocoda"
    if t in ("fine", "fine."):
        return "fine"
    return None


def _direction_markings(direction: Element, offset: Fraction, part_id: str, divisions: Fraction) -> list[Marking]:
    """Markings from one <direction>: dynamics, wedges, words, segno/coda, and
    the <sound> jumps (dacapo, dalsegno, fine, tocoda) that steer playback."""
    extra = direction.find("offset")
    if extra is not None and (extra.text or "").strip().lstrip("-").isdigit():
        offset = max(Fraction(0), offset + Fraction(int((extra.text or "0").strip())) / divisions)
    at = format_fraction(offset)
    found: list[Marking] = []
    for kind_el in direction.findall("direction-type"):
        for item in kind_el:
            if item.tag == "dynamics":
                for dyn in item:
                    value = (dyn.text or "").strip() if dyn.tag == "other-dynamics" else dyn.tag
                    if value:
                        found.append(Marking(kind="dynamic", value=value, offset=at, part_id=part_id))
            elif item.tag == "wedge":
                wedge = (item.get("type") or "").strip()
                if wedge in ("crescendo", "diminuendo", "stop"):
                    found.append(Marking(kind="wedge", value=wedge, offset=at, part_id=part_id))
            elif item.tag == "words":
                text = " ".join((item.text or "").split())
                if not text:
                    continue
                jump = jump_of_text(text)
                if jump:
                    found.append(Marking(kind="jump", value=jump, text=text, offset=at))
                elif text.lower() == "coda":
                    found.append(Marking(kind="coda", value="coda", text=text, offset=at))
                else:
                    found.append(Marking(kind="words", value=text[:120], text=text, offset=at, part_id=part_id))
            elif item.tag in ("segno", "coda"):
                found.append(Marking(kind=item.tag, value=item.tag, offset=at))  # type: ignore[arg-type]
    sound = direction.find("sound")
    if sound is not None:
        have = {(m.kind, m.value) for m in found}
        for attr in ("dacapo", "dalsegno", "fine", "tocoda"):
            if sound.get(attr) and ("jump", attr) not in have:
                found.append(Marking(kind="jump", value=attr, offset=at))
        for attr in ("segno", "coda"):
            if sound.get(attr) and (attr, attr) not in have:
                found.append(Marking(kind=attr, value=attr, offset=at))  # type: ignore[arg-type]
    return found


@dataclass
class _PartWalk:
    """Everything the walker produces for one MusicXML part."""

    part_id: str
    label: str
    records: list[_MeasureRecord] = field(default_factory=list)
    # By the bar's place in the part: printed numbers can repeat ("X", or 1 after a repeat).
    events_by_measure: dict[int, list[MusicEvent]] = field(default_factory=dict)
    markings_by_measure: dict[int, list[Marking]] = field(default_factory=dict)
    clef_by_staff: dict[int, str] = field(default_factory=dict)
    octave_shift_by_staff: dict[int, int] = field(default_factory=dict)
    transpose_semitones: int = 0
    grace_skipped: int = 0
    time_notes: list[tuple[str, str]] = field(default_factory=list)  # (code, message) meter notes


def _walk_part(part_el: Element, label: str, import_fp: str) -> _PartWalk:
    pid = part_el.get("id") or label
    walk = _PartWalk(part_id=pid, label=label)
    state = _AttrState()
    measure_start = Fraction(0, 1)

    measure_els = part_el.findall("measure")
    if not measure_els:
        raise ImportError_(f"part {pid!r}: contains no measures")

    for m_index, measure_el in enumerate(measure_els, start=1):
        label_m = measure_el.get("number") or str(m_index)
        m_key: tuple[str, str] = (import_fp, label_m)
        _ = m_key

        bar_accidentals: dict[tuple[int, str, int], int] = {}
        last_onset: dict[tuple[str, int], Fraction] = {}
        cursor_max = Fraction(0, 1)

        repeat_start_here = False
        repeat_end_here = False
        ending_here: int | None = None
        for barline in measure_el.findall("barline"):
            for rep in barline.findall("repeat"):
                direction = (rep.get("direction") or "").strip()
                if direction == "forward":
                    repeat_start_here = True
                elif direction == "backward":
                    repeat_end_here = True
            for ending_el in barline.findall("ending"):
                numbers = (ending_el.get("number") or "").replace(",", " ").split()
                for token in numbers:
                    if token.isdigit():
                        ending_here = int(token)
                        break
                if ending_here is not None:
                    break

        attrs_in_measure = measure_el.findall("attributes")
        if attrs_in_measure:
            walk.time_notes.extend(
                _apply_attributes(attrs_in_measure[0], state, f"part {pid!r} measure {label_m}")
            )
            for extra in attrs_in_measure[1:]:
                probe = _AttrState(
                    divisions=state.divisions,
                    key_signature=state.key_signature,
                    time_signature=state.time_signature,
                )
                _apply_attributes(extra, probe, f"part {pid!r} measure {label_m}")
                if probe.key_signature != state.key_signature or probe.time_signature != state.time_signature:
                    raise ImportError_(
                        f"part {pid!r} measure {label_m!r}: mid-measure key/time change "
                        "is not supported by this importer (restate it at a measure start)"
                    )
            walk.transpose_semitones = max(walk.transpose_semitones, _transpose_total(attrs_in_measure[0]))

        events_here: list[MusicEvent] = []
        markings_here: list[Marking] = []
        stream = Fraction(0, 1)  # MusicXML's current position in the bar, one for all voices

        for child in measure_el:
            if child.tag == "backup":
                stream = max(Fraction(0, 1), stream - Fraction(_int(child, "duration"), state.divisions))
            elif child.tag == "forward":
                stream += Fraction(_int(child, "duration"), state.divisions)
            elif child.tag == "note":
                is_chord = child.find("chord") is not None
                if child.find("grace") is not None:
                    walk.grace_skipped += 1
                    continue
                voice = _text(child, "voice") or ""
                staff = _int(child, "staff", default=1)
                key = (voice, staff)
                duration = Fraction(_int(child, "duration"), state.divisions)
                if duration <= 0:
                    raise ImportError_(
                        f"part {pid!r} measure {label_m!r}: non-positive duration"
                    )
                if is_chord:
                    onset_local = last_onset.get(key, Fraction(0, 1))
                else:
                    onset_local = stream
                    last_onset[key] = onset_local
                    stream = onset_local + duration
                if child.find("notations/fermata") is not None and not any(
                    m.kind == "fermata" and m.offset_f == onset_local for m in markings_here
                ):
                    markings_here.append(
                        Marking(kind="fermata", value="fermata", offset=format_fraction(onset_local), part_id=pid)
                    )
                cursor_max = max(cursor_max, onset_local + duration)
                onset = measure_start + onset_local
                event_id = f"{pid}-e{m_index}-{len(events_here) + 1}"

                pitch: WrittenPitch | None = None
                kind = "note"
                tie_literal = cast(LiteralTie, _tie_state(child))
                if child.find("rest") is not None:
                    kind = "rest"
                else:
                    pstep = _text(child, "pitch/step").upper()
                    if pstep not in STEPS:
                        raise ImportError_(
                            f"part {pid!r} measure {label_m!r}: invalid pitch step {pstep!r}"
                        )
                    octave = _int(child, "pitch/octave", default=0)
                    alter = _resolve_alter(child, pstep, octave, staff, bar_accidentals, label_m, pid)
                    shift = state.octave_shift_by_staff.get(staff, 0)
                    step_literal = cast(LiteralStep, pstep)
                    pitch = WrittenPitch(
                        step=step_literal, alter=alter, octave=octave, sounding_octave_shift=shift
                    )
                lyric_text, lyric_syllabic, lyric_extends = _lyric(child)
                events_here.append(
                    MusicEvent(
                        event_id=event_id,
                        part_id=pid,
                        measure_id=f"{pid}#m{m_index}",
                        onset=format_fraction(onset),
                        duration=format_fraction(duration),
                        kind=kind,  # type: ignore[arg-type]
                        pitch=pitch,
                        tie=tie_literal,
                        slur=_slur_state(child) if kind == "note" else "none",  # type: ignore[arg-type]
                        lyric=lyric_text,
                        lyric_syllabic=None if lyric_syllabic is None else lyric_syllabic,  # type: ignore[arg-type]
                        lyric_extend=lyric_extends,
                        more_lyrics=_more_lyrics(child),
                        voice_id=voice or None,
                        source_staff=staff,
                    )
                )
            elif child.tag == "direction":
                markings_here.extend(_direction_markings(child, stream, pid, state.divisions))
            elif child.tag == "harmony" or child.tag == "print":
                continue

        clean_label = (
            label_m
            if all(ch.isdigit() or (ch == "-" or ch == "X") for ch in label_m)
            else f"m{m_index}"
        )
        length = cursor_max
        implicit = (measure_el.get("implicit") or "no") == "yes"
        if state.time_signature is not None and not implicit and m_index == 1:
            expected = Fraction(4 * state.time_signature.numerator, state.time_signature.denominator)
            if length < expected and length > 0:
                implicit = True  # anacrusis inferred when the first bar is under-full
        walk.records.append(
            _MeasureRecord(
                label=clean_label,
                start=measure_start,
                length=length,
                is_pickup=implicit,
                key_signature=state.key_signature,
                time_signature=state.time_signature,
                repeat_start=repeat_start_here,
                repeat_end=repeat_end_here,
                ending=ending_here,
            )
        )
        walk.events_by_measure[m_index - 1] = events_here
        walk.markings_by_measure[m_index - 1] = markings_here
        measure_start += length

    _carry_slurs(walk.events_by_measure)
    # Clef state might be set after the first measure if attributes appear later;
    # merge whatever was collected so roles can use it.
    walk.clef_by_staff = dict(state.clef_by_staff)
    walk.octave_shift_by_staff = dict(dict(state.octave_shift_by_staff))
    return walk


def _resolve_alter(
    note_el: Element,
    step: str,
    octave: int,
    staff: int,
    bar_accidentals: dict[tuple[int, str, int], int],
    measure_label: str,
    pid: str,
) -> int:
    alter_el = note_el.find("pitch/alter")
    if alter_el is not None and (alter_el.text or "").strip():
        try:
            return int((alter_el.text or "").strip())
        except ValueError as exc:
            raise ImportError_(
                f"part {pid!r} measure {measure_label!r}: invalid alter text "
                f"{(alter_el.text or '').strip()!r}"
            ) from exc
    acc = note_el.find("accidental")
    if acc is not None:
        sign = (acc.text or "").strip() or (acc.get("type") or "")
        if not sign:
            return 0
        if sign not in _ACCIDENTAL_ALTER:
            raise ImportError_(
                f"part {pid!r} measure {measure_label!r}: unsupported accidental {sign!r}"
            )
        alter = _ACCIDENTAL_ALTER[sign]
        bar_accidentals[(staff, step, octave)] = alter
        return alter
    # No alter and no accidental: bar-scope inheritance within the same octave.
    return bar_accidentals.get((staff, step, octave), 0)


def _role_from_label(label: str) -> str | None:
    low = label.lower()
    for keyword, role in _ROLE_KEYWORDS:
        if keyword in low:
            return role
    return None


def _avg_pitch(events: list[MusicEvent]) -> Fraction | None:
    pitches = [
        Fraction(e.pitch.sounding_midi, 1) for e in events if e.kind == "note" and e.pitch is not None
    ]
    if not pitches:
        return None
    total = sum(pitches, Fraction(0))
    return total / len(pitches)


def _split_two_staff_by_register(
    score: NormalizedScore,
    walk: _PartWalk,
    findings: list[VerificationFinding],
) -> list[Part] | None:
    """Map upper/lower notes on treble and bass staves to SATB roles."""
    staff_ids = sorted(
        {
            event.source_staff or 1
            for events in walk.events_by_measure.values()
            for event in events
        }
    )
    if len(staff_ids) != 2:
        return None

    treble_staff = next((staff for staff in staff_ids if walk.clef_by_staff.get(staff, "").startswith("G-2")), None)
    bass_staff = next((staff for staff in staff_ids if walk.clef_by_staff.get(staff, "").startswith("F-4")), None)
    if treble_staff is None or bass_staff is None:
        treble_staff, bass_staff = staff_ids
    upper_role = {treble_staff: "S", bass_staff: "T"}
    lower_role = {treble_staff: "A", bass_staff: "B"}
    pitch_groups: dict[tuple[str, str, int], list[MusicEvent]] = {}
    pitches_by_voice: dict[tuple[str, int], list[MusicEvent]] = {}
    for measure in score.measures:
        for event in measure.events:
            if event.part_id != walk.part_id:
                continue
            staff = event.source_staff or 1
            key = (measure.measure_id, event.onset, staff)
            if event.kind == "note" and event.pitch is not None:
                pitch_groups.setdefault(key, []).append(event)
                pitches_by_voice.setdefault((event.voice_id or "", staff), []).append(event)

    thresholds: dict[int, float] = {}
    for staff in staff_ids:
        pairs = [
            sorted(event.pitch.sounding_midi for event in events if event.pitch is not None)
            for (measure_id, onset, event_staff), events in pitch_groups.items()
            if event_staff == staff and len(events) >= 2
        ]
        if pairs:
            upper_mean = sum(pair[-1] for pair in pairs) / len(pairs)
            lower_mean = sum(pair[0] for pair in pairs) / len(pairs)
            thresholds[staff] = (upper_mean + lower_mean) / 2
        else:
            stream_means = [
                _avg_pitch(events)
                for (voice_id, event_staff), events in pitches_by_voice.items()
                if event_staff == staff
            ]
            known_means = sorted(float(value) for value in stream_means if value is not None)
            thresholds[staff] = (
                (known_means[0] + known_means[-1]) / 2
                if len(known_means) >= 2
                else (67.0 if staff == treble_staff else 55.0)
            )

    role_by_event: dict[str, str] = {}
    lone: list[tuple[str, int, MusicEvent]] = []
    roles_of_voice: dict[tuple[str, int, str], set[str]] = {}
    for (measure_id, _onset, staff), events in pitch_groups.items():
        if len(events) == 1:
            lone.append((measure_id, staff, events[0]))
            continue
        ordered = sorted(events, key=lambda event: event.pitch.sounding_midi if event.pitch else -1)
        for index, event in enumerate(ordered):
            assert event.pitch is not None
            if len(ordered) >= 2 and index == len(ordered) - 1:
                role_by_event[event.event_id] = upper_role[staff]
            elif len(ordered) >= 2 and index == 0:
                role_by_event[event.event_id] = lower_role[staff]
            else:
                role_by_event[event.event_id] = (
                    upper_role[staff]
                    if event.pitch.sounding_midi >= thresholds[staff]
                    else lower_role[staff]
                )
        for event in (ordered[0], ordered[-1]):
            roles_of_voice.setdefault((measure_id, staff, event.voice_id or ""), set()).add(
                role_by_event[event.event_id]
            )
    # A note with nothing beside it (the other voice rests or holds) stays in the
    # voice it is written in, whatever its height. Only where the bar doesn't say
    # whose voice that is does the height decide.
    for measure_id, staff, event in lone:
        known = roles_of_voice.get((measure_id, staff, event.voice_id or ""), set())
        if len(known) == 1:
            role_by_event[event.event_id] = next(iter(known))
        else:
            assert event.pitch is not None
            role_by_event[event.event_id] = (
                upper_role[staff] if event.pitch.sounding_midi >= thresholds[staff] else lower_role[staff]
            )

    # Keep rests with the nearer note in their original voice; absent a local
    # neighbor, use that voice's average register on the same staff.
    for measure in score.measures:
        part_events = [event for event in measure.events if event.part_id == walk.part_id]
        for event in part_events:
            if event.event_id in role_by_event:
                continue
            staff = event.source_staff or 1
            voice_key = (event.voice_id or "", staff)
            nearby = [
                candidate
                for candidate in part_events
                if (candidate.source_staff or 1) == staff
                and candidate.voice_id == event.voice_id
                and candidate.pitch is not None
                and candidate.event_id in role_by_event
            ]
            if nearby:
                nearest = min(nearby, key=lambda candidate: abs(Fraction(candidate.onset) - Fraction(event.onset)))
                role_by_event[event.event_id] = role_by_event[nearest.event_id]
            else:
                average = _avg_pitch(pitches_by_voice.get(voice_key, []))
                role_by_event[event.event_id] = (
                    upper_role[staff]
                    if average is not None and float(average) >= thresholds[staff]
                    else lower_role[staff]
                )

    roles = [upper_role[staff_ids[0]], lower_role[staff_ids[0]], upper_role[staff_ids[1]], lower_role[staff_ids[1]]]
    role_parts: list[Part] = []
    for staff, role in zip((staff_ids[0], staff_ids[0], staff_ids[1], staff_ids[1]), roles, strict=True):
        part_id = f"{walk.part_id}-staff{staff}-{role.lower()}"
        role_parts.append(
            Part(
                part_id=part_id,
                label=f"{walk.label} ({role})",
                voice_role=role,  # type: ignore[arg-type]
                voice_role_source="inferred",
                clef=walk.clef_by_staff.get(staff, ""),
                staff_index=staff,
            )
        )
        for measure in score.measures:
            for event in measure.events:
                if (
                    event.part_id == walk.part_id
                    and role_by_event.get(event.event_id) == role
                    and (event.source_staff or 1) == staff
                ):
                    event.part_id = part_id

    findings.append(
        VerificationFinding(
            code="R_VOICE_REGISTER_ASSIGNMENT",
            severity="review",
            message=(
                f"Part {walk.part_id!r} was split by staff register: upper/lower treble notes map to S/A, "
                "and upper/lower bass notes map to T/B. Check crossing lines and chords."
            ),
            affected=[walk.part_id],
            origin="deterministic",
        )
    )
    return role_parts


def _separate_voices_and_roles(
    score: NormalizedScore,
    walks: list[_PartWalk],
    findings: list[VerificationFinding],
) -> None:
    """Assign voice roles and split multi-voice parts into virtual parts (7.1)."""
    role_sequence: list[str] = ["S", "A", "T", "B"]

    # Case A: a part with multiple voices/staves is split
    # (2-staff piano-style SATB, per MusicXML <voice> elements).
    new_parts: list[Part] = []
    for walk in walks:
        pid = walk.part_id
        register_parts = _split_two_staff_by_register(score, walk, findings)
        if register_parts is not None:
            new_parts.extend(register_parts)
            continue
        voice_keys: set[tuple[str, int]] = set()
        for events in walk.events_by_measure.values():
            for e in events:
                voice_keys.add((e.voice_id or "", e.source_staff or 1))
        if len(voice_keys) <= 1:
            # single-voice part (voice text like "1" still counts): keep the
            # original part id and let the score-part name decide the role.
            role = _role_from_label(walk.label)
            part = Part(
                part_id=pid,
                label=walk.label,
                voice_role=role if role in ("S", "A", "T", "B") else "unknown",  # type: ignore
                voice_role_source="explicit" if role else "inferred",
            )
            part.clef = walk.clef_by_staff.get(1, "") or (
                next(iter(walk.clef_by_staff.values()), "") if walk.clef_by_staff else ""
            )
            new_parts.append(part)
            continue

        # Collect events per voice-key with the register used for role choice.
        by_key: dict[tuple[str, int], list[MusicEvent]] = {k: [] for k in voice_keys}
        for events in walk.events_by_measure.values():
            for e in events:
                by_key[(e.voice_id or "", e.source_staff or 1)].append(e)

        staves = sorted({k[1] for k in voice_keys})
        key_order: list[tuple[str, int]] = list(voice_keys)
        # Deterministic order: staff-major, then by average pitch, descending.
        def _sort_key(
            k: tuple[str, int],
            _by_key: dict[tuple[str, int], list[MusicEvent]] = by_key,
        ) -> tuple[int, float]:
            avg = _avg_pitch(_by_key[k])
            return (k[1], -(float(avg) if avg is not None else 0.0))

        key_order.sort(key=_sort_key)

        roles_for_staves: dict[int, list[str]] = {}
        if len(staves) >= 2:
            roles_for_staves[staves[0]] = ["S", "A"]
            roles_for_staves[staves[1]] = ["T", "B"]
        else:
            roles_for_staves[staves[0]] = list(role_sequence)

        used: set[str] = set()
        assigned: list[tuple[tuple[str, int], str]] = []
        for key in key_order:
            staff = key[1]
            pool = roles_for_staves.get(staff, list(role_sequence))
            role = next((r for r in pool if r not in used), None)
            if role is None:
                assigned.append((key, "unknown"))
                findings.append(
                    VerificationFinding(
                        code="W_EXTRA_VOICE",
                        severity="review",
                        message=(
                            f"Part {pid!r} has more voices than SATB slots allow "
                            "(voice {!r} on staff {}); it is imported, unassigned.".format(
                                key[0] or "?", key[1]
                            )
                        ),
                        affected=[pid],
                        origin="deterministic",
                    )
                )
            else:
                used.add(role)
                assigned.append((key, role))

        for idx, (key, role) in enumerate(assigned, start=1):
            pseudo_id = pid if (len(assigned) == 1 and key[0] == "") else f"{pid}-v{idx}"
            label_text = walk.label if len(assigned) == 1 else f"{walk.label} (voice {key[0] or idx})"
            new_parts.append(
                Part(
                    part_id=pseudo_id,
                    label=label_text,
                    voice_role=role if role in ("S", "A", "T", "B") else "unknown",  # type: ignore
                    voice_role_source="inferred",
                    clef=walk.clef_by_staff.get(key[1], "") or walk.clef_by_staff.get(1, ""),
                    staff_index=key[1],
                )
            )
            # Re-point the events.
            for events in walk.events_by_measure.values():
                for e in events:
                    if (e.voice_id or "", e.source_staff or 1) == key:
                        e.part_id = pseudo_id
    score.parts = new_parts

    # Case B: fill any remaining 'unknown' roles in a 4-part score by document order.
    if len(score.parts) == 4:
        unresolved = [p for p in score.parts if p.voice_role == "unknown"]
        if len(unresolved) == len(score.parts):
            # Only infer blindly when no label hinted at a role.
            for part, role in zip(score.parts, role_sequence, strict=True):
                part.voice_role = role  # type: ignore
                part.voice_role_source = "inferred"
            findings.append(
                VerificationFinding(
                    code="R_VOICE_ORDER_GUESS",
                    severity="review",
                    message=(
                        "SATB roles were assigned by document order (S, A, T, B). "
                        "Confirm the assignment in the voice-assignment panel."
                    ),
                    origin="deterministic",
                )
            )

    # Unknown role(s) always become a review item the user must confirm.
    remaining_unknown = [p for p in score.parts if p.voice_role == "unknown"]
    if remaining_unknown:
        unassigned = [p.part_id for p in remaining_unknown]
        findings.append(
            VerificationFinding(
                code="R_VOICE_UNASSIGNED",
                severity="review",
                message=(
                    f"Parts {unassigned} need SATB assignment; "
                    "confirm in the voice-assignment panel."
                ),
                affected=unassigned,
                origin="deterministic",
            )
        )


def _all_events(walk: _PartWalk) -> list[MusicEvent]:
    out: list[MusicEvent] = []
    for events in walk.events_by_measure.values():
        out.extend(events)
    return out


def _merge_measures(
    walks: list[_PartWalk],
) -> tuple[list[Measure], list[VerificationFinding]]:
    findings: list[VerificationFinding] = []
    base = walks[0]
    if len({len(w.records) for w in walks}) != 1:
        counts = {w.part_id: len(w.records) for w in walks}
        raise ImportError_(
            f"parts disagree on measure count: {counts}; SATB rendering requires aligned bars"
        )
    measures: list[Measure] = []
    labels = {record.label for record in base.records}
    measure_ids: set[str] = set()
    start = base.records[0].start
    for idx, base_record in enumerate(base.records):
        label = base_record.label
        measure_id, place = label, idx + 1
        while measure_id in measure_ids or (measure_id != label and measure_id in labels):
            measure_id, place = f"m{place}", place + 1
        measure_ids.add(measure_id)
        # A bar starts at one moment for every part. Where a part has too few or too
        # many beats, the bar lasts as long as its longest part, so that the fault
        # stays in this bar and doesn't push the part's later bars out of place.
        length = max(w.records[idx].length for w in walks)
        for w in walks:
            shift = start - w.records[idx].start
            if shift:
                for event in w.events_by_measure[idx]:
                    event.onset = format_fraction(event.onset_f + shift)
        for other in walks[1:]:
            rec = other.records[idx]
            if rec.length != base_record.length:
                findings.append(
                    VerificationFinding(
                        code="E_MEASURE_GRID_MISMATCH",
                        severity="error",
                        message=(
                            f"measure {label!r}: part {other.part_id!r} spans "
                            f"{rec.length} quarters, part {base.part_id!r} "
                            f"spans {base_record.length}"
                        ),
                        affected=[measure_id, other.part_id, base.part_id],
                        origin="deterministic",
                    )
                )
        key_sig = base_record.key_signature
        time_sig = base_record.time_signature
        for other in walks[1:]:
            rec = other.records[idx]
            if key_sig is None:
                key_sig = rec.key_signature
            if time_sig is None:
                time_sig = rec.time_signature
        events: list[MusicEvent] = []
        repeat_start = any(w.records[idx].repeat_start for w in walks)
        repeat_end = any(w.records[idx].repeat_end for w in walks)
        ending: int | None = next((w.records[idx].ending for w in walks if w.records[idx].ending is not None), None)
        for w in walks:
            events.extend(w.events_by_measure[idx])
        events.sort(key=lambda e: (e.onset_f, e.part_id))
        # Score-wide signs (segno, coda, jumps) are often written in every part: keep one.
        markings: list[Marking] = []
        seen: set[tuple[str, str, str, str | None]] = set()
        for w in walks:
            for marking in w.markings_by_measure[idx]:
                key = (marking.kind, marking.value, marking.offset, marking.part_id)
                if key not in seen:
                    seen.add(key)
                    markings.append(marking)
        # A bar with all its beats is no pickup, whatever one short part suggests.
        full = None if time_sig is None else Fraction(4 * time_sig.numerator, time_sig.denominator)
        measures.append(
            Measure(
                measure_id=measure_id,
                number=_safe_int(label),
                label=label,
                time_signature=time_sig,
                key_signature=key_sig,
                is_pickup=any(w.records[idx].is_pickup for w in walks) and (full is None or length < full),
                repeat_start=repeat_start,
                repeat_end=repeat_end,
                repeat_ending=ending,
                start_offset=format_fraction(start),
                events=events,
                markings=markings,
            )
        )
        start += length
    return measures, findings


def _safe_int(text: str) -> int | None:
    try:
        return int(text)
    except ValueError:
        return None


def musicxml_to_score(
    raw: bytes, origin: str = "<bytes>"
) -> tuple[NormalizedScore, list[VerificationFinding]]:
    """Import MusicXML bytes into a typed NormalizedScore plus importer findings.

    Raises :class:`music_engine.exceptions.ImportError_` with file/location
    context on any structural problem. Findings cover warnings the importer
    itself generates (skipped grace notes, transposing parts, guessed roles).
    """
    if raw[:2] == b"PK":
        raw = _extract_mxl(raw, origin)
    root = _parse_xml_root(raw, origin)

    part_els = root.findall("part")
    if not part_els:
        raise ImportError_(f"{origin}: score contains no <part> elements")

    labels: dict[str, str] = {}
    part_list = root.find("part-list")
    if part_list is not None:
        for sp in part_list.iter("score-part"):
            pid = sp.get("id")
            if pid:
                labels[pid] = _text(sp, "part-name") or f"Part {pid}"

    title = _text(root, "movement-title") or _text(root, "work/work-title") or None
    creators = {
        (creator.get("type") or "composer"): (creator.text or "").strip()
        for creator in root.findall("identification/creator")
    }
    composer = "\n".join(creators[kind] for kind in ("composer", "arranger") if creators.get(kind)) or None
    subtitle = next(
        (_text(credit, "credit-words") for credit in root.findall("credit")
         if (_text(credit, "credit-type") or "") == "subtitle"), None,
    ) or None

    walks: list[_PartWalk] = []
    findings: list[VerificationFinding] = []
    seen_time_notes: set[tuple[str, str]] = set()
    for idx, part_el in enumerate(part_els, start=1):
        pid_named = part_el.get("id") or f"P{idx}"
        walk = _walk_part(part_el, labels.get(pid_named, f"Part {idx}"), IMPORTER_ID)
        walks.append(walk)
        for code, message in walk.time_notes:
            if (code, message) in seen_time_notes:
                continue  # every part repeats the same <time>; report it once
            seen_time_notes.add((code, message))
            findings.append(
                VerificationFinding(
                    code=code,
                    severity="review",
                    message=message,
                    affected=[pid_named],
                    origin="deterministic",
                )
            )
        if walk.grace_skipped:
            findings.append(
                VerificationFinding(
                    code="W_GRACE_NOTES_SKIPPED",
                    severity="warning",
                    message=(
                        f"{walk.grace_skipped} grace note(s) in part {pid_named!r} were "
                        "skipped by the importer."
                    ),
                    affected=[pid_named],
                    origin="deterministic",
                )
            )
        if walk.transpose_semitones != 0:
            findings.append(
                VerificationFinding(
                    code="W_TRANSPOSING_PART",
                    severity="warning",
                    message=(
                        f"Part {pid_named!r} declares instrument transposition "
                        f"({walk.transpose_semitones:+d} semitones). The engine converts "
                        "*written* pitch; the part is not a concert-pitch vocal line."
                    ),
                    affected=[pid_named],
                    origin="deterministic",
                )
            )

    measures, grid_findings = _merge_measures(walks)
    findings.extend(grid_findings)

    score = NormalizedScore(
        movement_title=title, composer=composer, subtitle=subtitle, parts=[], measures=measures
    )
    _separate_voices_and_roles(score, walks, findings)
    _keep_rests_off_held_notes(score)

    if not score.measures:
        raise ImportError_(f"{origin}: no measures could be imported")
    return score, findings


def _keep_rests_off_held_notes(score: NormalizedScore) -> None:
    """A voice cannot rest while it sounds: cut such a rest back to its silent part.

    Two voices written on one staff can leave the rest of one under the held
    note of the other; left there, the hold would print as a blank.
    """
    for measure in score.measures:
        notes: dict[str, list[tuple[Fraction, Fraction]]] = {}
        for event in measure.events:
            if event.kind == "note":
                notes.setdefault(event.part_id, []).append((event.onset_f, event.onset_f + event.duration_f))
        kept: list[MusicEvent] = []
        for event in measure.events:
            sounding = sorted(notes.get(event.part_id, []))
            if event.kind != "rest" or not sounding or event.duration_f <= 0:
                kept.append(event)
                continue
            start, stop = event.onset_f, event.onset_f + event.duration_f
            for note_start, note_stop in sounding:
                if note_start <= start < note_stop:
                    start = note_stop
                elif start < note_start < stop:
                    stop = note_start
            if start >= stop:
                continue
            if (start, stop) != (event.onset_f, event.onset_f + event.duration_f):
                event.onset, event.duration = format_fraction(start), format_fraction(stop - start)
            kept.append(event)
        measure.events = kept


def infer_key_context(score: NormalizedScore) -> tuple[KeyContext, list[VerificationFinding]]:
    """Infer tonic/mode from the first key signature.

    - If the MusicXML <mode> is present, the context is 'explicit' (from the file).
    - Without <mode>, the signature names its major key (two flats: B flat), and
      that is the doh. The relative minor, which shares the signature and the
      sol-fa letters, is listed as the other candidate.
    """
    sigs = [m.key_signature for m in score.measures if m.key_signature is not None]
    if not sigs:
        return (
            KeyContext(tonic="C", mode="major", source="inferred"),
            [
                VerificationFinding(
                    code="R_NO_KEY_SIGNATURE",
                    severity="review",
                    message="No key signature in the score; tonic/mode must be confirmed by the user.",
                    origin="deterministic",
                )
            ],
        )
    first = sigs[0]
    from music_engine.theory.keys import tonic_for

    findings: list[VerificationFinding] = []
    if first.mode in ("major", "minor"):
        tonic = tonic_for(first.fifths, first.mode)
        context = KeyContext(tonic=tonic.name(), mode=first.mode, source="explicit")  # type: ignore[arg-type]
    else:
        major, minor = tonic_for(first.fifths, "major"), tonic_for(first.fifths, "minor")
        context = KeyContext(
            tonic=major.name(),
            mode="major",
            source="inferred",
            candidates=[
                {"tonic": major.name(), "mode": "major"},
                {"tonic": minor.name(), "mode": "minor"},
            ],
        )

    if len({(s.fifths, s.mode) for s in sigs}) > 1:
        findings.append(
            VerificationFinding(
                code="R_KEY_CHANGE",
                severity="review",
                message="The score changes key signature mid-piece; key-change markers will be emitted.",
                origin="deterministic",
            )
        )
    return context, findings
