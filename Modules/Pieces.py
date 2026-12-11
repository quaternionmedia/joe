"""Pieces: each a recording, beside what joe hears in it, and beside its score
when there is one.

A piece is a folder of `Data/Pieces/`, with `piece.json` saying what it is and
what came of it. `add` makes one of a recording, `give_score` gives it a score,
and `run` has joe listen: the sound and the sheet music of both, how many of
the score's notes joe has, and where. The same recording and score come to the
same each time.

    uv run python -m Modules.Pieces Data/Pieces/<piece>

runs one. A `Runner` runs them one after another, each in a process of its own.
"""

import json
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
FOLDER = ROOT / "Data" / "Pieces"
RECORD = "piece.json"
ADDED = "added"  # the size of a piece that was: the others are the evaluation's

RECORDINGS = (".wav", ".mp3", ".ogg", ".oga", ".flac")
SCORES = (".mxl", ".musicxml", ".xml", ".mid", ".midi")
# Who plays it, when that is said: one of `Sections.PLAYERS`, or "" for joe to judge.
PLAYERS = ("", "piano", "organ", "strings", "woodwinds", "brass")
# How much of a recording is listened to, in seconds: 0 is all of it.
LENGTHS = (60, 180, 0)
LONGEST = 1800  # as long as all of it may be
PATIENCE = 1800  # seconds a run may take
# What a piece is said to be, which a run leaves as it is.
SAID = ("name", "title", "size", "place", "by", "licence", "page", "imslp", "players", "seconds")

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
    pieces = [read(one.parent) for one in FOLDER.glob(f"*/{RECORD}")]
    return sorted((one for one in pieces if one), key=lambda one: (one["place"], one["name"]))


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
        shutil.move(recording, piece / f"given{recording.suffix.lower()}")
        place = max((one["place"] for one in listed()), default=0) + 1
        write(piece, {"name": piece.name, "title": title, "size": ADDED, "place": place,
                      "by": "", "licence": "", "page": "", "imslp": "", "players": "", "seconds": LENGTHS[0]})
    return piece.name


def give_score(piece: Path, score: Path) -> None:
    """Give a piece its score, which is moved to it, in place of any it has."""
    for old in _given(piece, SCORES):
        old.unlink()
    shutil.move(score, piece / f"given{score.suffix.lower()}")


def remove(piece: Path) -> None:
    shutil.rmtree(piece)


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

    from Modules import Lineup, Sound, Written
    from Modules.Transcribe import listen

    record = read(piece)
    recording, = _given(piece, RECORDINGS)
    seconds = record["seconds"] or LONGEST
    channels, rate = _sound(recording, seconds + Lineup.OVER)
    over, channels = channels, channels[:, :round(seconds * rate)]
    seconds = min(seconds, channels.shape[1] / rate)
    if seconds < 1:
        raise Unfit("The recording is less than a second long.")

    score = None
    if given := _given(piece, SCORES):
        try:
            written = Written.read(given[0])
        except Exception as problem:
            raise Unfit("The score could not be read.") from problem
        lined = Lineup.line_up(written, librosa.resample(over, orig_sr=rate, target_sr=Lineup.RATE))
        due = Written.played(Written.by_clock(lined.music, lined.quarters, lined.seconds), seconds)
        score = Score(lined.music, lined.quarters, lined.seconds, due, lined.alike)

    music = listen(channels, rate)
    if record["players"]:
        music = music.played_by(record["players"])
    recorded = librosa.resample(channels, orig_sr=rate, target_sr=Sound.RATE)
    found = present(piece, recorded.T, seconds, music, score)
    write(piece, {key: record[key] for key in SAID} | found)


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


def present(piece: Path, recorded, seconds: float, music, score: Score | None = None) -> dict:
    """Write a piece's sound and sheet music, the recording's and joe's, and
    say what they are and, when there is a score, how right joe is."""
    from Modules import Sheet, Sound
    from Modules.MIDI import MIDI
    from Modules.Scoring import Played, matches, score_notes, score_sounding

    piece.mkdir(parents=True, exist_ok=True)
    MIDI(str(piece / "joe.mid"), music).write()
    Sound.keep(recorded, piece / "recording.mp3")
    Sound.keep(Sound.performed(piece / "joe.mid", seconds), piece / "joe.mp3")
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
    return {"recording": f"{piece.name}/recording.mp3", "lasts": round(seconds, 3),
            "joe": {"audio": f"{piece.name}/joe.mp3", "midi": f"{piece.name}/joe.mid",
                    "score": f"{piece.name}/joe.musicxml",
                    "bars": [{"number": one.number, "second": one.second} for one in sheet.bars]}} | said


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


# ─── One after another ────────────────────────────────────────────────────────


class Runner:
    """Runs pieces one after another, in the order asked, each in a process of its own."""

    def __init__(self):
        self._lock = threading.Lock()
        self._waiting: deque[Path] = deque()
        self._running: Path | None = None
        self._process: subprocess.Popen | None = None

    def ask(self, piece: Path) -> None:
        """Have a piece run when those asked before it have."""
        with self._lock:
            if piece == self._running or piece in self._waiting:
                return
            self._waiting.append(piece)
            if self._running is None:
                self._running = self._waiting.popleft()
                threading.Thread(target=self._run, name="joe-pieces", daemon=True).start()

    def state(self, piece: Path) -> str:
        """Whether it is "waiting", "running" or, as "", neither."""
        return self.states().get(piece.name, "")

    def states(self) -> dict[str, str]:
        """Of each piece that is waiting or running, by name, which it is."""
        with self._lock:
            waiting = {piece.name: "waiting" for piece in self._waiting}
            return waiting | ({self._running.name: "running"} if self._running else {})

    def stop(self) -> None:
        """Run no more, and end the one that runs."""
        with self._lock:
            self._waiting.clear()
            if self._process:
                self._process.kill()

    def _run(self) -> None:
        while True:
            problem = self._run_one(self._running)
            with self._lock:
                if problem and (record := read(self._running)):
                    write(self._running, record | {"problem": problem})
                self._process = None
                self._running = self._waiting.popleft() if self._waiting else None
                if self._running is None:
                    return

    def _run_one(self, piece: Path) -> str:
        """Run a piece, and say what went wrong, if anything did."""
        try:
            with self._lock:
                self._process = subprocess.Popen(
                    [sys.executable, "-W", "ignore", "-m", "Modules.Pieces", str(piece)], cwd=ROOT,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                    encoding="utf-8", errors="replace", env=os.environ | {"PYTHONIOENCODING": "utf-8"})
            said = self._process.communicate(timeout=PATIENCE)[1]
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.communicate()
            return f"It took more than {PATIENCE // 60} minutes."
        except OSError as problem:
            return f"It could not be started: {problem}"
        if self._process.returncode == 0:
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
