"""What joe's pipeline hears of an orchestra.

    uv run python -m evaluation

Runs the pipeline on the first minute of each piece in `evaluation/pieces.py`,
fetched the first time, and scores the `.mid` it writes against the notes that
were played. It ends with status 1 when a piece is under its bar.
"""

import os
import sys
import tempfile
from pathlib import Path

import librosa
import soundfile

from evaluation.pieces import PIECES, Piece
from evaluation.score import TOLERANCE, Played, read_midi, score_notes, score_sounding
from Modules.Audio import Audio
from Modules.Sections import SECTIONS

SECONDS = 60.0


def transcribed(recording: Path, folder: Path) -> list[Played]:
    """The notes of the `.mid` the pipeline writes for a recording."""
    there = str(folder) + os.sep
    audio = Audio(recording.stem, str(recording), there, there, there, 0.1)
    return read_midi(audio.chromas["Raw"].midi.file_path)


def evaluate(piece: Piece) -> bool:
    """Say what a piece scores, and whether that meets its bar, if it has one."""
    piece.fetch()
    with tempfile.TemporaryDirectory() as folder:
        excerpt = Path(folder) / "excerpt.wav"
        samples, rate = librosa.load(piece.audio, sr=None, mono=False, duration=SECONDS)
        soundfile.write(excerpt, samples.T, int(rate))
        found = transcribed(excerpt, Path(folder))
    played = piece.played(SECONDS)
    notes, sounding = score_notes(played, found), score_sounding(played, found)
    met = piece.bar is None or notes.f1 >= piece.bar
    verdict = "watched" if piece.bar is None else f"{'meets' if met else 'UNDER'} {piece.bar:.2f}"
    row = f"{piece.title:38s}{notes.f1:6.2f}{notes.precision:11.2f}{notes.recall:8.2f}{sounding.f1:10.2f}"
    for section in SECTIONS:
        given = [note for note in found if note.section == section]
        row += f"{score_notes(piece.played(SECONDS, section), given).f1:11.2f}"
    print(f"{row}   {verdict}", flush=True)
    return met


if __name__ == "__main__":
    print(f"A note is right when its pitch begins within {TOLERANCE} s of when it was played.\n")
    print(f"{'':38s}{'F1':>6s}{'precision':>11s}{'recall':>8s}{'sounding':>10s}"
          + "".join(f"{section:>11s}" for section in SECTIONS))
    sys.exit(0 if all([evaluate(piece) for piece in PIECES]) else 1)
