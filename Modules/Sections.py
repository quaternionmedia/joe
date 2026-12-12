"""Which section of an orchestra plays a note: the strings, the woodwinds or the
brass, judged by its tone.

What tells them apart is little, and each is a tendency. A woodwind's upper
partials are weak beside a violin's, the more so the higher it plays; low down,
a bassoon's or a clarinet's fundamental is. Brass is bright, keeps to the
middle of the keyboard, and plays when the orchestra is loud and many others
are playing. The strings are what is left, which in most music is most of it.

`sections` is all a caller needs.
"""

import librosa
import numpy as np
from scipy.ndimage import uniform_filter1d

from Modules.Spectrum import BINS, FRAMES_PER_SECOND, bin_of, decibels

SECTIONS = STRINGS, WOODWINDS, BRASS = "strings", "woodwinds", "brass"
# Whoever a recording may be said to be played by: joe itself hears sections alone.
PLAYERS = (*SECTIONS, "piano", "organ")

PARTIALS = np.arange(1, 8)  # of a note's, heard for its tone
SETTLED = 2  # frames into a note, past its attack, its tone is heard from
LONGEST = 20  # and for how many, of a long one
FAINTEST = -30.0  # decibels under a note's strongest partial, where hearing one stops

# A line of music stays in its section: notes this near are judged together.
TOGETHER_SECONDS = 0.3
TOGETHER_SEMITONES = 3.0

# A few players are all of one kind: where no more notes than this sound at
# once, they are the strings' unless they are this much more like another's.
FEW = 5.2
SURELY = 1.0


def sections(notes: list, shown: np.ndarray) -> list[str]:
    """The section playing each of `notes`, which have a start, an end and a
    pitch, in the spectrum they were found in."""
    if not notes:
        return []
    likely = _together(notes, _likelihood(notes, shown))
    if _sounding(notes).mean() < FEW:
        likely = np.broadcast_to(likely.mean(axis=0) - [0, SURELY, SURELY], likely.shape)
    return [SECTIONS[choice] for choice in likely.argmax(axis=1)]


def _likelihood(notes: list, shown: np.ndarray) -> np.ndarray:
    """How like each section each note is, by note and section: more is more
    like, and the strings are nought."""
    pitch = np.array([note.pitch for note in notes], dtype=float)
    tone = np.array([_tone(note, shown) for note in notes])
    fundamental, upper = tone[:, 0], tone[:, 2:].mean(axis=1)
    loudness = decibels(uniform_filter1d(np.sqrt((shown ** 2).sum(axis=0)), 9))
    loudness -= np.percentile(loudness, 98)
    loud = loudness[[_frames(note, shown)[0] for note in notes]]

    def points(excess: np.ndarray, least: float, most: float) -> np.ndarray:
        """One for every three decibels, within limits."""
        return np.clip(excess, least, most) / 3

    woodwinds = (points(-9 - upper, -8, 12)
                 + np.where(pitch < 67, points(-5 - fundamental, -5, 10), 0)
                 + 0.5 * (pitch - 67) / 12 - 0.5)
    # One player alone is as loud as the recording gets, and is not the brass.
    few = np.minimum(0, _sounding(notes) - 5)
    brass = (points(loud + 8, -10, 6) + 0.5 * points(upper + 8, -10, 8)
             - 2 * np.maximum(0, np.abs(pitch - 62) - 8) / 3 - 0.5 + few)
    return np.stack([np.zeros(len(notes)), woodwinds, brass], axis=1)


def _sounding(notes: list) -> np.ndarray:
    """How many of the notes sound as each begins, itself among them."""
    starts = np.sort([note.start for note in notes])
    ends = np.sort([note.end for note in notes])
    just_after = np.array([note.start for note in notes]) + 0.05
    return np.searchsorted(starts, just_after, side="right") - np.searchsorted(ends, just_after, side="right")


def _frames(note, shown: np.ndarray) -> tuple[int, int]:
    """The frames a note's tone is heard in, two at least."""
    last = shown.shape[1]
    first = min(int(note.start * FRAMES_PER_SECOND) + SETTLED, last - 2)
    return first, min(max(first + 2, int(note.end * FRAMES_PER_SECOND)), first + LONGEST, last)


def _tone(note, shown: np.ndarray) -> np.ndarray:
    """The note's partials, in decibels under the strongest: the first four,
    and the strongest of the next three."""
    first, last = _frames(note, shown)
    amplitude = np.zeros(len(PARTIALS))
    for index, at in enumerate(bin_of(librosa.midi_to_hz(note.pitch) * PARTIALS)):
        if at < BINS - 2:
            amplitude[index] = shown[max(at - 1, 0):at + 2, first:last].max(axis=0).mean()
    partials = np.maximum(decibels(amplitude / max(amplitude.max(), 1e-9)), FAINTEST)
    return np.append(partials[:4], partials[4:].max())


def _together(notes: list, likely: np.ndarray) -> np.ndarray:
    """Each note's likelihood, with that of the notes near it in time and pitch."""
    start = np.array([note.start for note in notes])
    pitch = np.array([note.pitch for note in notes], dtype=float)
    order = np.argsort(start)
    joined = np.empty_like(likely)
    for index in range(len(notes)):
        near = order[np.searchsorted(start, start[index] - 3 * TOGETHER_SECONDS, sorter=order):
                     np.searchsorted(start, start[index] + 3 * TOGETHER_SECONDS, sorter=order)]
        weight = np.exp(-((start[near] - start[index]) / TOGETHER_SECONDS) ** 2 / 2
                        - ((pitch[near] - pitch[index]) / TOGETHER_SEMITONES) ** 2 / 2)
        joined[index] = weight @ likely[near] / weight.sum()
    return joined
