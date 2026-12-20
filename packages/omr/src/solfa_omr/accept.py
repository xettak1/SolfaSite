"""Files as people have them, made into the kinds the readers take.

A phone's HEIC or WebP photo, a picture with the wrong name, a photo lying on its side or far
larger than needed, a scan of several pages in one TIFF, a PDF whose pages claim to be a metre
wide: each is the sheet somebody wants read, so it is converted, not refused. A file that is
already right is kept byte for byte. What is no sheet at all is left for ``validate_source``.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import TYPE_CHECKING, Any

from solfa_omr.source import MAX_PDF_PAGES, MAX_SOURCE_PIXELS, PDF_RENDER_DPI, SourceValidationError

if TYPE_CHECKING:
    from PIL import Image

# Besides the readers' own kinds.
CONVERTED = (".heic", ".heif", ".webp")
_PICTURES = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", *CONVERTED)
_KEPT = {"PNG": (".png",), "JPEG": (".jpg", ".jpeg"), "TIFF": (".tif", ".tiff"), "BMP": (".bmp",)}
_MOST_PIXELS = 130_000_000  # more than any phone takes; a larger one could fill the memory
_ENOUGH_PIXELS = 25_000_000  # an A4 page at more than 400 dots an inch
_PAGE = 842.0  # points: the long side of A4
_UPRIGHT = 1  # in a photo's own notes


def ready_to_read(data: bytes, filename: str) -> tuple[bytes, str]:
    """The file to keep and read, with its name."""
    path = Path(filename)
    if data.startswith(b"%PDF-"):
        return _fitting_pages(data), filename if path.suffix.lower() == ".pdf" else f"{path.stem}.pdf"
    if path.suffix.lower() in _PICTURES:
        return _picture(data, path)
    return data, filename


def _picture(data: bytes, path: Path) -> tuple[bytes, str]:
    from PIL import Image, UnidentifiedImageError
    from pillow_heif import register_heif_opener

    register_heif_opener()
    try:
        # The size is told before the picture is unpacked.
        with Image.open(io.BytesIO(data)) as image:
            pixels = image.width * image.height
            if pixels > _MOST_PIXELS:
                raise SourceValidationError("Image exceeds the render pixel limit")
            pages = getattr(image, "n_frames", 1)
            if image.format == "TIFF" and pages > 1:
                return _pages_as_pdf(image, pages), f"{path.stem}.pdf"
            names = _KEPT.get(image.format or "")
            upright = image.getexif().get(0x0112, _UPRIGHT) == _UPRIGHT
            if names and upright and pages == 1 and pixels <= MAX_SOURCE_PIXELS and not _see_through(image):
                return data, str(path.name) if path.suffix.lower() in names else path.stem + names[0]
            out = io.BytesIO()
            _plain(image).save(out, "JPEG", quality=94)
            return out.getvalue(), f"{path.stem}.jpg"
    except SourceValidationError:
        raise
    except UnidentifiedImageError:
        return data, path.name  # no picture: refused with the reason when it is checked
    except Exception as exc:
        raise SourceValidationError(f"Could not read image: {exc}") from exc


def _see_through(image: Image.Image) -> bool:
    return "A" in image.getbands() or "transparency" in image.info


def _plain(image: Image.Image) -> Image.Image:
    """Upright, on white paper, and no larger than is of use."""
    from PIL import Image, ImageOps

    if image.width * image.height > _ENOUGH_PIXELS:
        share = (_ENOUGH_PIXELS / (image.width * image.height)) ** 0.5
        size = (max(1, round(image.width * share)), max(1, round(image.height * share)))
        image.draft("RGB", size)  # a JPEG can be unpacked smaller at once
        turned = ImageOps.exif_transpose(image)
        turned.thumbnail((max(size), max(size)))
    else:
        turned = ImageOps.exif_transpose(image)
    if _see_through(turned):
        turned = turned.convert("RGBA")
        paper = Image.new("RGBA", turned.size, "white")
        turned = Image.alpha_composite(paper, turned)
    return turned.convert("RGB")


def _pages_as_pdf(image: Image.Image, count: int) -> bytes:
    if count > MAX_PDF_PAGES:
        raise SourceValidationError(f"Scan exceeds the {MAX_PDF_PAGES} page limit")
    import pypdfium2 as pdfium

    book = pdfium.PdfDocument.new()
    try:
        for number in range(count):  # a page at a time, so a long scan does not fill the memory
            image.seek(number)
            if image.width * image.height > _MOST_PIXELS:
                raise SourceValidationError("Image exceeds the render pixel limit")
            page = io.BytesIO()
            sheet = _plain(image.copy())
            sheet.save(page, "PDF", resolution=72 * max(sheet.size) / _PAGE, quality=90)
            with pdfium.PdfDocument(page.getvalue()) as one:
                book.import_pages(one)
        out = io.BytesIO()
        book.save(out)
        return out.getvalue()
    finally:
        book.close()


def _fitting_pages(data: bytes) -> bytes:
    """A PDF with every page that is too large to draw brought to the size of A4, its text kept."""
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(data)
    except pdfium.PdfiumError:
        return data
    try:
        changed = False
        for number in range(min(len(document), MAX_PDF_PAGES)):
            page = document[number]
            width, height = page.get_size()
            if width * height * (PDF_RENDER_DPI / 72) ** 2 > MAX_SOURCE_PIXELS:
                _shrink(page, _PAGE / max(width, height))
                changed = True
        if not changed:
            return data
        out = io.BytesIO()
        document.save(out)
        return out.getvalue()
    finally:
        document.close()


def _shrink(page: Any, share: float) -> None:
    import pypdfium2.raw as raw

    left, bottom, right, top = page.get_cropbox()
    matrix = raw.FS_MATRIX(share, 0, 0, share, -left * share, -bottom * share)
    clip = raw.FS_RECTF(0, (top - bottom) * share, (right - left) * share, 0)
    raw.FPDFPage_TransFormWithClip(page, matrix, clip)
    for put in (page.set_mediabox, page.set_cropbox):
        put(0, 0, (right - left) * share, (top - bottom) * share)
