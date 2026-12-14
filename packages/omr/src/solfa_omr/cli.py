"""Unified CLI: MusicXML stays on the engine; PDFs/images take the OMR path."""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path
from typing import Literal

from music_engine.cli import main as engine_main
from music_engine.exporters.musicxml import score_to_musicxml
from music_engine.models.findings import VerificationFinding
from music_engine.solfa.profiles import DEFAULT_PROFILE_ID
from music_engine.theory.keys import parse_tonic
from solfa_omr.pipeline import OMRPipelineError, PageResult, convert_document
from solfa_omr.sheet import render_sheet_pdf
from solfa_omr.solfa_pdf import SolfaPDFError, parse_solfa_pdf

RASTER_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="solfa-cli",
        description="Convert MusicXML, PDF, or raster staff notation to tonic sol-fa.",
    )
    parser.add_argument("--version", action="version", version="%(prog)s 0.1.0")
    parser.add_argument("file", help="MusicXML, PDF, or raster score")
    parser.add_argument("--key", help="confirmed key, for example C:major or A:minor")
    parser.add_argument("--tonic", help='tonic letter, e.g. "C" or "A" (MusicXML compatibility)')
    parser.add_argument("--mode", choices=("major", "minor"), help="major or minor")
    parser.add_argument("--profile", default=DEFAULT_PROFILE_ID, help="convention profile id")
    parser.add_argument("--marks", choices=("rich", "ascii"), default="rich")
    parser.add_argument("--format", choices=("text", "html"), default="text")
    parser.add_argument("--no-lyrics", action="store_true")
    parser.add_argument("--timeout", type=int, default=300, help="Audiveris timeout per page")
    parser.add_argument("--output-dir", type=Path, help="save per-page MusicXML and sol-fa files here")
    return parser


def _parse_key(key: str) -> tuple[str, Literal["major", "minor"]]:
    try:
        tonic, mode = key.split(":", maxsplit=1)
    except ValueError as exc:
        raise ValueError("--key must be TONIC:major or TONIC:minor") from exc
    if not tonic:
        raise ValueError("--key must be TONIC:major or TONIC:minor")
    try:
        parse_tonic(tonic)
    except ValueError as exc:
        raise ValueError(f"invalid tonic in --key: {exc}") from exc
    if mode == "major":
        return tonic, "major"
    if mode == "minor":
        return tonic, "minor"
    raise ValueError("--key must be TONIC:major or TONIC:minor")


def _save_page_results(
    source: str, output_dir: Path, pages: list[PageResult], output_format: str
) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    base = Path(source).stem
    files: list[tuple[Path, bytes]] = []
    for result in pages:
        name = f"{base}-page-{result.page:04d}"
        source_name = f"{name}-source{result.source_image_extension}"
        if result.source_image:
            files.append((output_dir / source_name, result.source_image))
        if result.musicxml is not None:
            extension = result.musicxml_extension or ".musicxml"
            files.append((output_dir / f"{name}{extension}", result.musicxml))
        if result.solfa_text is not None:
            extension = ".html" if output_format == "html" else ".txt"
            files.append((output_dir / f"{name}{extension}", result.solfa_text.encode("utf-8")))
        report = {
            "page": result.page,
            "review_required": True,
            "source_image": source_name if result.source_image else None,
            "musicxml": f"{name}{result.musicxml_extension or '.musicxml'}" if result.musicxml is not None else None,
            "solfa": (
                f"{name}{'.html' if output_format == 'html' else '.txt'}"
                if result.solfa_text is not None
                else None
            ),
            "findings": [finding.model_dump(mode="json") for finding in result.findings],
        }
        review_path = output_dir / f"{name}-review.json"
        review_bytes = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
        files.append((review_path, review_bytes))
    existing = [path for path, _ in files if path.exists()]
    if existing:
        raise FileExistsError(f"Output already exists: {existing[0]}")
    written: list[Path] = []
    for path, content in files:
        with path.open("xb") as stream:
            stream.write(content)
        written.append(path)
    return written


def _print_findings(findings: list[VerificationFinding]) -> None:
    grouped: dict[tuple[str, str], tuple[int, str]] = {}
    for finding in findings:
        key = finding.code, finding.severity
        count, first = grouped.get(key, (0, finding.message))
        grouped[key] = count + 1, first
    if grouped:
        print("review findings:")
        for (code, severity), (count, message) in grouped.items():
            print(f"  [{severity}] {code} x{count}: {message}")


def _reverse_main(raw_args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="solfa-cli reverse",
        description="Convert a tonic sol-fa PDF to MusicXML and staff PDF.",
    )
    parser.add_argument(
        "file",
        help="SolfaSite-format PDF with key, profile, metre, and voice rows; scanned pages need local Tesseract",
    )
    parser.add_argument("--key", help="override the key, for example C:major or A:minor")
    parser.add_argument("--profile", help="override the profile when the PDF has no profile header")
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="directory for MusicXML, staff PDF, and review JSON",
    )
    args = parser.parse_args(raw_args)
    try:
        key = _parse_key(args.key) if args.key else (None, None)
        source = Path(args.file)
        parsed = parse_solfa_pdf(
            source.read_bytes(),
            source.name,
            tonic=key[0],
            mode=key[1],
            profile_id=args.profile,
        )
        musicxml = score_to_musicxml(parsed.score)
        staff_pdf = render_sheet_pdf(parsed.score, None, None, "staff", title=source.stem)
    except (OSError, ValueError, SolfaPDFError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    findings = list(parsed.findings)
    findings.append(
        VerificationFinding(
            code="R_REVERSE_REVIEW",
            severity="review",
            message=(
                "Compare the rendered staff and every pitch/rhythm against the source sol-fa PDF "
                "before using this score."
            ),
            affected=[source.name],
        )
    )
    try:
        args.output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"error: could not create output directory: {exc}", file=sys.stderr)
        return 2
    stem = source.stem
    xml_path = args.output_dir / f"{stem}-staff.musicxml"
    pdf_path = args.output_dir / f"{stem}-staff.pdf"
    report_path = args.output_dir / f"{stem}-reverse-review.json"
    outputs = {
        xml_path: musicxml,
        pdf_path: staff_pdf,
        report_path: json.dumps(
            {
                "source": source.name,
                "musicxml": xml_path.name,
                "staff_pdf": pdf_path.name,
                "key": f"{parsed.context.tonic} {parsed.context.mode}",
                "profile": parsed.profile_id,
                "ocr_used": parsed.used_ocr,
                "review_required": True,
                "findings": [finding.model_dump(mode="json") for finding in findings],
            },
            ensure_ascii=True,
            indent=2,
        ).encode("utf-8"),
    }
    existing = [path for path in outputs if path.exists()]
    if existing:
        print(f"error: output already exists: {existing[0]}", file=sys.stderr)
        return 2
    written: list[Path] = []
    try:
        for path, content in outputs.items():
            with path.open("xb") as stream:
                stream.write(content)
            written.append(path)
    except OSError as exc:
        for path in written:
            path.unlink(missing_ok=True)
        print(f"error: could not save reverse-conversion outputs: {exc}", file=sys.stderr)
        return 2
    for path in outputs:
        print(f"saved: {path}")
    _print_findings(findings)
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            with contextlib.suppress(OSError, ValueError):
                stream.reconfigure(encoding="utf-8", errors="replace")
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if raw_args and raw_args[0] == "reverse":
        return _reverse_main(raw_args[1:])
    if raw_args and raw_args[0] == "convert":
        raw_args.pop(0)
    parser = _parser()
    args = parser.parse_args(raw_args)
    suffix = args.file.rsplit(".", maxsplit=1)[-1].lower() if "." in args.file else ""

    key: tuple[str, Literal["major", "minor"]] | None = None
    if args.key:
        try:
            key = _parse_key(args.key)
        except ValueError as exc:
            parser.error(str(exc))
    if key and (args.tonic or args.mode):
        parser.error("use either --key or --tonic/--mode, not both")

    if suffix not in {"pdf", *RASTER_EXTENSIONS}:
        if args.output_dir:
            parser.error("--output-dir is currently only supported for PDF/image input")
        engine_args = ["convert", args.file]
        if key:
            engine_args.extend(["--tonic", key[0], "--mode", key[1]])
        elif args.tonic or args.mode:
            if args.tonic:
                engine_args.extend(["--tonic", args.tonic])
            if args.mode:
                engine_args.extend(["--mode", args.mode])
        engine_args.extend(["--profile", args.profile, "--marks", args.marks, "--format", args.format])
        if args.no_lyrics:
            engine_args.append("--no-lyrics")
        return engine_main(engine_args)

    if args.tonic or args.mode:
        parser.error("for PDF/image input, use --key TONIC:major or TONIC:minor")
    try:
        pages = convert_document(
            args.file,
            tonic=key[0] if key else None,
            mode=key[1] if key else None,
            profile_id=args.profile,
            output_format=args.format,
            ascii_marks=args.marks == "ascii",
            show_lyrics=not args.no_lyrics,
            timeout=args.timeout,
        )
    except OMRPipelineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        saved = _save_page_results(args.file, args.output_dir, pages, args.format) if args.output_dir else []
    except OSError as exc:
        print(f"error: could not save review output: {exc}", file=sys.stderr)
        return 2
    for result in pages:
        print(f"== Page {result.page}")
        if args.output_dir:
            page_files = [path for path in saved if f"page-{result.page:04d}" in path.name]
            for path in page_files:
                print(f"saved: {path}")
        elif result.solfa_text:
            print(result.solfa_text)
        _print_findings(result.findings)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
