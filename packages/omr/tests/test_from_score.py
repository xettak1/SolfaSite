"""A score that was read opens in the composer as the grid a musician would type."""

from __future__ import annotations

from solfa_omr.compose import Song, SongBar, build_song
from solfa_omr.from_score import song_from_score


def test_a_read_score_comes_back_as_the_typed_grid() -> None:
    song = Song(doh="Eb", beats=6, beat_type=8, pickup=3, voices=["S", "A", "T", "B"], bars=[
        SongBar(cells={"S": ["m", "f", "-"], "A": ["d", "r", "-"], "T": ["", "", ""], "B": ["", "", ""]},
                words=["E-nua"]),
        SongBar(cells={"S": ["s", "s", "-", "-", "-", "-"], "A": ["m", "m", "-", "-", "-", "-"],
                       "T": ["", "", "", "m,", "f,", "-"], "B": ["", "", "", "d,", "r,", "-"]},
                words=["nom ei E-nua"]),
        SongBar(cells={"S": ["s", "-", "l.t", "d'", "l", "s"], "A": ["m", "-", "f", "f", "f", "m"],
                       "T": ["s,", "s,", "-", "-", "-", "-"], "B": ["m,", "m,", "-", "-", "-", "-"]},
                doh="Bb", repeat_end=True),
    ])
    built = build_song(song, "Round trip")
    made = song_from_score(built.score, built.context)
    assert not made.problems
    assert (made.song.doh, made.song.beats, made.song.beat_type, made.song.pickup) == ("Eb", 6, 8, 3)
    assert [bar.cells for bar in made.song.bars] == [bar.cells for bar in song.bars]
    assert [bar.words for bar in made.song.bars] == [["E-nua"], ["nom ei E-nua"], []]
    assert [bar.doh for bar in made.song.bars] == [None, None, "Bb"]
    assert made.song.bars[2].repeat_end
