from __future__ import annotations

from pathlib import Path

import pytest
from solfa_omr import OMRPipelineError, cli, convert_document, pipeline
from solfa_omr.audiveris import AudiverisError
from solfa_omr.pipeline import PageResult


def test_rejects_unsupported_input(tmp_path: Path) -> None:
    source = tmp_path / "score.docx"
    source.write_bytes(b"not a score")
    try:
        convert_document(source)
    except OMRPipelineError as exc:
        assert "PDF or a supported raster" in str(exc)
    else:
        raise AssertionError("unsupported input should be rejected")


def test_invalid_omr_musicxml_becomes_review_finding(tmp_path: Path, monkeypatch) -> None:
    image = tmp_path / "score.png"
    image.write_bytes(b"image placeholder")

    def fake_audiveris(_image: Path, output: Path, *, timeout: int) -> Path:
        del timeout
        output.mkdir()
        result = output / "score.mxl"
        result.write_bytes(b"not valid MusicXML")
        return result

    monkeypatch.setattr(pipeline, "run_audiveris", fake_audiveris)
    pages = convert_document(image)
    assert len(pages) == 1
    assert pages[0].solfa_text is None
    assert pages[0].musicxml == b"not valid MusicXML"
    assert pages[0].findings[0].code == "R_OMR_IMPORT"
    assert pages[0].findings[0].severity == "review"


def test_omr_page_failure_is_reported_and_does_not_abort(tmp_path: Path, monkeypatch) -> None:
    image = tmp_path / "score.png"
    image.write_bytes(b"image placeholder")

    def failed_audiveris(_image: Path, _output: Path, *, timeout: int) -> Path:
        del timeout
        raise AudiverisError("no staff found")

    monkeypatch.setattr(pipeline, "run_audiveris", failed_audiveris)
    pages = convert_document(image)
    assert len(pages) == 1
    assert pages[0].musicxml is None
    assert pages[0].findings[0].code == "R_OMR_PAGE"


def test_missing_source_fails_clearly(tmp_path: Path) -> None:
    try:
        convert_document(tmp_path / "missing.pdf")
    except OMRPipelineError as exc:
        assert "does not exist" in str(exc)
    else:
        raise AssertionError("missing input should be rejected")


def test_pipeline_converts_musicxml_and_adds_review_finding(tmp_path: Path, monkeypatch) -> None:
    image = tmp_path / "score.png"
    image.write_bytes(b"image placeholder")
    musicxml = Path("golden/musicxml/g01_c_major_scale_satb.musicxml").read_bytes()

    def fake_audiveris(_image: Path, output: Path, *, timeout: int) -> Path:
        del timeout
        output.mkdir()
        result = output / "score.musicxml"
        result.write_bytes(musicxml)
        return result

    monkeypatch.setattr(pipeline, "run_audiveris", fake_audiveris)
    pages = convert_document(image, tonic="C", mode="major")
    assert pages[0].solfa_text
    assert "d" in pages[0].solfa_text
    assert any(f.code == "R_OMR_REVIEW" for f in pages[0].findings)


def test_unified_cli_routes_musicxml_to_engine(monkeypatch) -> None:
    captured: list[str] = []
    monkeypatch.setattr(cli, "engine_main", lambda argv: captured.extend(argv) or 0)
    assert cli.main(["convert", "score.musicxml", "--key", "D:minor"]) == 0
    assert captured[:4] == ["convert", "score.musicxml", "--tonic", "D"]
    assert captured[4:6] == ["--mode", "minor"]


def test_unified_cli_routes_pdf_to_pipeline(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "score.pdf"
    source.write_bytes(b"pdf placeholder")
    captured: dict[str, object] = {}

    def fake_convert(path, **kwargs):
        captured["path"] = path
        captured.update(kwargs)
        return []

    monkeypatch.setattr(cli, "convert_document", fake_convert)
    assert cli.main(["convert", str(source), "--key", "A:minor", "--format", "html"]) == 0
    assert captured["tonic"] == "A"
    assert captured["mode"] == "minor"
    assert captured["output_format"] == "html"


def test_review_outputs_keep_musicxml_and_solfa_without_overwriting(tmp_path: Path) -> None:
    review = PageResult(1, b"mxl bytes", ".mxl", "d:r:m", [], b"source png", ".png")
    paths = cli._save_page_results("score.pdf", tmp_path / "review", [review], "text")
    assert {path.name for path in paths} == {
        "score-page-0001.mxl",
        "score-page-0001.txt",
        "score-page-0001-source.png",
        "score-page-0001-review.json",
    }
    assert (tmp_path / "review" / "score-page-0001.mxl").read_bytes() == b"mxl bytes"
    report = (tmp_path / "review" / "score-page-0001-review.json").read_text(encoding="utf-8")
    assert '"review_required": true' in report
    assert '"source_image": "score-page-0001-source.png"' in report
    with pytest.raises(FileExistsError):
        cli._save_page_results("score.pdf", tmp_path / "review", [review], "text")
