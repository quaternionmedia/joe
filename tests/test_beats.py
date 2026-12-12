"""Where joe hears the beats and the bars, the phrases and the passages, the key it hears, and
the `.mid` that says so."""

import numpy as np
import pytest
from music21 import midi

from Modules.Scoring import Played, read_beats, read_marks, read_midi, score_beats, score_pulse
from Modules.Beats import Beats
from Modules.Key import Key, find_key
from Modules.MIDI import MIDI
from Modules.Spectrum import RATE
from Modules.Transcribe import Heard, Music, listen

CHORDS = {"C": (60, 64, 67), "F": (60, 65, 69), "G": (59, 62, 67), "a": (57, 60, 64)}


def sounded(notes, seconds: float) -> np.ndarray:
    """Notes struck and dying away, each (start, end, pitch, how loud)."""
    samples = np.zeros(int(seconds * RATE))
    for start, end, pitch, loud in notes:
        at = np.arange(int((end - start) * RATE)) / RATE
        hz = 440 * 2 ** ((pitch - 69) / 12)
        one = sum(np.sin(2 * np.pi * hz * n * at) / n for n in range(1, 6)) * np.exp(-2 * at)
        one *= 0.05 * loud * np.minimum(1, np.minimum(at / 0.005, (end - start - at) / 0.03))
        first = int(start * RATE)
        samples[first:first + len(one)] += one[:len(samples) - first]
    return samples


def accompaniment(beat: float, size: int, harmony: str, begins: float = 0.0) -> tuple[np.ndarray, list[float]]:
    """A bass note on each bar's first beat, its chord on the rest, and when the beats fall."""
    notes, beats = [], []
    for bar, name in enumerate(harmony):
        for place in range(size):
            at = begins + (bar * size + place) * beat
            beats.append(at)
            if place == 0:
                notes.append((at, at + beat * size * 0.9, CHORDS[name][0] - 24, 2.0))
            else:
                notes += [(at, at + beat * 0.8, pitch, 1.0) for pitch in CHORDS[name]]
    return sounded(notes, begins + len(beats) * beat + 0.5), beats


@pytest.mark.parametrize("size, beat", [(3, 0.4), (3, 0.5), (4, 0.5), (4, 0.42)])
def test_the_beats_and_bars_of_an_accompaniment_are_heard(size, beat):
    samples, beats = accompaniment(beat, size, "CFGCaFGC")
    heard = listen(samples, RATE).beats
    assert heard.size == size
    assert score_beats(beats, list(heard.seconds)) > 0.9
    firsts = [second for second, place in zip(heard.seconds, heard.places) if place == 0]
    assert score_beats(beats[::size], firsts) > 0.85


@pytest.mark.parametrize("size", [3, 4])
def test_a_bar_begins_where_the_bass_does_when_nothing_else_says(size):
    """One chord throughout, as loud on every beat: the bass note under a
    bar's first beat is all that marks it, and the same note far above it
    is on the others."""
    beat, notes, beats = 0.5, [], []
    for place in range(size * 10):
        at = place * beat
        beats.append(at)
        notes += [(at, at + beat * 0.8, pitch, 1.0) for pitch in CHORDS["C"]]
        notes.append((at, at + beat * 0.8, 36 if place % size == 0 else 84, 1.0))
    heard = listen(sounded(notes, len(beats) * beat + 0.5), RATE).beats
    assert heard.size == size
    firsts = [second for second, place in zip(heard.seconds, heard.places) if place == 0]
    assert score_beats(beats[::size], firsts) > 0.85


def test_a_tempo_that_changes_is_followed():
    """From a beat of 0.5 s to one of 0.4 s, a little at a time."""
    gaps = np.linspace(0.5, 0.4, 40)
    beats = np.concatenate([[0.0], np.cumsum(gaps)[:-1]])
    notes = []
    for place, (at, gap) in enumerate(zip(beats, gaps)):
        chord = CHORDS["CFGC"[place // 4 % 4]]
        notes += [(at, at + gap * 0.9, pitch - 24 * (place % 4 == 0), 1.0) for pitch in chord]
    heard = listen(sounded(notes, beats[-1] + 1), RATE).beats
    assert score_beats(beats.tolist(), list(heard.seconds)) > 0.9


@pytest.mark.parametrize("parts, lasts, divides", [(3, 0.6, 3), (2, 0.3, 1), (4, 0.3, 2)])
def test_how_many_parts_a_beat_divides_in_is_heard(parts, lasts, divides):
    """A bass note every 0.6 s. Thirds of that are too quick to be beats, so
    it is the beat, in three, and not two of its thirds. Its half is the
    quick pulse, and so the beat, where there are halves: one that nothing
    falls between, or one in two where there are quarters."""
    notes = []
    for beat in range(32):
        name = "CFGC"[beat // 4 % 4]
        notes.append((beat * 0.6, beat * 0.6 + 0.55, CHORDS[name][0] - 24, 2.0))
        notes += [(beat * 0.6 + part * 0.6 / parts, beat * 0.6 + (part + 1) * 0.6 / parts, CHORDS[name][part % 3], 1.0)
                  for part in range(parts)]
    heard = listen(sounded(notes, 20), RATE).beats
    assert np.median(np.diff(heard.seconds)) == pytest.approx(lasts, abs=0.03)
    assert heard.parts == divides and heard.thirds == (divides == 3)


def phrased(lengths: list[int], harmonies: str, lifts: list[int] | None = None, louds: list[float] | None = None,
            beat: float = 0.5, size: int = 4) -> tuple[np.ndarray, list[float]]:
    """Phrases of so many bars each, and when each begins. A phrase is a bass
    note and its chords, bar by bar, and comes to rest in its last bar on
    one chord that dies away; each is so many semitones higher, and so loud."""
    notes, begins, at = [], [], 0.0
    for place, bars in enumerate(lengths):
        lift = (lifts or [0] * len(lengths))[place]
        loud = (louds or [1.0] * len(lengths))[place]
        begins.append(at)
        for bar in range(bars):
            chord = [pitch + lift for pitch in CHORDS[harmonies[(place + bar) % len(harmonies)]]]
            if bar == bars - 1:
                notes += [(at, at + beat * size * 0.7, pitch, loud) for pitch in [chord[0] - 12, *chord]]
            else:
                notes.append((at, at + beat * size * 0.9, chord[0] - 24, 2.0 * loud))
                notes += [(at + beat * step, at + beat * (step + 0.8), pitch, loud)
                          for step in range(1, size) for pitch in chord]
            at += beat * size
    return sounded(notes, at + 0.5), begins


@pytest.mark.parametrize("bars", [3, 4, 5])
def test_a_phrase_begins_after_the_music_has_come_to_rest(bars):
    """Of three, four or five bars: it is not how long a phrase most often is that says."""
    samples, begins = phrased([bars] * 8, "CFGa")
    heard = listen(samples, RATE).beats
    phrases = [heard.seconds[place] for place in heard.phrases]
    assert all(heard.places[place] == 0 for place in heard.phrases)
    assert score_beats(begins, phrases) > 0.85


def test_a_passage_begins_where_the_music_is_unlike_what_went_before():
    """Twelve phrases alike in their length and their rests: the fifth to the
    eighth are a fifth higher, in other chords, and louder."""
    samples, begins = phrased([4] * 12, "CFGa", lifts=[0] * 4 + [7] * 4 + [0] * 4, louds=[1.0] * 4 + [2.0] * 4 + [1.0] * 4)
    heard = listen(samples, RATE).beats
    passages = [heard.seconds[place] for place in heard.passages]
    assert set(heard.passages) <= set(heard.phrases) and heard.passages[0] == heard.phrases[0]
    assert passages[1:] == pytest.approx([begins[4], begins[8]], abs=0.1)


def test_a_phrase_s_mark_is_its_passage_s_letter_and_which_of_its_phrases_it_is():
    beats = Beats(tuple(0.5 * n for n in range(1, 25)), tuple(n % 4 for n in range(24)), 4,
                  phrases=(0, 8, 12, 20), passages=(0, 12))
    assert beats.marks() == [(0, "A"), (8, "A2"), (12, "B"), (20, "B2")]
    through = beats.through(13.0)  # a beat before them, at the recording's start
    assert through.marks() == [(1, "A"), (9, "A2"), (13, "B"), (21, "B2")]
    assert through.scales()["phrases"] == [0.5, 4.5, 6.5, 10.5] and through.scales()["passages"] == [0.5, 6.5]
    assert Beats(beats.seconds, beats.places, phrases=(0, 8)).marks() == [(0, "A"), (8, "A2")]
    assert not Beats().marks() and Beats().scales() == {name: [] for name in ("parts", "beats", "bars", "phrases",
                                                                              "passages")}


def test_each_scale_s_own_are_among_those_of_the_scale_before():
    samples, _ = phrased([4] * 8, "CFGa")
    scales = listen(samples, RATE).beats.scales()
    assert list(scales) == ["parts", "beats", "bars", "phrases", "passages"]
    for quicker, slower in zip(list(scales.values()), list(scales.values())[1:]):
        assert slower and set(slower) <= set(quicker)


@pytest.mark.parametrize("line, key", [
    ([60, 62, 64, 65, 67, 69, 71, 72, 67, 64, 60], Key(0)),
    ([62, 64, 66, 67, 69, 71, 73, 74, 69, 66, 62], Key(2)),
    ([63, 65, 67, 68, 70, 72, 74, 75, 70, 67, 63], Key(-3)),
    ([69, 71, 72, 74, 76, 77, 80, 81, 76, 72, 69], Key(0, minor=True)),
    ([60, 62, 63, 65, 67, 68, 71, 72, 67, 63, 60], Key(-3, minor=True)),
    ([66, 70, 73, 78, 66, 68, 70, 71, 73, 75, 77, 78], Key(6))])
def test_the_key_is_the_scale_s(line, key):
    assert find_key([Heard(n, n + 0.5, pitch, 90) for n, pitch in enumerate(line)]) == key


def test_there_is_no_beat_in_silence_and_no_key():
    assert listen(np.zeros(RATE * 10), RATE) == Music((), Beats(), Key())


NOTES = tuple(Heard(0.37 + 0.31 * n, 0.6 + 0.31 * n, 60 + n, 90) for n in range(20))
LATE = Beats(tuple(0.8 + 0.5 * n + 0.01 * n * n for n in range(9)), (3, 0, 1, 2, 3, 0, 1, 2, 3))


@pytest.mark.parametrize("beats", [Beats(), LATE, Beats(LATE.seconds, LATE.places, parts=3),
                                   Beats((0.1, 0.9, 1.6, 2.3), (0, 1, 0, 1), 2)])
def test_the_notes_stay_when_they_were_heard_whatever_the_beats(tmp_path, beats):
    MIDI(str(tmp_path / "take.mid"), Music(NOTES, beats)).write()
    read = read_midi(tmp_path / "take.mid")
    assert [note.pitch for note in read] == [note.pitch for note in NOTES]
    assert [note.start for note in read] == pytest.approx([note.start for note in NOTES], abs=0.001)
    assert [note.end for note in read] == pytest.approx([note.end for note in NOTES], abs=0.001)


@pytest.mark.parametrize("thirds, signature", [(False, (4, 2)), (True, (12, 3))])
def test_the_midi_file_s_beats_bars_and_key_are_those_heard(tmp_path, thirds, signature):
    MIDI(str(tmp_path / "take.mid"),
         Music(NOTES, Beats(LATE.seconds, LATE.places, 4, 3 if thirds else 2), Key(-3, True))).write()
    ruled = read_beats(tmp_path / "take.mid")
    beats = [second for second in ruled.beats if 0.79 < second < LATE.seconds[-1] + 0.01]
    bars = [second for second in ruled.bars if 0.79 < second < LATE.seconds[-1] + 0.01]
    assert beats == pytest.approx(LATE.seconds, abs=0.001)
    assert bars == pytest.approx([LATE.seconds[1], LATE.seconds[5]], abs=0.001)

    file = midi.MidiFile()
    file.open(str(tmp_path / "take.mid"))
    file.read()
    file.close()
    said = {event.type: event.data for event in file.tracks[0].events if not event.isDeltaTime()}
    assert tuple(said[midi.MetaEvents.TIME_SIGNATURE][:2]) == signature
    assert said[midi.MetaEvents.KEY_SIGNATURE] == bytes([253, 1])


def test_the_midi_file_has_a_marker_where_each_phrase_begins(tmp_path):
    beats = Beats(LATE.seconds, LATE.places, 4, phrases=(1, 5), passages=(1,))
    MIDI(str(tmp_path / "take.mid"), Music(NOTES, beats)).write()
    marks = read_marks(tmp_path / "take.mid")
    assert [name for _, name in marks] == ["A", "A2"]
    assert [second for second, _ in marks] == pytest.approx([LATE.seconds[1], LATE.seconds[5]], abs=0.001)
    assert [note.pitch for note in read_midi(tmp_path / "take.mid")] == [note.pitch for note in NOTES]


def test_the_bars_go_on_before_the_first_beat_and_after_the_last():
    through = Beats((1.0, 1.5, 2.0, 2.5), (2, 0, 1, 2), 3).through(4.2)
    assert through.seconds == pytest.approx((0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5))
    assert through.places == (0, 1, 2, 0, 1, 2, 0, 1, 2, 0)
    assert through.bars() == [0, 3, 6, 9]


def test_a_first_beat_just_after_the_start_is_the_start():
    assert Beats((0.1, 0.6, 1.1), (0, 1, 0), 2).through(1.0).seconds == (0.0, 0.6, 1.1)


def test_a_beat_is_right_near_where_it_falls_and_once():
    assert score_beats([1.0, 2.0], [1.05, 1.06]) == 0.5
    assert score_beats([1.0, 2.0], [1.1, 2.1]) == 0
    assert score_beats([], []) == 0


@pytest.mark.parametrize("step", [0.25, 1 / 3, 0.5, 1.0])
def test_a_pulse_is_right_as_fast_or_twice_or_half_as(step):
    written = [n * 0.5 for n in range(21)]
    assert score_pulse(written, [n * step for n in range(int(10 / step) + 1)]) > (0.95 if step != 1 / 3 else 0.3)


def test_a_midi_file_that_says_no_tempo_or_time_has_four_beats_a_bar_at_120(tmp_path):
    file = midi.MidiFile()
    file.ticksPerQuarterNote = 480
    track = midi.MidiTrack(0)
    for ticks, kind in ((0, midi.ChannelVoiceMessages.NOTE_ON), (480 * 5, midi.ChannelVoiceMessages.NOTE_OFF)):
        track.events.append(midi.DeltaTime(track, time=ticks))
        event = midi.MidiEvent(track, type=kind, channel=1)
        event.pitch, event.velocity = 60, 90
        track.events.append(event)
    track.events.append(midi.DeltaTime(track, time=0))
    track.events.append(midi.MidiEvent(track, type=midi.MetaEvents.END_OF_TRACK))
    track.events[-1].data = b""
    file.tracks = [track]
    file.open(str(tmp_path / "plain.mid"), "wb")
    file.write()
    file.close()
    ruled = read_beats(tmp_path / "plain.mid")
    assert ruled.beats == pytest.approx([0, 0.5, 1, 1.5, 2, 2.5])
    assert ruled.bars == pytest.approx([0, 2])
    assert read_midi(tmp_path / "plain.mid") == [Played(0.0, 2.5, 60)]
