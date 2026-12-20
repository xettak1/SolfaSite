"""Words read from pictures: under printed sol-fa, and under the staves of a recognised score."""

from __future__ import annotations

import io
import re
from xml.etree import ElementTree as ET

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont
from solfa_omr.from_score import song_from_score
from solfa_omr.recognised import correct_recognised
from solfa_omr.scan import parse_scan
from solfa_omr.scan.reader import _Bar, _Line, _sung
from solfa_omr.scan.words import ReadRow, _is_words, syllables_of
from solfa_omr.staff_words import bar_places
from solfa_omr.tonic_layout import Syllable

NOTES = [{voice: ["d:r:m", "s:f:m", "r:m:r", "d:d:d"] for voice in "SATB"}] * 2
# A syllable under each note; one that ends in "-" goes on in the next.
WORDS = [
    ["Ye-", "su", "te", "a-", "se", "ma", "yen", "hwe", "no", "da", "ne", "nyi-"],
    ["naa", "so", "wo", "so-", "ro", "ho", "na", "bra", "fi-", "e", "wo", "me"],
]
VERSES = "2. Onyame ne hene daa nyinaa"


def _png(page: Image.Image) -> bytes:
    out = io.BytesIO()
    page.save(out, "PNG")
    return out.getvalue()


def _solfa_sheet() -> bytes:
    page = Image.new("L", (1800, 1300), 255)
    draw, font = ImageDraw.Draw(page), ImageFont.load_default(size=40)
    for number, line in enumerate(NOTES):
        top, left, width = 250 + number * 420, 150, 370
        for edge in range(5):
            draw.line([(left + edge * width, top), (left + edge * width, top + 225)], fill=0, width=5)
        for bar in range(4):
            for pulse in range(3):
                x = left + bar * width + 35 + pulse * 110
                for row, voice in enumerate("SATB"):
                    foot = top + 34 + 58 * row
                    if pulse:
                        draw.text((x - 18, foot), ":", font=font, fill=0, anchor="ls")
                    draw.text((x, foot), line[voice][bar].split(":")[pulse], font=font, fill=0, anchor="ls")
                said = WORDS[number][3 * bar + pulse]
                draw.text((x, top + 34 + 58 * 4), said, font=font, fill=0, anchor="ls")
    draw.text((200, 1080), VERSES, font=font, fill=0, anchor="ls")
    return _png(page)


def test_the_words_under_a_scanned_line_reach_the_composer() -> None:
    score, context, findings = parse_scan(_solfa_sheet(), source_name="drawn", is_pdf=False, tonic="G", mode="major")
    song = song_from_score(score, context, "curwen_la_minor_v1").song
    expected = [
        ["Ye-su te"], ["a-se ma"], ["yen hwe no"], ["da ne nyi-"],
        ["naa so wo"], ["so-ro ho"], ["na bra fi-"], ["e wo me"],
    ]
    # One misread letter is for the composer to check; a syllable on another note is a fault here.
    read = [bar.words for bar in song.bars]
    assert [len(re.split("[ -]+", words[0].strip("-"))) for words in read] == [3] * 8
    assert sum(found == words for found, words in zip(read, expected, strict=True)) >= 7
    assert any(finding.code == "R_TONIC_LYRICS" for finding in findings)


def test_a_row_is_taken_apart_into_syllables_where_they_stand() -> None:
    text = "Ye-su te, a"
    found = syllables_of(text, [float(10 * n) for n in range(len(text))])
    assert [(s.text, s.x, s.syllabic) for s in found] == [
        ("Ye", 0.0, "begin"), ("su", 30.0, "end"), ("te,", 60.0, "single"), ("a", 100.0, "single")
    ]
    assert syllables_of("abc", [0.0, 10.0, 20.0], centred=True)[0].x == 10.0
    assert syllables_of("so-", [0.0, 5.0, 9.0])[0].syllabic == "begin"


@pytest.mark.parametrize(
    ("text", "sure", "words"),
    [
        ("Ye-su te a-se", 0.95, True), ("Ye-su te a-se", 0.4, False), ("Mat. 2:1-10.", 0.95, False),
        ("2. Yesu te ase", 0.95, False), ("TOBEA FOFORO", 0.95, False), ("s s f m r d", 0.95, False),
    ],
)
def test_only_rows_of_words_are_kept(text: str, sure: float, words: bool) -> None:
    row = ReadRow("under", syllables_of(text, [0.0] * len(text)), sure, text, 60.0)
    assert _is_words(row) is words


def test_rows_between_the_voices_belong_to_the_voices_above_them() -> None:
    def row(where: str) -> ReadRow:
        return ReadRow(where, [Syllable("a", 30.0)], 1.0, "a", 60.0)  # type: ignore[arg-type]

    def singers(*where: str) -> list[tuple[str, ...]]:
        line = _Line(1, [], {}, words=[row(w) for w in where])
        return [sung.voices for sung in _sung([line], [_Bar({}, 3, None, lines=(1,))])]

    assert singers("under") == [("S", "A", "T", "B")]
    assert singers("middle", "under") == [("S", "A"), ("T", "B")]
    assert singers("top", "middle", "under") == [("S",), ("A",), ("T", "B")]


def test_the_words_under_a_pictured_staff_are_put_on_its_notes() -> None:
    xs = [300 + 130 * n for n in range(8)]  # tenths, on a page 2000 wide
    said = ["O-", "nya-", "me", "te", "ase", "daa", "nyi-", "naa"]
    notes = "".join(
        f'<note default-x="{x - 206}"><pitch><step>G</step><octave>4</octave></pitch><duration>1</duration>'
        f"<voice>1</voice><type>quarter</type></note>" for x in xs
    )
    score = (
        '<score-partwise version="4.0"><defaults><page-layout><page-height>2600</page-height>'
        "<page-width>2000</page-width></page-layout></defaults>"
        '<part-list><score-part id="P1"><part-name>S</part-name></score-part></part-list><part id="P1">'
        '<measure number="1" width="1200"><print><system-layout><system-margins><left-margin>200</left-margin>'
        "<right-margin>0</right-margin></system-margins><top-system-distance>300</top-system-distance>"
        "</system-layout></print><attributes><divisions>1</divisions><time><beats>8</beats><beat-type>4</beat-type>"
        f"</time><clef><sign>G</sign><line>2</line></clef></attributes>{notes}</measure></part></score-partwise>"
    ).encode()
    page = Image.new("L", (2000, 2600), 255)
    draw, font = ImageDraw.Draw(page), ImageFont.load_default(size=34)
    for line in range(5):
        draw.line([(200, 300 + 10 * line), (1400, 300 + 10 * line)], fill=0, width=2)
    for x, syllable in zip(xs, said, strict=True):
        draw.ellipse([x - 6, 325, x + 6, 335], fill=0)
        draw.text((x, 400), syllable, font=font, fill=0, anchor="ms")
    (place,) = bar_places(ET.fromstring(score))
    assert place is not None
    assert (place.page, place.left, place.right) == (1, 0.1, 0.7) and place.top < 300 / 2600 < 340 / 2600 < place.bottom
    fixed, findings = correct_recognised(score, picture=_png(page))
    lyrics = [note.findtext("lyric/text") for note in ET.fromstring(fixed).iter("note")]
    assert lyrics == [syllable.rstrip("-") for syllable in said]
    assert [finding.code for finding in findings] == ["R_OMR_LYRICS"]
    blank = Image.fromarray(np.full((2600, 2000), 255, np.uint8))
    assert correct_recognised(score, picture=_png(blank)) == (score, [])
