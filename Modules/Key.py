"""The key a recording is in, by how much of each pitch class it sounds."""

from dataclasses import dataclass

import numpy as np

# How much of each degree of the scale, from the tonic up in semitones, music
# in a major and in a minor key has (Albrecht and Shanahan, 2013).
MAJOR = np.array([0.238, 0.006, 0.111, 0.006, 0.137, 0.094, 0.016, 0.214, 0.009, 0.080, 0.008, 0.081])
MINOR = np.array([0.220, 0.006, 0.104, 0.123, 0.019, 0.103, 0.012, 0.214, 0.062, 0.022, 0.061, 0.052])


@dataclass(frozen=True)
class Key:
    """The sharps of a key's signature, or its flats under nought, and whether it is minor."""

    sharps: int = 0
    minor: bool = False


def find_key(notes: list) -> Key:
    """The key of some notes, which have a start, an end and a pitch."""
    sounds = np.zeros(12)
    for note in notes:
        sounds[note.pitch % 12] += min(note.end - note.start, 1.0)
    if not sounds.any():
        return Key()
    likeness = {(tonic, minor): np.corrcoef(np.roll(degrees, tonic), sounds)[0, 1]
                for minor, degrees in ((False, MAJOR), (True, MINOR)) for tonic in range(12)}
    tonic, minor = max(likeness, key=likeness.get)
    # Each fifth up from C, or for a minor key from A, is a sharp more.
    sharps = (tonic - 9 * minor) * 7 % 12
    return Key(sharps - 12 if sharps > 6 else sharps, minor)
