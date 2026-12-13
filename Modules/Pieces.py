"""Pieces: each a recording, beside what joe hears in it, and beside its score
when there is one.

A piece is a folder of `Data/Pieces/`, with `piece.json` saying what it is and
what came of it. `add` makes one of a recording, `give_score` gives it a score,
and `run` has joe listen: the sound and the sheet music of both, how many of
the score's notes joe has, and where. The same recording and score come to the
same each time.

    uv run python -m Modules.Pieces Data/Pieces/<piece>

runs one. A `Runner` runs them in the order asked, each in a process of its
own, as many at once as `JOE_PIECES_AT_ONCE` says, and what it was asked to run
and has not is run when joe starts again.

The folder is `JOE_PIECES_DIR`, or `Data/Pieces/` in the checkout. However
many pieces it has and however many ask, what is said of them is read again
only where it has changed, and the folder is looked at once a second at most.
"""

import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = Path(os.environ.get("JOE_PIECES_DIR") or ROOT / "Data" / "Pieces")
RECORD = "piece.json"
SO_FAR = "so-far.json"  # what a run has of a piece, while it runs
ADDED = "added"  # the size of a piece that was: the others are the evaluation's

RECORDINGS = (".wav", ".mp3", ".ogg", ".oga", ".flac")
SCORES = (".mxl", ".musicxml", ".xml", ".mid", ".midi")
# Who plays it, when that is said: one of `Sections.PLAYERS`, or "" for joe to judge.
PLAYERS = ("", "piano", "organ", "strings", "woodwinds", "brass")
# How much of a recording is listened to, in seconds: 0 is all of it.
LENGTHS = (60, 180, 0)
LONGEST = 1800  # as long as all of it may be
PATIENCE = 1800  # seconds a run may take
LARGEST = 2**30  # bytes a recording or a score may be
ROOM = 2 * 2**30  # bytes left free on the disk, which no piece is added into
FRESH = 1.0  # seconds the folder is taken to be as it was when last looked at
# What a piece is said to be, which a run leaves as it is.
SAID = ("name", "title", "size", "place", "by", "licence", "page", "imslp", "players", "seconds")
# What is said of a piece that only the piece itself needs: each bar's, phrase's and beat's, by the second.
ITS_OWN = ("bars", "phrases", "passages", "beats", "parts")

# What a run leaves in a piece's folder, and nothing else there is served.
SERVED = {
    "recording.mp3": "audio/mpeg",
    "joe.mp3": "audio/mpeg",
    "joe.mid": "audio/midi",
    "joe.musicxml": "application/vnd.recordare.musicxml+xml",
    "score.musicxml": "application/vnd.recordare.musicxml+xml",
}


class Unfit(ValueError):
    """Why a piece cannot be what was asked, in a sentence for whoever asked."""


# ─── The folder ───────────────────────────────────────────────────────────────


def listed() -> list[dict]:
    """Every piece, in the order they came."""
    return [dict(one) for one in looked()[0]]


def looked() -> tuple[list[dict], int]:
    """Every piece, in the order they came, and how often that has changed:
    as the folder was when last looked at, if that was less than `FRESH`
    seconds ago. They are not to be changed."""
    return _shelf.look()


def brief(record: dict) -> dict:
    """What is said of a piece, without what only the piece itself needs."""
    told = {key: value for key, value in record.items() if key not in ITS_OWN}
    if isinstance(told.get("joe"), dict):
        told["joe"] = {key: value for key, value in told["joe"].items() if key not in ITS_OWN}
    return told


def room() -> bool:
    """Whether a piece may be added: whether the disk has room left."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(FOLDER).free > ROOM


class _Shelf:
    """What is said of each piece, read again only when its record has changed."""

    def __init__(self):
        self._lock = threading.Lock()
        self._kept: dict[str, tuple[tuple[int, int], dict]] = {}
        self._folder: Path | None = None
        self._looked = -math.inf
        self._listed: list[dict] = []
        self._changes = 0

    def look(self) -> tuple[list[dict], int]:
        with self._lock:
            if self._folder != FOLDER or time.monotonic() - self._looked >= FRESH:
                self._look()
            return self._listed, self._changes

    def forget(self, name: str = "") -> None:
        """Look again when next asked, and read that piece again: it has
        changed, or is gone."""
        with self._lock:
            self._looked = -math.inf
            if self._kept.pop(name, None) is not None:
                self._changes += 1

    def _look(self) -> None:
        if self._folder != FOLDER:
            self._folder, self._kept = FOLDER, {}
        try:
            entries = [entry for entry in os.scandir(FOLDER) if not entry.name.startswith(".") and entry.is_dir()]
        except FileNotFoundError:
            entries = []
        kept = {}
        for entry in entries:
            try:
                found = os.stat(os.path.join(entry.path, RECORD))
            except (FileNotFoundError, NotADirectoryError):
                continue
            mark = (found.st_mtime_ns, found.st_size)
            if (was := self._kept.get(entry.name)) is None or was[0] != mark:
                if (record := read(Path(entry.path))) is None:
                    continue
                was = (mark, record)
            kept[entry.name] = was
        if {name: one[0] for name, one in kept.items()} != {name: one[0] for name, one in self._kept.items()}:
            self._changes += 1
        self._kept, self._looked = kept, time.monotonic()
        self._listed = sorted((record for _, record in kept.values()),
                              key=lambda one: (one.get("place", 0), one.get("name", "")))


_shelf = _Shelf()


def find(name: str) -> Path:
    """A piece's folder, by a name anyone may have given; KeyError for one it does not have."""
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name) or not (FOLDER / name / RECORD).is_file():
        raise KeyError(name)
    return FOLDER / name


def read(piece: Path) -> dict | None:
    """What is said of a piece; None for one that is gone."""
    try:
        return json.loads(_patiently(lambda: (piece / RECORD).read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None


def write(piece: Path, record: dict) -> None:
    """Keep what is said of a piece, whole or not at all."""
    piece.mkdir(parents=True, exist_ok=True)
    partial = piece / f".{RECORD}"
    partial.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    _patiently(lambda: os.replace(partial, piece / RECORD))
    _shelf.forget(piece.name)


class SoFar:
    """What a run has of a piece so far, kept in its folder while it runs, for
    whoever watches: the step it is at, the seconds of the recording whose
    notes it has, of how many it listens to, and those notes, each `[start,
    end, pitch, velocity, section]`. `settled` says they are the notes, and
    not only those of what is heard so far; a note's section is "" until it
    is judged. `bars`, `phrases` and `passages` are the seconds its bars,
    its phrases and its passages begin at, once they are counted."""

    def __init__(self, piece: Path):
        self.path = piece / SO_FAR
        self.said = {"step": "", "through": 0.0, "of": 0.0, "settled": False, "notes": [], "bars": [],
                     "phrases": [], "passages": []}

    def __call__(self, step: str, through: float | None = None, notes=None, **also) -> None:
        """Say the step begun, and what there is by then. It is what
        `Transcribe.listen` tells, and `run` after it."""
        self.said |= {"step": step} | also
        if through is not None:
            self.said["through"] = round(through, 3)
        if notes is not None:
            # While the pitches are heard the notes may change, and until the sections are told no note has one.
            self.said["settled"] = step != "pitches"
            judged = step not in ("pitches", "sections")
            self.said["notes"] = [[round(one.start, 3), round(one.end, 3), one.pitch, one.velocity,
                                   one.section if judged else ""] for one in notes]
        partial = self.path.with_name(f".{SO_FAR}")
        partial.write_text(json.dumps(self.said, separators=(",", ":")), encoding="utf-8")
        _patiently(lambda: os.replace(partial, self.path))

    def over(self) -> None:
        """The run is, whatever came of it."""
        _patiently(lambda: self.path.unlink(missing_ok=True))


def so_far(piece: Path) -> bytes | None:
    """What a run has of a piece so far, as JSON, or None when none has said."""
    try:
        return _patiently((piece / SO_FAR).read_bytes)
    except FileNotFoundError:
        return None


def _patiently(does: Callable):
    """Windows lets no one replace a file while another reads it, for that moment."""
    for _ in range(20):
        try:
            return does()
        except PermissionError:
            time.sleep(0.05)
    return does()


_adding = threading.Lock()


def add(title: str, recording: Path) -> str:
    """Make a piece of a recording, which is moved to it; its name."""
    title = " ".join(title.split())
    if not title:
        raise Unfit("A piece needs a title.")
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    slug = "-".join(re.findall(r"[a-z0-9]+", plain))[:48].strip("-") or "piece"
    with _adding:
        number = 1
        while (FOLDER / f"{slug}-{number}").exists():
            number += 1
        piece = FOLDER / f"{slug}-{number}"
        piece.mkdir(parents=True)
        try:
            shutil.move(recording, piece / f"given{recording.suffix.lower()}")
            place = max((one["place"] for one in listed()), default=0) + 1
            write(piece, {"name": piece.name, "title": title, "size": ADDED, "place": place,
                          "by": "", "licence": "", "page": "", "imslp": "", "players": "", "seconds": LENGTHS[0]})
        except BaseException:
            # A folder with no record is listed by no one and removed by no one.
            shutil.rmtree(piece, ignore_errors=True)
            raise
    return piece.name


def give_score(piece: Path, score: Path) -> None:
    """Give a piece its score, which is moved to it, in place of any it has."""
    for old in _given(piece, SCORES):
        old.unlink()
    shutil.move(score, piece / f"given{score.suffix.lower()}")


def remove(piece: Path) -> None:
    shutil.rmtree(piece)
    _shelf.forget(piece.name)


def _given(piece: Path, suffixes: tuple[str, ...]) -> list[Path]:
    return [one for suffix in suffixes if (one := piece / f"given{suffix}").is_file()]


# ─── Listening ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Score:
    """A score as a recording plays it, with the notes due in what is listened to."""

    music: object  # a music21 Score
    quarters: list[float]
    seconds: list[float]
    due: list
    alike: bool = True  # whether it is likely of the recording at all


def run(piece: Path) -> None:
    """Have joe listen to a piece, and keep what comes of it."""
    import librosa

    from Modules import Lineup, Sheet, Sound, Written
    from Modules.Transcribe import listen

    record = read(piece)
    tell = SoFar(piece)
    try:
        try:  # before anything is listened to, so a run that cannot be played back fails at once
            Sound.instruments(tell)
        except Sound.Unfetched as problem:
            raise Unfit(str(problem)) from problem
        tell("recording")
        recording, = _given(piece, RECORDINGS)
        seconds = record["seconds"] or LONGEST
        channels, rate = _sound(recording, seconds + Lineup.OVER)
        over, channels = channels, channels[:, :round(seconds * rate)]
        seconds = min(seconds, channels.shape[1] / rate)
        if seconds < 1:
            raise Unfit("The recording is less than a second long.")

        # The notes first, for whoever watches: a score is slow to read, and joe does not hear by it.
        tell("recording", of=round(seconds, 3))
        music = listen(channels, rate, tell=tell)
        if record["players"]:
            music = music.played_by(record["players"])
        given = _given(piece, SCORES)
        marks = Sheet.marks_heard(music)
        tell("score" if given else "sound", seconds, music.notes,
             bars=[one.second for one in Sheet.bars_heard(music)], phrases=[one.second for one in marks],
             passages=[one.second for one in marks if one.passage])

        score = None
        if given:
            try:
                written = Written.read(given[0])
            except Exception as problem:
                raise Unfit("The score could not be read.") from problem
            try:
                lined = Lineup.line_up(written, librosa.resample(over, orig_sr=rate, target_sr=Lineup.RATE))
            except Lineup.Silent as problem:
                raise Unfit(str(problem)) from problem
            due = Written.played(Written.by_clock(lined.music, lined.quarters, lined.seconds), seconds)
            score = Score(lined.music, lined.quarters, lined.seconds, due, lined.alike)
        recorded = librosa.resample(channels, orig_sr=rate, target_sr=Sound.RATE)
        found = present(piece, recorded.T, seconds, music, score, tell)
        write(piece, {key: record[key] for key in SAID} | found)
    finally:
        tell.over()


def _sound(recording: Path, seconds: float) -> tuple:
    """A recording's channels, as far as that, and their rate. It is read by
    libsndfile alone: ffmpeg, which librosa falls back on, would open more
    than a recording (docs/security.md)."""
    import soundfile

    try:
        with soundfile.SoundFile(recording) as file:
            return file.read(round(seconds * file.samplerate), dtype="float32", always_2d=True).T, file.samplerate
    except soundfile.SoundFileError as problem:
        raise Unfit("The recording could not be read.") from problem


def present(piece: Path, recorded, seconds: float, music, score: Score | None = None,
            tell: Callable[[str], None] = lambda step: None) -> dict:
    """Write a piece's sound and sheet music, the recording's and joe's, and
    say what they are and, when there is a score, how right joe is. `tell` is
    told each step as it begins: "sound", then "sheet"."""
    from Modules import Sheet, Sound
    from Modules.MIDI import MIDI
    from Modules.Scoring import Played, matches, score_notes, score_sounding

    piece.mkdir(parents=True, exist_ok=True)
    tell("sound")
    MIDI(str(piece / "joe.mid"), music).write()
    Sound.keep(recorded, piece / "recording.mp3")
    Sound.keep(Sound.performed(piece / "joe.mid", seconds), piece / "joe.mp3")
    tell("sheet")
    found = [Played(one.start, one.end, one.pitch, one.section) for one in music.notes]
    right, said = None, {}
    if score:
        pairs = matches(score.due, found)
        right = {place for _, place in pairs}
        sheet = Sheet.written(score.music, score.quarters, score.seconds, seconds, score.due,
                              {place for place, _ in pairs})
        sheet.write(piece / "score.musicxml")
        notes = score_notes(score.due, found)
        said = {"score": f"{piece.name}/score.musicxml", "alike": score.alike,
                "notes": {"f1": round(notes.f1, 3), "precision": round(notes.precision, 3),
                          "recall": round(notes.recall, 3)},
                "sounding": round(score_sounding(score.due, found).f1, 3),
                "bars": _told(sheet.bars, score.due, found, pairs)}
    sheet = Sheet.heard(music, right=right)
    sheet.write(piece / "joe.musicxml")
    phrases = [{"name": one.name, "bar": one.bar, "second": one.second} for one in sheet.marks]
    return {"recording": f"{piece.name}/recording.mp3", "lasts": round(seconds, 3),
            "joe": {"audio": f"{piece.name}/joe.mp3", "midi": f"{piece.name}/joe.mid",
                    "score": f"{piece.name}/joe.musicxml",
                    "bars": [{"number": one.number, "second": one.second} for one in sheet.bars],
                    "phrases": phrases,
                    "passages": [phrase for phrase, one in zip(phrases, sheet.marks) if one.passage],
                    "beats": [round(second, 3) for second in music.beats.seconds],
                    "parts": music.beats.parts}} | said


def _told(bars: list, due: list, found: list, pairs: list[tuple[int, int]]) -> list[dict]:
    """Of each bar of the score, when it begins, the notes it has, those joe
    has in it, and those that are right, which are in the bar the score has
    them in."""
    import numpy as np

    starts = [one.second for one in bars]
    meant = {found_at: due[due_at].start for due_at, found_at in pairs}
    counts = [np.searchsorted(starts, seconds, side="right") - 1 for seconds in (
        [one.start for one in due], [meant.get(place, one.start) for place, one in enumerate(found)],
        list(meant.values()))]
    return [{"number": one.number, "second": one.second}
            | {name: int((which == place).sum()) for name, which in zip(("due", "found", "right"), counts)}
            for place, one in enumerate(bars)]


# ─── In the order asked ───────────────────────────────────────────────────────


def at_once() -> int:
    """How many pieces run at once: `JOE_PIECES_AT_ONCE`, or one. One, too,
    for a setting that cannot be read, which `problems` says."""
    raw = os.environ.get("JOE_PIECES_AT_ONCE", "1")
    return int(raw) if raw.isdigit() and 1 <= int(raw) <= 64 else 1


def problems() -> list[str]:
    """Each setting of the pieces' that cannot be read, in a sentence."""
    raw = os.environ.get("JOE_PIECES_AT_ONCE", "1")
    if not raw.isdigit() or not 1 <= int(raw) <= 64:
        return [f"JOE_PIECES_AT_ONCE={raw!r} is not a whole number from 1 to 64"]
    return []


class Runner:
    """Runs pieces in the order asked, so many at once, each in a process of
    its own. A piece asked for is marked so in its record until its run is
    over, so what joe was stopped before running can be run when it starts."""

    def __init__(self, at_once: int | None = None):
        self._at_once = at_once
        self._lock = threading.Lock()
        self._waiting: deque[Path] = deque()
        self._running: dict[Path, subprocess.Popen | None] = {}
        self._working = 0
        self._stopped = False
        self._asked = 0  # when the last piece was asked for, so no two were at once

    def ask(self, piece: Path) -> None:
        """Have a piece run when those asked before it have."""
        with self._lock:
            if self._stopped or piece in self._running or piece in self._waiting:
                return
            if (record := read(piece)) is not None and "asked" not in record:
                self._asked = max(time.time_ns(), self._asked + 1)
                write(piece, record | {"asked": self._asked})
            self._waiting.append(piece)
            if self._working < (self._at_once or at_once()):
                self._working += 1
                threading.Thread(target=self._work, name="joe-pieces", daemon=True).start()

    def resume(self) -> int:
        """Ask again for each piece that was asked for and has not been run,
        in the order it was asked; how many."""
        asked = sorted((one for one in looked()[0] if "asked" in one), key=lambda one: one["asked"])
        for one in asked:
            self.ask(FOLDER / one["name"])
        return len(asked)

    def state(self, piece: Path) -> str:
        """Whether it is "waiting", "running" or, as "", neither."""
        return self.states().get(piece.name, "")

    def states(self) -> dict[str, str]:
        """Of each piece that is waiting or running, by name, which it is."""
        with self._lock:
            return {piece.name: "waiting" for piece in self._waiting} | {piece.name: "running" for piece in self._running}

    def stop(self) -> None:
        """Run no more, and end those that run. Each stays asked for."""
        with self._lock:
            self._stopped = True
            self._waiting.clear()
            for process in self._running.values():
                if process:
                    process.kill()

    def _work(self) -> None:
        while True:
            with self._lock:
                if self._stopped or not self._waiting:
                    self._working -= 1
                    return
                piece = self._waiting.popleft()
                self._running[piece] = None
            # Whatever goes wrong with one piece is its own: it is said of it,
            # its place is given up, and the pieces after it are run.
            try:
                SoFar(piece).over()  # what a run that was stopped had
                problem = self._run_one(piece)
                SoFar(piece).over()
            except Exception as error:
                problem = f"joe could not run it: {error}"
            with self._lock:
                try:
                    _shelf.forget(piece.name)
                    if not self._stopped and (record := read(piece)) is not None and ("asked" in record or problem):
                        record.pop("asked", None)
                        write(piece, record | ({"problem": problem} if problem else {}))
                except Exception as error:
                    # Still asked for in its record, it is run again when joe starts.
                    print(f"joe: what came of {piece.name} could not be kept: {error}", file=sys.stderr, flush=True)
                finally:
                    del self._running[piece]

    def _run_one(self, piece: Path) -> str:
        """Run a piece, and say what went wrong, if anything did."""
        from Modules import Sound

        try:  # fetched here, so that a slow line's wait is not counted against the run's patience
            Sound.instruments(SoFar(piece))
        except Sound.Unfetched as problem:
            return str(problem)
        try:
            with self._lock:
                if self._stopped:
                    return "It was stopped."
                process = self._running[piece] = subprocess.Popen(
                    [sys.executable, "-W", "ignore", "-m", "Modules.Pieces", str(piece)], cwd=ROOT,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                    encoding="utf-8", errors="replace", env=os.environ | {"PYTHONIOENCODING": "utf-8"})
            said = process.communicate(timeout=PATIENCE)[1]
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            return f"It took more than {PATIENCE // 60} minutes."
        except OSError as problem:
            return f"It could not be started: {problem}"
        if process.returncode == 0:
            return ""
        return (said.strip().splitlines() or ["It was stopped."])[-1]


def main(pieces: list[str]) -> int:
    try:
        for piece in pieces:
            run(Path(piece).resolve())
    except Unfit as problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
