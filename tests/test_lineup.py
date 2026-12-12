"""A score read, and lined up with a recording of it."""

import numpy as np
import pytest
from music21 import bar, chord, duration, expressions, meter, note, spanner, stream

from Modules.Lineup import RATE, _rising, _settled, line_up
from Modules.Scoring import Played
from Modules.Sections import BRASS, STRINGS, WOODWINDS
from Modules.Written import beaten, begun_later, by_clock, played, played_through, read, repeated, section, sounded

TUNE = [60, 64, 67, 72, 69, 65, 62, 67, 64, 60, 65, 69, 72, 71, 67, 62, 60, 67, 65, 64]


def performed(pitches, lasts) -> np.ndarray:
    """Notes struck one after another, so many seconds each."""
    notes = []
    for pitch, last in zip(pitches, lasts):
        at = np.arange(int(last * RATE)) / RATE
        tone = sum(np.sin(2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * partial * at) / partial for partial in (1, 2, 3))
        notes.append(0.2 * tone * np.exp(-2 * at))
    return np.concatenate(notes).astype(np.float32)


def a_score(pitches, repeats=False) -> stream.Score:
    """Crotchets, four to a bar, said to be played twice or not."""
    part = stream.Part()
    for number, first in enumerate(range(0, len(pitches), 4), start=1):
        part.append(stream.Measure([note.Note(pitch, quarterLength=1) for pitch in pitches[first:first + 4]],
                                   number=number))
    measures = list(part.getElementsByClass(stream.Measure))
    measures[0].insert(0, meter.TimeSignature("4/4"))
    if repeats:
        measures[-1].rightBarline = bar.Repeat(direction="end")
    return stream.Score([part])


def found(score, pitches, lasts):
    """A score lined up with those pitches played, and how far out each of its moments is, at most."""
    lined = line_up(score, performed(pitches, lasts))
    begins = np.concatenate([[0], np.cumsum(lasts)])[:-1]
    return lined, max(abs(second - begins[round(quarter)]) for quarter, second in zip(lined.quarters, lined.seconds))


@pytest.mark.parametrize("lasts", [0.3, 0.8, np.linspace(0.4, 0.8, 40)])
def test_a_score_is_lined_up_however_fast_it_is_played(lasts):
    lined, out = found(a_score(TUNE * 2), TUNE * 2, np.broadcast_to(lasts, 40))
    assert lined.quarters == list(range(40))
    assert out < 0.1
    assert lined.alike


@pytest.mark.parametrize("semitones", [-2, 1, 3])
def test_a_recording_in_another_key_has_the_score_moved_to_it(semitones):
    lined, out = found(a_score(TUNE * 2), [pitch + semitones for pitch in TUNE * 2], [0.5] * 40)
    assert out < 0.1
    assert [one.pitch.midi for one in lined.music.recurse().notes][:4] == [pitch + semitones for pitch in TUNE[:4]]


def test_a_repeat_is_taken_when_the_recording_takes_it_and_not_when_it_does_not():
    score = a_score(TUNE, repeats=True)
    lined, out = found(score, TUNE * 2, [0.5] * 40)
    assert (len(lined.quarters), len(lined.music.recurse().notes)) == (40, 40) and out < 0.1
    lined, out = found(score, TUNE, [0.5] * 20)
    assert (len(lined.quarters), len(lined.music.recurse().notes)) == (20, 20) and out < 0.1


def test_a_score_of_something_else_is_not_alike():
    chance = np.random.default_rng(1)
    one, other = chance.integers(55, 80, (2, 100)).tolist()
    assert line_up(a_score(one), performed(one, [0.4] * 100)).alike
    assert not line_up(a_score(other), performed(one, [0.4] * 100)).alike


def test_the_same_recording_lines_up_the_same_each_time():
    once, again = (line_up(a_score(TUNE), performed(TUNE, [0.45] * 20)) for _ in range(2))
    assert (once.quarters, once.seconds, once.cost) == (again.quarters, again.seconds, again.cost)


def test_a_moment_lined_up_wrong_settles_where_its_pitch_begins():
    pitches = [[60], [64], [67], [72], [69], [65], [62], [67], [64, 48], [60, 48]]
    begins = np.arange(len(pitches)) * 0.5
    rate = 22050
    at = np.arange(int(0.5 * rate)) / rate
    sound = np.concatenate([0.1 * sum(np.sin(2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * partial * at) / partial
                                      for pitch in chord for partial in (1, 2, 3)) * np.exp(-3 * at)
                            for chord in pitches]).astype(np.float32)
    wrong = begins + np.array([0.1, -0.08, 0.1, -0.1, 0.05, 0.1, -0.1, 0.1, -0.05, 0.1])
    settled = _settled(np.arange(len(pitches)), pitches, wrong, _rising(sound[None]))
    assert np.abs(settled - begins).max() < 0.09
    assert np.abs(settled - begins).mean() < 0.6 * np.abs(wrong - begins).mean()


def test_a_repeat_is_written_out_in_the_order_it_is_played():
    part = stream.Part()
    for number, pitch in enumerate(["C4", "D4", "E4"], start=1):
        measure = stream.Measure(number=number)
        if number == 1:
            measure.insert(0, meter.TimeSignature("3/4"))
        measure.append(note.Note(pitch, quarterLength=3))
        part.append(measure)
    part.getElementsByClass(stream.Measure)[1].rightBarline = bar.Repeat(direction="end")
    music = stream.Score([part])

    through = played_through(music, ((0, 6), (3, 9))).parts[0]
    assert [(one.nameWithOctave, float(one.getOffsetInHierarchy(through))) for one in through.recurse().notes] == [
        ("C4", 0), ("D4", 3), ("D4", 6), ("E4", 9)]
    measures = list(through.getElementsByClass(stream.Measure))
    assert [one.number for one in measures] == [1, 2, 3, 4]
    assert not through.recurse().getElementsByClass(bar.Repeat)
    assert measures[2].timeSignature.ratioString == "3/4"


def test_a_score_that_begins_inside_a_bar_has_the_rests_before_it():
    part = stream.Part([meter.TimeSignature("4/4"), note.Note("C4", quarterLength=0.5),
                        note.Note("D4", quarterLength=4), note.Note("E4", quarterLength=2)])
    later = begun_later(stream.Score([part]), 3.5).parts[0]
    bars = list(later.getElementsByClass(stream.Measure))
    assert [[(float(one.offset), one.name) for one in each.notesAndRests][-1] for each in bars] == [
        (3.5, "C"), (0, "D"), (2, "rest")]
    assert bars[0].notesAndRests[0].isRest
    assert [float(one.duration.quarterLength) for one in bars] == [4, 4, 4]


def test_a_score_s_beats_are_its_time_signature_s_and_a_pickup_is_the_end_of_a_bar():
    part = stream.Part()
    pickup = stream.Measure([meter.TimeSignature("6/8"), note.Note("C4", quarterLength=0.5)], number=0)
    part.append([pickup, stream.Measure([note.Note("C4", quarterLength=3)], number=1),
                 stream.Measure([meter.TimeSignature("2/4"), note.Note("C4", quarterLength=2)], number=2)])
    beats, bars = beaten(part)
    assert beats == [0.5, 2.0, 3.5, 4.5]
    assert bars == [0.5, 3.5]


def test_the_bars_for_each_time_through_are_played_in_it():
    """|: 1 2 [1. 3 :| [2. 4 ] 5 :|"""
    part = stream.Part([stream.Measure([note.Note(60 + n, quarterLength=4)], number=n) for n in range(1, 6)])
    one = list(part.getElementsByClass(stream.Measure))
    one[2].rightBarline = bar.Repeat(direction="end")
    one[4].rightBarline = bar.Repeat(direction="end")
    part.insert(0, spanner.RepeatBracket([one[2]], number=1))
    part.insert(0, spanner.RepeatBracket([one[3]], number=2))
    assert repeated(part) == ((0, 12), (0, 8), (12, 20), (16, 20))


def test_a_part_with_no_repeats_is_played_once():
    assert repeated(a_score(TUNE).parts[0]) == ((0, 20),)


@pytest.mark.parametrize("name, its", [
    ("Violino I", STRINGS), ("Contrabassoon", WOODWINDS), ("Horn in F", BRASS), ("Timpani", ""), (None, "")])
def test_a_part_s_section_is_by_its_name(name, its):
    assert section(name) == its


def test_a_score_s_notes_are_by_the_recording_s_clock():
    score = a_score([60, 62, 64, 65])
    score.parts[0].partName = "Flute"
    notes = by_clock(score, [0, 2, 4], [1.0, 2.0, 4.0])
    assert notes == [Played(1.0, 1.5, 60, WOODWINDS), Played(1.5, 2.0, 62, WOODWINDS),
                     Played(2.0, 3.0, 64, WOODWINDS), Played(3.0, 4.0, 65, WOODWINDS)]
    assert [one.pitch for one in played(notes, 2.5)] == [60, 62, 64]
    assert played(notes, 2.5, BRASS) == []


def slashed(one: note.NotRest, slashes: int) -> note.NotRest:
    """A note with so many slashes through its stem."""
    mark = expressions.Tremolo()
    mark.numberOfMarks = slashes
    one.expressions.append(mark)
    return one


def test_a_note_with_slashes_through_its_stem_is_each_of_its_strokes(tmp_path):
    """One slash is quavers and two are semiquavers, on a crotchet; a quaver's
    are twice as fast; three are a shimmer, which is one note."""
    in_three = note.Note(67, quarterLength=1.5)
    in_three.duration.appendTuplet(duration.Tuplet(3, 2))
    part = stream.Part(stream.Measure([
        slashed(note.Note(60, quarterLength=1), 1), slashed(chord.Chord([62, 74], quarterLength=1), 2),
        slashed(note.Note(64, quarterLength=0.5), 1), note.Note(65, quarterLength=0.5),
        slashed(in_three, 1), slashed(note.Note(69, quarterLength=1), 3)], number=1))
    score = stream.Score([part])
    score.write("musicxml", fp=tmp_path / "score.musicxml")

    for music in (score, read(tmp_path / "score.musicxml")):
        strokes = [(round(begins, 3), pitches) for begins, _, pitches in sounded(music.parts[0])]
        assert strokes == [(0, [60]), (0.5, [60]), (1, [62, 74]), (1.25, [62, 74]), (1.5, [62, 74]), (1.75, [62, 74]),
                           (2, [64]), (2.25, [64]), (2.5, [65]), (3, [67]), (3.333, [67]), (3.667, [67]), (4, [69])]


def test_a_score_is_read_at_the_pitch_it_sounds(tmp_path):
    score = a_score([60, 62, 64, 65])
    score.write("musicxml", fp=tmp_path / "score.musicxml")
    assert [one.pitch.midi for one in read(tmp_path / "score.musicxml").recurse().notes] == [60, 62, 64, 65]


def test_a_file_that_is_no_score_is_refused(tmp_path):
    (tmp_path / "score.musicxml").write_text("this is not music")
    with pytest.raises(Exception):
        read(tmp_path / "score.musicxml")
