"""Turning a stored score into a file to download."""

from __future__ import annotations

from typing import Literal

_LAYOUTS: dict[str, Literal["solfa", "staff", "both"]] = {"solfa-pdf": "solfa", "pdf": "staff", "combined-pdf": "both"}


def export_file(
    score_json: str, conversion_json: str, profile_id: str, kind: str, title: str
) -> tuple[bytes, str, str]:
    """A printable sheet or MusicXML: (file, media type, file ending)."""
    from solfa_omr.sheet import render_sheet_pdf

    from music_engine.exporters.musicxml import score_to_musicxml
    from music_engine.models.score import NormalizedScore
    from music_engine.models.solfa import ConversionResult
    from music_engine.solfa.profiles import ProfileRegistry

    score = NormalizedScore.model_validate_json(score_json)
    if kind == "musicxml":
        return score_to_musicxml(score), "application/vnd.recordare.musicxml+xml", "musicxml"
    pdf = render_sheet_pdf(
        score, ConversionResult.model_validate_json(conversion_json), ProfileRegistry().get(profile_id),
        _LAYOUTS[kind], title=title,
    )
    return pdf, "application/pdf", "pdf"
