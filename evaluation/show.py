"""The baseline to listen to and look at: each recording beside joe's `.mid`
of it, and each score beside joe's notes.

    uv run --group listen python -m evaluation.show [a piece's name ...]

Writes `Data/Baseline/`, which git ignores: a folder for each piece, and
`baseline.json`, which says what is in them. Leo's compare page shows it.
"""

import json
import sys
import tempfile
from pathlib import Path

import librosa
import numpy as np
import soundfile

from evaluation.__main__ import SECONDS, transcribe
from evaluation.piece import FOLDER as FETCHED
from evaluation.piece import Piece
from evaluation.pieces import PIECES
from evaluation.score import read_midi, score_notes, score_sounding
from evaluation.sheet import Bar, sheets

FOLDER = FETCHED.parent / "Baseline"
RATE = 44100
LOUDNESS = 0.09  # every sound's, as the root of its mean square, so none is judged by how loud it is
TAIL = 1.0  # seconds a last note is left to die away


def show(piece: Piece) -> dict:
    """Write a piece's folder, and say what is in it."""
    piece.fetch()
    folder = FOLDER / piece.name
    folder.mkdir(parents=True, exist_ok=True)
    midi = folder / "joe.mid"
    with tempfile.TemporaryDirectory() as there:
        midi.write_bytes(transcribe(piece, Path(there)).read_bytes())

    found = read_midi(midi)
    recorded, _ = librosa.load(piece.audio, sr=RATE, mono=False, duration=SECONDS)
    _keep(np.atleast_2d(recorded).T, folder / "recording.mp3")
    _keep(performed(midi), folder / "joe.mp3")
    both = sheets(piece, found, SECONDS)
    both.score.write("musicxml", fp=folder / "score.musicxml")
    both.heard.write("musicxml", fp=folder / "joe.musicxml")

    played = piece.played(SECONDS)
    notes, sounding = score_notes(played, found), score_sounding(played, found)
    return {"name": piece.name, "title": piece.title, "size": piece.size, "by": piece.by,
            "licence": piece.licence, "page": piece.page, "imslp": piece.imslp,
            "recording": f"{piece.name}/recording.mp3", "score": f"{piece.name}/score.musicxml",
            "joe": {"audio": f"{piece.name}/joe.mp3", "midi": f"{piece.name}/joe.mid",
                    "score": f"{piece.name}/joe.musicxml"},
            "notes": {"f1": round(notes.f1, 3), "precision": round(notes.precision, 3),
                      "recall": round(notes.recall, 3)},
            "sounding": round(sounding.f1, 3),
            "bars": [_told(one) for one in both.bars]}


def _told(one: Bar) -> dict:
    return {"number": one.number, "second": one.second, "due": one.due, "found": one.found, "right": one.right}


def performed(midi: Path) -> np.ndarray:
    """A `.mid` as it sounds, each track on its own instrument."""
    import pretty_midi
    import tinysoundfont

    synth = tinysoundfont.Synth(samplerate=RATE)
    font = synth.sfload(str(Path(pretty_midi.__file__).parent / "TimGM6mb.sf2"))
    events = []  # when, whether a note begins, and which
    for channel, instrument in enumerate(pretty_midi.PrettyMIDI(str(midi)).instruments):
        synth.program_select(channel, font, 0, instrument.program)
        for note in instrument.notes:
            if note.start < SECONDS:
                events.append((note.start, True, channel, note.pitch, note.velocity))
                events.append((min(note.end, SECONDS), False, channel, note.pitch, 0))
    sound, at = [], 0

    def sounds_until(second: float) -> None:
        nonlocal at
        until = round(second * RATE)
        if until > at:
            sound.append(np.frombuffer(bytes(synth.generate(until - at)), dtype=np.float32).reshape(-1, 2))
            at = until

    # sorted, so a pitch that ends as it begins again ends first
    for when, begins, channel, pitch, velocity in sorted(events):
        sounds_until(when)
        if begins:
            synth.noteon(channel, pitch, velocity)
        else:
            synth.noteoff(channel, pitch)
    sounds_until(SECONDS + TAIL)
    return np.concatenate(sound)


def _keep(samples: np.ndarray, path: Path) -> None:
    samples = samples * (LOUDNESS / max(float(np.sqrt((samples ** 2).mean())), 1e-6))
    soundfile.write(path, samples / max(1.0, float(np.abs(samples).max())), RATE, format="MP3")


def main(names: list[str]) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    told = FOLDER / "baseline.json"
    shown = {}
    if told.is_file():
        shown = {piece["name"]: piece for piece in json.loads(told.read_text(encoding="utf-8"))["pieces"]}
    for piece in PIECES:
        if names and piece.name not in names:
            continue
        shown[piece.name] = show(piece)
        # Told as it goes, so the first can be looked at before the last is done.
        pieces = [shown[each.name] for each in PIECES if each.name in shown]
        told.write_text(json.dumps({"seconds": SECONDS, "pieces": pieces}, ensure_ascii=False, indent=1) + "\n",
                        encoding="utf-8")
        print(f"{piece.title}: {shown[piece.name]['notes']['f1']:.2f}", flush=True)
    print(FOLDER)


if __name__ == "__main__":
    main(sys.argv[1:])
