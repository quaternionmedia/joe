"""The notes the pipeline writes are the notes that were played."""

import io
import os

import numpy as np
import pytest
import soundfile

from evaluation.score import read_midi
from Modules.Audio import Audio
from Modules.Family import synthesize

wrong_pitches = pytest.mark.xfail(strict=True, reason="the pipeline reads rows of the spectrum as pitches")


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
        audio = Audio("take", str(recording), there, there, there, [0.5, 0.4, 0.3, 0.2], 0.3, 0.1, 0.3)
        return read_midi(audio.chromas["Raw"].midi.file_path)

    return run


@wrong_pitches
def test_a_scale_comes_out_as_its_notes_when_they_were_played(heard):
    scale = [60, 62, 64, 65, 67]
    notes = heard(*played(*scale))
    assert [note.pitch for note in notes] == scale
    assert [note.start for note in notes] == pytest.approx([0.0, 0.5, 1.0, 1.5, 2.0], abs=0.1)


@wrong_pitches
def test_a_chord_comes_out_whole(heard):
    voices = [played(pitch, seconds=1.0) for pitch in (60, 64, 67)]
    assert [note.pitch for note in heard(sum(samples for samples, _ in voices) / 3, voices[0][1])] == [60, 64, 67]


@wrong_pitches
@pytest.mark.parametrize("pitch", [36, 48, 84, 96])
def test_low_notes_and_high_ones_are_heard(heard, pitch):
    assert [note.pitch for note in heard(*played(pitch, seconds=1.0))] == [pitch]


@wrong_pitches
def test_concert_a_is_concert_a(heard):
    assert [note.pitch for note in heard(*played(69, seconds=1.0))] == [69]
