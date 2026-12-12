"""A recording's spectrum as joe's transcription reads it: three bins to a
semitone, each heard through a window long enough to tell it from the next, or
a little shorter for the lowest, whose notes would begin too slowly."""

import librosa
import numpy as np

# 100 semitones from A0, three bins to each, 43 frames a second.
RATE = 22050
HOP = 512
FRAMES_PER_SECOND = RATE / HOP
BINS_PER_OCTAVE = 36
LOWEST_BIN_HZ = librosa.midi_to_hz(21)
BINS = 300
# A bin's bandwidth as a share of its frequency, as librosa's constant-Q has it, and what is added to every bin's.
BANDWIDTH = (2 ** (2 / BINS_PER_OCTAVE) - 1) / (2 ** (2 / BINS_PER_OCTAVE) + 1)
WIDER_HZ = 2.0


def spectrum(channels: np.ndarray, sharp: float = 0.0) -> np.ndarray:
    """Amplitude by bin and frame, of players tuned so many semitones sharp of
    concert pitch. Channels add in power: what is out of phase between them,
    as the sides of an orchestra are, is not lost."""
    power = sum(np.abs(librosa.vqt(channel, sr=RATE, hop_length=HOP, fmin=LOWEST_BIN_HZ * 2 ** (sharp / 12),
                                   n_bins=BINS, bins_per_octave=BINS_PER_OCTAVE, gamma=WIDER_HZ, tuning=0.0)) ** 2
                for channel in channels)
    # librosa scales each bin by the root of its window's length; undone, a
    # partial measures the same whatever its pitch.
    return (2 * np.sqrt(power / len(channels)) / np.sqrt(window_lengths())[:, None]).astype(np.float32)


def tuning(shown: np.ndarray) -> float:
    """How many semitones sharp of concert pitch the players of a spectrum are
    tuned, up to half of one either way: where its peaks fall between the
    semitones, in the middle of the keyboard."""
    level = np.log1p(1000 * shown / np.percentile(shown, 99.5))
    under, at, over = level[:-2], level[1:-1], level[2:]
    bins, frames = np.nonzero((at > under) & (at >= over) & (at > 1))
    middle = (bins >= 60) & (bins < 230)
    bins, frames = bins[middle], frames[middle]
    if not len(bins):
        return 0.0
    under, at, over = under[bins, frames], at[bins, frames], over[bins, frames]
    semitones = (bins + 1 + (under - over) / (2 * (under - 2 * at + over))) * 12 / BINS_PER_OCTAVE
    strength = np.sqrt(shown[bins + 1, frames])
    return float(np.angle((strength * np.exp(2j * np.pi * semitones)).sum()) / (2 * np.pi))


def bin_hz() -> np.ndarray:
    return LOWEST_BIN_HZ * 2 ** (np.arange(BINS) / BINS_PER_OCTAVE)


def window_lengths() -> np.ndarray:
    """In samples, by bin."""
    return RATE / (bin_hz() * BANDWIDTH + WIDER_HZ)


def bin_of(hz: np.ndarray) -> np.ndarray:
    """The bin nearest a frequency, which may be past the last."""
    return np.round(np.log2(hz / LOWEST_BIN_HZ) * BINS_PER_OCTAVE).astype(int)


def decibels(amplitude: np.ndarray) -> np.ndarray:
    return 20 * np.log10(amplitude + 1e-5)
