"""Parts the staff reader makes up go back to the choir's four."""

from __future__ import annotations

from solfa_omr.compose import Song, SongBar, build_song
from solfa_omr.recognised import drop_empty_parts, fold_stray_parts

from music_engine.models.score import Part


def test_a_system_read_into_extra_parts_goes_back_to_the_four_voices() -> None:
    bar = SongBar(cells={"S": ["s", "l", "s", "-"], "A": ["m", "f", "m", "-"],
                         "T": ["d", "d", "d", "-"], "B": ["d,", "f,", "d,", "-"]})
    score = build_song(Song(bars=[bar.model_copy(deep=True) for _ in range(3)]), "x").score
    # The reader put bar 2 in a part of its own and added an empty one.
    score.parts += [Part(part_id="X-hi", label="Voice"), Part(part_id="X-lo", label="Voice"),
                    Part(part_id="Empty", label="Voice")]
    middle = score.measures[1]
    for event in middle.events:
        if event.part_id in ("S", "B"):
            event.part_id = "X-hi" if event.part_id == "S" else "X-lo"
    findings = fold_stray_parts(score) + drop_empty_parts(score)
    assert [part.part_id for part in score.parts] == ["S", "A", "T", "B"]
    assert [e.pitch.step for e in middle.events if e.part_id == "S" and e.pitch] == ["G", "A", "G"]
    assert [e.pitch.step for e in middle.events if e.part_id == "B" and e.pitch] == ["C", "F", "C"]
    assert {f.code for f in findings} == {"R_OMR_STRAY_PARTS", "R_OMR_EMPTY_PARTS"}
