"""PDF/image -> Audiveris -> MusicXML -> existing sol-fa engine."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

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
from solfa_omr.audiveris import AudiverisError, AudiverisUnavailableError, run_audiveris
from solfa_omr.recognised import correct_recognised

MAX_INPUT_BYTES = 50 * 1024 * 1024
MAX_PDF_PAGES = 30
MAX_RENDER_PIXELS = 40_000_000
RENDER_DPI = 300


class OMRPipelineError(RuntimeError):
    """An input could not be rendered or passed through Audiveris."""


@dataclass
class PageResult:
    """Per-page result; invalid OMR output is retained as a review finding."""

    page: int
    musicxml: bytes | None
    musicxml_extension: str | None
    solfa_text: str | None
    findings: list[VerificationFinding]
    source_image: bytes = b""
    source_image_extension: str = ".png"


def _review(code: str, message: str, source: str) -> VerificationFinding:
    return VerificationFinding(code=code, severity="review", message=message, affected=[source])


def _render_input(source: Path, directory: Path) -> list[Path]:
    if source.stat().st_size > MAX_INPUT_BYTES:
        raise OMRPipelineError(f"Input exceeds {MAX_INPUT_BYTES} byte limit")
    suffix = source.suffix.lower()
    if suffix != ".pdf":
        if suffix not in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}:
            raise OMRPipelineError("Input must be a PDF or a supported raster image")
        return [source]
    try:
        import pypdfium2 as pdfium

        directory.mkdir(parents=True, exist_ok=True)
        document = pdfium.PdfDocument(str(source))
        if len(document) > MAX_PDF_PAGES:
            raise OMRPipelineError(f"PDF exceeds {MAX_PDF_PAGES} page limit")
        images: list[Path] = []
        render_scale = RENDER_DPI / 72
        for index, page in enumerate(document):
            width, height = page.get_size()
            if width * height * render_scale**2 > MAX_RENDER_PIXELS:
                raise OMRPipelineError(f"PDF page {index + 1} exceeds the render pixel limit")
            image_path = directory / f"page-{index + 1:04d}.png"
            page.render(scale=render_scale).to_pil().save(image_path, format="PNG")
            images.append(image_path)
        return images
    except OMRPipelineError:
        raise
    except OSError as exc:
        raise OMRPipelineError(f"Could not read input: {exc}") from exc
    except Exception as exc:
        raise OMRPipelineError(f"Could not render PDF: {exc}") from exc


def convert_document(
    source: str | Path,
    *,
    tonic: str | None = None,
    mode: Literal["major", "minor"] | None = None,
    profile_id: str = DEFAULT_PROFILE_ID,
    output_format: Literal["text", "html"] = "text",
    ascii_marks: bool = False,
    show_lyrics: bool = True,
    timeout: int = 300,
) -> list[PageResult]:
    """Convert each page independently; callers should present review findings."""
    source = Path(source)
    if not source.is_file():
        raise OMRPipelineError(f"Input file does not exist: {source}")
    try:
        with tempfile.TemporaryDirectory(prefix="solfa-omr-") as temp:
            root = Path(temp)
            images = _render_input(source, root / "rendered")
            results: list[PageResult] = []
            for index, image in enumerate(images, start=1):
                output = root / f"audiveris-{index:04d}"
                source_image = image.read_bytes()
                image_extension = image.suffix.lower()
                try:
                    mxl = run_audiveris(image, output, timeout=timeout)
                except AudiverisUnavailableError as exc:
                    raise OMRPipelineError(str(exc)) from exc
                except AudiverisError as exc:
                    results.append(
                        PageResult(
                            index,
                            None,
                            None,
                            None,
                            [_review("R_OMR_PAGE", f"OMR could not recognize this page: {exc}", f"page:{index}")],
                            source_image,
                            image_extension,
                        )
                    )
                    continue
                try:
                    recognized, corrections = correct_recognised(mxl.read_bytes())
                    score, import_findings = musicxml_to_score(recognized, origin=str(mxl))
                    import_findings = corrections + import_findings
                    context, key_findings = infer_key_context(score)
                    if tonic or mode:
                        context = KeyContext(tonic=tonic or context.tonic, mode=mode or context.mode, source="user")
                    conversion = convert_score(
                        score,
                        context,
                        profile_id=profile_id,
                        options=ConversionOptions(ascii_marks=ascii_marks),
                    )
                    first_fifths = (
                        score.measures[0].key_signature.fifths
                        if score.measures and score.measures[0].key_signature
                        else 0
                    )
                    profile = ProfileRegistry().get(profile_id)
                    if output_format == "html":
                        text, render_findings = render_score_html(
                            score, conversion, profile, ascii_mode=ascii_marks, show_lyrics=show_lyrics
                        )
                    else:
                        text, render_findings = render_score_text(
                            score, conversion, profile, ascii_mode=ascii_marks, show_lyrics=show_lyrics
                        )
                    findings = (
                        import_findings
                        + key_findings
                        + conversion.findings
                        + run_all_checks(score)
                        + roundtrip_check(score, conversion, first_fifths, context.mode, profile_id)
                        + recompute_check(score, conversion, first_fifths, context.mode, profile_id)
                        + render_findings
                    )
                    findings.append(
                        _review(
                            "R_OMR_REVIEW",
                            "Check OMR pitches, voices, and rhythms against the source page.",
                            f"page:{index}",
                        )
                    )
                    results.append(PageResult(index, mxl.read_bytes(), mxl.suffix, text, findings))
                except (MusicEngineError, ValueError, OSError) as exc:
                    results.append(
                        PageResult(
                            index,
                            mxl.read_bytes(),
                            mxl.suffix,
                            None,
                            [_review("R_OMR_IMPORT", f"OMR MusicXML needs manual correction: {exc}", f"page:{index}")],
                            source_image,
                            image_extension,
                        )
                    )
            return results
    except OMRPipelineError:
        raise
