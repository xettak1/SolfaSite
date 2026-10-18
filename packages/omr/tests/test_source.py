from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image
from solfa_omr import source
from solfa_omr.source import OMRMultipleScoresError, SourceValidationError


def make_pdf(page_count: int = 1) -> bytes:
    pages = [Image.new("RGB", (500, 700), "white") for _ in range(page_count)]
    stream = io.BytesIO()
    pages[0].save(stream, format="PDF", save_all=True, append_images=pages[1:])
    return stream.getvalue()


def test_validates_pdf_images_and_rejects_extension_spoofing() -> None:
    pdf = make_pdf(2)
    info = source.validate_source(pdf, "score.pdf")
    assert (info.kind, info.content_type, info.page_count) == ("pdf", "application/pdf", 2)

    image_stream = io.BytesIO()
    Image.new("RGB", (30, 40), "white").save(image_stream, format="PNG")
    image_info = source.validate_source(image_stream.getvalue(), "page.png")
    assert (image_info.kind, image_info.content_type, image_info.page_count) == ("image", "image/png", 1)

    with pytest.raises(SourceValidationError, match="extension is PDF"):
        source.validate_source(b"not a pdf", "score.pdf")
    with pytest.raises(SourceValidationError, match="extension does not match"):
        source.validate_source(image_stream.getvalue(), "page.jpg")


def test_render_source_preview_returns_png_for_requested_pdf_page() -> None:
    preview = source.render_source_preview(make_pdf(2), "score.pdf", page_number=2)
    with Image.open(io.BytesIO(preview)) as image:
        assert image.format == "PNG"
        assert image.size == (1000, 1400)
    with pytest.raises(SourceValidationError, match="only 2 pages"):
        source.render_source_preview(make_pdf(2), "score.pdf", page_number=3)


def test_recognizes_whole_multipage_pdf_in_one_audiveris_book(tmp_path: Path, monkeypatch) -> None:
    pdf = make_pdf(2)
    calls: list[tuple[str, bytes]] = []

    def fake_audiveris(pdf_path: Path, output: Path, *, timeout: int) -> list[Path]:
        assert timeout == 900
        calls.append((pdf_path.suffix, pdf_path.read_bytes()))
        output.mkdir(parents=True)
        score = output / "book.mxl"
        score.write_bytes(b"recognized complete book")
        return [score]

    monkeypatch.setattr(source, "run_audiveris_outputs", fake_audiveris)
    result = source.recognize_source(pdf, "hymn.pdf")
    assert result == b"recognized complete book"
    assert len(calls) == 1
    assert calls[0] == (".pdf", pdf)


def test_rejects_multiple_audiveris_movements_instead_of_dropping_scores(monkeypatch) -> None:
    pdf = make_pdf()

    def fake_audiveris(_pdf_path: Path, output: Path, *, timeout: int) -> list[Path]:
        del timeout
        output.mkdir(parents=True)
        first, second = output / "movement-1.mxl", output / "movement-2.mxl"
        first.write_bytes(b"one")
        second.write_bytes(b"two")
        return [first, second]

    monkeypatch.setattr(source, "run_audiveris_outputs", fake_audiveris)
    with pytest.raises(OMRMultipleScoresError, match="separate scores"):
        source.recognize_source(pdf, "collection.pdf")
