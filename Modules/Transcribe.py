"""Which pitches a recording sounds, when, and how loud: signal processing, with
nothing trained.

1. The recording's spectrum, three bins to a semitone, its channels summed in
   power (`spectrum`).
2. That spectrum explained as a sum of harmonic series, one per pitch, which
   says how much of each pitch sounds in each frame (`pitch_levels`).
3. A note begins where a pitch's level rises and the evidence for it, counted
   in decibels, is enough (`evidence`, `find_notes`).

`transcribe` does all three, and is all a caller needs.
"""

from dataclasses import dataclass

import librosa
import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d, uniform_filter1d

# The spectrum: 100 semitones from A0, three bins to each, 43 frames a second.
RATE = 22050
HOP = 512
FRAMES_PER_SECOND = RATE / HOP
BINS_PER_OCTAVE = 36
LOWEST_BIN_HZ = librosa.midi_to_hz(21)
BINS = 300
# A bin's bandwidth as a share of its frequency, as librosa's constant-Q has it.
BANDWIDTH = (2 ** (2 / BINS_PER_OCTAVE) - 1) / (2 ** (2 / BINS_PER_OCTAVE) + 1)
SILENCE = 1e-3  # the loudest bin's amplitude, -60 dB of full scale, below which nothing sounds

# The pitches looked for, C1 to G7, as MIDI numbers.
LOWEST, HIGHEST = 24, 103
PITCHES = np.arange(LOWEST, HIGHEST + 1)

PARTIALS = 40  # in a pitch's harmonic series, as many as the spectrum holds
ROLL_OFF = 1.1  # the n-th partial's amplitude is n ** -ROLL_OFF
DIVERGENCE = 0.5  # the beta-divergence minimised, between Itakura-Saito's 0 and Kullback-Leibler's 1
ITERATIONS = 60
BLOCK = 4096  # frames decomposed at a time; each frame's answer is its own

# What begins a note. Levels and evidence are in decibels.
RISE_FRAMES = 4  # a rise is measured from this many frames before to as many after
RISE_LEAST = 1.5
ATTACK_FRAMES = 7  # a note's level is its loudest in its first 160 ms
FLOOR = -38.0  # nothing quieter than this, under the passage it is in
ENOUGH = -12.0  # the evidence a note needs
SPLASH = 12.0  # a note this far under the semitone beside it is that one's attack
OVERTONE = 20.0  # and this far under the pitch an octave below, that one's second partial
AGAIN = 4.0  # the rise that starts a sounding pitch again
AGAIN_FRAMES = 4  # and how long after it began
FALL = 14.0  # a note ends this far under its level
ONSET = 6.0  # a note's start is where its pitch comes within this of its level


@dataclass(frozen=True)
class Heard:
    """One note: seconds from the recording's start, a MIDI pitch, a MIDI velocity."""

    start: float
    end: float
    pitch: int
    velocity: int


def transcribe(audio: np.ndarray, rate: float, shortest: float = 0.1) -> list[Heard]:
    """The notes in `audio`, samples or channels of them, lasting at least
    `shortest` seconds, in the order they begin."""
    channels = np.atleast_2d(audio).astype(np.float32)
    if rate != RATE:
        channels = librosa.resample(channels, orig_sr=rate, target_sr=RATE)
    if channels.shape[1] < HOP:
        return []
    shown = spectrum(channels)
    if shown.max() < SILENCE:
        return []
    return find_notes(pitch_levels(shown), shown, shortest)


def spectrum(channels: np.ndarray) -> np.ndarray:
    """Amplitude by bin and frame. Channels add in power: what is out of phase
    between them, as the sides of an orchestra are, is not lost."""
    power = sum(np.abs(librosa.cqt(channel, sr=RATE, hop_length=HOP, fmin=LOWEST_BIN_HZ,
                                   n_bins=BINS, bins_per_octave=BINS_PER_OCTAVE)) ** 2
                for channel in channels)
    # librosa scales each bin by the root of its window's length; undone, a
    # partial measures the same whatever its pitch.
    return (2 * np.sqrt(power / len(channels)) / np.sqrt(_window_lengths())[:, None]).astype(np.float32)


def _bin_hz() -> np.ndarray:
    return LOWEST_BIN_HZ * 2 ** (np.arange(BINS) / BINS_PER_OCTAVE)


def _window_lengths() -> np.ndarray:
    """In samples, by bin."""
    return RATE / (_bin_hz() * BANDWIDTH)


def harmonic_series() -> np.ndarray:
    """The spectrum of each pitch alone, as a column of unit length: its
    partials, each as a Hann window shows a steady sine."""
    columns = []
    for pitch in PITCHES:
        partials = librosa.midi_to_hz(pitch) * np.arange(1, PARTIALS + 1)
        partials = partials[partials < 0.85 * RATE / 2]
        off = (partials[:, None] - _bin_hz()) * _window_lengths() / RATE
        with np.errstate(divide="ignore", invalid="ignore"):
            seen = np.abs(np.where(np.isclose(np.abs(off), 1), 0.5, np.sinc(off) / (1 - off ** 2)))
        strengths = np.arange(1, len(partials) + 1) ** -ROLL_OFF
        columns.append(np.sqrt(((strengths[:, None] * seen) ** 2).sum(axis=0)))
    series = np.array(columns, dtype=np.float32).T
    return series / np.linalg.norm(series, axis=0)


def pitch_levels(shown: np.ndarray) -> np.ndarray:
    """How much of each pitch sounds in each frame: the non-negative mixture of
    harmonic series nearest the spectrum, by multiplicative updates."""
    series = harmonic_series()
    least = np.float32(1e-7 * shown.max())
    blocks = []
    for first in range(0, shown.shape[1], BLOCK):
        target = shown[:, first:first + BLOCK] + least
        levels = series.T @ target
        for _ in range(ITERATIONS):
            mixture = series @ levels + least
            levels *= (series.T @ (mixture ** np.float32(DIVERGENCE - 2) * target)
                       / (series.T @ mixture ** np.float32(DIVERGENCE - 1)))
            np.maximum(levels, 1e-12, out=levels)
        blocks.append(levels)
    return np.hstack(blocks)


def _decibels(amplitude: np.ndarray) -> np.ndarray:
    return 20 * np.log10(amplitude + 1e-5)


def _attack(levels: np.ndarray) -> np.ndarray:
    """The loudest from each frame to `ATTACK_FRAMES` on."""
    return maximum_filter1d(levels, ATTACK_FRAMES, axis=1, origin=-(ATTACK_FRAMES // 2))


def _rise(levels: np.ndarray, frames: int) -> np.ndarray:
    """From `frames` before each frame to `frames` after it."""
    padded = np.pad(levels, ((0, 0), (frames, frames)), mode="edge")
    return padded[:, 2 * frames:] - padded[:, :-2 * frames]


def _shifted(levels: np.ndarray, semitones: int) -> np.ndarray:
    """At each pitch, the level of the one `semitones` away."""
    moved = np.full_like(levels, -60.0)
    if semitones > 0:
        moved[:-semitones] = levels[semitones:]
    else:
        moved[-semitones:] = levels[:semitones]
    return moved


def _partial_contrast(shown: np.ndarray, partial: int) -> np.ndarray:
    """How far each pitch's `partial` stands over the spectrum four bins
    either side of it, from -10 to 30 dB."""
    spectrum_db = _decibels(shown / np.percentile(shown, 99))
    bins = np.round(np.log2(librosa.midi_to_hz(PITCHES) * partial / LOWEST_BIN_HZ) * BINS_PER_OCTAVE).astype(int)
    held = (bins >= 4) & (bins < BINS - 5)
    at = bins[held]
    contrast = np.zeros((len(PITCHES), shown.shape[1]))
    peak = np.maximum(np.maximum(spectrum_db[at - 1], spectrum_db[at]), spectrum_db[at + 1])
    contrast[held] = _attack(peak - (spectrum_db[at - 4] + spectrum_db[at + 4]) / 2)
    return np.clip(contrast, -10, 30)


def evidence(levels: np.ndarray, attack: np.ndarray, shown: np.ndarray) -> np.ndarray:
    """What says a note begins at each pitch and frame, in decibels: its own
    level, and what is usual of a note.

    The weights are constants, set on two of the pieces `evaluation` scores.
    """
    # A note is a sudden thing.
    sudden = np.minimum(maximum_filter1d(_rise(levels, 2), 3, axis=1, origin=-1), 20)
    # It has partials: its second and third stand out of the spectrum.
    partials = 0.55 * _partial_contrast(shown, 2) + 0.45 * _partial_contrast(shown, 3)
    # Its octave sounds with it, and it is louder than the semitones beside it.
    octave = _shifted(attack, 12) - attack
    beside = np.maximum(_shifted(attack, 1), _shifted(attack, -1)) - attack
    # It belongs to the harmony: its pitch class is strong over these eight seconds.
    amplitude = 10 ** (levels / 20)
    classes = np.array([amplitude[(PITCHES % 12) == c].sum(axis=0) for c in range(12)])
    classes = uniform_filter1d(classes, int(8 * FRAMES_PER_SECOND), axis=1)
    harmony = np.log(classes / (classes.mean(axis=0) + 1e-9) + 0.01)[PITCHES % 12]
    # Most music is near the middle of the keyboard.
    octaves_out = ((PITCHES - 62) / 12)[:, None]
    return (attack + 0.5 * sudden + 0.6 * partials + 0.1 * octave - 0.15 * beside
            + 4.0 * harmony - 2.8 * octaves_out ** 2)


def find_notes(levels: np.ndarray, shown: np.ndarray, shortest: float) -> list[Heard]:
    """The notes in the pitches' levels."""
    levels = gaussian_filter1d(levels, 1, axis=1)
    loudest = levels.max(axis=0)
    loud = np.percentile(loudest, 95)
    # Decibels under the passage: the loudest within two seconds, and partly
    # the loudest of the recording.
    passage = maximum_filter1d(uniform_filter1d(loudest, 5), int(4 * FRAMES_PER_SECOND))
    under = _decibels(levels / (loud ** 0.4 * np.maximum(passage, loud * 1e-3) ** 0.6))
    attack = _attack(under)
    rise = _rise(under, RISE_FRAMES)
    begins = ((rise == maximum_filter1d(rise, 5, axis=1)) & (rise > RISE_LEAST) & (attack > FLOOR)
              & (evidence(under, attack, shown) > ENOUGH)
              & (np.maximum(_shifted(attack, 1), _shifted(attack, -1)) - attack < SPLASH)
              & (_shifted(attack, -12) - attack < OVERTONE))

    notes = []
    frames = levels.shape[1]
    for row, pitch in enumerate(PITCHES):
        for first, last in _spans(under[row], attack[row], rise[row], np.flatnonzero(begins[row])):
            start = _onset(under[row], first, attack[row, first] - ONSET)
            if (last - start) / FRAMES_PER_SECOND < shortest:
                continue
            peak = levels[row, first:min(first + ATTACK_FRAMES, frames)].max()
            # A third of the decibels a synthesizer gives a velocity, so a
            # quiet line under a loud one is still heard.
            velocity = int(np.clip(round(100 * (peak / loud) ** (1 / 3)), 20, 127))
            notes.append(Heard(start / FRAMES_PER_SECOND, last / FRAMES_PER_SECOND, int(pitch), velocity))
    return sorted(notes, key=lambda note: (note.start, note.pitch))


def _spans(under: np.ndarray, attack: np.ndarray, rise: np.ndarray, begins: np.ndarray):
    """One pitch's notes, as the frames each begins and ends at."""
    sounding = None
    for frame in begins:
        if sounding:
            began, ends = sounding
            if frame < ends and (rise[frame] < AGAIN or frame - began < AGAIN_FRAMES):
                continue
            yield began, min(ends, frame)
        after = min(frame + RISE_FRAMES, len(under))
        fallen = np.flatnonzero(under[after:] < attack[frame] - FALL)
        sounding = frame, after + (fallen[0] if len(fallen) else len(under) - after)
    if sounding:
        yield sounding


def _onset(under: np.ndarray, frame: int, level: float) -> float:
    """Where a pitch beginning about `frame` reaches `level`, between frames."""
    at = max(0, frame - 3)
    while at < min(frame + ATTACK_FRAMES, len(under) - 1) and under[at] < level:
        at += 1
    if at > 0 and under[at - 1] < level <= under[at]:
        return at - 1 + (level - under[at - 1]) / (under[at] - under[at - 1])
    return float(at)
