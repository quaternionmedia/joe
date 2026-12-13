"""A recording, and what is played in it."""

import bisect
import csv
import hashlib
import io
import json
import tarfile
import urllib.request
import zipfile
from dataclasses import astuple, dataclass
from pathlib import Path

import numpy as np
from music21 import converter, corpus, interval, meter, stream

from Modules import Written
from Modules.Scoring import Played, Ruled

FOLDER = Path(__file__).resolve().parent.parent / "Data" / "Evaluation"
TIMINGS = Path(__file__).resolve().parent / "timings"

SIZES = SOLO, SMALL, MEDIUM, LARGE = "solo", "small ensemble", "medium ensemble", "large ensemble"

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


def _quarter(beat: float, signatures: list[tuple[float, int]]) -> float:
    """The quarter note a beat of MusicNet's falls on. It counts from the
    score's beginning in each time signature's own beats, its lower number's:
    its labels of a prelude in 12/16, 2194, count sixteenths. `signatures` are
    the quarter each begins at and its lower number, the first at 0."""
    counted = 0.0
    for (begins, lower), (ends, _) in zip(signatures, signatures[1:]):
        within = (ends - begins) * lower / 4  # the beats until the next signature
        if beat < counted + within:
            break
        counted += within
    else:
        begins, lower = signatures[-1]
    return begins + (beat - counted) * 4 / lower


def _in_order(seconds: list[float]) -> list[int]:
    """The places of the longest run of seconds that only rise, in order."""
    ends, before, last = [], [-1] * len(seconds), []  # each run's last second, the place before each, and each run's last place
    for i, second in enumerate(seconds):
        at = bisect.bisect_left(ends, second)
        before[i] = last[at - 1] if at else -1
        ends[at:at + 1], last[at:at + 1] = [second], [i]
    kept, i = [], last[-1] if last else -1
    while i >= 0:
        kept.append(i)
        i = before[i]
    return kept[::-1]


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
    labels: bool = False  # whether the published timing is MusicNet's labels of each note, not a column of moments
    delay: float = 0.0  # seconds its timing is moved by: a published one's, taken of another copy (`evaluation.delay`)
    parts: tuple[tuple[str, str], ...] = ()  # each part's name and section, where the score's names will not do
    order: tuple[tuple[float, float], ...] = ()  # the score's quarter notes in the order played, with any repeats
    rests: float = 0  # the quarter notes of rest its first bar begins with, which a score that is a `.mid` leaves out
    players: str = ""  # who it is said to be played by, as whoever adds a piece may say
    transposed: str = ""  # how far from the score's key it is played, as an interval: "M-2" is a tone down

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
            music = Written.begun_later(music, self.rests)
        if self.transposed:
            music = music.transpose(interval.Interval(self.transposed))
        for part, (name, _) in zip(music.parts, self.parts):
            part.partName, part.partAbbreviation = name, ""
        return Written.played_through(music, self.order) if self.order else music

    def section(self, index: int, name: str | None) -> str:
        """The section a part is in, by its place in the score and its name."""
        if self.parts:
            return self.parts[index][1]
        return Written.section(name)

    def clock(self) -> tuple[list[float], list[float]]:
        """The score's quarter notes and the seconds they fall at in the
        recording, in step."""
        if self.labels:
            quarters, seconds = self._labelled()
        else:
            quarter, second = ("score_qstamp", self.column) if self.timing else ("quarter", "second")
            with open(self.timed, encoding="utf-8", newline="") as lines:
                rows = [row for row in csv.DictReader(lines) if row[second]]
            quarters, seconds = [float(row[quarter]) for row in rows], [float(row[second]) for row in rows]
        return quarters, [one + self.delay for one in seconds]

    def _labelled(self) -> tuple[list[float], list[float]]:
        """The moments of MusicNet's labels: each note's first sample, at
        44,100 a second, and its beat, counted from the score's beginning in
        the beats the time signature's lower number says. A moment several
        notes begin at is when the middle of them is labelled to begin, and
        the few moments out of order, of labels that are wrong, are left out."""
        flat = converter.parse(str(self.written)).flatten()
        signatures = sorted({(float(one.getOffsetBySite(flat)), one.denominator)
                             for one in flat.getElementsByClass(meter.TimeSignature)})
        if not signatures or signatures[0][0] > 0:
            signatures.insert(0, (0.0, 4))  # a .mid's, until it says otherwise
        begun = {}  # each moment's quarter note, and the seconds its notes are labelled to begin
        with open(self.timed, encoding="utf-8", newline="") as lines:
            for row in csv.DictReader(lines):
                quarter = self.rests + _quarter(float(row["start_beat"]), signatures)
                begun.setdefault(round(quarter, 6), []).append(int(row["start_time"]) / 44100)
        moments = sorted((quarter, float(np.median(seconds))) for quarter, seconds in begun.items())
        kept = _in_order([second for _, second in moments])
        return [moments[i][0] for i in kept], [moments[i][1] for i in kept]

    def played(self, seconds: float, section: str | None = None) -> list[Played]:
        """The notes beginning in the recording's first `seconds`, all of them
        or a section's, a pitch that several players begin together counted
        once."""
        return Written.played([Played(*one) for one in self._read()["notes"]], seconds, section)

    def ruled(self, seconds: float) -> Ruled:
        """The beats and bars beginning in the recording's first `seconds`."""
        read = self._read()
        return Ruled(*([second for second in read[kind] if 0 <= second < seconds] for kind in ("beats", "bars")))

    def themes(self, seconds: float) -> list[float]:
        """When, in the recording's first `seconds`, a part takes up a theme.
        The Hauptstimme scores letter each statement of one under the note it
        begins on; of a score that does not, there are none. Reading a score
        is slow, so they are read once."""
        if not self.timing:
            return []
        made_of = hashlib.sha256(("themes" + repr(self) + self.timed.read_text(encoding="utf-8")).encode()).hexdigest()
        kept = self.folder / "themes.json"
        if not kept.is_file() or (read := json.loads(kept.read_text(encoding="utf-8")))["of"] != made_of:
            quarters, times = self.clock()
            lettered = sorted({float(one.getOffsetInHierarchy(part)) for part in self.music().parts
                               for one in part.recurse().notes if one.lyric})
            read = {"of": made_of, "themes": [round(float(np.interp(quarter, quarters, times)), 3)
                                              for quarter in lettered if quarter <= quarters[-1]]}
            kept.write_text(json.dumps(read), encoding="utf-8")
        return [second for second in read["themes"] if 0 <= second < seconds]

    def _read(self) -> dict:
        """Every note of the score, as [start, end, pitch, section], and every
        beat and bar, by the recording's clock. Reading a score is slow, so
        each is read once."""
        made_of = hashlib.sha256(("by clock, each stroke, within the clock" + repr(self) + self.timed.read_text(encoding="utf-8")).encode()).hexdigest()
        kept = self.folder / "played.json"
        if kept.is_file() and (read := json.loads(kept.read_text(encoding="utf-8")))["of"] == made_of:
            return read

        quarters, times = self.clock()
        music = self.music()
        notes = [astuple(one) for one in Written.by_clock(music, quarters, times, self.section)]
        read = {"of": made_of, "notes": notes}
        for kind, fall in zip(("beats", "bars"), Written.beaten(music.parts[0])):
            # Outside the clock, in the rests before a recording's first note or after its last, nothing says when.
            read[kind] = [float(np.interp(quarter, quarters, times)) for quarter in fall
                          if quarters[0] <= quarter <= quarters[-1]]
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps(read), encoding="utf-8")
        return read
