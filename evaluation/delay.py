"""How much later a recording's sound falls in another copy of it.

    uv run python -m evaluation.delay schubert-sonata another-copy.wav

A published timing was taken of its makers' own copy of a recording, which need
not begin where the one fetched here does: the padding an `.mp3` is decoded
with moves it by 25 ms. This lines up the sound of the two copies, in three
stretches of their first half minute, and says the `delay` the piece wants in
`evaluation/pieces.py`: the seconds its timing is moved by, to be this
recording's.
"""

import argparse
import sys
from pathlib import Path

import librosa
import numpy as np

from evaluation.pieces import PIECES

RATE = 44100
STRETCHES = ((2.0, 8.0), (10.0, 8.0), (18.0, 8.0))  # where each begins and how long it lasts, in seconds
WITHIN = 0.2  # seconds apart, at most, that the two copies are looked for
ALIKE = 0.9  # how alike two copies of one recording are at the least, lined up: 1 is the same sound
APART = 0.001  # seconds the stretches may differ by, and the two still be one recording at one speed


def later(ours: np.ndarray, theirs: np.ndarray) -> tuple[int, float]:
    """How many samples later the sound of `ours` falls in `theirs`, and how
    alike the two are, lined up so."""
    ours, theirs = ours - ours.mean(), theirs - theirs.mean()
    size = 1 << (len(ours) + len(theirs)).bit_length()
    together = np.fft.irfft(np.fft.rfft(theirs, size) * np.conj(np.fft.rfft(ours, size)), size)
    reach = round(WITHIN * RATE)
    lags = np.r_[0:reach + 1, -reach:0]  # a copy that is earlier is at the end of what an FFT lines up
    best = int(lags[np.argmax(together[lags])])
    return best, float(together[best] / np.sqrt((ours @ ours) * (theirs @ theirs)))


def delay(ours: Path, theirs: Path, say=lambda line: None) -> float | None:
    """The seconds a timing taken of `theirs` is moved by to be that of
    `ours`, or None when the two do not line up as one recording."""
    most = max(begins + lasts for begins, lasts in STRETCHES)
    one, other = (librosa.load(path, sr=RATE, mono=True, duration=most)[0] for path in (ours, theirs))
    found = []
    for begins, lasts in STRETCHES:
        cut = slice(round(begins * RATE), round((begins + lasts) * RATE))
        samples, alike = later(one[cut], other[cut])
        say(f"from {begins:g} s: {samples / RATE * 1000:+.2f} ms later in the other copy, alike {alike:.3f}")
        found.append((samples, alike))
    lags = [samples for samples, _ in found]
    if min(alike for _, alike in found) < ALIKE or max(lags) - min(lags) > APART * RATE:
        return None
    return 0.0 - float(np.median(lags)) / RATE


def main(argv: list[str] | None = None) -> int:
    asked = argparse.ArgumentParser(prog="python -m evaluation.delay", description=__doc__.split("\n")[0])
    asked.add_argument("name", metavar="piece", help="the piece, whose recording is fetched here")
    asked.add_argument("other", type=Path, help="the copy of that recording its timing was taken of")
    asked = asked.parse_args(argv)
    piece = next((one for one in PIECES if one.name == asked.name), None)
    if piece is None:
        print(f"no such piece: {asked.name}; there are {', '.join(one.name for one in PIECES)}", file=sys.stderr)
        return 2
    piece.recording.fetch(piece.audio)
    found = delay(piece.audio, asked.other, print)
    if found is None:
        print("The two do not line up as one recording, so no delay is said.", file=sys.stderr)
        return 1
    print(f"delay={found:.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
