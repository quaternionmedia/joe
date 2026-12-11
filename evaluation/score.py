"""Notes against notes: how many a transcription got right."""

from dataclasses import dataclass

from music21 import midi

TOLERANCE = 0.1  # seconds a note may begin from where it should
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


def score_notes(expected: list[Played], found: list[Played], tolerance: float = TOLERANCE) -> Score:
    """A note is right when one of its pitch begins within `tolerance` of it,
    and answers for one note only."""
    right = 0
    for pitch in {note.pitch for note in found}:
        due = sorted(note.start for note in expected if note.pitch == pitch)
        heard = sorted(note.start for note in found if note.pitch == pitch)
        while due and heard:
            # Rounded, so a note late by the whole tolerance is right however
            # its seconds are stored.
            if round(abs(due[0] - heard[0]), 6) <= tolerance:
                right += 1
                due.pop(0)
                heard.pop(0)
            elif due[0] < heard[0]:
                due.pop(0)
            else:
                heard.pop(0)
    return Score(len(expected), len(found), right)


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


def read_midi(path: str) -> list[Played]:
    """The notes of a `.mid` file, in seconds by its own tempo, each the
    section its track is named for."""
    file = midi.MidiFile()
    file.open(str(path))
    try:
        file.read()
    finally:
        file.close()

    tempos, spans = [(0, 500_000)], []  # 120 beats a minute, until a file says otherwise
    for track in file.tracks:
        tick, sounding, name = 0, {}, ""
        for event in track.events:
            if event.isDeltaTime():
                tick += event.time
            elif event.type == midi.MetaEvents.SET_TEMPO:
                tempos.append((tick, int.from_bytes(event.data, "big")))
            elif event.type == midi.MetaEvents.SEQUENCE_TRACK_NAME:
                name = event.data.decode(errors="replace")
            elif event.isNoteOn() and event.velocity:
                sounding.setdefault((event.channel, event.pitch), []).append(tick)
            elif event.isNoteOn() or event.isNoteOff():
                if begun := sounding.get((event.channel, event.pitch)):
                    spans.append((begun.pop(0), tick, event.pitch, name))
    tempos.sort()

    def seconds(tick: int) -> float:
        ends = [since for since, _ in tempos[1:]] + [tick]
        spent = sum(max(0, min(tick, until) - since) * tempo for (since, tempo), until in zip(tempos, ends))
        return spent / file.ticksPerQuarterNote / 1e6

    return sorted((Played(seconds(a), seconds(b), pitch, name) for a, b, pitch, name in spans),
                  key=lambda note: (note.start, note.pitch))
