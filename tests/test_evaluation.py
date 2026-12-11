"""The evaluation's own arithmetic, which reads no recording."""

import json
from collections import Counter
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile
from music21 import bar, meter, midi, note, stream

from evaluation.__main__ import BASELINE, fallen
from evaluation.align import _rising, _settled, align
from evaluation.piece import SIZES, beaten, begun_later, played_through
from evaluation.pieces import PIECES
from evaluation.score import Played, matches, read_midi, score_notes, score_sounding


def notes(*starts_and_pitches):
    return [Played(start, start + 0.5, pitch) for start, pitch in starts_and_pitches]


def test_a_note_is_right_by_its_pitch_and_when_it_begins():
    played = notes((0.0, 60), (0.5, 64), (1.0, 67))
    found = notes((0.05, 60), (0.5, 65), (1.2, 67))  # right; a semitone out; late
    score = score_notes(played, found)
    assert (score.expected, score.found, score.right) == (3, 3, 1)
    assert score.f1 == pytest.approx(1 / 3)


def test_a_note_answers_for_one_note_only():
    assert score_notes(notes((1.0, 60)), notes((0.95, 60), (1.0, 60), (1.05, 60))).right == 1
    assert score_notes(notes((0.9, 60), (1.0, 60)), notes((1.0, 60))).right == 1


def test_repeated_notes_are_matched_in_the_order_they_come():
    played = notes((0.0, 60), (0.1, 60), (0.2, 60))
    assert score_notes(played, notes((0.1, 60), (0.2, 60), (0.3, 60))).right == 3


def test_finding_nothing_scores_nothing():
    score = score_notes(notes((0.0, 60)), [])
    assert (score.precision, score.recall, score.f1) == (0, 0, 0)


def test_what_sounds_counts_however_it_is_cut_into_notes():
    held = [Played(0.0, 2.0, 60)]
    cut = [Played(0.0, 1.0, 60), Played(1.0, 2.0, 60)]
    assert score_sounding(held, cut).f1 == 1
    assert score_sounding(held, [Played(0.0, 1.0, 60)]).recall == pytest.approx(0.5)
    assert score_sounding(held, [Played(0.0, 2.0, 72)]).f1 == 0


def test_a_midi_file_is_read_in_seconds_by_its_tempo(tmp_path):
    """A crotchet at 120, then the tempo halves and one more."""
    file = midi.MidiFile()
    file.ticksPerQuarterNote = 480
    track = midi.MidiTrack(0)

    def after(ticks, kind, **fields):
        track.events.append(midi.DeltaTime(track, time=ticks))
        event = midi.MidiEvent(track, type=kind, channel=fields.pop("channel", None))
        for name, value in fields.items():
            setattr(event, name, value)
        track.events.append(event)

    after(0, midi.MetaEvents.SET_TEMPO, data=midi.putNumber(500_000, 3))
    after(0, midi.ChannelVoiceMessages.NOTE_ON, channel=1, pitch=60, velocity=80)
    after(480, midi.ChannelVoiceMessages.NOTE_OFF, channel=1, pitch=60, velocity=0)
    after(0, midi.MetaEvents.SET_TEMPO, data=midi.putNumber(1_000_000, 3))
    after(0, midi.ChannelVoiceMessages.NOTE_ON, channel=1, pitch=64, velocity=80)
    # The other way a file ends a note: begun again, at no velocity.
    after(480, midi.ChannelVoiceMessages.NOTE_ON, channel=1, pitch=64, velocity=0)
    after(0, midi.MetaEvents.END_OF_TRACK, data=b"")
    file.tracks = [track]
    file.open(str(tmp_path / "two.mid"), "wb")
    file.write()
    file.close()

    assert read_midi(tmp_path / "two.mid") == [Played(0.0, 0.5, 60), Played(0.5, 1.5, 64)]


def test_a_pitch_two_players_begin_together_is_one_note(monkeypatch):
    piece = PIECES[0]
    monkeypatch.setattr(type(piece), "_read", lambda self: {"notes": [
        [1.00, 1.5, 60, "strings"], [1.01, 2.0, 60, "brass"],  # doubled, one of them longer
        [1.00, 1.5, 64, "strings"],
        [61.0, 62.0, 60, "strings"], [-0.1, 0.2, 60, "strings"]]})  # one past the excerpt, one before it
    assert sorted((note.pitch, note.end) for note in piece.played(60)) == [(60, 2.0), (64, 1.5)]
    assert [(note.pitch, note.end) for note in piece.played(60, "brass")] == [(60, 2.0)]


def test_a_score_s_beats_are_its_time_signature_s_and_a_pickup_is_the_end_of_a_bar():
    part = stream.Part()
    pickup = stream.Measure([meter.TimeSignature("6/8"), note.Note("C4", quarterLength=0.5)], number=0)
    part.append([pickup, stream.Measure([note.Note("C4", quarterLength=3)], number=1),
                 stream.Measure([meter.TimeSignature("2/4"), note.Note("C4", quarterLength=2)], number=2)])
    beats, bars = beaten(part)
    assert beats == [0.5, 2.0, 3.5, 4.5]
    assert bars == [0.5, 3.5]


def test_every_size_has_its_pieces_and_every_piece_its_timing_and_baseline():
    assert all(count >= 3 for count in Counter(piece.size for piece in PIECES).values())
    assert {piece.size for piece in PIECES} == set(SIZES)
    assert len({piece.name for piece in PIECES}) == len(PIECES)
    for piece in PIECES:
        assert piece.timing or piece.timed.is_file(), piece.name
    assert list(json.loads(BASELINE.read_text(encoding="utf-8"))) == [piece.name for piece in PIECES]


def test_a_piece_falls_when_it_is_well_under_its_baseline():
    baseline = {"a": {"notes": 0.5}, "b": {"notes": 0.5}}
    assert fallen({"a": {"notes": 0.49}, "b": {"notes": 0.4}, "new": {"notes": 0.1}}, baseline) == ["b"]


def test_each_note_found_is_matched_to_the_note_it_is():
    played = notes((0.0, 60), (1.0, 64), (2.0, 60))
    found = notes((2.0, 60), (1.0, 65), (0.0, 60))
    assert sorted(matches(played, found)) == [(0, 2), (2, 0)]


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


def test_a_score_is_lined_up_with_a_recording_that_slows_down(tmp_path):
    pitches = [60, 64, 67, 72, 69, 65, 62, 67, 64, 60, 65, 69, 72, 71, 67, 62] * 2
    lasts = np.linspace(0.4, 0.8, len(pitches))  # seconds each, the last twice the first
    begins = np.concatenate([[0], np.cumsum(lasts)[:-1]])
    rate = 22050
    sound = np.zeros(int((begins[-1] + lasts[-1]) * rate) + 1)
    for pitch, begin, last in zip(pitches, begins, lasts):
        at = np.arange(int(last * rate)) / rate
        tone = sum(np.sin(2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * partial * at) / partial for partial in (1, 2, 3))
        sound[int(begin * rate):int(begin * rate) + len(at)] += 0.2 * tone * np.exp(-2 * at)
    soundfile.write(tmp_path / "slowing.wav", sound, rate)

    part = stream.Part([note.Note(pitch, quarterLength=1) for pitch in pitches])
    piece = SimpleNamespace(audio=tmp_path / "slowing.wav", music=lambda: stream.Score([part]), pace=0.5)
    quarters, seconds = zip(*align(piece))
    assert quarters == tuple(range(len(pitches)))
    assert np.abs(np.array(seconds) - begins).max() < 0.1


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
