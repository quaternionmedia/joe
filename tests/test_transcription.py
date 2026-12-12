"""The notes the pipeline writes are the notes that were played."""

import io
import os

import numpy as np
import pytest
import soundfile
from music21 import converter, midi

from Modules.Scoring import read_midi
from Modules.Audio import Audio
from Modules.Family import synthesize
from Modules.MIDI import MIDI
from Modules.Spectrum import RATE, spectrum, tuning
from Modules.Transcribe import Heard, Music, listen, transcribe


def played(*pitches: int, seconds: float = 0.5) -> tuple[np.ndarray, int]:
    """Notes one after another, as a hub's take is synthesized."""
    return soundfile.read(io.BytesIO(synthesize(list(pitches), seconds)))


@pytest.fixture
def heard(tmp_path):
    """The notes of the `.mid` the pipeline writes for some samples."""

    def run(samples, rate):
        recording = tmp_path / "take.wav"
        soundfile.write(recording, samples, rate)
        there = str(tmp_path) + os.sep
        audio = Audio("take", str(recording), there, there, there, 0.1)
        return read_midi(audio.chromas["Raw"].midi.file_path)

    return run


def test_a_scale_comes_out_as_its_notes_when_they_were_played(heard):
    scale = [60, 62, 64, 65, 67]
    notes = heard(*played(*scale))
    assert [note.pitch for note in notes] == scale
    assert [note.start for note in notes] == pytest.approx([0.0, 0.5, 1.0, 1.5, 2.0], abs=0.1)


def test_a_run_writes_sheet_music_too(heard, tmp_path):
    heard(*played(60, 62, 64, 65))
    sheet = converter.parse(tmp_path / "take_r.musicxml")
    assert [note.pitch.midi for note in sheet.parts[0].flatten().stripTies().notes] == [60, 62, 64, 65]


def test_a_chord_comes_out_whole(heard):
    voices = [played(pitch, seconds=1.0) for pitch in (60, 64, 67)]
    notes = heard(sum(samples for samples, _ in voices) / 3, voices[0][1])
    assert sorted(note.pitch for note in notes) == [60, 64, 67]


@pytest.mark.parametrize("pitch", [36, 48, 84, 96])
def test_low_notes_and_high_ones_are_heard(heard, pitch):
    assert [note.pitch for note in heard(*played(pitch, seconds=1.0))] == [pitch]


@pytest.mark.parametrize("pitch", [100, 104, 108])
def test_the_top_of_a_piano_is_heard_though_it_dies_away_at_once(pitch):
    """Up to its last key, C8, each at its own pitch and not an octave under it."""
    rate = 44100
    at = np.arange(int(0.8 * rate)) / rate
    hertz = 440 * 2 ** ((pitch - 69) / 12)
    string = (np.sin(2 * np.pi * hertz * at) + np.sin(4 * np.pi * hertz * at) / 2) * 10 ** (-3 * at / 0.3)
    samples = np.concatenate([np.zeros(rate // 2), 0.4 * string]).astype(np.float32)
    assert [(note.pitch, round(note.start, 1)) for note in transcribe(samples, rate)] == [(pitch, 0.5)]


def test_concert_a_is_concert_a(heard):
    assert [note.pitch for note in heard(*played(69, seconds=1.0))] == [69]


def test_what_is_out_of_phase_between_the_channels_is_heard():
    """Summed to one channel it would cancel."""
    samples, rate = played(69, seconds=1.0)
    assert [note.pitch for note in transcribe(np.array([samples, -samples]), rate)] == [69]


def test_a_louder_note_has_the_greater_velocity():
    samples, rate = played(60, 67, seconds=1.0)
    samples[:rate] *= 0.2
    quiet, loud = transcribe(samples, rate)
    assert (quiet.pitch, loud.pitch) == (60, 67)
    assert quiet.velocity < loud.velocity - 20


def tones(*pitches: float, partials=(1, 0.5, 0.33, 0.25), seconds: float = 0.5) -> np.ndarray:
    """Notes one after another, at pitches that may lie between two, their
    partials as strong as given."""
    at = np.arange(int(seconds * RATE)) / RATE
    edges = np.minimum(1.0, np.minimum(at / 0.01, (seconds - at) / 0.05))
    return np.concatenate([0.1 * edges * sum(strength * np.sin(2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * n * at)
                                             for n, strength in enumerate(partials, start=1)) for pitch in pitches])


@pytest.mark.parametrize("sharp", [-0.4, -0.2, 0.0, 0.3])
def test_players_who_tune_sharp_or_flat_are_heard_at_the_pitch_they_mean(sharp):
    line = [60, 64, 67, 71, 72, 69, 65]
    samples = tones(*(pitch + sharp for pitch in line))
    assert tuning(spectrum(samples[None].astype(np.float32))) == pytest.approx(sharp, abs=0.08)
    assert [note.pitch for note in transcribe(samples, RATE)] == line


def test_an_instrument_whose_odd_partials_are_strong_is_not_heard_as_two():
    """As a clarinet's are: the twelfth over each note as loud as the note."""
    line = [60, 62, 64, 65, 67, 69, 71, 72]
    heard = transcribe(tones(*line, partials=(1, 0.2, 1, 0.1, 0.5)), RATE)
    assert [note.pitch for note in heard] == line


def test_a_note_the_recording_begins_on_is_heard():
    pitches = [60, 64, 67, 72]
    at = np.arange(int(0.5 * RATE)) / RATE
    struck = [0.2 * np.exp(-2 * at) * sum(np.sin(2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * n * at) / n
                                          for n in (1, 2, 3)) for pitch in pitches]
    notes = transcribe(np.concatenate(struck), RATE)
    assert [note.pitch for note in notes if note.start < 0.5 + 0.1][:2] == pitches[:2]
    assert notes[0].start == 0


def test_what_is_heard_so_far_is_told_and_changes_nothing(monkeypatch):
    """A block of the recording at a time, its notes as far as it is heard,
    then all of them; and the music is what it is when no one is told."""
    monkeypatch.setattr("Modules.Transcribe.BLOCK", 400)  # frames: some nine seconds
    samples, rate = played(*[60, 64, 67, 72] * 12, seconds=0.5)
    told = []
    music = listen(samples, rate, tell=lambda step, through=None, notes=(): told.append((step, through, list(notes))))
    assert music == listen(samples, rate) and len(music.notes) == 48

    steps = [step for step, _, _ in told]
    assert sorted(set(steps), key=steps.index) == ["spectrum", "pitches", "sections", "beats"]
    heard = [(through, notes) for step, through, notes in told if step == "pitches" and through is not None]
    assert len(heard) == 3 and [through for through, _ in heard] == sorted(through for through, _ in heard)
    assert heard[-1][0] == pytest.approx(24)
    for (through, notes), (_, more) in zip(heard, heard[1:]):
        assert notes and more[:len(notes)] == notes and max(note.start for note in notes) < through
    assert [(note.pitch, round(note.start, 1)) for note in heard[-1][1]] == [
        (note.pitch, round(note.start, 1)) for note in music.notes]
    assert told[-1] == ("beats", pytest.approx(24), list(music.notes))


def test_a_recording_that_falls_silent_is_heard_so_far_all_the_same(monkeypatch):
    monkeypatch.setattr("Modules.Transcribe.BLOCK", 400)
    samples, rate = played(60, 64, 67, 72, seconds=0.5)
    samples = np.concatenate([samples, np.zeros(20 * rate), samples])
    told = []
    music = listen(samples, rate, tell=lambda step, through=None, notes=(): told.append(len(notes)))
    assert [note.pitch for note in music.notes] == [60, 64, 67, 72] * 2 and told[-1] == 8 and 4 in told


def test_the_hiss_left_when_the_music_has_stopped_is_not_notes():
    """As a recording ends, or before it begins: what is left is far under
    the music, and is loud only beside the silence about it."""
    samples, rate = played(60, 64, 67, 72, seconds=0.5)
    hiss = 1e-4 * np.random.default_rng(1).standard_normal(4 * rate)
    assert [note.pitch for note in listen(np.concatenate([samples, hiss]), rate).notes] == [60, 64, 67, 72]
    between = listen(np.concatenate([hiss, samples, hiss]), rate).notes
    assert {60, 64, 67, 72} <= {note.pitch for note in between}
    assert all(3.9 < note.start < 6 for note in between)


def test_a_pitch_struck_again_begins_where_it_is_struck():
    """And no sooner: the note before it, of that pitch, sounds until then."""
    at = np.arange(int(1.5 * RATE)) / RATE
    struck = 0.1 * np.minimum(1.0, np.minimum(at / 0.01, (1.5 - at) / 0.05)) * np.exp(-0.5 * at) * sum(
        np.sin(2 * np.pi * 440 * 2 ** ((60 - 69) / 12) * n * at) / n for n in (1, 2, 3, 4))
    samples = np.zeros(int(2.5 * RATE))
    for second in (0.3, 0.9):
        samples[int(second * RATE):int(second * RATE) + len(struck)] += struck
    first, again = transcribe(samples, RATE)
    assert first.pitch == again.pitch == 60
    assert first.end <= again.start == pytest.approx(0.9, abs=0.025)


def test_a_recording_is_heard_the_same_each_time():
    samples = sum(tones(*line) for line in ([60, 62, 64, 65], [67, 67, 69, 69]))
    assert transcribe(samples, RATE) == transcribe(samples, RATE)


@pytest.mark.parametrize("samples", [np.zeros(22050), np.zeros((2, 22050)), np.zeros(0), np.zeros(10)])
def test_silence_has_no_notes(samples):
    assert transcribe(samples, 22050) == []


def test_a_note_shorter_than_the_shortest_is_left_out():
    samples, rate = played(69, seconds=1.0)
    assert transcribe(samples, rate, shortest=2.0) == []


def test_the_midi_file_says_what_was_heard(tmp_path):
    """In seconds, with its velocities; a pitch that ends as it begins again
    is two notes."""
    heard = [Heard(0.25, 1.0, 60, 90), Heard(1.0, 1.5, 60, 40), Heard(1.0, 2.0, 67, 100)]
    MIDI(str(tmp_path / "three.mid"), Music(tuple(heard))).write()

    notes = read_midi(tmp_path / "three.mid")
    assert [note.pitch for note in notes] == [60, 60, 67]
    assert [note.start for note in notes] == pytest.approx([0.25, 1.0, 1.0], abs=0.001)
    assert [note.end for note in notes] == pytest.approx([1.0, 1.5, 2.0], abs=0.001)

    file = midi.MidiFile()
    file.open(str(tmp_path / "three.mid"))
    file.read()
    file.close()
    begun = [event for track in file.tracks for event in track.events if event.isNoteOn()]
    assert [event.velocity for event in begun] == [90, 40, 100]


def test_the_notes_are_kept_by_pitch_in_seconds():
    heard = [Heard(0.25, 1.0, 60, 90), Heard(0.5, 2.0, 67, 100), Heard(1.0, 1.5, 60, 40)]
    kept = MIDI("unwritten.mid", Music(tuple(heard))).notes
    assert [(note.pitch, note.note, note.start_dur) for note in kept] == [
        (60, "C4", [[0.25, 0.75], [1.0, 0.5]]), (67, "G4", [[0.5, 1.5]])]
