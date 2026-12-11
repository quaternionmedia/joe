"""joe's notes as sheet music, beside the score's."""

from types import SimpleNamespace

import pytest
from music21 import chord, key, meter, note, stream

from evaluation.score import Played
from evaluation.sheet import ASTRAY, sheets, spelled
from Modules.Sections import BRASS, STRINGS


def a_piece(*bars, seconds_a_quarter=0.5, time="4/4", sharps=2):
    """A piece of one violin's, its bars given as the pitches of their crotchets."""
    part, played = stream.Part(), []
    part.partName = "Violin"
    for number, pitches in enumerate(bars, start=1):
        measure = stream.Measure(number=number)
        if number == 1:
            measure.insert(0, meter.TimeSignature(time))
            measure.insert(0, key.KeySignature(sharps))
        for pitch in pitches:
            begins = (part.highestTime + measure.highestTime) * seconds_a_quarter
            played.append(Played(begins, begins + seconds_a_quarter, pitch))
            measure.append(note.Note(pitch, quarterLength=1))
        part.append(measure)
    quarters = [float(quarter) for quarter in range(int(part.highestTime) + 1)]
    return SimpleNamespace(music=lambda: stream.Score([part]), played=lambda seconds: played,
                           clock=lambda: (quarters, [quarter * seconds_a_quarter for quarter in quarters]))


def heard(*notes, section=STRINGS):
    return [Played(start, end, pitch, section) for start, end, pitch in notes]


def colours(score):
    return [one.style.color for one in score.recurse().notes]


def test_a_note_is_coloured_where_the_score_and_joe_differ():
    piece = a_piece([62, 64, 66, 67], [69, 71, 73, 74])
    found = heard((0.0, 0.5, 62), (0.5, 1.0, 65), (2.0, 2.5, 69))  # right; a semitone out; right
    both = sheets(piece, found, seconds=4.0)
    assert colours(both.score) == [None, ASTRAY, ASTRAY, ASTRAY, None, ASTRAY, ASTRAY, ASTRAY]
    assert colours(both.heard) == [None, ASTRAY, None]
    assert [(one.due, one.found, one.right) for one in both.bars] == [(4, 2, 1), (4, 1, 1)]
    assert [one.second for one in both.bars] == [0.0, 2.0]


def test_the_two_sheets_have_the_same_bars():
    piece = a_piece([62, 64, 66], [69, 71, 73], [74, 73, 71], time="3/4")
    # Notes that begin off the beat, overlap, last across a barline, and leave a bar empty.
    found = heard((0.13, 0.4, 62), (0.62, 1.9, 64), (0.8, 1.1, 50), (0.97, 1.2, 67))
    both = sheets(piece, found, seconds=4.5)
    for part in both.heard.parts:
        bars = list(part.getElementsByClass(stream.Measure))
        assert [one.number for one in bars] == [1, 2, 3]
        assert [one.highestTime for one in bars] == pytest.approx([3, 3, 3])
    assert both.heard.parts[0].recurse().getElementsByClass(key.KeySignature)[0].sharps == 2


def test_joe_has_a_stave_above_middle_c_and_one_below_for_each_section_that_plays_there():
    piece = a_piece([62, 64, 66, 67])
    found = heard((0.0, 0.5, 72), (0.0, 0.5, 48)) + heard((0.5, 1.0, 50), section=BRASS)
    staves = sheets(piece, found, seconds=2.0).heard.parts
    assert [(one.partName, [each.pitch.midi for each in one.recurse().notes]) for one in staves] == [
        ("Strings", [72]), ("", [48]), ("Brass", [50])]


def test_notes_begun_together_are_a_chord_and_one_held_over_a_bar_is_tied():
    piece = a_piece([62, 64, 66, 67], [69, 71, 73, 74])
    found = heard((1.5, 2.5, 66), (1.51, 2.5, 69))
    bars = list(sheets(piece, found, seconds=4.0).heard.parts[0].getElementsByClass(stream.Measure))
    first, second = bars[0].notes[0], bars[1].notes[0]
    assert isinstance(first, chord.Chord) and [each.midi for each in first.pitches] == [66, 69]
    assert (first.offset, first.tie.type, second.offset, second.tie.type) == (3, "start", 0, "stop")


@pytest.mark.parametrize("midi, sharps, name", [
    (61, 2, "C#4"), (61, -4, "D-4"), (70, 0, "B-4"), (66, 0, "F#4"), (68, 0, "G#4"), (60, 7, "B#3"), (59, -7, "C-4")])
def test_a_pitch_is_spelled_as_its_key_would(midi, sharps, name):
    pitch = spelled(midi, sharps)
    assert (pitch.nameWithOctave, pitch.midi) == (name, midi)
