"""Basic Pitch's ear, in place of joe's own."""

import subprocess
import sys

import numpy as np
import pytest

from Modules import Ears
from Modules.Ears import BASIC_PITCH, JOE
from Modules.Transcribe import listen

RATE = 22050


def sounded(*pitches, seconds=0.5):
    """Each pitch in turn, on something like a piano."""
    at = np.arange(int(seconds * RATE)) / RATE
    return np.concatenate([0.2 * np.exp(-3 * at) * np.minimum(1, at / 0.005) * sum(
        np.sin(2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * n * at) / n for n in (1, 2, 3, 4)) for pitch in pitches])


def test_basic_pitch_hears_a_tune_and_joe_finds_its_beats():
    line = [60, 62, 64, 65, 67, 69, 71, 72] * 2
    music = listen(sounded(*line), RATE, ear=BASIC_PITCH)
    begun = [(round(note.start / 0.5), note.pitch) for note in music.notes if note.end - note.start > 0.2]
    assert set(enumerate(line)) <= set(begun)
    assert music.beats.seconds and music.key.sharps == 0
    assert all(1 <= note.velocity <= 127 for note in music.notes)


def test_silence_has_no_notes():
    assert listen(np.zeros(RATE * 3), RATE, ear=BASIC_PITCH).notes == ()


def test_joe_listens_by_its_own_ear_unless_told(monkeypatch):
    monkeypatch.delenv("JOE_EAR", raising=False)
    assert Ears.usual() == JOE and Ears.problems() == []
    samples = sounded(60, 64, 67)
    assert listen(samples, RATE) == listen(samples, RATE, ear=JOE)
    monkeypatch.setenv("JOE_EAR", BASIC_PITCH)
    assert listen(samples, RATE) == listen(samples, RATE, ear=BASIC_PITCH) and Ears.problems() == []


def test_an_ear_joe_has_not_is_said(monkeypatch):
    monkeypatch.setenv("JOE_EAR", "tin")
    assert Ears.problems() == ["JOE_EAR='tin' is not one of joe, basic-pitch"] and Ears.usual() == JOE
    with pytest.raises(ValueError, match="tin"):
        listen(sounded(60), RATE, ear="tin")


def test_joe_s_own_ear_loads_no_model():
    """Whoever never asks for Basic Pitch does not wait for it."""
    script = ("import sys, numpy as np; from Modules.Transcribe import listen; listen(np.random.rand(22050), 22050); "
              "print([name for name in ('basic_pitch', 'onnxruntime') if name in sys.modules])")
    said = subprocess.run([sys.executable, "-W", "ignore", "-c", script], capture_output=True, text=True, check=True)
    assert said.stdout.strip() == "[]"
