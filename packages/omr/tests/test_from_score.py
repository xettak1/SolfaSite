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


def _slurred_song() -> Song:
    return Song(doh="C", beats=4, voices=["S", "A"], bars=[
        SongBar(cells={"S": ["(d", "r", "m)", "f"], "A": ["d", "d", "d", "d"]}, words=["A-men"]),
        SongBar(cells={"S": ["(s.f", "m", "-", "r)"], "A": ["t,", "d", "-", "t,"]}, words=["Lord"]),
    ])


def test_a_slur_is_sung_on_one_syllable() -> None:
    built = build_song(_slurred_song(), "Slurs")
    assert not built.problems
    soprano = [e for m in built.score.measures for e in m.events if e.part_id == "S" and e.kind == "note"]
    assert [e.slur for e in soprano] == ["start", "continue", "stop", "none", "start", "continue", "continue", "stop"]
    assert [e.lyric for e in soprano] == ["A", None, None, "men", "Lord", None, None, None]
    alto = [e.lyric for m in built.score.measures for e in m.events if e.part_id == "A" and e.kind == "note"]
    assert alto[:4] == [None, None, None, None]  # the alto sings along; the slur keeps "men" off its beats


def test_slurs_go_through_musicxml_the_sheets_and_back_to_the_grid() -> None:
    from solfa_omr.sheet.document import render_sheet_pdf

    from music_engine.exporters.musicxml import score_to_musicxml
    from music_engine.importers.musicxml import musicxml_to_score
    from music_engine.solfa.convert import convert_score
    from music_engine.solfa.profiles import ProfileRegistry

    built = build_song(_slurred_song(), "Slurs")
    xml = score_to_musicxml(built.score)
    assert xml.count(b'<slur type="start"') == 2 and xml.count(b'<slur type="stop"') == 2
    back, _ = musicxml_to_score(xml)
    top = back.parts[0].part_id
    assert [e.slur for m in back.measures for e in m.events if e.kind == "note" and e.part_id == top] == [
        "start", "continue", "stop", "none", "start", "continue", "continue", "stop"]
    conversion = convert_score(built.score, built.context)
    for layout in ("solfa", "staff", "both"):
        pdf = render_sheet_pdf(built.score, conversion, ProfileRegistry().get("curwen_la_minor_v1"), layout)
        assert pdf.startswith(b"%PDF")
    made = song_from_score(built.score, built.context)
    assert [bar.cells["S"] for bar in made.song.bars] == [["(d", "r", "m)", "f"], ["(s.f", "m", "-", "r)"]]


def test_a_slur_left_open_or_closed_twice_is_reported() -> None:
    song = Song(doh="C", beats=2, voices=["S"],
                bars=[SongBar(cells={"S": ["(d", "r"]}), SongBar(cells={"S": ["m)", "f)"]})])
    messages = [p.message for p in build_song(song, "x").problems]
    assert any("closes no slur" in m for m in messages)
    open_song = Song(doh="C", beats=2, voices=["S"], bars=[SongBar(cells={"S": ["(d", "r"]})])
    assert any("not closed" in p.message for p in build_song(open_song, "x").problems)


def test_markings_reach_the_score_the_sheets_and_the_grid_again() -> None:
    from solfa_omr.compose import SongMark
    from solfa_omr.sheet import render_sheet_pdf, render_staff_svg

    from music_engine.exporters.musicxml import score_to_musicxml
    from music_engine.importers.musicxml import musicxml_to_score
    from music_engine.solfa.convert import convert_score
    from music_engine.solfa.profiles import ProfileRegistry

    first = [
        SongMark(kind="segno", value="segno"), SongMark(kind="dynamic", value="mf"),
        SongMark(kind="dynamic", value="p", pulse=1, voice="A"), SongMark(kind="wedge", value="crescendo", pulse=2),
    ]
    last = [
        SongMark(kind="wedge", value="stop"), SongMark(kind="words", value="rit.", pulse=1),
        SongMark(kind="fermata", value="fermata", pulse=3), SongMark(kind="jump", value="dalsegno", pulse=3),
    ]
    cells = {"S": ["d", "r", "m", "f"], "A": ["d", "d", "d", "d"]}
    song = Song(voices=["S", "A"], bars=[SongBar(cells=cells, marks=first), SongBar(cells=cells, marks=last)])
    built = build_song(song, "Marked")
    assert not built.problems
    assert [(m.value, m.offset, m.part_id) for m in built.score.measures[0].markings] == [
        ("segno", "0", None), ("mf", "0", None), ("p", "1", "A"), ("crescendo", "2", None)]
    profile = ProfileRegistry().get("curwen_la_minor_v1")
    assert all(text in render_staff_svg(built.score) for text in ("mf", "A: p", "cresc.", "rit.", "D.S."))
    conversion = convert_score(built.score, built.context)
    assert render_sheet_pdf(built.score, conversion, profile, "solfa").startswith(b"%PDF")

    def marks(of: Song) -> list[set[tuple[str, str, int, str | None]]]:
        return [{(m.kind, m.value, m.pulse, m.voice) for m in bar.marks} for bar in of.bars]

    assert marks(song_from_score(built.score, built.context).song) == marks(song)
    back, _ = musicxml_to_score(score_to_musicxml(built.score))
    values = [{m.value for m in measure.markings} for measure in back.measures]
    assert {"mf", "p", "crescendo"} <= values[0] and {"stop", "rit.", "fermata", "dalsegno"} <= values[1]


def test_a_marking_the_song_cannot_hold_is_refused_and_lost_signs_are_named() -> None:
    import pytest
    from solfa_omr.compose import SongMark

    with pytest.raises(ValueError):
        SongMark(kind="dynamic", value="loud")
    ends = [SongMark(kind="jump", value="dalsegno"), SongMark(kind="jump", value="tocoda")]
    song = Song(voices=["S"], bars=[SongBar(cells={"S": ["d", "r", "m", "f"]}, marks=ends)])
    messages = " ".join(problem.message for problem in build_song(song, "x").problems)
    assert "Segno" in messages and "Coda" in messages


def test_time_changes_go_through_musicxml_and_back_to_the_grid() -> None:
    from music_engine.exporters.musicxml import score_to_musicxml
    from music_engine.importers.musicxml import musicxml_to_score

    song = Song(beats=4, pickup=1, voices=["S"], bars=[
        SongBar(cells={"S": ["s,"]}), SongBar(cells={"S": ["d", "r", "m", "-"]}),
        SongBar(cells={"S": ["d.r", "m", "f"]}, time="3/4"), SongBar(cells={"S": ["d", "r", "m"]}),
        SongBar(cells={"S": ["d", "-", "r", "m", "-", "-"]}, time="6/8"),
    ])
    built = build_song(song, "Times")
    back, _ = musicxml_to_score(score_to_musicxml(built.score))
    for score in (built.score, back):
        made = song_from_score(score, built.context)
        assert not made.problems
        assert (made.song.beats, made.song.beat_type, made.song.pickup) == (4, 4, 1)
        assert [bar.time for bar in made.song.bars] == [None, None, "3/4", None, "6/8"]
        assert [bar.cells["S"] for bar in made.song.bars] == [bar.cells["S"] for bar in song.bars]


def test_a_time_the_grid_cannot_hold_is_named_once() -> None:
    from music_engine.models.score import TimeSignature

    built = build_song(Song(voices=["S"], bars=[SongBar(cells={"S": ["d"] * 4}) for _ in range(3)]), "Odd")
    for measure in built.score.measures[1:]:
        measure.time_signature = TimeSignature(numerator=16, denominator=16)
    made = song_from_score(built.score, built.context)
    assert [p.bar for p in made.problems if "cannot be written" in p.message] == [1]
