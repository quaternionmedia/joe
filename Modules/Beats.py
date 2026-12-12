"""The scales of a recording's time, from the parts of a beat to the passages
of the piece: signal processing, with nothing trained.

1. How much a beat is heard in each frame: new sound begins there, notes
   begin there, long ones the more, and the harmony changes.
2. The run of beats that hears the most of that, at a tempo that changes
   little from one to the next (`_run`). They are the quick pulse of the
   music, which is what a recording holds to most closely: where the score
   counts slower, its beat is two or three of these. A pulse too quick to
   be a beat is a part of one, and the beats are every second or third.
3. Which of them begin bars, of two, three or four beats: those the harmony
   changes on, and the bass and the long notes begin on (`_bars`).
4. How many parts a beat divides in, by where notes fall inside it (`_parts`).
5. Which bars begin phrases, and which phrases begin passages: those the
   music has come to rest before, and is unlike what went before from
   (`_marked`), a phrase or a passage lasting about as long as one does
   (`_groups`).

`find_beats` does all five, and is all a caller needs.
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

# A beat divides where as many notes begin, beside those that begin on it, and so many times those at its other parts.
PART_HEARD, PART_OVER = 0.3, 1.5

# A phrase most often lasts about so long, in seconds. A passage has no usual length: it is as much music as is
# alike, heard so long at a time, and lasts at least about so long.
PHRASE_USUAL, PASSAGE_HEARD, PASSAGE_LEAST = 8.0, 40.0, 20.0
GROUP_OFF = 0.5  # as far from that, in times as long, as may well be
# What marks where a phrase begins, and how much: the harmony and where the sound lies, low to high, are unlike what
# they were, which says most where an orchestra takes up another theme; how loud it is is unlike; nothing new has
# begun just before, and the music has died away. A passage is marked by the first three, every phrase having come
# to rest.
PHRASE_MARKS = {"harmony": 1.0, "lies": 1.0, "loud": 0.5, "still": 0.5, "died": 0.5}
PASSAGE_MARKS = {"harmony": 1.0, "lies": 1.0, "loud": 1.0}
# How far each must differ from one moment to another to tell them apart: less is no mark, however alike all are.
TELLS = {"harmony": 0.1, "lies": 0.05, "loud": 0.3, "died": 0.5, "still": 0.3}
PASSAGE_MARKED = 1.0  # how far a passage's beginning stands out of those of the phrases


@dataclass(frozen=True)
class Beats:
    """The scales of a recording's time. When each beat falls, in seconds, its
    place in its bar, from nought, and how many a bar has; how many parts a
    beat divides in, one where nothing falls between beats; and which of the
    beats begin a phrase, and which a passage, both first beats of bars."""

    seconds: tuple[float, ...] = ()
    places: tuple[int, ...] = ()
    size: int = 4
    parts: int = 2
    phrases: tuple[int, ...] = ()
    passages: tuple[int, ...] = ()

    @property
    def thirds(self) -> bool:
        """Whether a beat divides in three."""
        return self.parts == 3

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
        phrases, passages = (tuple(place + count for place in begun) for begun in (self.phrases, self.passages))
        return Beats(tuple(seconds), tuple(places), self.size, self.parts, phrases, passages)

    def bars(self) -> list[int]:
        """Where among the beats each bar begins, the first beat among them
        wherever in its bar it falls."""
        return [0] + [place for place in range(1, len(self.places)) if self.places[place] == 0]

    def marks(self) -> list[tuple[int, str]]:
        """Where among the beats each phrase begins, and its mark: its
        passage's letter, and from the passage's second phrase on which of
        them it is, as A, A2, A3, B. The first phrase begins a passage, said
        to or not."""
        marks, letter, which = [], -1, 0
        for place in self.phrases:
            if place in self.passages or not marks:
                letter, which = letter + 1, 0
            which += 1
            # A to Z, then AA to ZZ, as rehearsal marks go.
            name = chr(ord("A") + letter % 26) * (1 + letter // 26)
            marks.append((place, name if which == 1 else f"{name}{which}"))
        return marks

    def scales(self) -> dict[str, list[float]]:
        """The seconds each scale's own begin at, from the quickest to the
        slowest: the parts of beats, beats, bars, phrases and passages. Each
        is among those of the scale before it."""
        parts = np.interp(np.arange((len(self.seconds) - 1) * self.parts + 1) / self.parts,
                          np.arange(len(self.seconds)), self.seconds).round(4).tolist() if self.seconds else []
        return {"parts": parts, "beats": list(self.seconds)} | {
            name: [self.seconds[place] for place in begun] for name, begun in (
                ("bars", [place for place, where in enumerate(self.places) if where == 0]),
                ("phrases", self.phrases), ("passages", self.passages))}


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
    at = np.round(run).astype(int)
    size, places = _bars(at, new, long, bass, shown, BARS, BAR_USUAL)
    # A frame is too coarse a clock for a tempo: each beat is where those about it say.
    seconds = savgol_filter(run / FRAMES_PER_SECOND, min(5, len(run) - 1 + len(run) % 2), 1)

    lasts = float(np.median(np.diff(run)))
    bars = np.flatnonzero(np.array(places) == 0)
    marked = _marked(at[bars], PHRASE_USUAL, lasts, shown, new, PHRASE_MARKS)
    phrases = bars[_groups(marked, seconds[bars], PHRASE_USUAL, True)]
    marked = _marked(at[phrases], PASSAGE_HEARD, lasts, shown, new, PASSAGE_MARKS) - PASSAGE_MARKED
    passages = phrases[_groups(marked, seconds[phrases], PASSAGE_LEAST, False)]
    return Beats(tuple(seconds.round(4).tolist()), tuple(places), size, parts or _parts(notes, seconds),
                 tuple(phrases.tolist()), tuple(passages.tolist()))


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


def _parts(notes: list, seconds: np.ndarray) -> int:
    """How many parts a beat divides in, by where the notes begin, to the
    nearest sixth of a beat: three where they do at its thirds, two at its
    half, and one where at neither."""
    starts = np.array([note.start for note in notes])
    starts = starts[(starts > seconds[0]) & (starts < seconds[-1])]
    through = np.interp(starts, seconds, np.arange(len(seconds))) % 1
    sixths = np.bincount(np.round(through * 6).astype(int) % 6, minlength=6)
    on, half, thirds = sixths[0], sixths[3], (sixths[2] + sixths[4]) / 2
    if thirds >= max(PART_HEARD * on, PART_OVER * half, FEWEST):
        return 3
    return 2 if half >= max(PART_HEARD * on, PART_OVER * thirds, FEWEST) else 1


def _marked(frames: np.ndarray, usual: float, beat: float, shown: np.ndarray, new: np.ndarray,
            marks: dict[str, float]) -> np.ndarray:
    """How strongly a phrase or a passage is marked to begin at each of some
    frames, beside the others, by so much of each mark: one lasts the usual
    seconds, and half of that is heard either side, or as much as there is
    both sides: the silence before the music and after it is no part of it.
    Where there is not half as much as that, at its start and its end,
    nothing is marked. `beat` is the frames a beat lasts."""
    either_side, beat = int(usual / 2 * FRAMES_PER_SECOND), max(2, round(beat))
    either_side = np.minimum(either_side, np.minimum(frames, shown.shape[1] - frames))
    marked, inside = np.zeros(len(frames)), either_side >= either_side.max() // 2
    frames, either_side = frames[inside], either_side[inside]
    if len(frames) < 2:
        return marked
    octaves = shown.shape[0] // BINS_PER_OCTAVE
    level = np.log1p(100 * shown[:octaves * BINS_PER_OCTAVE] / np.percentile(shown, 99))
    lies = np.cumsum(np.pad(level.reshape(octaves, BINS_PER_OCTAVE, -1).sum(axis=1), ((0, 0), (1, 0))), axis=1)
    energy = np.cumsum(np.pad((shown ** 2).sum(axis=0), (1, 0)))
    begun = np.cumsum(np.pad(new, (1, 0)))

    def mean(total: np.ndarray, first: np.ndarray, then: np.ndarray) -> np.ndarray:
        first, then = np.clip(first, 0, len(total) - 1), np.clip(then, 0, len(total) - 1)
        return (total[then] - total[first]) / np.maximum(then - first, 1) + 1e-12

    before, after = mean(energy, frames - either_side, frames), mean(energy, frames, frames + either_side)
    cues = {"harmony": _changed(_classes(shown), frames, either_side),
            "lies": _changed(lies, frames, either_side),
            "loud": np.abs(np.log(after / before)),
            "died": np.log(np.sqrt(before * after) / mean(energy, frames - beat, frames)),
            # in the two beats before, short of what begins here itself
            "still": -mean(begun, frames - 2 * beat, frames - 2)}
    # A mark that is there adds to the others; one that is not takes nothing from them.
    for name, weight in marks.items():
        cue = cues[name]
        marked[inside] += weight * np.clip((cue - cue.mean()) / max(cue.std(), TELLS[name]), 0, 2.5)
    marked[inside] -= marked[inside].mean()
    return marked


def _groups(marked: np.ndarray, seconds: np.ndarray, usual: float, no_longer: bool) -> np.ndarray:
    """Which of some moments begin a group of them, a phrase of bars or a
    passage of phrases: the first, and after it those most strongly marked
    that leave each group about the usual seconds long, or no shorter where
    it may as well be longer."""
    def off(lasts: float) -> float:
        return (np.log(max(lasts, 1e-3) / usual) / GROUP_OFF) ** 2 if no_longer or lasts < usual else 0.0

    best, came = np.full(len(marked), -np.inf), np.zeros(len(marked), dtype=int)
    best[0] = 0.0
    for then in range(1, len(marked)):
        for first in range(then):
            if (how := best[first] + marked[then] - off(seconds[then] - seconds[first])) > best[then]:
                best[then], came[then] = how, first
    # The last is cut short by the music's end, and is none the worse for it.
    left = seconds[-1] - seconds
    last = int(np.argmax(best - np.array([off(lasts) if lasts > usual else 0.0 for lasts in left])))
    groups = [last]
    while groups[-1]:
        groups.append(int(came[groups[-1]]))
    return np.array(groups[::-1])
