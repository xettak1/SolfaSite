"""Files as phones and scanners make them, brought to what the readers take; and what a sheet shows."""

from __future__ import annotations

import io

import numpy as np
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageDraw
from pillow_heif import from_pillow
from solfa_omr.accept import ready_to_read
from solfa_omr.detect import detect_notation
from solfa_omr.source import SourceValidationError, validate_source
from test_scan import _sheet
from test_tonic_layout import make_tonic_pdf


def _saved(image: Image.Image, kind: str, **more: object) -> bytes:
    out = io.BytesIO()
    image.save(out, kind, **more)
    return out.getvalue()


def _marked(size: tuple[int, int] = (800, 1000)) -> Image.Image:
    """White, with a black corner at the top left."""
    page = Image.new("RGB", size, "white")
    page.paste("black", (0, 0, size[0] // 4, size[1] // 4))
    return page


def _read(data: bytes, name: str) -> tuple[Image.Image, str]:
    ready, called = ready_to_read(data, name)
    validate_source(ready, called)
    return Image.open(io.BytesIO(ready)).convert("L"), called


def test_a_file_that_is_right_is_kept_byte_for_byte() -> None:
    for data, name in (
        (_saved(_marked(), "PNG"), "a.png"), (_saved(_marked(), "JPEG"), "a.JPG"), (make_tonic_pdf(), "a.pdf"),
        (b"<score-partwise/>", "a.musicxml"),
    ):
        assert ready_to_read(data, name) == (data, name)


def _heic(page: Image.Image) -> bytes:
    out = io.BytesIO()
    from_pillow(page).save(out, quality=90)
    return out.getvalue()


def test_phone_photos_are_converted() -> None:
    second = Image.new("RGB", (80, 100))
    for data, name in (
        (_heic(_marked()), "IMG_1.HEIC"), (_saved(_marked(), "WEBP"), "a.webp"),
        (_saved(_marked(), "MPO", save_all=True, append_images=[second]), "a.jpg"),
    ):
        picture, called = _read(data, name)
        assert called.endswith(".jpg") and picture.size == (800, 1000)
        assert picture.getpixel((50, 50)) < 40 and picture.getpixel((700, 900)) > 215


def test_a_wrong_name_is_put_right() -> None:
    data = _saved(_marked(), "PNG")
    assert ready_to_read(data, "shot.jpg") == (data, "shot.png")
    assert ready_to_read(make_tonic_pdf(), "sheet.png")[1] == "sheet.pdf"
    with pytest.raises(SourceValidationError):
        validate_source(*ready_to_read(b"no picture at all", "a.jpg"))


def test_a_photo_taken_sideways_stands_upright_and_clear_paper_is_white() -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # the camera was turned: show it a quarter turn to the right
    picture, _ = _read(_saved(_marked().rotate(90, expand=True), "JPEG", exif=exif), "a.jpg")
    assert picture.size == (800, 1000) and picture.getpixel((50, 50)) < 40
    clear = Image.new("RGBA", (300, 400), (0, 0, 0, 0))
    ImageDraw.Draw(clear).line([(10, 10), (200, 10)], fill="black", width=8)
    picture, _ = _read(_saved(clear, "PNG"), "a.png")
    assert picture.getpixel((150, 300)) == 255 and picture.getpixel((100, 10)) < 40


def test_a_very_large_photo_is_made_smaller() -> None:
    picture, _ = _read(_saved(_marked((8000, 6000)), "JPEG"), "a.jpg")
    assert picture.width * picture.height <= 25_100_000 and abs(picture.width / picture.height - 4 / 3) < 0.01
    assert picture.getpixel((50, 50)) < 40


def test_a_scan_of_several_pages_becomes_a_pdf() -> None:
    pages = [_marked(), Image.new("1", (800, 1000), 1), _marked()]
    data = _saved(pages[0], "TIFF", save_all=True, append_images=pages[1:])
    ready, name = ready_to_read(data, "scan.tif")
    assert name == "scan.pdf" and validate_source(ready, name).page_count == 3
    with pdfium.PdfDocument(ready) as book:
        assert max(book[2].get_size()) == pytest.approx(842, abs=2)
    many = _saved(pages[1], "TIFF", save_all=True, append_images=[pages[1]] * 30)
    with pytest.raises(SourceValidationError, match="page limit"):
        ready_to_read(many, "scan.tif")


def test_a_pdf_with_huge_pages_is_shrunk_with_its_text_in_place() -> None:
    with pdfium.PdfDocument(make_tonic_pdf()) as book:
        page = book[0]
        import pypdfium2.raw as raw

        raw.FPDFPage_TransFormWithClip(page, raw.FS_MATRIX(4, 0, 0, 4, 0, 0), raw.FS_RECTF(0, 3368, 2380, 0))
        page.set_mediabox(0, 0, 2380, 3368)
        page.set_cropbox(0, 0, 2380, 3368)
        out = io.BytesIO()
        book.save(out)
    with pytest.raises(SourceValidationError):
        validate_source(out.getvalue(), "a.pdf")
    ready, name = ready_to_read(out.getvalue(), "a.pdf")
    validate_source(ready, name)
    with pdfium.PdfDocument(ready) as small, pdfium.PdfDocument(make_tonic_pdf()) as first:
        assert small[0].get_size() == pytest.approx(first[0].get_size(), abs=1)
        assert small[0].get_textpage().get_text_range() == first[0].get_textpage().get_text_range()
        assert small[0].get_textpage().get_charbox(5) == pytest.approx(first[0].get_textpage().get_charbox(5), abs=1)


def _staves(lean: float = 0.0) -> Image.Image:
    page = Image.new("L", (1200, 1600), 255)
    draw = ImageDraw.Draw(page)
    for system in range(6):
        for line in range(5):
            y = 200 + 220 * system + 12 * line
            draw.line([(100, y), (1100, y)], fill=0, width=2)
        for note in range(12):
            draw.ellipse([150 + 75 * note, 210 + 220 * system, 164 + 75 * note, 222 + 220 * system], fill=0)
    return page.rotate(lean, fillcolor=255, resample=Image.Resampling.BICUBIC)


def test_what_a_sheet_shows() -> None:
    for lean in (0.0, 3.0, -6.0):
        assert detect_notation(_saved(_staves(lean), "PNG"), is_pdf=False) == "staff"
    shaded = np.asarray(_staves(2.0), np.float32) * np.linspace(1.0, 0.5, 1200)[None]
    assert detect_notation(_saved(Image.fromarray(shaded.astype(np.uint8)), "PNG"), is_pdf=False) == "staff"
    assert detect_notation(_sheet(), is_pdf=False) == "solfa"
    assert detect_notation(make_tonic_pdf(), is_pdf=True) == "solfa"
    assert detect_notation(_saved(_staves(), "PDF"), is_pdf=True) == "staff"


def test_what_is_no_score_is_not_guessed() -> None:
    blank = Image.new("L", (1200, 1600), 255)
    assert detect_notation(_saved(blank, "PNG"), is_pdf=False) is None
    draw = ImageDraw.Draw(blank)
    for line in range(40):  # ruled paper has lines too, but not in fives
        draw.line([(80, 60 + 38 * line), (1120, 60 + 38 * line)], fill=0, width=2)
    assert detect_notation(_saved(blank, "PNG"), is_pdf=False) != "staff"
