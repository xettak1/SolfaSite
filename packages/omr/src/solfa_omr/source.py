"""Input validation, source previews, and whole-document OMR helpers."""

from __future__ import annotations

import io
import tempfile
from dataclasses import dataclass
from pathlib import Path

from solfa_omr.audiveris import AudiverisError, AudiverisUnavailableError, run_audiveris_outputs

MAX_SOURCE_BYTES = 25 * 1024 * 1024
MAX_PDF_PAGES = 30
MAX_SOURCE_PIXELS = 40_000_000
PDF_RENDER_DPI = 300
PREVIEW_DPI = 144

SUPPORTED_EXTENSIONS = {
    ".xml": "musicxml",
    ".musicxml": "musicxml",
    ".mxl": "musicxml",
    ".pdf": "pdf",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".tif": "image",
    ".tiff": "image",
    ".bmp": "image",
}


class SourceValidationError(ValueError):
    """An uploaded document is unsupported, malformed, or exceeds safe limits."""


class OMRDocumentError(RuntimeError):
    """Audiveris could not produce exactly one score for the uploaded document."""

    code = "E_OMR_FAILED"


class OMRUnavailableError(OMRDocumentError):
    """The worker does not have a usable Audiveris installation."""

    code = "E_OMR_UNAVAILABLE"


class OMRMultipleScoresError(OMRDocumentError):
    """The input contains multiple independent scores, not one continuous score."""

    code = "E_OMR_MULTIPLE_SCORES"


@dataclass(frozen=True)
class SourceInfo:
    kind: str
    content_type: str
    page_count: int | None


def validate_source(
    data: bytes, filename: str, *, max_bytes: int = MAX_SOURCE_BYTES
) -> SourceInfo:
    """Validate the file signature and resource bounds; return kind and media type."""
    suffix = Path(filename).suffix.lower()
    kind = SUPPORTED_EXTENSIONS.get(suffix)
    if kind is None:
        raise SourceValidationError("Supported inputs are MusicXML, PDF, PNG, JPEG, TIFF, and BMP")
    if not data:
        raise SourceValidationError("Uploaded file is empty")
    if len(data) > max_bytes:
        raise SourceValidationError(f"Upload exceeds {max_bytes // (1024 * 1024)} MB limit")

    if kind == "musicxml":
        content_type = (
            "application/vnd.recordare.musicxml"
            if suffix == ".mxl"
            else "application/vnd.recordare.musicxml+xml"
        )
        return SourceInfo(kind, content_type, None)
    if kind == "pdf":
        return _validate_pdf(data)
    return _validate_image(data, suffix)


def _validate_pdf(data: bytes) -> SourceInfo:
    if not data.startswith(b"%PDF-"):
        raise SourceValidationError("File extension is PDF, but the content is not a PDF document")
    document = None
    try:
        import pypdfium2 as pdfium

        document = pdfium.PdfDocument(data)
        if len(document) < 1:
            raise SourceValidationError("PDF contains no pages")
        if len(document) > MAX_PDF_PAGES:
            raise SourceValidationError(f"PDF exceeds the {MAX_PDF_PAGES} page limit")
        render_scale = PDF_RENDER_DPI / 72
        for index, page in enumerate(document):
            width, height = page.get_size()
            if width <= 0 or height <= 0 or width * height * render_scale**2 > MAX_SOURCE_PIXELS:
                raise SourceValidationError(f"PDF page {index + 1} exceeds the render pixel limit")
        page_count = len(document)
    except SourceValidationError:
        raise
    except Exception as exc:
        raise SourceValidationError(f"Could not read PDF: {exc}") from exc
    finally:
        if document is not None:
            document.close()
    return SourceInfo("pdf", "application/pdf", page_count)


def _validate_image(data: bytes, suffix: str) -> SourceInfo:
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as image:
            expected = {
                ".png": ("PNG", "image/png"),
                ".jpg": ("JPEG", "image/jpeg"),
                ".jpeg": ("JPEG", "image/jpeg"),
                ".tif": ("TIFF", "image/tiff"),
                ".tiff": ("TIFF", "image/tiff"),
                ".bmp": ("BMP", "image/bmp"),
            }[suffix]
            if image.format != expected[0]:
                raise SourceValidationError("File extension does not match the image content")
            if getattr(image, "n_frames", 1) != 1:
                raise SourceValidationError("Upload one image per file; multi-frame images are not supported")
            width, height = image.size
            if width < 1 or height < 1 or width * height > MAX_SOURCE_PIXELS:
                raise SourceValidationError("Image exceeds the render pixel limit")
            image.verify()
    except SourceValidationError:
        raise
    except Exception as exc:
        raise SourceValidationError(f"Could not read image: {exc}") from exc
    return SourceInfo("image", expected[1], 1)


def recognize_source(
    data: bytes,
    filename: str,
    *,
    timeout: int = 900,
    max_bytes: int = MAX_SOURCE_BYTES,
) -> bytes:
    """Run one Audiveris book job and return its sole MusicXML/MXL score.

    A multi-page PDF is passed intact so Audiveris can interpret its pages as
    one book. If it exports multiple independent movements, callers receive a
    clear error rather than a silently selected first movement.
    """
    info = validate_source(data, filename, max_bytes=max_bytes)
    if info.kind == "musicxml":
        return data
    suffix = Path(filename).suffix.lower()
    try:
        with tempfile.TemporaryDirectory(prefix="solfa-omr-book-") as temp_dir:
            root = Path(temp_dir)
            source = root / f"source{suffix}"
            source.write_bytes(data)
            outputs = run_audiveris_outputs(source, root / "audiveris", timeout=timeout)
            if len(outputs) != 1:
                raise OMRMultipleScoresError(
                    f"Audiveris found {len(outputs)} separate scores in this document; "
                    "upload one score or split the document into separate files"
                )
            return outputs[0].read_bytes()
    except AudiverisUnavailableError as exc:
        raise OMRUnavailableError(str(exc)) from exc
    except AudiverisError as exc:
        raise OMRDocumentError(str(exc)) from exc


def render_source_preview(
    data: bytes,
    filename: str,
    page_number: int = 1,
    *,
    max_bytes: int = MAX_SOURCE_BYTES,
) -> bytes:
    """Render one private PDF page or single image as a PNG review preview."""
    info = validate_source(data, filename, max_bytes=max_bytes)
    if page_number < 1:
        raise SourceValidationError("Page number must be 1 or greater")
    try:
        if info.kind == "pdf":
            import pypdfium2 as pdfium

            document = pdfium.PdfDocument(data)
            if page_number > len(document):
                raise SourceValidationError(f"PDF has only {len(document)} pages")
            page = document[page_number - 1]
            width, height = page.get_size()
            scale = PREVIEW_DPI / 72
            if width * height * scale**2 > MAX_SOURCE_PIXELS:
                raise SourceValidationError("Rendered preview exceeds the pixel limit")
            image = page.render(scale=scale).to_pil()
        elif info.kind == "image":
            from PIL import Image, ImageOps

            # Upright, as it is read: a phone notes on the photo how it was held.
            image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        else:
            raise SourceValidationError("Preview is available for PDF and image uploads")
        image.thumbnail((2400, 2400))
        stream = io.BytesIO()
        image.save(stream, format="PNG")
        return stream.getvalue()
    except SourceValidationError:
        raise
    except Exception as exc:
        raise SourceValidationError(f"Could not render source preview: {exc}") from exc
