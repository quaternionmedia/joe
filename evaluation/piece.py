"""A recording, and what is played in it."""

import copy
import csv
import hashlib
import io
import json
import tarfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from music21 import chord, clef, converter, corpus, interval, key, meter, note, stream

from evaluation.score import Played, Ruled
from Modules.Sections import BRASS, STRINGS, WOODWINDS

FOLDER = Path(__file__).resolve().parent.parent / "Data" / "Evaluation"
TIMINGS = Path(__file__).resolve().parent / "timings"

SIZES = SOLO, SMALL, MEDIUM, LARGE = "solo", "small ensemble", "medium ensemble", "large ensemble"

SAME_MOMENT = 0.03  # seconds within which two players of a pitch are one note
# Whose part it is, by a word in its name: the first that is there, so a
# contrabassoon is not a contrabass. The timpani are in no section.
PLAYERS = {"bassoon": WOODWINDS, "flute": WOODWINDS, "piccolo": WOODWINDS, "oboe": WOODWINDS, "clarinet": WOODWINDS,
           "horn": BRASS, "trumpet": BRASS, "trombone": BRASS, "tuba": BRASS,
           "viol": STRINGS, "cello": STRINGS, "bass": STRINGS}


@dataclass(frozen=True)
class Source:
    """A file to fetch."""

    url: str
    sum: str  # sha256 of what is fetched
    member: str = ""  # the file that is wanted, of an archive
    first: int = 0  # how many bytes to fetch, when not all of them

    @property
    def suffix(self) -> str:
        return Path(self.member or self.url).suffix

    def fetch(self, path: Path) -> None:
        """Fetch it, unless it is here already."""
        if path.is_file():
            return
        print(f"fetching {self.url}", flush=True)
        headers = {"User-Agent": "music-evaluation/1.0"}
        if self.first:
            headers["Range"] = f"bytes=0-{self.first - 1}"
        with urllib.request.urlopen(urllib.request.Request(self.url, headers=headers), timeout=120) as answer:
            body = answer.read(self.first or None)
        if hashlib.sha256(body).hexdigest() != self.sum:
            raise ValueError(f"{self.url} is not the file its sum was taken from")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self._wanted(body))

    def _wanted(self, body: bytes) -> bytes:
        if not self.member:
            return body
        if ".tar" in self.url:
            with tarfile.open(fileobj=io.BytesIO(body)) as archive:
                return archive.extractfile(self.member).read()
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            return archive.read(self.member)


@dataclass(frozen=True)
class Piece:
    name: str  # its folder's
    title: str
    size: str
    recording: Source
    score: Source | str  # one to fetch, or the name of one that comes with music21
    by: str  # who plays it
    licence: str  # the recording's
    page: str  # where the recording is told of
    imslp: str  # the work's page at IMSLP
    timing: Source | None = None  # a published one, or None for one of joe's own
    column: str = ""  # a published timing's, for this recording
    parts: tuple[tuple[str, str], ...] = ()  # each part's name and section, where the score's names will not do
    order: tuple[tuple[float, float], ...] = ()  # the score's quarter notes in the order played, with any repeats
    rests: float = 0  # the quarter notes of rest its first bar begins with, which a score that is a `.mid` leaves out
    transposed: str = ""  # how far from the score's key it is played, as an interval: "M-2" is a tone down
    pace: float = 0.5  # seconds a quarter note lasts, roughly, to line the score up by

    @property
    def folder(self) -> Path:
        return FOLDER / self.name

    @property
    def audio(self) -> Path:
        return self.folder / f"recording{self.recording.suffix}"

    @property
    def timed(self) -> Path:
        return self.folder / "timing.csv" if self.timing else TIMINGS / f"{self.name}.csv"

    @property
    def written(self) -> Path:
        return self.folder / f"score{self.score.suffix}"

    def fetch(self) -> None:
        """Fetch whatever of it is not here yet."""
        self.recording.fetch(self.audio)
        if isinstance(self.score, Source):
            self.score.fetch(self.written)
        if self.timing:
            self.timing.fetch(self.timed)

    def music(self) -> stream.Score:
        """The score as it is played: every part at the pitch it sounds, in
        the recording's key, with the repeats the recording takes."""
        written = corpus.parse(self.score) if isinstance(self.score, str) else converter.parse(str(self.written))
        music = written.toSoundingPitch()
        if self.rests:
            music = begun_later(music, self.rests)
        if self.transposed:
            music = music.transpose(interval.Interval(self.transposed))
        for part, (name, _) in zip(music.parts, self.parts):
            part.partName, part.partAbbreviation = name, ""
        return played_through(music, self.order) if self.order else music

    def section(self, index: int, name: str | None) -> str:
        """The section a part is in, by its place in the score and its name."""
        if self.parts:
            return self.parts[index][1]
        return next((section for word, section in PLAYERS.items() if word in (name or "").lower()), "")

    def clock(self) -> tuple[list[float], list[float]]:
        """The score's quarter notes and the seconds they fall at in the
        recording, in step."""
        quarter, second = ("score_qstamp", self.column) if self.timing else ("quarter", "second")
        with open(self.timed, encoding="utf-8", newline="") as lines:
            rows = [row for row in csv.DictReader(lines) if row[second]]
        return [float(row[quarter]) for row in rows], [float(row[second]) for row in rows]

    def played(self, seconds: float, section: str | None = None) -> list[Played]:
        """The notes beginning in the recording's first `seconds`, all of them
        or a section's, a pitch that several players begin together counted
        once."""
        notes: list[Played] = []
        for pitch, start, end, plays in sorted((pitch, start, end, plays)
                                               for start, end, pitch, plays in self._read()["notes"]):
            if not 0 <= start < seconds or (section and plays != section):
                continue
            end = max(end, start + 0.05)
            if notes and notes[-1].pitch == pitch and start - notes[-1].start <= SAME_MOMENT:
                notes[-1] = Played(notes[-1].start, max(end, notes[-1].end), pitch, section or "")
            else:
                notes.append(Played(start, end, pitch, section or ""))
        return notes

    def ruled(self, seconds: float) -> Ruled:
        """The beats and bars beginning in the recording's first `seconds`."""
        read = self._read()
        return Ruled(*([second for second in read[kind] if 0 <= second < seconds] for kind in ("beats", "bars")))

    def _read(self) -> dict:
        """Every note of the score, as [start, end, pitch, section], and every
        beat and bar, by the recording's clock. Reading a score is slow, so
        each is read once."""
        made_of = hashlib.sha256(("ruled" + repr(self) + self.timed.read_text(encoding="utf-8")).encode()).hexdigest()
        kept = self.folder / "played.json"
        if kept.is_file() and (read := json.loads(kept.read_text(encoding="utf-8")))["of"] == made_of:
            return read

        quarters, times = self.clock()
        music = self.music()
        notes = []
        for index, part in enumerate(music.parts):
            if "triangle" in (part.partName or "").lower():
                continue  # it has no pitch to find
            plays = self.section(index, part.partName)
            for begins, ends, pitches in sounded(part):
                if begins <= quarters[-1]:  # the timing stops there
                    start, end = np.interp([begins, ends], quarters, times)
                    notes.extend([float(start), float(end), pitch, plays] for pitch in pitches)
        read = {"of": made_of, "notes": notes}
        for kind, fall in zip(("beats", "bars"), beaten(music.parts[0])):
            read[kind] = [float(np.interp(quarter, quarters, times)) for quarter in fall if quarter <= quarters[-1]]
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps(read), encoding="utf-8")
        return read


def sounded(part: stream.Part):
    """Each note or chord of a part, tied ones joined, as the quarter notes it
    begins and ends at and its pitches. Grace notes, whose moment a score
    does not say, are left out."""
    for note in part.flatten().stripTies().notes:
        if note.duration.quarterLength:
            begins = float(note.offset)
            yield begins, begins + float(note.duration.quarterLength), [pitch.midi for pitch in note.pitches]


def beaten(part: stream.Part) -> tuple[list[float], list[float]]:
    """The quarter notes a part's beats fall at, and its bars begin at."""
    beats, bars, time = [], [], meter.TimeSignature("4/4")
    for place, measure in enumerate(part.getElementsByClass(stream.Measure)):
        time = next(iter(measure.getElementsByClass(meter.TimeSignature)), time)
        begins, lasts = float(measure.offset), float(measure.duration.quarterLength)
        whole, step = float(time.barDuration.quarterLength), float(time.beatDuration.quarterLength)
        missing = max(0.0, whole - lasts) if place == 0 else 0.0  # a pickup is the end of a bar
        if not missing:
            bars.append(begins)
        beats += [begins + beat * step - missing for beat in range(time.beatCount)
                  if -1e-6 < beat * step - missing < lasts - 1e-6]
    return beats, bars


def begun_later(music: stream.Score, rests: float) -> stream.Score:
    """A score with so many quarter notes of rest before it, in bars anew."""
    later = stream.Score()
    for part in music.parts:
        moved = stream.Part()
        moved.partName, moved.partAbbreviation = part.partName, part.partAbbreviation
        for one in part.flatten():
            if isinstance(one, (note.Note, chord.Chord)):
                moved.insert(one.offset + rests, one)
            elif one.offset == 0 and not isinstance(one, note.Rest):
                moved.insert(0, one)
        moved.makeMeasures(inPlace=True)
        for measure in moved.getElementsByClass(stream.Measure):
            measure.makeRests(inPlace=True, fillGaps=True, timeRangeFromBarDuration=True)
        moved.makeTies(inPlace=True)
        later.insert(0, moved)
    return later


def played_through(music: stream.Score, order: tuple[tuple[float, float], ...]) -> stream.Score:
    """A score's bars in the order they are played, each stretch from one
    quarter note to another, so a repeat is written out."""
    through = stream.Score()
    for part in music.parts:
        bars = list(part.getElementsByClass(stream.Measure))
        played = stream.Part()
        played.partName, played.partAbbreviation = part.partName, part.partAbbreviation
        for since, until in order:
            for number, measure in enumerate(one for one in bars if since <= one.offset < until):
                again = copy.deepcopy(measure)
                again.leftBarline = again.rightBarline = None
                if number == 0:  # it says what the bars before it would have
                    for kind in (clef.Clef, key.KeySignature, meter.TimeSignature):
                        said = measure.getContextByClass(kind)
                        if said is not None and not again.getElementsByClass(kind):
                            again.insert(0, copy.deepcopy(said))
                again.number = len(played.getElementsByClass(stream.Measure)) + 1
                played.append(again)
        through.insert(0, played)
    return through
