"""Notes against notes, and beats against beats: how many a transcription got
right."""

from bisect import bisect_right
from dataclasses import dataclass

from music21 import midi

TOLERANCE = 0.1  # seconds a note may begin from where it should
BEAT_TOLERANCE = 0.07  # and a beat
PHRASE_TOLERANCE = 1.0  # and a phrase, from where a theme is taken up: a theme may begin before its bar
FRAME = 0.05  # seconds, for what is sounding when


@dataclass(frozen=True)
class Played:
    """One note: seconds from the start, a MIDI pitch, and who plays it."""

    start: float
    end: float
    pitch: int
    section: str = ""


@dataclass(frozen=True)
class Score:
    """How many notes there were, how many were found, and how many of those were right."""

    expected: int
    found: int
    right: int

    @property
    def precision(self) -> float:
        """Of the notes found, the share that were right."""
        return self.right / self.found if self.found else 0.0

    @property
    def recall(self) -> float:
        """Of the notes there were, the share that were found."""
        return self.right / self.expected if self.expected else 0.0

    @property
    def f1(self) -> float:
        both = self.expected + self.found
        return 2 * self.right / both if both else 0.0


def matches(expected: list[Played], found: list[Played], tolerance: float = TOLERANCE) -> list[tuple[int, int]]:
    """The notes that were found, each as its place in `expected` and its
    finding's in `found`. A note is found when one of its pitch begins within
    `tolerance` of it, and a finding answers for one note only."""
    pairs = []
    for pitch in {note.pitch for note in found}:
        due = sorted((note.start, place) for place, note in enumerate(expected) if note.pitch == pitch)
        heard = sorted((note.start, place) for place, note in enumerate(found) if note.pitch == pitch)
        while due and heard:
            # Rounded, so a note late by the whole tolerance is right however
            # its seconds are stored.
            if round(abs(due[0][0] - heard[0][0]), 6) <= tolerance:
                pairs.append((due.pop(0)[1], heard.pop(0)[1]))
            elif due[0] < heard[0]:
                due.pop(0)
            else:
                heard.pop(0)
    return pairs


def score_notes(expected: list[Played], found: list[Played], tolerance: float = TOLERANCE) -> Score:
    return Score(len(expected), len(found), len(matches(expected, found, tolerance)))


def score_sounding(expected: list[Played], found: list[Played]) -> Score:
    """The same of every pitch sounding in every frame: what is heard, whenever
    each note is said to begin."""

    def frames(notes: list[Played]) -> set[tuple[int, int]]:
        sounding = set()
        for note in notes:
            first = round(note.start / FRAME)
            last = max(first + 1, round(note.end / FRAME))
            sounding.update((note.pitch, frame) for frame in range(first, last))
        return sounding

    due, heard = frames(expected), frames(found)
    return Score(len(due), len(heard), len(due & heard))


def score_beats(expected: list[float], found: list[float]) -> float:
    """Of when beats fall, or bars begin: the F1 of those found."""
    due, heard, right = sorted(expected), sorted(found), 0
    while due and heard:
        if abs(due[0] - heard[0]) <= BEAT_TOLERANCE:
            right += 1
            due.pop(0), heard.pop(0)
        else:
            (due if due[0] < heard[0] else heard).pop(0)
    both = len(expected) + len(found)
    return 2 * right / both if both else 0.0


def score_pulse(expected: list[float], found: list[float]) -> float:
    """The same, of beats that may be twice or three times as fast as those
    written, or half as: which of them is the beat, a listener may not say."""

    def between(parts: int) -> list[float]:
        return [since + (until - since) * part / parts for since, until in zip(expected, expected[1:])
                for part in range(parts)] + expected[-1:]

    levels = [expected[first::every] for every in (1, 2, 3) for first in range(every)] + [between(2), between(3)]
    return max(score_beats(level, found) for level in levels)


@dataclass(frozen=True)
class Ruled:
    """When each beat of a piece falls, in seconds, and when each bar begins."""

    beats: list[float]
    bars: list[float]


class _File:
    """A `.mid` file, and its clock."""

    def __init__(self, path: str):
        file = midi.MidiFile()
        file.open(str(path))
        try:
            file.read()
        finally:
            file.close()
        self.resolution = file.ticksPerQuarterNote
        self.tracks = []  # of each, its events, as (tick, event)
        for track in file.tracks:
            tick, events = 0, []
            for event in track.events:
                if event.isDeltaTime():
                    tick += event.time
                else:
                    events.append((tick, event))
            self.tracks.append(events)
        # 120 beats a minute, until a file says otherwise
        tempos = [(0, 500_000)] + [(tick, int.from_bytes(event.data, "big"))
                                   for tick, event in self.said(midi.MetaEvents.SET_TEMPO)]
        self._since, self._at, self._tempo = [0], [0.0], [tempos[0][1]]  # ticks, seconds, and the tempo from there
        for tick, tempo in tempos[1:]:
            self._at.append(self.seconds(tick))
            self._since.append(tick)
            self._tempo.append(tempo)

    def said(self, kind) -> list[tuple]:
        """Every event of a kind, in order."""
        return sorted(((tick, event) for track in self.tracks for tick, event in track if event.type == kind),
                      key=lambda one: one[0])

    def seconds(self, tick: int) -> float:
        place = bisect_right(self._since, tick) - 1
        return self._at[place] + (tick - self._since[place]) * self._tempo[place] / self.resolution / 1e6


def score_phrases(themes: list[float], found: list[float]) -> float:
    """Of where phrases are found to begin, or bars: how many of them begin
    where a theme is taken up, of each one found."""
    return sum(any(abs(second - theme) <= PHRASE_TOLERANCE for theme in themes) for second in found) / max(len(found), 1)


def read_beats(path: str) -> Ruled:
    """The beats and bars of a `.mid` file, by its own tempo and time
    signatures."""
    file = _File(path)
    end = max((tick for track in file.tracks for tick, _ in track), default=0)
    signatures = [(tick, event.data[0], 2 ** event.data[1])
                  for tick, event in file.said(midi.MetaEvents.TIME_SIGNATURE)] or [(0, 4, 4)]
    beats, bars = [], []
    for (since, upper, lower), until in zip(signatures, [tick for tick, *_ in signatures[1:]] + [end + 1]):
        # A beat of six, nine or twelve quavers is three of them.
        three = 3 if lower == 8 and upper % 3 == 0 else 1
        step = file.resolution * 4 * three // lower
        for place, tick in enumerate(range(since, until, step)):
            beats.append(file.seconds(tick))
            if place % (upper // three) == 0:
                bars.append(file.seconds(tick))
    return Ruled(beats, bars)


def read_marks(path: str) -> list[tuple[float, str]]:
    """The markers of a `.mid` file: the second each is at, and what it says."""
    file = _File(path)
    return [(file.seconds(tick), event.data.decode(errors="replace")) for tick, event in file.said(midi.MetaEvents.MARKER)]


def read_midi(path: str) -> list[Played]:
    """The notes of a `.mid` file, in seconds by its own tempo, each the
    section its track is named for."""
    file = _File(path)
    notes = []
    for track in file.tracks:
        sounding, name = {}, ""
        for tick, event in track:
            if event.type == midi.MetaEvents.SEQUENCE_TRACK_NAME:
                name = event.data.decode(errors="replace")
            elif event.isNoteOn() and event.velocity:
                sounding.setdefault((event.channel, event.pitch), []).append(tick)
            elif event.isNoteOn() or event.isNoteOff():
                if begun := sounding.get((event.channel, event.pitch)):
                    notes.append(Played(file.seconds(begun.pop(0)), file.seconds(tick), event.pitch, name))
    return sorted(notes, key=lambda note: (note.start, note.pitch))
