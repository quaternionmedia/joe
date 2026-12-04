"""joe in the performing family: a hub's cue, taken and reported.

The hub fires a cue and delivers each member its part of the cue's `family`
block. joe's part is one of three, and joe is the family's audio at the bench:

- a take: `{"take": {"notes": ["C4", "E4"], "seconds_per_note": 0.5}}`. joe
  synthesizes those notes as a recording, saves it where the page's own
  recordings go, and runs the pipeline on it; the state names the file and how
  many note events the pipeline found in it.
- `{"say": {"text": "...", "voice": "system" | "formant"}}`: speech at the bench,
  through vox's synthesizer and joe's output; the state names what was said.
- `{"listen": {"seconds": 4, "hint": "koppen", "language": "sv"}}`: the bench's
  microphone for that long, transcribed; the state says what was heard and, with
  a hint, whether every word of it was.

Each takes seconds, so the cue is answered at once with `busy` and the work runs
on a worker of its own; `GET /family/state` says when it is done.

Work runs one piece at a time, in the order the cues came. A cue that is not
understood is refused whole and changes nothing, not even the last cue.

These are the routes of the family contract, `family/1`, which hearth
publishes (its docs/contract.md). Beside the cue and the state, joe says what
it is (`identity`), names the running joe that took each cue (`instance`), and
tells a follower the state at every change (`latest`).
"""

from __future__ import annotations

import io
import json
import os
import queue
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable

CONTRACT = "family/1"
# The version of the contract's vector set joe's suite replays
# (tests/test_family_conformance.py).
CONFORMANCE = "0.0.1"
NAME = "joe"
FAMILY = "performer-display"
VERBS = ("take", "say", "listen")

NOTE = re.compile(r"^([A-G])([#b]?)(-?\d)$")
SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
MAX_NOTES = 16
# The pipeline drops a note shorter than its 0.1 s minimum duration.
SECONDS_PER_NOTE = (0.1, 4.0)
DEFAULT_SECONDS_PER_NOTE = 0.5
RATE = 22050
MAX_SAY = 500                  # characters
VOICES = ("system", "formant")  # vox's real system voice, and its formant synthesizer
LISTEN_SECONDS = (0.5, 30.0)
LANGUAGE = re.compile(r"^(auto|[a-z]{2,3})$")
WORD = re.compile(r"[^\w']+")


class NotUnderstood(ValueError):
    """A cue or an action joe cannot act on; answered 422 with this message."""


def note_number(name) -> int:
    """MIDI number of a note name such as C4, F#3 or Bb2 (C4 is 60)."""
    match = NOTE.match(name) if isinstance(name, str) else None
    if match is None:
        raise NotUnderstood(f"{name!r} is not a note name like C4, F#3 or Bb2")
    letter, accidental, octave = match.groups()
    number = 12 * (int(octave) + 1) + SEMITONE[letter] + {"#": 1, "b": -1, "": 0}[accidental]
    if not 0 <= number <= 127:
        raise NotUnderstood(f"{name!r} is outside the MIDI range")
    return number


def parse_action(action) -> tuple[str, tuple]:
    """The verb an action names and what it asks of it, or NotUnderstood."""
    if not isinstance(action, dict) or len(action) != 1 or next(iter(action)) not in VERBS:
        keys = sorted(action) if isinstance(action, dict) else type(action).__name__
        raise NotUnderstood('joe understands one action, {"take": {...}}, {"say": {...}} '
                            f'or {{"listen": {{...}}}}; got {keys}')
    verb = next(iter(action))
    return verb, {"take": parse_take, "say": parse_say, "listen": parse_listen}[verb](action)


def parse_say(action) -> tuple[str, str]:
    """What to say, and in which of vox's voices."""
    say = action["say"]
    if not isinstance(say, dict):
        raise NotUnderstood("say must be an object with text and, if you like, voice")
    unknown = sorted(set(say) - {"text", "voice"})
    if unknown:
        raise NotUnderstood(f"say has keys joe does not know: {unknown}")
    text = say.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_SAY:
        raise NotUnderstood(f"say.text must be words, 1 to {MAX_SAY} characters")
    voice = say.get("voice", "system")
    if voice not in VOICES:
        raise NotUnderstood(f"say.voice must be one of {', '.join(VOICES)}")
    return text.strip(), voice


def parse_listen(action) -> tuple[float, str | None, str | None]:
    """How long to listen, the words expected if any, and their language."""
    listen = action["listen"]
    if not isinstance(listen, dict):
        raise NotUnderstood("listen must be an object with seconds, and hint and language if you like")
    unknown = sorted(set(listen) - {"seconds", "hint", "language"})
    if unknown:
        raise NotUnderstood(f"listen has keys joe does not know: {unknown}")
    seconds = listen.get("seconds", 4)
    lo, hi = LISTEN_SECONDS
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not lo <= seconds <= hi:
        raise NotUnderstood(f"listen.seconds must be a number from {lo} to {hi}")
    hint = listen.get("hint")
    if hint is not None and (not isinstance(hint, str) or not hint.strip() or len(hint) > MAX_SAY):
        raise NotUnderstood("listen.hint must be the words expected")
    language = listen.get("language")
    if language is not None and (not isinstance(language, str) or not LANGUAGE.match(language)):
        raise NotUnderstood("listen.language must be a language code like sv or en, or auto")
    return float(seconds), (hint.strip() if hint else None), language


def words(text: str) -> list[str]:
    """Text as the words in it, for comparing what was heard with what was hoped for."""
    return [w for w in WORD.split(text.casefold()) if w]


def heard_all(hint: str, text: str) -> bool:
    """Whether every word of the hint is among the words heard."""
    said = set(words(text))
    return all(w in said for w in words(hint))


def parse_take(action) -> tuple[list[int], float]:
    """The MIDI notes and seconds per note an action asks for, or NotUnderstood."""
    take = action["take"]
    if not isinstance(take, dict):
        raise NotUnderstood("take must be an object with notes and seconds_per_note")
    unknown = sorted(set(take) - {"notes", "seconds_per_note"})
    if unknown:
        raise NotUnderstood(f"take has keys joe does not know: {unknown}")
    notes = take.get("notes")
    if not isinstance(notes, list) or not 1 <= len(notes) <= MAX_NOTES:
        raise NotUnderstood(f"take.notes must be a list of 1 to {MAX_NOTES} note names")
    midi = [note_number(n) for n in notes]
    seconds = take.get("seconds_per_note", DEFAULT_SECONDS_PER_NOTE)
    lo, hi = SECONDS_PER_NOTE
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not lo <= seconds <= hi:
        raise NotUnderstood(f"take.seconds_per_note must be a number from {lo} to {hi}")
    return midi, float(seconds)


def synthesize(midi: list[int], seconds: float, rate: int = RATE) -> bytes:
    """The notes, one after another, as a 16-bit WAV file.

    Each note has five partials falling off as 1/n, because the pipeline's
    harmonic check looks for overtones and a bare sine has none -- the recipe
    of the walkthrough's own fixture.
    """
    import numpy as np
    import soundfile

    def note(number: int):
        frequency = 440.0 * 2 ** ((number - 69) / 12)
        t = np.arange(int(seconds * rate)) / rate
        tone = sum(np.sin(2 * np.pi * frequency * k * t) / k for k in range(1, 6))
        # 10 ms in and 50 ms out, so no note starts or ends on a click.
        return tone * np.minimum(1.0, np.minimum(t / 0.01, (seconds - t) / 0.05))

    signal = np.concatenate([note(m) for m in midi])
    signal = 0.5 * signal / np.abs(signal).max()
    out = io.BytesIO()
    soundfile.write(out, signal, rate, format="WAV", subtype="PCM_16")
    return out.getvalue()


def events(process_data: dict, track: str) -> int:
    """Every note event the pipeline found in one track, across its transforms."""
    return sum(len(note["start_dur"])
               for transform in process_data["audio"][track]["chroma"].values()
               for note in transform["midi"]["notes"])


def result_for(output_dir: Path, track: str) -> dict | None:
    """The newest Process_Data JSON under `output_dir` that holds `track`."""
    found = sorted(Path(output_dir).glob("**/Process_Data_*.json"),
                   key=lambda f: f.stat().st_mtime, reverse=True)
    for path in found:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if track in (data.get("audio") or {}):
            return data
    return None


class Member:
    """joe's side of the family routes: the last cue, and the takes it asked for.

    `run(path)` runs the pipeline on one recording and returns its exit
    status; `output_dir` is where the pipeline writes its Process_Data.
    `speak(text, voice)` says text at the bench and returns what it made, and
    `hear(seconds, hint, language)` listens and returns `{"text", ...}`; a joe
    given neither refuses say and listen. `version` is the API's own.
    """

    def __init__(self, audio_dir: Path, output_dir: Path, run: Callable[[Path], int],
                 version: str = "0", speak: Callable[[str, str], dict] | None = None,
                 hear: Callable[[float, str | None, str | None], dict] | None = None):
        self.speak = speak
        self.hear = hear
        self.audio_dir = Path(audio_dir)
        self.output_dir = Path(output_dir)
        self.run = run
        self.version = version
        # This running joe, new at every start: each answer to a cue carries it,
        # so a hub never credits a delivery to the joe before a restart.
        self.instance = uuid.uuid4().hex[:12]
        self.cue: dict | None = None
        # How many times the cue or the state has changed, for a follower.
        self._changes = 0
        self._latest: dict | None = None
        self._error: str | None = None
        self._pending = 0
        self._lock = threading.Lock()
        self._takes: queue.Queue = queue.Queue()
        self._worker: threading.Thread | None = None

    def identity(self) -> dict:
        """What this joe is, so a reader can tell it from anything else on the port."""
        return {"member": NAME, "family": FAMILY, "version": self.version,
                "contract": CONTRACT, "conformance": CONFORMANCE, "verbs": list(VERBS),
                "instance": self.instance, "pid": os.getpid()}

    def state(self) -> dict:
        with self._lock:
            return self._state()

    def snapshot(self) -> dict:
        """The last cue taken and the state, as `GET /family/state` answers."""
        with self._lock:
            return self._snapshot()

    def latest(self) -> tuple[int, dict]:
        """The count of changes so far and the snapshot now, read together: a
        follower sends the snapshot on whenever the count has moved."""
        with self._lock:
            return self._changes, self._snapshot()

    def _state(self) -> dict:
        return {"latest": self._latest, "busy": self._pending > 0, "error": self._error}

    def _snapshot(self) -> dict:
        return {"member": NAME, "cue": self.cue, "state": self._state()}

    def receive(self, cue, action) -> dict:
        """Accept a cue's take and start it, returning the state; or NotUnderstood."""
        if not isinstance(cue, dict):
            raise NotUnderstood("cue must be an object: number, name and fired_at")
        verb, asked = parse_action(action)
        if verb == "say" and self.speak is None:
            raise NotUnderstood("this joe has no voice out: say is not taken here")
        if verb == "listen" and self.hear is None:
            raise NotUnderstood("this joe has no microphone in: listen is not taken here")
        with self._lock:
            if self._worker is None:
                # One worker for the life of the process, so takes run in turn.
                # Started before the cue is recorded: a cue joe fails to act on
                # changes nothing either.
                worker = threading.Thread(target=self._work, name="joe-family", daemon=True)
                worker.start()
                self._worker = worker
            self.cue = cue
            self._pending += 1
            self._changes += 1
            self._takes.put((verb, cue, asked))
            return self._state()

    def _work(self) -> None:
        while True:
            verb, cue, asked = self._takes.get()
            try:
                doing = {"take": self._take, "say": self._say, "listen": self._listen}[verb]
                latest, error = doing(cue, *asked), None
            except Exception as exc:  # noqa: BLE001 -- reported in the state, not raised
                latest, error = None, f"{type(exc).__name__}: {exc}"
            with self._lock:
                if latest is not None:
                    self._latest = latest
                self._error = error
                self._pending -= 1
                self._changes += 1

    def _take(self, cue: dict, midi: list[int], seconds: float) -> dict:
        number = re.sub(r"[^A-Za-z0-9.-]", "-", str(cue.get("number", "")))[:16].strip(".") or "none"
        name = f"cue-{number}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.wav"
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        path = self.audio_dir / name
        path.write_bytes(synthesize(midi, seconds))
        status = self.run(path)
        if status != 0:
            raise RuntimeError(f"the pipeline exited {status} on {name}")
        track = path.stem
        data = result_for(self.output_dir, track)
        if data is None:
            raise RuntimeError(f"the pipeline wrote no result for {name} under {self.output_dir}")
        return {"file": name, "events": events(data, track)}

    def _say(self, cue: dict, text: str, voice: str) -> dict:
        return {"said": text, "voice": voice, **(self.speak(text, voice) or {})}

    def _listen(self, cue: dict, seconds: float, hint: str | None, language: str | None) -> dict:
        heard = self.hear(seconds, hint, language) or {}
        text = str(heard.get("text", "")).strip()
        return {"heard": text, "hint": hint, "language": language, "seconds": seconds,
                "matched": heard_all(hint, text) if hint else None}
