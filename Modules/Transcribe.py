"""Which pitches a recording sounds, when, and how loud: signal processing, with
nothing trained, unless Basic Pitch is asked to listen in its place.

1. The recording's spectrum, three bins to a semitone, in the players' own
   tuning, its channels summed in power (`spectrum`).
2. That spectrum explained as a sum of harmonic series, one per pitch, each
   with the partials this recording gives it, which says how much of each
   pitch sounds in each frame (`pitch_levels`).
3. A note begins where a pitch's level rises and the evidence for it, counted
   in decibels, is enough (`evidence`, `find_notes`).
4. Each note's tone says which section of an orchestra plays it
   (`Modules.Sections`).
5. The notes say where the beats and the bars fall, and the key
   (`Modules.Beats`, `Modules.Key`).

`listen` does all five, and is all a caller needs. By the ear named
"basic-pitch", the notes are Basic Pitch's (`Modules.BasicPitch`) in place of
the second and third, and the rest is joe's as ever.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace

import librosa
import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d, uniform_filter1d

from Modules.Beats import Beats, find_beats
from Modules.Ears import BASIC_PITCH, EARS, usual
from Modules.Key import Key, find_key
from Modules.Sections import STRINGS, sections
from Modules.Spectrum import (BINS, FRAMES_PER_SECOND, HOP, RATE, bin_hz, bin_of, decibels, spectrum, tuning,
                              window_lengths)

SILENCE = 1e-3  # the loudest bin's amplitude, -60 dB of full scale, below which nothing sounds

# The pitches looked for, C1 to C8, the top of a piano, as MIDI numbers.
LOWEST, HIGHEST = 24, 108
PITCHES = np.arange(LOWEST, HIGHEST + 1)

PARTIALS = 40  # in a pitch's harmonic series, as many as the spectrum holds
ROLL_OFF = 1.1  # the n-th partial's amplitude is n ** -ROLL_OFF, until the recording says otherwise
OTHERWISE = 4.0  # and it may say so many times as strong, or as weak
DIVERGENCE = 0.5  # the beta-divergence minimised, between Itakura-Saito's 0 and Kullback-Leibler's 1
ITERATIONS = 40
BLOCK = 4096  # frames decomposed at a time; each frame's answer is its own
HEARINGS = 3  # of the recording's own partials
HEARD_FRAMES = 1500  # of it, evenly through it, for those

# What begins a note. Levels and evidence are in decibels.
RISE_FRAMES = 4  # a rise is measured from this many frames before to as many after
RISE_LEAST = 1.5
ATTACK_FRAMES = 7  # a note's level is its loudest in its first 160 ms
PASSAGE_SECONDS = 4.0  # about a note, that it is judged in
AGAIN = 4.0  # the rise that starts a sounding pitch again
AGAIN_FRAMES = 4  # and how long after it began
SPLASH = 12.0  # a note this far under the semitone beside it is that one's attack
HUSH = -60.0  # a moment this far under the recording's loud is what is left when the music stops: nothing begins in it
FALL = 14.0  # a note ends this far under its level
BEFORE = 16  # frames of silence a recording is given, for a note it begins on to rise from
ONSET = 6.0  # a note's start is where its pitch comes within this of its level
ONSET_BEFORE = 3  # frames before its rise, at the soonest
OWN_PARTIALS = 6  # of a pitch, that say when its note begins by where each comes so near its own level
BY_PARTIALS = 0.3  # of the way from where the pitch's level says it begins to where they do
BRIEF_FROM = 96  # C7, above which a string dies away the sooner the higher it is: in half the time an octave up

# What is said of a recording while it is listened to (`listen`'s `tell`).
SO_FAR_BEFORE = 8.0  # seconds before what is new, that its notes are found with
SO_FAR_HELD = 4.0  # seconds at the end of what is heard so far, whose notes are not said yet

# The evidence for a note: how much it has of each of these (`cues`), beside
# how loud it is. The weights are constants, set on the pieces `evaluation`
# calls SET_ON; `ENOUGH` is the evidence a note needs.
WEIGHTS = {"partials": 0.4, "own": 2.7, "above": 0.3, "rise": 0.2, "passage": -0.5, "middle": -3.0}
ENOUGH = -4.5


@dataclass(frozen=True)
class Heard:
    """One note: seconds from the recording's start, a MIDI pitch, a MIDI velocity,
    and the section of the orchestra playing it."""

    start: float
    end: float
    pitch: int
    velocity: int
    section: str = STRINGS


@dataclass(frozen=True)
class Music:
    """What is heard in a recording: its notes, in the order they begin, and
    its beats and key."""

    notes: tuple[Heard, ...] = ()
    beats: Beats = Beats()
    key: Key = Key()

    def played_by(self, players: str) -> "Music":
        """The same, all of it played by one of `Sections.PLAYERS`."""
        return replace(self, notes=tuple(replace(note, section=players) for note in self.notes))


def listen(audio: np.ndarray, rate: float, shortest: float = 0.1,
           tell: Callable[..., None] | None = None, ear: str | None = None) -> Music:
    """What is heard in `audio`, samples or channels of them, its notes lasting
    at least `shortest` seconds, or less at the top of the keyboard, where
    none lasts.

    `tell` is told how far it has got, as `tell(step, through=, notes=)`: the
    step it begins, of "spectrum", "pitches", "sections" and "beats"; the
    seconds of the recording whose notes it has; and those notes. While it
    hears the pitches they are the notes as far as it has heard, which the
    whole recording may yet change; after, they are the notes. Basic Pitch
    says none before it has them all.

    `ear` is one of `Ears.EARS`, whose notes they are: the usual one when not said."""
    ear = ear or usual()
    if ear not in EARS:
        raise ValueError(f"{ear!r} is not one of {', '.join(EARS)}")
    tell = tell or (lambda step, **what: None)
    channels = np.atleast_2d(audio).astype(np.float32)
    if rate != RATE:
        channels = librosa.resample(channels, orig_sr=rate, target_sr=RATE)
    if channels.shape[1] < HOP:
        return Music()
    lasts = channels.shape[1] / RATE
    sounded, channels = channels, np.pad(channels, ((0, 0), (BEFORE * HOP, 0)))
    tell("spectrum")
    shown = spectrum(channels)
    if shown.max() < SILENCE:
        return Music()
    shown = spectrum(channels, tuning(shown))
    tell("pitches")
    if ear == BASIC_PITCH:
        from Modules import BasicPitch  # here, as it loads a model's runtime

        notes = [Heard(*note) for note in BasicPitch.notes(sounded, RATE, shortest)]
    else:
        levels, series = pitch_levels(shown, _SoFar(shown, shortest, lambda through, notes: tell(
            "pitches", through=min(through, lasts), notes=notes)))
        notes = _from_the_start(find_notes(levels, series, shown, shortest))
    tell("sections", through=lasts, notes=notes)
    shown = shown[:, BEFORE:]
    notes = tuple(replace(note, section=section) for note, section in zip(notes, sections(notes, shown)))
    tell("beats", through=lasts, notes=notes)
    return Music(notes, find_beats(notes, shown), find_key(notes))


def _from_the_start(notes: list[Heard], frames: int = 0) -> list[Heard]:
    """Notes found so many frames into a spectrum, by the recording's own
    clock: the spectrum has silence before the recording begins."""
    by = (frames - BEFORE) / FRAMES_PER_SECOND
    return [replace(note, start=max(0.0, float(note.start + by)), end=float(note.end + by)) for note in notes]


class _SoFar:
    """The notes of a recording as far as its pitches are heard: found a block
    at a time from what is heard up to there, and so not quite the notes the
    whole recording comes to, which are found once all of it is heard."""

    def __init__(self, shown: np.ndarray, shortest: float, tell: Callable[[float, list[Heard]], None]):
        self.shown, self.shortest, self.tell = shown, shortest, tell
        self.notes: list[Heard] = []
        self.said = 0  # frames of the spectrum whose notes are said

    def __call__(self, levels: np.ndarray, series: np.ndarray) -> None:
        """Say the notes of what is newly heard: `levels` are of the frames so far."""
        frames = levels.shape[1]
        until = frames if frames >= self.shown.shape[1] else frames - int(SO_FAR_HELD * FRAMES_PER_SECOND)
        if until <= self.said:
            return
        first = max(0, self.said - int(SO_FAR_BEFORE * FRAMES_PER_SECOND))
        heard = self.shown[:, first:frames]
        if heard.max() >= SILENCE:
            with np.errstate(all="ignore"):  # most of it may be silence
                found = find_notes(levels[:, first:], series, heard, self.shortest)
            since, before = (self.said - BEFORE) / FRAMES_PER_SECOND, (until - BEFORE) / FRAMES_PER_SECOND
            self.notes += [note for note in _from_the_start(found, first)
                           if since <= note.start < before or (not self.said and note.start < before)]
        self.said = until
        self.tell(max(0.0, (until - BEFORE) / FRAMES_PER_SECOND), list(self.notes))


def transcribe(audio: np.ndarray, rate: float, shortest: float = 0.1) -> list[Heard]:
    """The notes alone."""
    return list(listen(audio, rate, shortest).notes)


def partial_shapes() -> np.ndarray:
    """Each partial of each pitch, by pitch, partial and bin: what a Hann window
    shows of a steady sine."""
    shapes = np.zeros((len(PITCHES), PARTIALS, BINS), dtype=np.float32)
    for row, pitch in enumerate(PITCHES):
        partials = librosa.midi_to_hz(pitch) * np.arange(1, PARTIALS + 1)
        partials = partials[partials < 0.85 * RATE / 2]
        off = (partials[:, None] - bin_hz()) * window_lengths() / RATE
        with np.errstate(divide="ignore", invalid="ignore"):
            shapes[row, :len(partials)] = np.abs(
                np.where(np.isclose(np.abs(off), 1), 0.5, np.sinc(off) / (1 - off ** 2)))
    return shapes


def pitch_levels(shown: np.ndarray,
                 each: Callable[[np.ndarray, np.ndarray], None] | None = None) -> tuple[np.ndarray, np.ndarray]:
    """How much of each pitch sounds in each frame, and the spectrum of each
    pitch alone: the non-negative mixture of harmonic series nearest the
    spectrum, by multiplicative updates. `each` is given the levels of the
    frames so far, and the spectra, as each block of them is done."""
    shapes = partial_shapes()
    usual = np.arange(1, PARTIALS + 1, dtype=np.float32) ** -np.float32(ROLL_OFF)
    strengths = np.tile(usual, (len(PITCHES), 1))
    floor = np.float32(1e-7 * shown.max())
    target = shown + floor

    heard = target[:, ::max(1, target.shape[1] // HEARD_FRAMES)]
    series = _series(strengths, shapes)
    levels = _fitted(series.T @ heard, series, heard, floor)
    for _ in range(HEARINGS):
        mixture = series @ levels + floor
        more = np.einsum("pnb,bp->pn", shapes, (mixture ** np.float32(DIVERGENCE - 2) * heard) @ levels.T)
        less = np.einsum("pnb,bp->pn", shapes, mixture ** np.float32(DIVERGENCE - 1) @ levels.T)
        strengths = strengths * more / np.maximum(less, 1e-12)
        strengths = strengths / np.maximum(strengths[:, :1], 1e-12)
        strengths = np.clip(strengths, usual / OTHERWISE, usual * OTHERWISE)
        series = _series(strengths, shapes)
        levels = _fitted(levels, series, heard, floor, iterations=8)

    levels = np.empty((len(PITCHES), target.shape[1]), dtype=np.float32)
    for first in range(0, target.shape[1], BLOCK):
        block = target[:, first:first + BLOCK]
        levels[:, first:first + BLOCK] = _fitted(series.T @ block, series, block, floor)
        if each:
            each(levels[:, :first + block.shape[1]], series)
    return levels, series


def _series(strengths: np.ndarray, shapes: np.ndarray) -> np.ndarray:
    """The spectrum of each pitch, its partials so strong, as a column of unit length."""
    series = np.sqrt(np.einsum("pn,pnb->bp", strengths ** 2, shapes ** 2))
    return (series / np.linalg.norm(series, axis=0)).astype(np.float32)


def _fitted(levels: np.ndarray, series: np.ndarray, target: np.ndarray, floor: np.float32,
            iterations: int = ITERATIONS) -> np.ndarray:
    """Levels, brought nearer those that mix the series into the target."""
    for _ in range(iterations):
        mixture = series @ levels + floor
        levels = np.maximum(levels * (series.T @ (mixture ** np.float32(DIVERGENCE - 2) * target)
                                      / (series.T @ mixture ** np.float32(DIVERGENCE - 1))), np.float32(1e-12))
    return levels


def _attack(levels: np.ndarray) -> np.ndarray:
    """The loudest from each frame to `ATTACK_FRAMES` on."""
    return maximum_filter1d(levels, ATTACK_FRAMES, axis=1, origin=-(ATTACK_FRAMES // 2))


def _rise(levels: np.ndarray, frames: int) -> np.ndarray:
    """From `frames` before each frame to `frames` after it."""
    padded = np.pad(levels, ((0, 0), (frames, frames)), mode="edge")
    return padded[:, 2 * frames:] - padded[:, :-2 * frames]


def _over(attack: np.ndarray, semitones: int) -> np.ndarray:
    """How far the pitch so many semitones above each stands over it."""
    over = np.full_like(attack, -12.0)  # as is usual, where there is no such pitch
    over[:-semitones] = attack[semitones:] - attack[:-semitones]
    return np.clip(over, -30, 10)


def _beside(attack: np.ndarray) -> np.ndarray:
    """How far the louder of the semitones beside each pitch stands over it."""
    padded = np.pad(attack, ((1, 1), (0, 0)), constant_values=-60.0)
    return np.maximum(padded[2:], padded[:-2]) - attack


def _contrast(spectrum_db: np.ndarray, partial: int) -> np.ndarray:
    """How far each pitch's `partial` stands over the spectrum four bins
    either side of it, as it begins."""
    bins = bin_of(librosa.midi_to_hz(PITCHES) * partial)
    held = (bins >= 4) & (bins < BINS - 5)
    at = bins[held]
    contrast = np.zeros((len(PITCHES), spectrum_db.shape[1]))
    peak = np.maximum(np.maximum(spectrum_db[at - 1], spectrum_db[at]), spectrum_db[at + 1])
    contrast[held] = peak - (spectrum_db[at - 4] + spectrum_db[at + 4]) / 2
    return _attack(contrast)


def cues(levels: np.ndarray, series: np.ndarray, shown: np.ndarray) -> dict[str, np.ndarray]:
    """What says a note begins at each pitch and frame: how loud it would be,
    and what is usual of a note."""
    smooth = gaussian_filter1d(levels, 1, axis=1)
    loudest = smooth.max(axis=0)
    loud = np.percentile(loudest, 95)
    frames = int(PASSAGE_SECONDS * FRAMES_PER_SECOND)
    passage = maximum_filter1d(uniform_filter1d(loudest, 5), frames)
    # Decibels under the passage: the loudest within two seconds, and partly
    # the loudest of the recording.
    under = decibels(smooth / (loud ** 0.4 * np.maximum(passage, loud * 1e-3) ** 0.6))
    attack = _attack(under)
    spectrum_db = decibels(shown / np.percentile(shown, 99))
    # Of the spectrum where a pitch's partials are, the share that is its own;
    # a share is worth the more, the more pitches there are to share it.
    mixture = series @ levels + np.float32(1e-7 * shown.max())
    share = levels * ((series ** 2).T @ (1 / mixture)) / series.sum(axis=0)[:, None]
    many = uniform_filter1d(smooth.sum(axis=0) / np.maximum(loudest, 1e-9), frames)
    return {"under": under, "attack": attack, "rise": _rise(under, RISE_FRAMES),
            # It has partials: its second to fifth stand out of the spectrum.
            "partials": sum(_contrast(spectrum_db, partial) for partial in (2, 3, 4, 5)) / 4,
            "own": uniform_filter1d(share, ATTACK_FRAMES + 1, axis=1, origin=-((ATTACK_FRAMES + 1) // 2)) * many,
            # Its octave and its twelfth sound with it.
            "above": (_over(attack, 12) + _over(attack, 19)) / 2,
            # The louder the moment is in the recording, the more else rises with it.
            "passage": np.broadcast_to(_attack(decibels(loudest / loud)[None]), under.shape),
            # Most music is near the middle of the keyboard: octaves from it, to two, squared.
            "middle": np.broadcast_to(np.minimum(((PITCHES - 62) / 12) ** 2, 4.0)[:, None], under.shape)}


def evidence(cue: dict[str, np.ndarray]) -> np.ndarray:
    """That a note begins at each pitch and frame, in decibels."""
    return cue["attack"] + sum(weight * cue[name] for name, weight in WEIGHTS.items())


def find_notes(levels: np.ndarray, series: np.ndarray, shown: np.ndarray, shortest: float) -> list[Heard]:
    """The notes in the pitches' levels."""
    cue = cues(levels, series, shown)
    under, attack, rise = cue["under"], cue["attack"], cue["rise"]
    begins = ((rise == maximum_filter1d(rise, 5, axis=1)) & (rise > RISE_LEAST) & (evidence(cue) > ENOUGH)
              & (_beside(attack) < SPLASH) & (cue["passage"] > HUSH))

    smooth = gaussian_filter1d(levels, 1, axis=1)
    loud = np.percentile(smooth.max(axis=0), 95)
    spectrum_db = decibels(gaussian_filter1d(shown, 1, axis=1) / np.percentile(shown, 99))
    notes = []
    frames = levels.shape[1]
    for row, pitch in enumerate(PITCHES):
        spans = list(_spans(under[row], attack[row], rise[row], np.flatnonzero(begins[row])))
        if not spans:
            continue
        partials = _partials(spectrum_db, pitch)
        ended = 0  # where the note before, of this pitch, did: one begun again begins no sooner
        for first, last in spans:
            start = _onset(under[row], first, attack[row, first] - ONSET)
            theirs = _partials_onset(partials, first)
            start = max(start if theirs is None else start + BY_PARTIALS * (theirs - start), ended)
            if (last - start) / FRAMES_PER_SECOND < shortest * 2.0 ** (min(0, BRIEF_FROM - pitch) / 12):
                continue
            ended = last
            peak = smooth[row, first:min(first + ATTACK_FRAMES, frames)].max()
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


def _partials(spectrum_db: np.ndarray, pitch: int) -> np.ndarray:
    """A pitch's first partials in the spectrum itself, a row to each."""
    bins = bin_of(librosa.midi_to_hz(pitch) * np.arange(1, OWN_PARTIALS + 1))
    bins = bins[(bins >= 1) & (bins < BINS - 1)]
    return np.maximum(np.maximum(spectrum_db[bins - 1], spectrum_db[bins]), spectrum_db[bins + 1])


def _partials_onset(partials: np.ndarray, frame: int) -> float | None:
    """Where a pitch's partials say the note beginning about `frame` does: the
    middle one of where each comes within `ONSET` of its own level. A partial
    that loud already is another note's, and says nothing; so there may be
    too few to say."""
    onsets = []
    for partial in partials:
        level = partial[frame:frame + ATTACK_FRAMES].max() - ONSET
        if partial[max(0, frame - ONSET_BEFORE)] < level:
            onsets.append(_onset(partial, frame, level))
    return float(np.median(onsets)) if len(onsets) > 1 else None


def _onset(under: np.ndarray, frame: int, level: float) -> float:
    """Where a pitch beginning about `frame` reaches `level`, between frames."""
    at = max(0, frame - ONSET_BEFORE)
    while at < min(frame + ATTACK_FRAMES, len(under) - 1) and under[at] < level:
        at += 1
    if at > 0 and under[at - 1] < level <= under[at]:
        return at - 1 + (level - under[at - 1]) / (under[at] - under[at - 1])
    return float(at)
