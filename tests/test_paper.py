"""The chords joe hears, and its sheet music and its chord chart as PDFs."""

import pytest

from Modules import Paper, Sheet
from Modules.Beats import Beats
from Modules.Chords import find_chords
from Modules.Key import Key
from Modules.Transcribe import Heard, Music

C, F, G7, AM, BDIM = (60, 64, 67), (53, 57, 60, 65), (55, 59, 62, 65), (57, 60, 64), (59, 62, 65)


def beats(count, size=4, first=0, **marks):
    return Beats(tuple(0.5 * place for place in range(count)), tuple((first + place) % size for place in range(count)),
                 size, 2, **marks)


def played(*chords, each=4):
    """Chords, each for so many beats of half a second."""
    return tuple(Heard(0.5 * each * place, 0.5 * each * (place + 1), pitch, 90)
                 for place, chord in enumerate(chords) for pitch in chord)


def named(notes, on):
    return [(one.beat, one.root, one.kind) for one in find_chords(notes, list(on.seconds), list(on.places))]


def test_chords_are_found_on_the_beats_they_begin():
    assert named(played(C, F, G7, AM, BDIM), beats(21)) == [
        (0, 0, ""), (4, 5, ""), (8, 7, "7"), (12, 9, "m"), (16, 11, "dim")]


def test_a_chord_changes_inside_a_bar():
    assert named(played(C, G7, each=2), beats(5)) == [(0, 0, ""), (2, 7, "7")]


def test_a_passing_note_is_no_chord():
    passing = (Heard(0.75, 1.0, 74, 90),)
    assert named(played(C, C) + passing, beats(9)) == [(0, 0, "")]


def test_there_is_no_chord_before_anything_sounds():
    late = tuple(Heard(one.start + 2, one.end + 2, one.pitch, 90) for one in played(C))
    assert named(late, beats(9)) == [(4, 0, "")]
    assert named((), beats(9)) == []


def test_the_chart_and_the_sheet_number_and_letter_their_bars_alike():
    music = Music(played(C, F, G7, C, AM, F), beats(25, phrases=(0, 16), passages=(0, 16)), Key())
    bars, sheet = Paper.charted(music), Sheet.heard(music)
    assert [bar.number for bar in bars] == [bar.number for bar in sheet.bars]
    assert [(bar.number, bar.mark, bar.passage) for bar in bars if bar.mark] == [
        (mark.bar, mark.name, mark.passage) for mark in sheet.marks]


def test_a_line_of_the_chart_begins_with_the_chord_it_is_in():
    bars = Paper.charted(Music(played(C, C, C, C, C, C), beats(25), Key()))
    assert [bar.number for bar in bars if any(bar.beats)] == [1, 5]


@pytest.mark.parametrize("sharps, minor, root, said", [
    (-3, False, 3, "E\u266d"), (4, False, 8, "G\u266f"), (0, False, 11, "B")])
def test_a_chord_is_named_as_its_key_is_written(sharps, minor, root, said):
    from Modules.Chords import Chord

    assert Paper._named(Chord(root, "m7", 0), sharps) == {"root": said, "third": "m", "more": "7"}


@pytest.mark.parametrize("music", [Music(played(C, F, G7, C), beats(17), Key()), Music()], ids=["music", "silence"])
def test_both_are_written_as_pdfs_whatever_the_title(music, tmp_path):
    title = 'A "tune" #1 \\ [x] $y$ *z* \u266d \u66f2'
    Paper.sheet(Sheet.heard(music), title, tmp_path / "sheet.pdf")
    Paper.chart(music, title, tmp_path / "chords.pdf")
    for name in ("sheet.pdf", "chords.pdf"):
        assert (tmp_path / name).read_bytes().startswith(b"%PDF-")


def test_the_same_music_is_the_same_pdf(tmp_path):
    music = Music(played(C, F), beats(9), Key())
    for name in ("one.pdf", "two.pdf"):
        Paper.chart(music, "A tune", tmp_path / name)
    assert (tmp_path / "one.pdf").read_bytes() == (tmp_path / "two.pdf").read_bytes()


def test_long_music_goes_over_the_page(tmp_path):
    assert len(Paper.engraved(Sheet.heard(Music(played(*[C, F] * 60), beats(481), Key())))) > 1
