"""A recording's spectrum as joe's transcription reads it: constant-Q, three bins
to a semitone."""

import librosa
import numpy as np

# 100 semitones from A0, three bins to each, 43 frames a second.
RATE = 22050
HOP = 512
FRAMES_PER_SECOND = RATE / HOP
BINS_PER_OCTAVE = 36
LOWEST_BIN_HZ = librosa.midi_to_hz(21)
BINS = 300
# A bin's bandwidth as a share of its frequency, as librosa's constant-Q has it.
BANDWIDTH = (2 ** (2 / BINS_PER_OCTAVE) - 1) / (2 ** (2 / BINS_PER_OCTAVE) + 1)


def spectrum(channels: np.ndarray) -> np.ndarray:
    """Amplitude by bin and frame. Channels add in power: what is out of phase
    between them, as the sides of an orchestra are, is not lost."""
    power = sum(np.abs(librosa.cqt(channel, sr=RATE, hop_length=HOP, fmin=LOWEST_BIN_HZ,
                                   n_bins=BINS, bins_per_octave=BINS_PER_OCTAVE)) ** 2
                for channel in channels)
    # librosa scales each bin by the root of its window's length; undone, a
    # partial measures the same whatever its pitch.
    return (2 * np.sqrt(power / len(channels)) / np.sqrt(window_lengths())[:, None]).astype(np.float32)


def bin_hz() -> np.ndarray:
    return LOWEST_BIN_HZ * 2 ** (np.arange(BINS) / BINS_PER_OCTAVE)


def window_lengths() -> np.ndarray:
    """In samples, by bin."""
    return RATE / (bin_hz() * BANDWIDTH)


def bin_of(hz: np.ndarray) -> np.ndarray:
    """The bin nearest a frequency, which may be past the last."""
    return np.round(np.log2(hz / LOWEST_BIN_HZ) * BINS_PER_OCTAVE).astype(int)


def decibels(amplitude: np.ndarray) -> np.ndarray:
    return 20 * np.log10(amplitude + 1e-5)
