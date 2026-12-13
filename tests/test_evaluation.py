"""The evaluation's own arithmetic, which reads no recording."""

import json
from collections import Counter

import numpy as np
import pytest
from music21 import midi

from evaluation import __main__ as evaluation
from evaluation.__main__ import BASELINE, chosen, fallen
from evaluation import piece as evaluated
from evaluation.piece import SIZES, Piece, Source, _in_order, _quarter
from evaluation.pieces import HELD_OUT, PIECES, SET_ON
from Modules.Scoring import Played, matches, read_midi, score_notes, score_phrases, score_sounding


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


def test_every_size_has_its_pieces_and_every_piece_its_timing_and_baseline():
    assert all(count >= 3 for count in Counter(piece.size for piece in PIECES).values())
    assert {piece.size for piece in PIECES} == set(SIZES)
    assert len({piece.name for piece in PIECES}) == len(PIECES)
    for piece in PIECES:
        assert piece.timing or piece.timed.is_file(), piece.name
    assert list(json.loads(BASELINE.read_text(encoding="utf-8"))) == [piece.name for piece in PIECES]


def test_the_pieces_held_out_are_of_every_size_never_set_on_and_timed_by_others():
    held = [piece for piece in PIECES if piece.name in HELD_OUT]
    assert {piece.name for piece in held} == HELD_OUT and not HELD_OUT & SET_ON
    assert {piece.size for piece in held} == set(SIZES)
    assert all(piece.timing for piece in held)  # published, so joe's own line-up is not the yardstick


def test_a_piece_held_out_is_scored_only_when_asked(monkeypatch):
    monkeypatch.setattr(evaluation, "HELD_OUT", {"bach-flute"})
    assert "bach-flute" not in [piece.name for piece in chosen([], held_out=False)]
    assert [piece.name for piece in chosen([], held_out=True)] == ["bach-flute"]
    for names, held_out, wrong in (
            (["bach-flute", "bach-flute"], False, "held out, so taken only with --held-out: bach-flute"),
            (["bach-organ", "bach-flute"], True, "not held out, so not taken with --held-out: bach-organ"),
            (["bach-flutee"], True, "no such piece: bach-flutee; there are bach-violin, ")):
        with pytest.raises(ValueError, match=f"^{wrong}"):
            chosen(names, held_out)


def test_asking_for_a_piece_held_out_without_saying_so_fetches_nothing(capsys, monkeypatch):
    monkeypatch.setattr(evaluation, "HELD_OUT", {"bach-flute"})
    monkeypatch.setattr(evaluation.Piece, "fetch", lambda piece: pytest.fail("fetched"))
    assert evaluation.main(["bach-flute"]) == 2
    assert capsys.readouterr().err == "held out, so taken only with --held-out: bach-flute\n"


def test_a_piece_held_out_is_written_for_leo_only_when_asked_and_listed_after_the_rest(capsys, monkeypatch, tmp_path):
    from evaluation import show
    from Modules import Pieces

    monkeypatch.setattr(evaluation, "HELD_OUT", {"bach-flute"})
    monkeypatch.setattr(Pieces, "FOLDER", tmp_path)
    monkeypatch.setattr(evaluation.Piece, "fetch", lambda piece: pytest.fail("fetched"))
    assert show.main(["bach-flute"]) == 2
    assert capsys.readouterr().err == "held out, so taken only with --held-out: bach-flute\n"
    assert list(tmp_path.iterdir()) == []
    rest = [piece for piece in PIECES if piece.name != "bach-flute"]
    assert [evaluation.place(piece) for piece in rest] == list(range(len(rest)))  # as if it were not among them
    assert evaluation.place(next(piece for piece in PIECES if piece.name == "bach-flute")) == len(rest)


def test_a_piece_with_a_published_timing_is_not_lined_up_by_joe(capsys, monkeypatch):
    from evaluation import align

    monkeypatch.setattr(evaluation.Piece, "fetch", lambda piece: pytest.fail("fetched"))
    assert align.main(["bach-organ", "beethoven-sextet", "brahms-4-i"]) == 2
    assert capsys.readouterr().err == "with a published timing, so not lined up: beethoven-sextet, brahms-4-i\n"


def test_how_much_later_a_copy_of_a_recording_begins_is_found_from_its_sound(tmp_path):
    import soundfile

    from evaluation import delay

    sound = np.random.default_rng(1).standard_normal(27 * delay.RATE) * 0.1
    for name, written in (("ours.wav", sound), ("theirs.wav", np.r_[np.zeros(1105), sound]),
                          ("another.wav", np.random.default_rng(2).standard_normal(27 * delay.RATE) * 0.1)):
        soundfile.write(tmp_path / name, written, delay.RATE)
    said = []
    assert delay.delay(tmp_path / "ours.wav", tmp_path / "theirs.wav", said.append) == pytest.approx(-1105 / delay.RATE)
    assert said[0].startswith("from 2 s: +25.06 ms later in the other copy, alike 0.99") and len(said) == 3
    assert delay.delay(tmp_path / "theirs.wav", tmp_path / "ours.wav") == pytest.approx(1105 / delay.RATE)
    assert delay.delay(tmp_path / "ours.wav", tmp_path / "another.wav") is None  # not one recording


def test_a_beat_of_musicnet_s_is_counted_in_its_time_signature_s_lower_number():
    assert _quarter(3, [(0.0, 4)]) == 3
    assert [_quarter(beat, [(0.0, 4), (8.0, 8)]) for beat in (7, 8, 9, 10)] == [7, 8, 8.5, 9]
    assert [_quarter(beat, [(0.0, 2), (4.0, 4)]) for beat in (1, 2, 3)] == [2, 4, 5]


def test_the_moments_out_of_order_are_left_out():
    assert _in_order([0.0, 1.0, 5.0, 2.0, 3.0, 4.0]) == [0, 1, 3, 4, 5]
    assert _in_order([]) == []


def test_musicnet_s_labels_are_a_clock_of_the_middle_of_each_moment(tmp_path, monkeypatch):
    from music21 import meter, note, stream

    monkeypatch.setattr(evaluated, "FOLDER", tmp_path)
    piece = Piece(name="labelled", title="", size=SIZES[0], recording=Source("a.ogg", ""), by="", licence="",
                  page="", imslp="", score=Source("a.mid", ""), timing=Source("a.csv", ""), labels=True, delay=-0.025)
    piece.folder.mkdir()
    part = stream.Part([meter.TimeSignature("6/8"), *(note.Note(60 + i, quarterLength=1.5) for i in range(3))])
    stream.Score([part]).write("midi", fp=str(piece.written))
    labels = ["start_time,end_time,instrument,note,start_beat,end_beat,note_value",
              "22050,0,1,60,0.0,3,x", "23814,0,1,64,0.0,3,x",  # one moment, two notes: 0.5 s and 0.54 s
              "66150,0,1,61,3.0,3,x", "8820,0,1,61,4.5,3,x",  # a label out of order: 0.2 s, after 1.5 s
              "110250,0,1,62,6.0,3,x"]
    piece.timed.write_text("\n".join(labels) + "\n", encoding="utf-8")
    quarters, seconds = piece.clock()
    assert quarters == [0.0, 1.5, 3.0]  # beats of eighths
    assert seconds == pytest.approx([0.52 - 0.025, 1.5 - 0.025, 2.5 - 0.025])


def test_the_beats_and_bars_a_score_has_before_its_recording_s_first_note_are_not_counted(tmp_path, monkeypatch):
    from music21 import meter, note, stream

    monkeypatch.setattr(evaluated, "FOLDER", tmp_path)
    piece = Piece(name="begun-late", title="", size=SIZES[0], recording=Source("a.ogg", ""), by="", licence="",
                  page="", imslp="", score=Source("a.mid", ""), timing=Source("a.csv", ""), labels=True)
    piece.folder.mkdir()
    part = stream.Part([meter.TimeSignature("4/4"), note.Rest(quarterLength=4),
                        *(note.Note(60 + i, quarterLength=1) for i in range(4))])
    stream.Score([part]).write("midi", fp=str(piece.written))
    labels = ["start_time,end_time,instrument,note,start_beat,end_beat,note_value",
              *(f"{44100 + 22050 * i},0,1,{60 + i},{4.0 + i},1,x" for i in range(4))]  # from 1 s, two a second
    piece.timed.write_text("\n".join(labels) + "\n", encoding="utf-8")
    ruled = piece.ruled(60.0)
    assert ruled.beats == pytest.approx([1.0, 1.5, 2.0, 2.5])  # and none of the bar of rest, heaped on the first
    assert ruled.bars == pytest.approx([1.0])


def test_a_piece_falls_when_it_is_well_under_its_baseline():
    baseline = {"a": {"notes": 0.5}, "b": {"notes": 0.5}}
    assert fallen({"a": {"notes": 0.49}, "b": {"notes": 0.4}, "new": {"notes": 0.1}}, baseline) == ["b"]


def test_each_note_found_is_matched_to_the_note_it_is():
    played = notes((0.0, 60), (1.0, 64), (2.0, 60))
    found = notes((2.0, 60), (1.0, 65), (0.0, 60))
    assert sorted(matches(played, found)) == [(0, 2), (2, 0)]


def test_a_phrase_is_right_near_where_a_theme_is_taken_up():
    """Of those found, however many themes there are: two of these three are."""
    assert score_phrases([0.0, 8.0, 9.0, 30.0], [0.4, 9.9, 20.0]) == pytest.approx(2 / 3)
    assert score_phrases([0.0], []) == 0


def test_only_a_score_that_letters_its_themes_has_them():
    for piece in PIECES:
        if not piece.timing:
            assert piece.themes(60.0) == []


def test_a_piece_the_baseline_does_not_have_is_named_and_nothing_is_written(capsys, monkeypatch, tmp_path):
    from evaluation import show
    from Modules import Pieces

    monkeypatch.setattr(Pieces, "FOLDER", tmp_path)
    assert show.main(["bach-flutee"]) == 2
    assert "no such piece: bach-flutee; there are bach-violin" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []
