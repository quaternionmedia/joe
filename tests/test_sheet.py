"""joe's notes as sheet music, and a score's."""

import re

import pytest
from music21 import chord, converter, expressions, key, meter, note, stream

from Modules import Sheet
from Modules.Beats import Beats
from Modules.Key import Key
from Modules.Scoring import Played
from Modules.Sections import BRASS, STRINGS
from Modules.Sheet import ASTRAY, spelled
from Modules.Transcribe import Heard, Music


def a_score(*bars, time="4/4", sharps=2):
    """A violin's, its bars given as the pitches of their crotchets."""
    part = stream.Part()
    part.partName = "Violin"
    for number, pitches in enumerate(bars, start=1):
        measure = stream.Measure(number=number)
        if number == 1:
            measure.insert(0, meter.TimeSignature(time))
            measure.insert(0, key.KeySignature(sharps))
        for pitch in pitches:
            measure.append(note.Note(pitch, quarterLength=1))
        part.append(measure)
    return stream.Score([part])


def beats(count, size=4, lasts=0.5, first=0, thirds=False):
    return Beats(tuple(lasts * place for place in range(count)),
                 tuple((first + place) % size for place in range(count)), size, 3 if thirds else 2)


def heard(*notes, section=STRINGS):
    return tuple(Heard(start, end, pitch, 90, section) for start, end, pitch in notes)


def measures(part):
    return list(part.getElementsByClass(stream.Measure))


def written_out(part):
    """Each bar of a stave, as (offset, length, pitches) of what is in it."""
    return [[(float(one.offset), float(one.quarterLength), [each.midi for each in one.pitches])
             for one in measure.notesAndRests] for measure in measures(part)]


def colours(score):
    return [one.style.color for one in score.recurse().notes]


def test_joe_s_notes_are_on_the_bars_joe_hears():
    """Three beats to a bar, at two beats a second."""
    notes = heard((0.02, 0.98, 72), (1.01, 1.5, 74), (1.5, 2.0, 76), (2.26, 2.5, 77))
    sheet = Sheet.heard(Music(notes, beats(6, size=3), Key(-1)))
    part = sheet.music.parts[0]
    assert part.recurse().getElementsByClass(meter.TimeSignature)[0].ratioString == "3/4"
    assert part.recurse().getElementsByClass(key.KeySignature)[0].sharps == -1
    assert written_out(part) == [[(0, 2, [72]), (2, 1, [74])],
                                 [(0, 1, [76]), (1, 0.5, []), (1.5, 0.5, [77]), (2, 1, [])]]
    assert [(one.number, one.second) for one in sheet.bars] == [(1, 0.0), (2, 1.5)]


def test_music_that_begins_inside_a_bar_has_a_pickup():
    """On the last beat of four."""
    sheet = Sheet.heard(Music(heard((0.0, 0.5, 67), (0.5, 2.5, 72)), beats(5, first=3)))
    first, second = measures(sheet.music.parts[0])
    assert [(one.number, one.second) for one in sheet.bars] == [(0, 0.0), (1, 0.5)]
    assert (first.number, first.highestTime, first.paddingLeft) == (0, 1, 3)
    assert [one.ratioString for one in sheet.music.recurse().getElementsByClass(meter.TimeSignature)] == ["4/4"]
    assert [one.pitch.midi for one in second.notes] == [72]


def test_beats_that_divide_in_three_are_written_in_quavers_by_threes():
    notes = heard((0.0, 0.2, 72), (0.2, 0.4, 74), (0.4, 0.6, 76), (0.6, 1.2, 77))
    part = Sheet.heard(Music(notes, beats(2, size=2, lasts=0.6, thirds=True))).music.parts[0]
    assert part.recurse().getElementsByClass(meter.TimeSignature)[0].ratioString == "6/8"
    assert [(begins, pitches) for begins, _, pitches in written_out(part)[0]][:4] == [
        (0, [72]), (0.5, [74]), (1, [76]), (1.5, [77])]


def test_a_bar_cut_short_says_so():
    places = (0, 1, 2, 3, 0, 1, 0, 1, 2, 3, 0)
    sheet = Sheet.heard(Music(heard((0.0, 4.9, 72)), Beats(tuple(0.5 * n for n in range(11)), places)))
    assert [(one.measureNumber, one.ratioString)
            for one in sheet.music.recurse().getElementsByClass(meter.TimeSignature)] == [
        (1, "4/4"), (2, "2/4"), (3, "4/4")]
    assert [one.highestTime for one in measures(sheet.music.parts[0])] == [4, 2, 4]


def test_every_bar_is_full_however_the_notes_fall():
    """Off the beat, overlapping, past a barline, and leaving a bar empty."""
    notes = heard((0.13, 0.4, 62), (0.62, 1.9, 64), (0.8, 1.1, 50), (0.97, 1.2, 67), (5.1, 5.2, 71))
    sheet = Sheet.heard(Music(notes, beats(12, size=3)))
    for part in sheet.music.parts:
        assert [one.highestTime for one in measures(part)] == pytest.approx([3] * len(sheet.bars))


def test_joe_has_a_stave_above_middle_c_and_one_below_for_each_section_that_plays_there():
    notes = heard((0.0, 0.5, 72), (0.0, 0.5, 48)) + heard((0.5, 1.0, 50), section=BRASS)
    staves = Sheet.heard(Music(notes, beats(4))).music.parts
    assert [(one.partName, [each.pitch.midi for each in one.recurse().notes]) for one in staves] == [
        ("Strings", [72]), ("", [48]), ("Brass", [50])]


def test_notes_begun_together_are_a_chord_and_one_held_over_a_bar_is_tied():
    notes = heard((1.5, 2.5, 66), (1.51, 2.5, 69))
    bars = measures(Sheet.heard(Music(notes, beats(8))).music.parts[0])
    first, second = bars[0].notes[0], bars[1].notes[0]
    assert isinstance(first, chord.Chord) and [each.midi for each in first.pitches] == [66, 69]
    assert (first.offset, first.tie.type, second.offset, second.tie.type) == (3, "start", 0, "stop")


@pytest.mark.parametrize("music", [Music(), Music(heard((0.0, 0.5, 60)))])
def test_there_is_a_sheet_whatever_was_heard_and_it_is_the_same_each_time(tmp_path, music):
    for name in ("once", "again"):
        Sheet.heard(music, "A take").write(tmp_path / f"{name}.musicxml")
    once, again = (re.sub("<encoding-date>.*?</encoding-date>", "", (tmp_path / f"{name}.musicxml").read_text("utf-8"))
                   for name in ("once", "again"))
    assert once == again
    assert "A take" in once
    read = converter.parse(tmp_path / "once.musicxml")
    assert [one.pitch.midi for one in read.recurse().notes] == [one.pitch for one in music.notes]


def test_a_note_is_coloured_where_the_score_and_joe_differ():
    score = a_score([62, 64, 66, 67], [69, 71, 73, 74])
    due = [Played(0.5 * place, 0.5 * place + 0.5, pitch)
           for place, pitch in enumerate((62, 64, 66, 67, 69, 71, 73, 74))]
    sheet = Sheet.written(score, list(range(9)), [0.5 * place for place in range(9)], 4.0, due, {0, 4})
    assert colours(sheet.music) == [None, ASTRAY, ASTRAY, ASTRAY, None, ASTRAY, ASTRAY, ASTRAY]
    assert [(one.number, one.second) for one in sheet.bars] == [(1, 0.0), (2, 2.0)]

    notes = heard((0.0, 0.5, 62), (0.5, 1.0, 65), (2.0, 2.5, 69))
    assert colours(Sheet.heard(Music(notes, beats(8)), right={0, 2}).music) == [None, ASTRAY, None]
    assert colours(Sheet.heard(Music(notes, beats(8))).music) == [None, None, None]


def test_a_score_goes_as_far_as_the_recording_s_first_seconds():
    sheet = Sheet.written(a_score(*[[62, 64, 66]] * 5, time="3/4"), [0, 15], [0.0, 7.5], 3.1)
    assert [one.number for one in sheet.bars] == [1, 2, 3]
    assert len(measures(sheet.music.parts[0])) == 3


@pytest.mark.parametrize("midi, sharps, name", [
    (61, 2, "C#4"), (61, -4, "D-4"), (70, 0, "B-4"), (66, 0, "F#4"), (68, 0, "G#4"), (60, 7, "B#3"), (59, -7, "C-4")])
def test_a_pitch_is_spelled_as_its_key_would(midi, sharps, name):
    pitch = spelled(midi, sharps)
    assert (pitch.nameWithOctave, pitch.midi) == (name, midi)


def test_joe_s_sheet_marks_where_each_phrase_begins_and_letters_the_passages(tmp_path):
    """A beat before the first bar: the bars are numbered from the first whole one."""
    counted = Beats(tuple(0.5 * place for place in range(17)), tuple((3 + place) % 4 for place in range(17)), 4,
                    phrases=(1, 9, 13), passages=(1, 13))
    sheet = Sheet.heard(Music(heard((0.5, 8.4, 72)), counted))
    assert [(one.name, one.bar, one.second, one.passage) for one in sheet.marks] == [
        ("A", 1, 0.5, True), ("A2", 3, 4.5, False), ("B", 4, 6.5, True)]
    said = {one.number: [each.content for each in one.getElementsByClass((expressions.TextExpression,
                                                                          expressions.RehearsalMark))]
            for one in measures(sheet.music.parts[0])}
    assert {number: marks for number, marks in said.items() if marks} == {1: ["A"], 3: ["A2"], 4: ["B"]}
    lettered = [one for one in sheet.music.parts[0].recurse().getElementsByClass(expressions.RehearsalMark)]
    assert [one.content for one in lettered] == ["A", "B"]
    sheet.write(tmp_path / "joe.musicxml")
    written = (tmp_path / "joe.musicxml").read_text(encoding="utf-8")
    assert written.count("<rehearsal") == 2 and ">A2<" in written
