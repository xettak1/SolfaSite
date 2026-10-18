"""``solfa-cli`` — command-line entry point for the M2 engine.

Examples:
    solfa-cli convert score.musicxml --tonic C --mode major
    solfa-cli convert score.musicxml --tonic A --mode minor
    solfa-cli convert score.musicxml --marks ascii

If tonic/mode are omitted the engine infers them from the score and says so
(ambiguity is surfaced, never silently guessed).
"""

from __future__ import annotations

import argparse
import contextlib
import sys

from music_engine.exceptions import MusicEngineError
from music_engine.importers.musicxml import infer_key_context, musicxml_to_score
from music_engine.models.findings import VerificationFinding
from music_engine.models.score import KeyContext
from music_engine.render.html import render_score_html
from music_engine.render.text import render_score_text
from music_engine.solfa.convert import ConversionOptions, convert_score
from music_engine.solfa.profiles import DEFAULT_PROFILE_ID, ProfileRegistry
from music_engine.verification.recompute import recompute_check
from music_engine.verification.roundtrip import roundtrip_check
from music_engine.verification.rules import run_all_checks

ENGINE_VERSION = "0.1.0"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="solfa-cli", description="Convert SATB staff notation to tonic sol-fa."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {ENGINE_VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)
    convert = sub.add_parser("convert", help="convert a MusicXML file")
    convert.add_argument("file", help="path to a .musicxml/.xml/.mxl file")
    convert.add_argument("--tonic", default=None, help='tonic letter, e.g. "C" or "A"')
    convert.add_argument(
        "--mode", default=None, choices=("major", "minor"), help="major or minor"
    )
    convert.add_argument("--profile", default=DEFAULT_PROFILE_ID, help="convention profile id")
    convert.add_argument(
        "--marks",
        default="rich",
        choices=("rich", "ascii"),
        help="octave mark style: rich (d subscript/superscript) or ascii (d, d')",
    )
    convert.add_argument(
        "--format",
        default="text",
        choices=("text", "html"),
        help="output format (text = SATB grid, html = full page layout)",
    )
    convert.add_argument(
        "--no-lyrics",
        action="store_true",
        help="omit lyrics lines from the rendered layout",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    # Windows consoles default to cp1252; our rich octave marks need UTF-8.
    for stream_name in ("stdout", "stderr"):
        stream = getattr(
            sys,
            stream_name,
            None,
        )
        if stream is not None and hasattr(stream, "reconfigure"):
            with contextlib.suppress(OSError, ValueError):  # pragma: no cover
                stream.reconfigure(encoding="utf-8", errors="replace")
    parser = _build_parser()
    args = parser.parse_args(argv)

    command = getattr(args, "command", None)
    if command != "convert":
        parser.print_usage(sys.stderr)
        return 2

    profile_id: str = args.profile or DEFAULT_PROFILE_ID
    try:
        with open(args.file, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        print(f"error: cannot read {args.file}: {exc}", file=sys.stderr)
        return 2

    try:
        score, import_findings = musicxml_to_score(raw, origin=args.file)
        context, context_findings = infer_key_context(score)
        if args.tonic or args.mode:
            context = KeyContext(
                tonic=(args.tonic or context.tonic) or "C",
                mode=(args.mode or context.mode),
                source="user",
            )
    except MusicEngineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    ascii_mode = (getattr(args, "marks", "rich") or "rich") == "ascii"
    conversion = convert_score(score, context, profile_id=profile_id, options=ConversionOptions(ascii_marks=ascii_mode))
    findings = import_findings + context_findings + conversion.findings
    findings = find_dedupe(findings)

    range_findings = run_all_checks(score)
    first_fifths = (
        score.measures[0].key_signature.fifths if score.measures and score.measures[0].key_signature else 0
    )
    findings = find_dedupe(
        findings
        + range_findings
        + roundtrip_check(score, conversion, first_fifths, context.mode, profile_id)
        + recompute_check(score, conversion, first_fifths, context.mode, profile_id)
    )

    show_lyrics = not getattr(args, "no_lyrics", False)
    profile = ProfileRegistry().get(profile_id)
    if getattr(args, "format", "text") == "html":
        text, render_findings = render_score_html(
            score, conversion, profile, ascii_mode=ascii_mode, show_lyrics=show_lyrics
        )
    else:
        text, render_findings = render_score_text(
            score, conversion, profile, ascii_mode=ascii_mode, show_lyrics=show_lyrics
        )
    findings = find_dedupe(findings + render_findings)

    title = score.movement_title or args.file
    print(f"== {title}")
    print(
        f"key: {context.tonic} {context.mode} "
        f"({'user-confirmed' if context.source == 'user' else context.source})"
    )
    if context.candidates:
        candidates = ", ".join(f"{c['tonic']} {c['mode']}" for c in context.candidates)
        print(f"candidates to confirm: {candidates}")
    print("profile:", profile_id)
    print(text)

    counted = _count_findings(findings)
    if counted:
        print("\nnotes & flags (deterministic):")
        for code, severity, count, first in counted:
            print(f"  [{severity}] {code} x{count}: {first}")
    return 0


def find_dedupe(findings: list[VerificationFinding]) -> list[VerificationFinding]:
    seen: set[tuple[str, str, str, tuple[str, ...]]] = set()
    out: list[VerificationFinding] = []
    for f in findings:
        key = (f.code, f.severity, f.message, tuple(sorted(f.affected)))
        if key in seen:
            continue
        seen.add(key)
        out.append(f)
    return out


def _count_findings(findings: list[VerificationFinding]) -> list[tuple[str, str, int, str]]:
    grouped: dict[tuple[str, str], tuple[int, str]] = {}
    for f in findings:
        key = (f.code, f.severity)
        if key in grouped:
            count, _ = grouped[key]
            grouped[key] = (count + 1, grouped[key][1])
        else:
            grouped[key] = (1, f.message)
    return [(code, severity, count, message) for (code, severity), (count, message) in grouped.items()]


if __name__ == "__main__":
    sys.exit(main())
