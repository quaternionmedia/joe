"""The baseline to listen to and look at: each recording beside joe's `.mid`
of it, and each score beside joe's notes.

    uv run python -m evaluation.show [a piece's name ...]

Writes the pieces to `Data/Pieces/`, which git ignores, beside those added by
hand. Leo's compare page shows them.
"""

import sys
import tempfile
from pathlib import Path

import librosa
import numpy as np

from evaluation.__main__ import SECONDS, transcribe
from evaluation.piece import Piece
from evaluation.pieces import PIECES
from Modules import Pieces, Sound


def show(piece: Piece, place: int) -> dict:
    """Write a piece's folder, and say what is in it."""
    piece.fetch()
    with tempfile.TemporaryDirectory() as there:
        music = transcribe(piece, Path(there)).music
    if piece.players:
        music = music.played_by(piece.players)
    recorded, _ = librosa.load(piece.audio, sr=Sound.RATE, mono=False, duration=SECONDS)
    score = Pieces.Score(piece.music(), *piece.clock(), piece.played(SECONDS))
    folder = Pieces.FOLDER / piece.name
    found = Pieces.present(folder, np.atleast_2d(recorded).T, SECONDS, music, score)
    record = {"name": piece.name, "title": piece.title, "size": piece.size, "place": place, "by": piece.by,
              "licence": piece.licence, "page": piece.page, "imslp": piece.imslp, "players": piece.players,
              "seconds": int(SECONDS)} | found
    Pieces.write(folder, record)
    return record


def main(names: list[str]) -> None:
    for place, piece in enumerate(PIECES):
        if not names or piece.name in names:
            print(f"{piece.title}: {show(piece, place)['notes']['f1']:.2f}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
