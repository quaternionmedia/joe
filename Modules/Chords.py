"""The chords a recording goes through, by what sounds in each beat: signal
processing, with nothing trained.

1. How much of each pitch class sounds in each beat, and which is the lowest
   (`_sounding`).
2. How well each chord there may be explains that: what sounds is its notes,
   its notes sound, and its root is in the bass (`_fits`).
3. The run of chords that explains the beats best, a change costing something
   between them, and less where a bar begins (`_run`).

`find_chords` does all three, and is all a caller needs.
"""

from dataclasses import dataclass

import numpy as np

# Each kind of chord, as it is written after its root, and its semitones above it.
KINDS = {"": (0, 4, 7), "m": (0, 3, 7), "7": (0, 4, 7, 10), "maj7": (0, 4, 7, 11), "m7": (0, 3, 7, 10),
         "dim": (0, 3, 6), "dim7": (0, 3, 6, 9), "m7b5": (0, 3, 6, 10)}
CHORDS = [(root, kind) for kind in KINDS for root in range(12)]

# These were set on seven pieces of the When in Rome corpus, each performed by
# `Sound` and heard by joe, and hold about as well on seven others.
NOTE_LONGEST = 1.0  # seconds past which a note held says no more of a beat than one that long
IN_BASS = 0.1  # what a chord gains when its root is the lowest that sounds
MISSING = 0.6  # what it loses for each of its notes that is not heard, as a share of them
CHANGE, CHANGE_ON_BAR = 0.3, 0.1  # what it costs for the chord to change, and on the first beat of a bar
LEAST = 0.08  # of a beat something must sound in, for it to say anything of the chord


@dataclass(frozen=True)
class Chord:
    """A chord: its root's pitch class, its kind, one of `KINDS`, and the beat it begins on."""

    root: int
    kind: str
    beat: int


def find_chords(notes: list, seconds: list[float], places: list[int]) -> list[Chord]:
    """The chords of some notes, which have a start, an end and a pitch, on
    beats that begin at `seconds`, the last ending there, each at its place in
    its bar. Beats before anything sounds have none."""
    if len(seconds) < 2 or not notes:
        return []
    sounds, bass = _sounding(notes, np.asarray(seconds, dtype=float))
    heard = np.flatnonzero(sounds.any(axis=1))
    if not len(heard):
        return []
    first = int(heard[0])
    run = _run(_fits(sounds, bass)[first:], [place == 0 for place in places[first:len(seconds) - 1]])
    return [Chord(*CHORDS[one], first + at) for at, one in enumerate(run) if at == 0 or one != run[at - 1]]


def _sounding(notes: list, seconds: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Of each beat, how much of each pitch class sounds, as shares, and the
    lowest pitch class to sound, as a share of one."""
    beats = len(seconds) - 1
    sounds, bass = np.zeros((beats, 12)), np.zeros((beats, 12))
    lowest = np.full(beats, 128)
    for note in notes:
        since = max(int(np.searchsorted(seconds, note.start, side="right")) - 1, 0)
        for beat in range(since, beats):
            begins, ends = seconds[beat], seconds[beat + 1]
            if begins >= note.end:
                break
            lasts = min(note.end, ends) - max(note.start, begins)
            if lasts < LEAST * (ends - begins):
                continue
            sounds[beat, note.pitch % 12] += min(lasts, NOTE_LONGEST)
            if note.pitch < lowest[beat]:
                lowest[beat] = note.pitch
    for beat in np.flatnonzero(lowest < 128):
        bass[beat, lowest[beat] % 12] = 1.0
        sounds[beat] /= sounds[beat].sum()
    return sounds, bass


def _fits(sounds: np.ndarray, bass: np.ndarray) -> np.ndarray:
    """How well each chord explains each beat, by beat and chord. One that
    nothing sounds in is explained by all alike."""
    fits = np.zeros((len(sounds), len(CHORDS)))
    for place, (root, kind) in enumerate(CHORDS):
        tones = [(root + each) % 12 for each in KINDS[kind]]
        within = sounds[:, tones]
        missing = (within < LEAST).mean(axis=1)
        fits[:, place] = within.sum(axis=1) + IN_BASS * bass[:, root] - MISSING * missing
    fits[~sounds.any(axis=1)] = 0.0
    return fits


def _run(fits: np.ndarray, on_bar: list[bool]) -> list[int]:
    """The run of chords that fits best, a change costing what it does."""
    best, came = fits[0], np.empty(fits.shape, dtype=int)
    for beat in range(1, len(fits)):
        cost = CHANGE_ON_BAR if on_bar[beat] else CHANGE
        other = int(best.argmax())
        changes = best[other] - cost > best
        came[beat] = np.where(changes, other, np.arange(len(best)))
        best = np.where(changes, best[other] - cost, best) + fits[beat]
    run = [int(best.argmax())]
    for beat in range(len(fits) - 1, 0, -1):
        run.append(int(came[beat][run[-1]]))
    return run[::-1]
