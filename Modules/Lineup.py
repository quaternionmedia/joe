"""When each note of a score falls in a recording of it: signal processing, with
nothing trained, and nothing to be told.

The score is heard as the pitch classes it sounds and begins, frame by frame,
and so is the recording; dynamic time warping finds the way through both that
keeps them most alike. How fast it is played, how far from the score's key,
and whether with its repeats, are whichever of those tried is most alike.
Each moment of the score then settles where its own pitches are heard to
begin, as near as a steady tempo lets it.

`line_up` does it all, and is all a caller needs.
"""

from dataclasses import dataclass

import librosa
import numpy as np
from music21 import interval, stream
from scipy.ndimage import gaussian_filter1d, uniform_filter1d

from Modules.Spectrum import bin_of, decibels, spectrum
from Modules.Written import played_through, repeated, sounded

RATE, HOP = 22050, 512
FRAMES_PER_SECOND = RATE / HOP
OVER = 10.0  # seconds past what is wanted that are lined up too, so what is wanted is not at the edge
LOWEST, PITCHES = 28, 80  # the pitches listened to: a double bass's low E, and up
OVERTONES = ((0, 1.0), (12, 0.5), (19, 0.25), (24, 0.2), (28, 0.1))  # a note's, in semitones, and their strength

# What is tried: the seconds a quarter note lasts, and the semitones the
# recording is above the score.
PACES = tuple(0.15 * 1.3 ** step for step in range(11))
TRANSPOSED = tuple(range(-5, 7))
TRIED_SECONDS = 70.0  # of the recording, for that
TRIED_FRAMES = 4  # at a time
MOST_FRAMES = 3200  # of a recording, however long, at which the rest is done
ALIKE = 0.54  # what it costs a frame, at most, when the score is of the recording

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


@dataclass(frozen=True)
class Lineup:
    """A score as a recording plays it, and the seconds its quarter notes fall
    at in the recording, in step."""

    music: stream.Score
    quarters: list[float]
    seconds: list[float]
    cost: float  # a frame: the less, the more alike they are

    @property
    def alike(self) -> bool:
        """Whether the score is likely of the recording at all."""
        return self.cost <= ALIKE


def line_up(music: stream.Score, channels: np.ndarray) -> Lineup:
    """A score lined up with a recording's channels, at `RATE`."""
    channels = np.atleast_2d(channels)
    recorded = _of_recording(librosa.to_mono(channels))
    tried = tuple(_pooled(one, TRIED_FRAMES)[:, :int(TRIED_SECONDS * FRAMES_PER_SECOND / TRIED_FRAMES)]
                  for one in recorded)

    def costs(notes: list[tuple]):
        for pace in PACES:
            sounding, begun = _of_score(notes, pace, tried, TRIED_FRAMES)
            for semitones in TRANSPOSED:
                yield _warped((np.roll(sounding, semitones, axis=0), np.roll(begun, semitones, axis=0)),
                              tried)[0], pace, semitones

    written = [note for part in music.parts for note in sounded(part)]
    forms = {order: _in_order(written, order) for order in ((), repeated(music.parts[0])) if len(order) != 1}
    _, pace, semitones, order = min((*tried_so, order) for order, notes in forms.items() for tried_so in costs(notes))
    notes = forms[order]
    played = music
    if order:
        played = played_through(music, _until(order, 1.5 * channels.shape[1] / RATE / pace))
    if semitones:
        played = played.transpose(interval.Interval(semitones))
        notes = [(begins, ends, [pitch + semitones for pitch in pitches]) for begins, ends, pitches in notes]
    return Lineup(played, *_timed(notes, pace, channels, recorded))


def _in_order(notes: list[tuple], order: tuple[tuple[float, float], ...]) -> list[tuple]:
    """Notes in the order their quarter notes are played, or as written."""
    if not order:
        return notes
    played, begun = [], 0.0
    for since, until in order:
        played += [(begins - since + begun, ends - since + begun, pitches)
                   for begins, ends, pitches in notes if since <= begins < until]
        begun += until - since
    return played


def _until(order: tuple[tuple[float, float], ...], quarters: float) -> tuple[tuple[float, float], ...]:
    """As much of an order as plays for so many quarter notes, or a little more."""
    kept, lasts = [], 0.0
    for since, until in order:
        if lasts < quarters:
            kept.append((since, until))
            lasts += until - since
    return tuple(kept)


def _timed(notes: list[tuple], pace: float, channels: np.ndarray, recorded: tuple) -> tuple[list, list, float]:
    """The quarter notes at which notes begin, and the seconds they fall at,
    in step, and how alike they are."""
    pooled = max(1, -(-recorded[0].shape[1] // MOST_FRAMES))
    heard = tuple(_pooled(one, pooled) for one in recorded)
    cost, path = _warped(_of_score(notes, pace, heard, pooled), heard, way=True)
    reached: dict[int, int] = {}
    for frame, second in path:
        reached.setdefault(frame, second)

    rate = FRAMES_PER_SECOND / pooled
    frames, times = np.array(list(reached)), np.array(list(reached.values()))
    begun = sorted({begins for begins, _, _ in notes if begins <= frames[-1] / rate / pace})
    seconds = np.interp(np.array(begun) * pace * rate, frames, times) / rate
    chords: dict[float, set] = {moment: set() for moment in begun}
    for begins, _, pitches in notes:
        if begins in chords:
            chords[begins].update(pitches)
    settled = _settled(np.array(begun), [sorted(chord) for chord in chords.values()], seconds, _rising(channels))
    return begun, settled.tolist(), cost


def _pooled(classes: np.ndarray, frames: int) -> np.ndarray:
    """So many frames at a time made one."""
    whole = classes.shape[1] // frames * frames
    return classes[:, :whole].reshape(len(classes), -1, frames).mean(axis=2)


def _warped(score: tuple, recorded: tuple, way: bool = False) -> tuple[float, list[tuple[int, int]]]:
    """What the best way through a score and a recording costs a frame, and
    its (score, recording) frames when they are asked for."""
    (sounding, begun), (heard, heard_begun) = score, recorded
    begins_apart = np.sqrt(np.maximum(0, (begun ** 2).sum(0)[:, None] + (heard_begun ** 2).sum(0)[None]
                                      - 2 * begun.T @ heard_begun))
    apart = 1 - sounding.T @ heard + ONSETS_WEIGH * begins_apart
    total, came = librosa.sequence.dtw(C=apart, step_sizes_sigma=STEPS, weights_mul=WEIGHTS, weights_add=WAITING,
                                       backtrack=False, return_steps=True)
    # The recording's end is somewhere in the score: where it costs least a frame.
    each = total[:, -1] / (np.arange(total.shape[0]) + total.shape[1])
    soonest = max(0, min(int(0.6 * total.shape[1]), len(each) - 2))
    frame, second = soonest + int(np.argmin(each[soonest:])), total.shape[1] - 1
    cost = float(each[frame])
    if not way:
        return cost, []

    # librosa puts its own three steps before those it is given.
    ways = np.vstack([[[1, 1], [0, 1], [1, 0]], STEPS])
    path = [(frame, second)]
    while frame or second:
        back = ways[came[frame, second]] if frame and second else (min(frame, 1), min(second, 1))
        frame, second = frame - int(back[0]), second - int(back[1])
        path.append((frame, second))
    return cost, path[::-1]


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
    # A moment drawn earlier than the recording's first is at its first.
    return np.maximum(seconds + LATE, 0.0)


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


def _of_score(notes: list[tuple], pace: float, beside: tuple, pooled: int) -> tuple:
    """What a score sounds, and what it begins, by pitch class and by so many
    frames at once, so many seconds to a quarter note: as much of it as may
    be played in what is beside it."""
    longest = 1.5 * beside[0].shape[1] * pooled
    last = max((begins for begins, _, _ in notes), default=0.0) + 2
    frames = int(min(last * pace * FRAMES_PER_SECOND, longest)) + 1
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
    return (_unit(_pooled(_unit(_classes(sounding), 1e-3), pooled), 1e-3),
            _pooled(_lingering(_classes(beginning)), pooled))


class Silent(ValueError):
    """A recording with nothing in it to line a score up with."""


def _of_recording(samples: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The same of a recording: what stands out above its neighbours in pitch."""
    spectrum = np.abs(librosa.cqt(samples, sr=RATE, hop_length=HOP, fmin=librosa.midi_to_hz(LOWEST), n_bins=PITCHES,
                                  tuning=librosa.estimate_tuning(y=samples, sr=RATE)))
    loudest = np.percentile(spectrum, 99)
    if not loudest > 0:
        raise Silent("The recording is silent: there is nothing to line its score up with.")
    loud = np.log1p(100 * spectrum / loudest)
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
