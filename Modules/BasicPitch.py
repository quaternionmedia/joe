"""Basic Pitch's ear, in place of joe's own: which notes a recording sounds, by
Spotify's trained model (https://github.com/spotify/basic-pitch, Apache-2.0).

It is a small neural network, which comes with its package and runs on this
machine with ONNX Runtime: nothing is downloaded, and nothing is sent.
`Transcribe.listen` asks it for notes when it is told to listen by it, and the
sections, the beats and the key are joe's either way.
"""

import contextlib
import functools
import io
import logging
import tempfile
from pathlib import Path

import numpy as np
import soundfile


def notes(channels: np.ndarray, rate: float, shortest: float) -> list[tuple[float, float, int, int]]:
    """The notes in some channels of samples, in the order they begin: when
    each begins and ends in seconds, its MIDI pitch and its velocity."""
    from basic_pitch.inference import predict

    with tempfile.TemporaryDirectory() as folder:  # it reads a file, and no samples
        recording = Path(folder) / "recording.wav"
        soundfile.write(recording, channels.T, int(rate), subtype="FLOAT")
        with contextlib.redirect_stdout(io.StringIO()):  # it says what it is doing
            _, _, found = predict(recording, _model())
    return sorted((float(start), float(end), int(pitch), int(np.clip(round(127 * float(loud)), 1, 127)))
                  for start, end, pitch, loud, _ in found if end - start >= shortest)


@functools.cache
def _model():
    """The model, loaded once. Its package warns of each runtime it is not
    given, of which joe uses none."""
    root = logging.getLogger()
    level = root.level
    root.setLevel(logging.ERROR)
    try:
        from basic_pitch import FilenameSuffix, build_icassp_2022_model_path
        from basic_pitch.inference import Model
    finally:
        root.setLevel(level)
    return Model(build_icassp_2022_model_path(FilenameSuffix.onnx))
