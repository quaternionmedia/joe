"""When each note of a score falls in a recording of it.

    uv run python -m evaluation.align bach-organ

Lines up the pieces named, or every one that has no published timing, and
keeps what it finds in `evaluation/timings/`. The score is heard as the pitch
classes it sounds and begins, frame by frame, and so is the recording; dynamic
time warping finds the way through both that keeps them most alike. Each
moment of the score then settles where its own pitches are heard to begin, as
near as a steady tempo lets it.
"""

import csv
import sys
from pathlib import Path

import librosa
import numpy as np
from scipy.ndimage import gaussian_filter1d, uniform_filter1d

from evaluation.piece import TIMINGS, Piece, sounded
from Modules.Spectrum import bin_of, decibels, spectrum

RATE, HOP = 22050, 512
FRAMES_PER_SECOND = RATE / HOP
SECONDS = 70.0  # lined up, of a recording: what is scored, and some over
LOWEST, PITCHES = 28, 80  # the pitches listened to: a double bass's low E, and up
OVERTONES = ((0, 1.0), (12, 0.5), (19, 0.25), (24, 0.2), (28, 0.1))  # a note's, in semitones, and their strength

ONSETS_WEIGH = 0.5  # beside what is sounding
# The ways on from a frame of each, in (score, recording) frames, what each
# weighs, and what it costs to wait in one while the other goes on.
STEPS = np.array([[1, 1], [1, 2], [2, 1], [0, 1], [1, 0]])
WEIGHTS = np.array([1.5, 2.2, 2.2, 1.0, 1.0])
WAITING = np.array([0.0, 0.0, 0.0, 0.3, 0.3])

# How each moment settles, about where the warping puts it.
TIMES = 2  # that they all do
REACH = 12  # frames either way
TEMPO_SECONDS = 6.0  # of music that say how fast it goes
STEADY = 0.2  # what a gap costs that is out by as much as it may well be
PULL = 4.0  # what it costs to be a second from where it was, squared
LATE = 0.018  # seconds after a level begins to rise that its note does


def align(piece: Piece) -> list[tuple[float, float]]:
    """The piece's quarter notes and the seconds they fall at, in step."""
    channels, _ = librosa.load(piece.audio, sr=RATE, mono=False, duration=SECONDS)
    channels = np.atleast_2d(channels)
    samples = librosa.to_mono(channels)
    notes = [note for part in piece.music().parts for note in sounded(part)]
    longest = min(max(begins for begins, _, _ in notes) + 2, 1.5 * len(samples) / RATE / piece.pace)
    score, score_begins = _of_score(notes, piece.pace, longest)
    heard, heard_begins = _of_recording(samples)
    begins_apart = np.sqrt(np.maximum(0, (score_begins ** 2).sum(0)[:, None] + (heard_begins ** 2).sum(0)[None]
                                      - 2 * score_begins.T @ heard_begins))
    apart = 1 - score.T @ heard + ONSETS_WEIGH * begins_apart
    total, came = librosa.sequence.dtw(C=apart, step_sizes_sigma=STEPS, weights_mul=WEIGHTS, weights_add=WAITING,
                                       backtrack=False, return_steps=True)
    # The recording's end is somewhere in the score: where it costs least a frame.
    each = total[:, -1] / (np.arange(total.shape[0]) + total.shape[1])
    soonest = min(int(0.6 * total.shape[1]), len(each) - 2)
    frame, second = soonest + int(np.argmin(each[soonest:])), total.shape[1] - 1

    # librosa puts its own three steps before those it is given.
    ways = np.vstack([[[1, 1], [0, 1], [1, 0]], STEPS])
    path = [(frame, second)]
    while frame or second:
        back = ways[came[frame, second]] if frame and second else (min(frame, 1), min(second, 1))
        frame, second = frame - back[0], second - back[1]
        path.append((frame, second))
    reached: dict[int, int] = {}
    for frame, second in reversed(path):
        reached.setdefault(int(frame), int(second))

    frames, times = np.array(list(reached)), np.array(list(reached.values()))
    begun = sorted({begins for begins, _, _ in notes if begins <= frames[-1] / FRAMES_PER_SECOND / piece.pace})
    seconds = np.interp(np.array(begun) * piece.pace * FRAMES_PER_SECOND, frames, times) / FRAMES_PER_SECOND
    chords = [sorted({pitch for begins, _, pitches in notes if begins == moment for pitch in pitches})
              for moment in begun]
    return list(zip(begun, _settled(np.array(begun), chords, seconds, _rising(channels)).tolist()))


def _settled(quarters: np.ndarray, chords: list[list[int]], seconds: np.ndarray, rising: np.ndarray) -> np.ndarray:
    """The seconds of a score's moments, each near where it was and where its
    pitches rise, and each as long after the one before as the tempo says."""
    reach = np.arange(-REACH, REACH + 1) / FRAMES_PER_SECOND
    for _ in range(TIMES):
        since = np.maximum(seconds - TEMPO_SECONDS / 2, seconds[0])
        until = np.minimum(seconds + TEMPO_SECONDS / 2, seconds[-1])
        pace = (until - since) / np.maximum(np.interp(until, seconds, quarters) - np.interp(since, seconds, quarters),
                                            1e-6)
        heard = np.array([_heard(chord, second, rising) for chord, second in zip(chords, seconds)])
        best, came = heard[0], []
        for place in range(1, len(quarters)):
            gaps = seconds[place] - seconds[place - 1] + reach[:, None] - reach[None]
            due = (quarters[place] - quarters[place - 1]) * pace[place]
            cost = np.where(gaps < 0.015, np.inf, STEADY * ((gaps - due) / (0.02 + 0.12 * due)) ** 2)
            ways = best[None] - cost
            came.append(ways.argmax(axis=1))
            best = ways.max(axis=1) + heard[place] - PULL * reach ** 2
        chosen = [int(best.argmax())]
        for way in reversed(came):
            chosen.append(int(way[chosen[-1]]))
        seconds = seconds + reach[chosen[::-1]]
    return seconds + LATE


def _rising(channels: np.ndarray) -> np.ndarray:
    """How fast each bin of a recording's spectrum rises, beside the bins about it."""
    shown = spectrum(channels)
    levels = gaussian_filter1d(np.maximum(decibels(shown / np.percentile(shown, 99)), -55), 0.7, axis=1)
    rise = np.zeros_like(levels)
    rise[:, 2:-2] = np.clip(levels[:, 4:] - levels[:, :-4], 0, 20)
    return rise - 0.7 * uniform_filter1d(rise, 21, axis=0)


def _heard(chord: list[int], second: float, rising: np.ndarray) -> np.ndarray:
    """How much the pitches of a chord rise, at each frame within reach of a second."""
    bins = np.concatenate([bin_of(librosa.midi_to_hz(np.array(chord)) * partial) for partial in (1, 2, 3)])
    bins = bins[(bins > 0) & (bins < len(rising) - 1)]
    frames = round(second * FRAMES_PER_SECOND) + np.arange(-REACH, REACH + 1)
    there = (frames >= 0) & (frames < rising.shape[1])
    heard = np.full(len(frames), -1.0)
    if len(bins):
        heard[there] = np.max([rising[bins + aside][:, frames[there]] for aside in (-1, 0, 1)], axis=0).mean(axis=0)
    return heard / 6


def _of_score(notes: list, pace: float, quarters: float) -> tuple[np.ndarray, np.ndarray]:
    """What a score sounds, and what it begins, by pitch class and frame."""
    frames = int(quarters * pace * FRAMES_PER_SECOND) + 1
    sounding, beginning = np.zeros((PITCHES, frames)), np.zeros((PITCHES, frames))
    for begins, ends, pitches in notes:
        # A frame later, as a recording's onset is heard.
        first = round(begins * pace * FRAMES_PER_SECOND) + 1
        last = min(frames, max(first + 1, round(ends * pace * FRAMES_PER_SECOND)))
        fading = np.exp(-np.arange(last - first) / (3 * FRAMES_PER_SECOND)) if first < last else None
        for pitch in pitches if fading is not None else ():
            for above, strength in OVERTONES:
                if 0 <= (row := pitch + above - LOWEST) < PITCHES:
                    sounding[row, first:last] = np.maximum(sounding[row, first:last], strength * fading)
                    beginning[row, first] = max(beginning[row, first], strength)
    return _unit(_classes(sounding), 1e-3), _lingering(_classes(beginning))


def _of_recording(samples: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The same of a recording: what stands out above its neighbours in pitch."""
    spectrum = np.abs(librosa.cqt(samples, sr=RATE, hop_length=HOP, fmin=librosa.midi_to_hz(LOWEST), n_bins=PITCHES,
                                  tuning=librosa.estimate_tuning(y=samples, sr=RATE)))
    loud = np.log1p(100 * spectrum / np.percentile(spectrum, 99))
    sounding = np.maximum(0, loud - uniform_filter1d(loud, 13, axis=0))
    beginning = np.zeros_like(sounding)
    beginning[:, 2:] = np.maximum(0, sounding[:, 2:] - sounding[:, :-2])
    classes = _classes(sounding)
    return _unit(classes, 0.05 * np.linalg.norm(classes, axis=0).max()), _lingering(_classes(beginning))


def _classes(by_pitch: np.ndarray) -> np.ndarray:
    """Pitches an octave apart added together."""
    together = np.zeros((12, by_pitch.shape[1]))
    np.add.at(together, (np.arange(PITCHES) + LOWEST) % 12, by_pitch)
    return together


def _unit(classes: np.ndarray, least: float) -> np.ndarray:
    """Each frame at one strength, unless it has next to none."""
    return classes / np.maximum(np.linalg.norm(classes, axis=0), least)


def _lingering(beginning: np.ndarray) -> np.ndarray:
    """What begins, beside the most that begins within a second of it, dying
    away over ten frames."""
    strength = np.linalg.norm(beginning, axis=0)
    near = librosa.util.frame(np.pad(strength, int(FRAMES_PER_SECOND)), frame_length=2 * int(FRAMES_PER_SECOND) + 1,
                              hop_length=1).max(axis=0)
    beside = beginning / np.maximum(near, 1e-6 + 0.05 * strength.max())
    return np.maximum.reduce([np.pad(beside, ((0, 0), (late, 0)))[:, :beside.shape[1]] * np.sqrt(1 - late / 10)
                              for late in range(10)])


def keep(timing: list[tuple[float, float]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as lines:
        writer = csv.writer(lines, lineterminator="\n")
        writer.writerow(["quarter", "second"])
        writer.writerows([f"{quarter:.6g}", f"{second:.3f}"] for quarter, second in timing)


if __name__ == "__main__":
    from evaluation.pieces import PIECES

    for piece in PIECES:
        if piece.name in sys.argv[1:] or (len(sys.argv) == 1 and piece.timing is None):
            piece.fetch()
            timing = align(piece)
            keep(timing, TIMINGS / f"{piece.name}.csv")
            print(f"{piece.name}: {timing[-1][0]:g} quarter notes by {timing[-1][1]:.1f} s", flush=True)
