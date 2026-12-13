"""The baseline to listen to and look at: each recording beside joe's `.mid`
of it, and each score beside joe's notes.

    uv run python -m evaluation.show [--held-out] [a piece's name ...]

Writes the pieces to `Data/Pieces/`, which git ignores, beside those added by
hand. Leo's Scores page shows them. The pieces held out are written only when
`--held-out` asks, as they are scored only then (`python -m evaluation`).
"""

import argparse
import sys
import tempfile
from pathlib import Path

import librosa
import numpy as np

from evaluation.__main__ import SECONDS, chosen, transcribe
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


def main(names: list[str] | None = None) -> int:
    asked = argparse.ArgumentParser(prog="python -m evaluation.show", description=__doc__.split("\n\n")[0])
    asked.add_argument("names", nargs="*", metavar="piece", help="the pieces to write, or all of them")
    asked.add_argument("--held-out", action="store_true", help="write the pieces held out, and only them")
    asked = asked.parse_args(names)
    pieces = chosen(asked.names, asked.held_out)
    if isinstance(pieces, str):
        print(f"{pieces}; there are {', '.join(piece.name for piece in PIECES)}" if pieces.startswith("no such")
              else pieces, file=sys.stderr)
        return 2
    try:
        Sound.instruments(lambda step: print("Downloading the instruments joe plays its notes on…", flush=True))
    except Sound.Unfetched as problem:
        print(problem, file=sys.stderr)
        return 1
    for piece in pieces:
        print(f"{piece.title}: {show(piece, PIECES.index(piece))['notes']['f1']:.2f}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
