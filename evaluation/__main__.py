"""What joe's pipeline hears, against what was played.

    uv run python -m evaluation [--held-out] [--keep] [a piece's name ...]

Runs the pipeline on the first minute of each piece in `evaluation/pieces.py`,
or of the ones named, fetched the first time, and scores the `.mid` it writes
against the notes that were played, and its phrases against where the score
says a theme is taken up, if it says. Beside each score is how far it is from
the one in `evaluation/baseline.json`, and it ends with status 1 when a piece
has fallen from it. `--keep` makes these scores the baseline.

The pieces `HELD_OUT` names are left out, and `--held-out` scores them and only
them: joe is never set on them, so how it does on them is how it does on music
it has not been set on. Look at them when a change is done, not while it is
being made.
"""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

import librosa
import soundfile

from evaluation.piece import SIZES, Piece
from evaluation.pieces import HELD_OUT, PIECES
from Modules.Audio import Audio
from Modules.MIDI import MIDI
from Modules.Scoring import (BEAT_TOLERANCE, PHRASE_TOLERANCE, TOLERANCE, Played, Ruled, read_beats, read_marks,
                             read_midi, score_beats, score_notes, score_phrases, score_pulse, score_sounding)
from Modules.Sections import SECTIONS

SECONDS = 60.0
BASELINE = Path(__file__).resolve().parent / "baseline.json"
FALLEN = 0.02  # how far under the baseline a piece may be and still be said to keep to it


def transcribe(piece: Piece, folder: Path) -> MIDI:
    """What the pipeline hears in the piece's first minute, its files in a folder."""
    excerpt = folder / "excerpt.wav"
    samples, rate = librosa.load(piece.audio, sr=None, mono=False, duration=SECONDS)
    soundfile.write(excerpt, samples.T, int(rate))
    there = str(folder) + os.sep
    audio = Audio(excerpt.stem, str(excerpt), there, there, there, 0.1)
    return audio.chromas["Raw"].midi


def evaluate(piece: Piece, found: list[Played], heard: Ruled, phrases: list[float], baseline: dict) -> dict:
    """Say what a piece scores, and return it."""
    played = piece.played(SECONDS)
    notes, sounding = score_notes(played, found), score_sounding(played, found)
    ruled = piece.ruled(SECONDS)
    beats, bars = score_pulse(ruled.beats, _within(heard.beats)), score_beats(ruled.bars, _within(heard.bars))
    was = baseline.get(piece.name)
    row = f"  {piece.title:46s}{notes.f1:6.2f}" + (f"{notes.f1 - was['notes']:+7.2f}" if was else f"{'new':>7s}")
    row += f"{notes.precision:11.2f}{notes.recall:8.2f}{sounding.f1:10.2f}{beats:8.2f}{bars:7.2f}"
    scored = {"notes": round(notes.f1, 3), "sounding": round(sounding.f1, 3),
              "beats": round(beats, 3), "bars": round(bars, 3)}
    if themes := piece.themes(SECONDS):
        scored["phrases"] = round(score_phrases(themes, _within(phrases)), 3)
        row += f"{scored['phrases']:9.2f}{score_phrases(themes, _within(heard.bars)):10.2f}"
    else:
        row += f"{'':19s}"
    for section in SECTIONS:
        due = piece.played(SECONDS, section)
        given = [note for note in found if note.section == section]
        row += f"{score_notes(due, given).f1:11.2f}" if due else f"{'':11s}"
    print(row.rstrip(), flush=True)
    return scored


def _within(seconds: list[float]) -> list[float]:
    return [second for second in seconds if second < SECONDS]


def fallen(scores: dict, baseline: dict) -> list[str]:
    """The pieces whose notes are further under the baseline than they may be."""
    return [name for name, score in scores.items()
            if name in baseline and score["notes"] < baseline[name]["notes"] - FALLEN]


def chosen(names: list[str], held_out: bool) -> list[Piece]:
    """The pieces asked for, of those held out or of the others: every one of
    them when none is named. ValueError says what is wrong with the asking."""
    if unknown := sorted(set(names) - {piece.name for piece in PIECES}):
        raise ValueError(f"no such piece: {', '.join(unknown)}; there are {', '.join(piece.name for piece in PIECES)}")
    if astray := sorted({name for name in names if (name in HELD_OUT) != held_out}):
        raise ValueError(f"not held out, so not taken with --held-out: {', '.join(astray)}" if held_out
                         else f"held out, so taken only with --held-out: {', '.join(astray)}")
    return [piece for piece in PIECES if (piece.name in HELD_OUT) == held_out and (not names or piece.name in names)]


def place(piece: Piece) -> int:
    """Where a piece comes when they are listed: those held out after the
    rest, so that adding one moves no other."""
    return sorted(PIECES, key=lambda one: one.name in HELD_OUT).index(piece)


def main(argv: list[str] | None = None) -> int:
    asked = argparse.ArgumentParser(prog="python -m evaluation", description=__doc__.split("\n")[0])
    asked.add_argument("names", nargs="*", metavar="piece", help="the pieces to score, or all of them")
    asked.add_argument("--held-out", action="store_true", help="score the pieces held out, and only them")
    asked.add_argument("--keep", action="store_true", help="make these scores the baseline")
    asked = asked.parse_args(argv)
    try:
        pieces = chosen(asked.names, asked.held_out)
    except ValueError as problem:
        print(problem, file=sys.stderr)
        return 2

    baseline = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.is_file() else {}
    print(f"A note is right when its pitch begins within {TOLERANCE} s of when it was played, and a beat\n"
          f"or a bar within {BEAT_TOLERANCE} s; a beat may be half of the score's, or two or three of them.\n"
          f"A phrase is right when it begins within {PHRASE_TOLERANCE:g} s of where a part takes up a theme, in a\n"
          f"score that letters them: `phrases` is how many of joe's are, and `its bars` how many\n"
          f"of the bars they are among.\n")
    if asked.held_out:
        print("Held out: joe has never been set on these, and is not to be.\n")
    print(f"{'':48s}{'F1':>6s}{'change':>7s}{'precision':>11s}{'recall':>8s}{'sounding':>10s}{'beats':>8s}{'bars':>7s}"
          f"{'phrases':>9s}{'its bars':>10s}" + "".join(f"{section:>11s}" for section in SECTIONS))
    scores = {}
    for size in SIZES:
        sized = [piece for piece in pieces if piece.size == size]
        if sized:
            print(size)
        for piece in sized:
            piece.fetch()
            with tempfile.TemporaryDirectory() as folder:
                written = transcribe(piece, Path(folder)).file_path
                found, heard = read_midi(written), read_beats(written)
                phrases = [second for second, _ in read_marks(written)]
            scores[piece.name] = evaluate(piece, found, heard, phrases, baseline)

    if asked.keep:
        baseline |= scores
        kept = {piece.name: baseline[piece.name] for piece in PIECES if piece.name in baseline}
        BASELINE.write_text(json.dumps(kept, indent=2) + "\n", encoding="utf-8")
        return 0
    if under := fallen(scores, baseline):
        print(f"\nUnder the baseline: {', '.join(under)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
