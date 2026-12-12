"""Where a recording's beats and bars fall: signal processing, with nothing
trained.

1. How much a beat is heard in each frame: new sound begins there, notes
   begin there, long ones the more, and the harmony changes.
2. The run of beats that hears the most of that, at a tempo that changes
   little from one to the next (`_run`). They are the quick pulse of the
   music, which is what a recording holds to most closely: where the score
   counts slower, its beat is two or three of these. A pulse too quick to
   be a beat is a part of one, and the beats are every second or third.
3. Which of them begin bars, of two, three or four beats: those the harmony
   changes on, and the bass and the long notes begin on (`_bars`).
4. Whether a beat divides in two or in three, by where notes fall inside it.

`find_beats` does all four, and is all a caller needs.
"""

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import gaussian_filter1d, uniform_filter1d
from scipy.signal import savgol_filter

from Modules.Spectrum import BINS_PER_OCTAVE, FRAMES_PER_SECOND

FEWEST = 4  # beats, under which a recording has none

# The pulse that is followed lasts between these, in seconds, and most often about this.
SHORTEST, LONGEST, USUAL = 0.2, 0.6, 0.33
OCTAVES_OFF = 0.4  # how far from the usual is as far off as may well be
STEADY = 150.0  # what it costs for a beat to be longer than the last by as much again
NEAR = 0.03  # seconds a beat is heard either side of where it falls
FINER = 2  # times as fine a clock as the spectrum's the beats are followed by, a quick one being few frames long

# What makes a beat: how much of each is heard.
NEW, NOTE, LONG, CHANGE = 0.5, 0.5, 0.6, 0.6
NOTE_SECONDS = 0.1  # a note as long as this counts whole, so every note counts alike
LONG_SECONDS = 1.0  # a note as long as this is as long as one need be
CHANGE_SECONDS = 0.35  # the harmony either side of a beat that is compared

# What makes the first beat of a bar.
BAR_NEW, BAR_LONG, BAR_BASS, BAR_LOUDER, BAR_CHANGE = 0.5, 0.1, 0.5, 0.5, 1.0
BASS = 52  # the pitch a bass note is under
BARS = {2: (1, 0), 3: (1, 0, 0), 4: (1, 0, 0.4, 0)}  # how strong each beat of a bar is
BAR_USUAL = 1.8  # seconds
# A pulse quicker than a beat may be is a part of one, of two or three, which most often lasts about so long.
BEAT_SHORTEST, BEAT_USUAL = 0.26, 0.45
PARTS = {2: (1, 0), 3: (1, 0, 0)}
BAR_OFF = 0.5  # as far from that, in times as long, as may well be
SLIP = 9.0  # what it costs to begin a bar before the last is done

THIRDS = 0.65  # times as near to thirds of a beat as to its half and quarters, and it divides in three


@dataclass(frozen=True)
class Beats:
    """When each beat falls, in seconds, its place in its bar, from nought, how
    many a bar has, and whether a beat divides in three."""

    seconds: tuple[float, ...] = ()
    places: tuple[int, ...] = ()
    size: int = 4
    thirds: bool = False

    def through(self, second: float) -> "Beats":
        """The same, and beats before and after them: from a recording's start
        to the first of a bar that begins at a second of it, or after. Where
        there are none they are half a second apart."""
        seconds, places = list(self.seconds) or [0.0, 0.5], list(self.places) or [0, 1]
        gaps = np.diff(seconds)
        before, after = float(np.median(gaps[:4])), float(np.median(gaps[-4:]))
        count = round(seconds[0] / before)
        if count:
            seconds[:0] = [seconds[0] * place / count for place in range(count)]
            places[:0] = [(places[0] - count + place) % self.size for place in range(count)]
        else:
            seconds[0] = 0.0
        while seconds[-1] < second or places[-1]:
            seconds.append(seconds[-1] + after)
            places.append((places[-1] + 1) % self.size)
        return Beats(tuple(seconds), tuple(places), self.size, self.thirds)

    def bars(self) -> list[int]:
        """Where among the beats each bar begins, the first beat among them
        wherever in its bar it falls."""
        return [0] + [place for place in range(1, len(self.places)) if self.places[place] == 0]


def find_beats(notes: list, shown: np.ndarray) -> Beats:
    """The beats of a recording, from its notes, which have a start, an end and
    a pitch, and the spectrum they were found in."""
    if not notes:
        return Beats()
    frames = shown.shape[1]
    new, change = _standing_out(_new(shown)), _standing_out(_change(shown))
    long = _standing_out(_begun(notes, frames, LONG_SECONDS))
    note = _standing_out(_begun(notes, frames, NOTE_SECONDS))
    run = _run(NEW * new + NOTE * note + LONG * long + CHANGE * change)
    if len(run) < FEWEST:
        return Beats()
    bass = _standing_out(_begun([note for note in notes if note.pitch < BASS], frames, 2 * LONG_SECONDS))
    parts = 0
    if np.median(np.diff(run)) < BEAT_SHORTEST * FRAMES_PER_SECOND:
        parts, places = _bars(np.round(run).astype(int), new, long, bass, shown, PARTS, BEAT_USUAL)
        run = run[np.array(places) == 0]
        if len(run) < FEWEST:
            return Beats()
    size, places = _bars(np.round(run).astype(int), new, long, bass, shown, BARS, BAR_USUAL)
    # A frame is too coarse a clock for a tempo: each beat is where those about it say.
    seconds = savgol_filter(run / FRAMES_PER_SECOND, min(5, len(run) - 1 + len(run) % 2), 1)
    return Beats(tuple(seconds.round(4).tolist()), tuple(places), size, parts == 3 if parts else _in_thirds(notes, seconds))


def _new(shown: np.ndarray) -> np.ndarray:
    """How much new sound each frame has, over two before it: it is new where
    it has come, which is where a note is said to begin, not where it is coming."""
    level = gaussian_filter1d(np.log1p(1000 * shown / np.percentile(shown, 99.5)), 0.7, axis=1)
    rise = np.zeros(shown.shape[1])
    rise[2:] = np.maximum(0, level[:, 2:] - level[:, :-2]).sum(axis=0)
    return rise


def _begun(notes: list, frames: int, longest: float) -> np.ndarray:
    """The seconds of the notes that begin in each frame, or so many of each."""
    begun = np.zeros(frames)
    for note in notes:
        begun[min(frames - 1, round(note.start * FRAMES_PER_SECOND))] += min(note.end - note.start, longest)
    return gaussian_filter1d(begun, 1.2)


def _classes(shown: np.ndarray) -> np.ndarray:
    """How much of each pitch class sounds, added up to each frame from the first."""
    octaves = shown.shape[0] // BINS_PER_OCTAVE
    level = np.log1p(100 * shown[:octaves * BINS_PER_OCTAVE] / np.percentile(shown, 99))
    level = np.maximum(0, level - uniform_filter1d(level, 13, axis=0))
    pitches = level.reshape(octaves * 12, BINS_PER_OCTAVE // 12, -1).max(axis=1)
    classes = pitches.reshape(octaves, 12, -1).sum(axis=0)
    return np.cumsum(np.pad(classes, ((0, 0), (1, 0))), axis=1)


def _changed(classes: np.ndarray, frames: np.ndarray, either_side: int) -> np.ndarray:
    """How unlike the harmony is before and after each frame, from nought to one."""
    last = classes.shape[1] - 1

    def between(first: np.ndarray, then: np.ndarray) -> np.ndarray:
        heard = classes[:, np.clip(then, 0, last)] - classes[:, np.clip(first, 0, last)]
        return heard / (np.linalg.norm(heard, axis=0) + 1e-9)

    return 1 - (between(frames - either_side, frames) * between(frames, frames + either_side)).sum(axis=0)


def _change(shown: np.ndarray) -> np.ndarray:
    return _changed(_classes(shown), np.arange(shown.shape[1]), int(CHANGE_SECONDS * FRAMES_PER_SECOND))


def _standing_out(heard: np.ndarray) -> np.ndarray:
    """How far each frame stands out of the two seconds about it, beside how
    far others do in the six."""
    out = np.maximum(0, heard - 0.8 * uniform_filter1d(heard, int(2 * FRAMES_PER_SECOND)))
    usual = np.sqrt(np.maximum(0, uniform_filter1d(out ** 2, int(6 * FRAMES_PER_SECOND))))
    return np.minimum(out / (usual + 1e-9), 3.0)


def _run(heard: np.ndarray) -> np.ndarray:
    """The frames the beats fall in, and parts of frames. A state is a beat's
    length and how far through it a moment is; the best way through them is
    kept moment by moment, and a beat's length changes only as it begins."""
    rate = FINER * FRAMES_PER_SECOND
    heard = np.interp(np.arange(FINER * len(heard)) / FINER, np.arange(len(heard)), heard) / FINER
    lengths = np.arange(int(SHORTEST * rate), int(LONGEST * rate) + 1)
    first = np.concatenate([[0], np.cumsum(lengths)[:-1]])
    last = first + lengths - 1

    through = np.concatenate([np.minimum(np.arange(length), length - np.arange(length)) for length in lengths])
    beat = np.exp(-0.5 * (through / rate / NEAR) ** 2)
    # As much is lost between beats as is won on them, whatever their length.
    beat -= np.repeat(np.add.reduceat(beat, first) / lengths, lengths)
    beat /= np.sqrt(np.repeat(np.add.reduceat(beat ** 2, first) / lengths, lengths))
    likely = np.repeat(-0.5 * (np.log(lengths / rate / USUAL) / OCTAVES_OFF) ** 2, lengths)
    likely = likely / rate

    follow = -STEADY * np.abs(np.log(lengths[:, None] / lengths[None]))
    follow -= np.log(np.exp(follow).sum(axis=0))[None]

    score = beat * heard[0] + likely
    came = np.zeros((len(heard), len(lengths)), dtype=np.int16)
    for frame in range(1, len(heard)):
        ways = follow + score[last][None]
        came[frame] = ways.argmax(axis=1)
        score[1:] = score[:-1].copy()
        score[first] = ways.max(axis=1)
        score += beat * heard[frame] + likely

    state, frame, beats = int(score.argmax()), len(heard) - 1, []
    while True:
        length = int(np.searchsorted(first, state, side="right")) - 1
        frame -= state - int(first[length])
        if frame < 0:
            break
        beats.append(frame)
        if frame == 0:
            break
        state = int(last[came[frame, length]])
        frame -= 1
    return np.array(beats[::-1]) / FINER


def _bars(beats: np.ndarray, new: np.ndarray, long: np.ndarray, bass: np.ndarray, shown: np.ndarray,
          sizes: dict[int, tuple], usual: float) -> tuple[int, list[int]]:
    """How many beats a bar has, of the sizes there are, and each beat's place
    in its own, from nought. A bar most often lasts the usual seconds; and
    what is said of beats and their bars is as true of the parts of a beat
    and their beats."""
    lasts = float(np.median(np.diff(beats)))
    half = max(2, int(lasts / 2))

    def near(heard: np.ndarray) -> np.ndarray:
        padded = np.pad(heard, 4)
        return np.array([padded[beat + 2:beat + 8].max() for beat in beats])

    energy = np.cumsum(np.pad((shown ** 2).sum(axis=0), (1, 0)))

    def loud(first: np.ndarray, then: np.ndarray) -> np.ndarray:
        first, then = np.clip(first, 0, len(energy) - 1), np.clip(then, 0, len(energy) - 1)
        return (energy[then] - energy[first]) / np.maximum(then - first, 1) + 1e-12

    louder = np.log(loud(beats, beats + half) / loud(beats - 2 * half, beats + 2 * half)) / 2
    strong = np.zeros(len(beats))
    weighed = ((BAR_NEW, near(new)), (BAR_LONG, near(long)), (BAR_BASS, near(bass)), (BAR_LOUDER, louder),
               (BAR_CHANGE, _changed(_classes(shown), beats, half)))
    for weight, cue in weighed:
        strong += weight * np.clip((cue - cue.mean()) / (cue.std() + 1e-9), -2.5, 2.5)
    strong /= np.sqrt(sum(weight ** 2 for weight, _ in weighed))

    best, chosen = -np.inf, None
    for size, shape in sizes.items():
        shape = np.array(shape) - np.mean(shape)
        shape = shape / np.sqrt((shape ** 2).mean())
        score, came = strong[0] * shape, []
        for each in strong[1:]:
            then, way = np.roll(score, 1), (np.arange(size) - 1) % size
            if score.max() - SLIP > then[0]:
                then[0], way[0] = score.max() - SLIP, score.argmax()
            score = then + each * shape
            came.append(way)
        off = np.log(size * lasts / FRAMES_PER_SECOND / usual) / BAR_OFF
        if (how := score.max() / len(beats) - 0.2 * off ** 2) > best:
            places = [int(score.argmax())]
            for way in reversed(came):
                places.append(int(way[places[-1]]))
            best, chosen = how, (size, places[::-1])
    return chosen


def _in_thirds(notes: list, seconds: np.ndarray) -> bool:
    """Whether the notes between beats fall nearer thirds of them than quarters."""
    starts = np.array([note.start for note in notes])
    starts = starts[(starts > seconds[0]) & (starts < seconds[-1])]
    through = np.interp(starts, seconds, np.arange(len(seconds))) % 1
    inside = through[(through > 0.15) & (through < 0.85)]
    if len(inside) < FEWEST:
        return False

    def off(grid: tuple) -> float:
        return float(np.abs(inside[:, None] - np.array(grid)).min(axis=1).mean())

    # As many places to fall near, each way.
    return off((1 / 3, 2 / 3)) < THIRDS * off((1 / 2,)) and off((1 / 3, 2 / 3)) < off((1 / 4, 1 / 2, 3 / 4))
