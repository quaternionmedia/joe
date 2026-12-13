"""When each note of a score falls in a recording of it.

    uv run python -m evaluation.align bach-organ

Lines up the pieces named, or every one that has no published timing, and
keeps what it finds in `evaluation/timings/`. A piece with a published timing
is not lined up: it is measured against that, which joe had no hand in.
"""

import csv
import sys
from pathlib import Path

import librosa

from evaluation.piece import TIMINGS
from Modules.Lineup import OVER, RATE, line_up

SECONDS = 60.0 + OVER  # lined up, of a recording: what is scored, and some over


def keep(timing: list[tuple[float, float]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as lines:
        writer = csv.writer(lines, lineterminator="\n")
        writer.writerow(["quarter", "second"])
        writer.writerows([f"{quarter:.6g}", f"{second:.3f}"] for quarter, second in timing)


def main(names: list[str]) -> int:
    from evaluation.pieces import PIECES

    if published := [piece.name for piece in PIECES if piece.name in names and piece.timing is not None]:
        print(f"with a published timing, so not lined up: {', '.join(published)}", file=sys.stderr)
        return 2
    for piece in PIECES:
        if piece.timing is None and (not names or piece.name in names):
            piece.fetch()
            channels, _ = librosa.load(piece.audio, sr=RATE, mono=False, duration=SECONDS)
            found = line_up(piece.music(), channels)
            keep(list(zip(found.quarters, found.seconds)), TIMINGS / f"{piece.name}.csv")
            print(f"{piece.name}: {found.quarters[-1]:g} quarter notes by {found.seconds[-1]:.1f} s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
