"""A transform's spectrogram, as it is drawn."""

import numpy as np
import pytest
from matplotlib.figure import Figure

from Modules.Chroma import COLUMNS, HOP, draw_spectrogram

BINS = 1025


def drawn(stft: np.ndarray, rate: float):
    ax = Figure().subplots()
    draw_spectrogram(stft, rate, np.abs(stft).max(), ax)
    return ax


@pytest.mark.parametrize("rate", [22050, 44100])
@pytest.mark.parametrize("frames", [500, 5 * COLUMNS])
def test_its_axes_are_the_recording_s(rate, frames):
    ax = drawn(np.ones((BINS, frames)), rate)
    assert ax.get_xlim()[1] == pytest.approx(frames * HOP / rate, rel=0.01)
    assert ax.get_ylim()[1] == pytest.approx(rate / 2, rel=0.01)


def test_a_long_recording_is_drawn_in_as_many_columns_as_a_short_one():
    for frames in (COLUMNS, COLUMNS + 1, 60 * COLUMNS):
        assert drawn(np.ones((BINS, frames)), 22050).collections[0].get_array().size <= BINS * COLUMNS


def test_a_single_loud_frame_of_a_long_recording_is_drawn():
    stft = np.full((BINS, 10 * COLUMNS), 1e-3)
    stft[100, 4321] = 1.0
    assert drawn(stft, 22050).collections[0].get_array().max() == pytest.approx(0, abs=0.01)
