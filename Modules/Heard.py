"""What joe hears of a job's sound: a window measured, a job's baseline, and
the sentence that says plainly what changed.

**Measures.** A window is mono at `RATE` (22050 Hz, the rate joe's rhythm
analysis is made for). `Modules/Analysis.py` measures it, as it measures an
upload -- its level and peak in dBFS and the times of its onsets -- and the
window's mean spectrum, librosa's STFT as `Modules/Audio.py` takes it, gives its
dominant frequency. Three bands are the share of the window's mean square that
falls in them, in dBFS (Parseval over the whole window), so a band's level is
comparable to the window's own:

| Measure | Unit | Is |
|---|---|---|
| `rms_db` | dBFS | the RMS over the window |
| `peak_db` | dBFS | the largest sample |
| `dominant_hz` | Hz | the strongest bin of the mean spectrum above 20 Hz; None for silence |
| `band_db` | dBFS | `low` 20-250 Hz, `mid` 250-2000 Hz, `high` 2000 Hz to Nyquist |
| `onsets` | count | onsets librosa finds in the window |

**Baseline.** The first `BASELINE_WINDOWS` windows of a job are its baseline:
their mean `rms_db` and `band_db`, and their median `dominant_hz`. Each window
after them says how far its level and bands are from it, in dB.

**What is said.** A sentence of what was heard -- "level rose 9 dB over the
job's baseline at 12:03:10" -- and never what it means: joe has no model of a
machine's faults, and nothing here recognises one.

**Sources.** `Microphone` is joe's own, and answers `SourceOff` while the
microphone capability is off; `File` plays a recording through as if live.
"""

from __future__ import annotations

import math
import statistics
import tempfile
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import soundfile as sf

from Modules import Access, Analysis

RATE = Analysis.RHYTHM_RATE
BANDS = {"low": (20.0, 250.0), "mid": (250.0, 2000.0), "high": (2000.0, RATE / 2 + 1)}
BASELINE_WINDOWS = 3
# A change of at least this many dB, in the level or in a band, is said.
NOTICE_DB = 6.0
N_FFT = 4096
UNITS = {"rms_db": "dBFS", "peak_db": "dBFS", "dominant_hz": "Hz", "band_db": "dBFS",
         "onsets": "count"}
FORMAT = "joe.heard/1"


class SourceOff(Exception):
    """A source that cannot be heard now, and the plain reason why."""


# --- the measures -----------------------------------------------------------------------------


def measure(samples: np.ndarray, rate: int = RATE) -> dict:
    """The measures of one window of mono samples at `rate`, as the table above."""
    if rate != RATE:
        raise ValueError(f"a window is {RATE} Hz, not {rate}")
    samples = np.asarray(samples, dtype=np.float32)
    if samples.ndim != 1 or samples.size < N_FFT:
        raise ValueError(f"a window is mono and at least {N_FFT} samples")
    samples = np.nan_to_num(samples, nan=0.0, posinf=0.0, neginf=0.0)

    # joe's own analysis, on the window as a file it would have been uploaded as.
    with tempfile.TemporaryDirectory(prefix="joe-workshop-") as folder:
        path = Path(folder) / "window.wav"
        sf.write(str(path), samples, rate, subtype="FLOAT")
        found = Analysis.analyze(path, path, features=("loudness", "onsets"))

    import librosa

    mean = np.abs(librosa.stft(samples, n_fft=N_FFT)).mean(axis=1)
    freqs = librosa.fft_frequencies(sr=rate, n_fft=N_FFT)
    usable = freqs >= 20.0
    strongest = int(np.argmax(np.where(usable, mean, 0.0)))
    dominant = round(float(freqs[strongest]), 1) if mean[usable].max() > 0 else None

    # Parseval over the whole window: each bin's share of the mean square.
    spectrum = np.fft.rfft(samples.astype(np.float64))
    share = np.abs(spectrum) ** 2 / samples.size**2
    share[1:] *= 2.0
    if samples.size % 2 == 0:
        share[-1] /= 2.0
    bins = np.fft.rfftfreq(samples.size, 1.0 / rate)
    bands = {name: Analysis._db(float(share[(bins >= low) & (bins < high)].sum()))
             for name, (low, high) in BANDS.items()}

    return {
        "rms_db": found["loudness"]["rms_db"],
        "peak_db": found["loudness"]["peak_db"],
        "dominant_hz": dominant,
        "band_db": bands,
        "onsets": len(found["onsets"]),
    }


def warm() -> None:
    """Measure a window of noise once: librosa and its compiled helpers load on
    the first measure, which takes seconds, and a window must not wait on them
    while a job runs."""
    measure(np.random.default_rng(0).normal(0.0, 0.01, 2 * RATE).astype(np.float32))


# --- a job's baseline, and what changed from it ------------------------------------------------


class Course:
    """One job's windows, heard in order: its baseline once `BASELINE_WINDOWS`
    are in, and each later window's change from it."""

    def __init__(self, job_id: str):
        self.job_id = job_id
        self.windows: list[dict] = []
        self.baseline: dict | None = None
        # The job's stage as the hub last said it, and the windows heard in it:
        # each stage's first windows are its own baseline, for a stage sounds like
        # itself and not like the one before.
        self.stage: str | None = None
        self.in_stage = 0
        self._stage_windows: list[dict] = []
        # The window that moved furthest from the baseline, for the summary.
        self.furthest: dict | None = None

    def add(self, measures: dict, at: datetime, stage: str | None = None) -> dict | None:
        """Take a window heard in `stage`; its change from the baseline, or None
        while the stage's baseline is still being heard (the window that completes
        it included). A stage that is not the last one's begins a baseline again."""
        if stage != self.stage:
            self.stage, self.in_stage, self._stage_windows, self.baseline = stage, 0, [], None
        index = len(self.windows) + 1
        self.windows.append(measures)
        self._stage_windows.append(measures)
        self.in_stage = len(self._stage_windows)
        if self.baseline is None:
            if self.in_stage == BASELINE_WINDOWS:
                self.baseline = self._baseline()
            return None
        change = {
            "rms_db": round(measures["rms_db"] - self.baseline["rms_db"], 2),
            "band_db": {name: round(measures["band_db"][name] - self.baseline["band_db"][name], 2)
                        for name in BANDS},
        }
        if self.furthest is None or abs(change["rms_db"]) > abs(self.furthest["rms_db"]):
            self.furthest = {"rms_db": change["rms_db"], "at": at.isoformat(timespec="seconds"),
                             "window": index}
        return change

    def _baseline(self) -> dict:
        heard = self._stage_windows[:BASELINE_WINDOWS]
        pitches = [w["dominant_hz"] for w in heard if w["dominant_hz"] is not None]
        return {
            "windows": len(heard),
            "rms_db": round(statistics.fmean(w["rms_db"] for w in heard), 2),
            "band_db": {name: round(statistics.fmean(w["band_db"][name] for w in heard), 2)
                        for name in BANDS},
            "dominant_hz": round(statistics.median(pitches), 1) if pitches else None,
        }

    def summary(self) -> dict:
        """Everything the job's windows were, in few numbers."""
        levels = [w["rms_db"] for w in self.windows]
        return {
            "windows": len(self.windows),
            "rms_db": {"min": min(levels), "max": max(levels),
                       "mean": round(statistics.fmean(levels), 2)} if levels else None,
            "baseline": self.baseline,
            "furthest_from_baseline": self.furthest,
        }


def _rose(change: float) -> str:
    return "rose" if change > 0 else "fell"


def said(measures: dict, change: dict | None, window: int, at: datetime) -> str:
    """What was heard in a window, in a sentence of fact."""
    when = at.strftime("%H:%M:%S")
    if change is None:
        return (f"building the job's baseline, window {window} of {BASELINE_WINDOWS}: level "
                f"{measures['rms_db']:.1f} dBFS at {when}")
    level = change["rms_db"]
    if abs(level) >= NOTICE_DB:
        parts = [f"level {_rose(level)} {abs(level):.0f} dB "
                 f"{'over' if level > 0 else 'under'} the job's baseline at {when}"]
    else:
        parts = [f"level within {NOTICE_DB:.0f} dB of the job's baseline at {when}"]
    for name, moved in change["band_db"].items():
        if abs(moved) >= NOTICE_DB:
            parts.append(f"the {name} band {_rose(moved)} {abs(moved):.0f} dB")
    return "; ".join(parts)


# --- the body of an observation ----------------------------------------------------------------


def machine_of(job: dict) -> dict:
    machine = job.get("machine") or {}
    return {key: machine.get(key) for key in ("kind", "port", "path")}


def window_body(job: dict, source: str, start: datetime, end: datetime, window: int,
                measures: dict, course: Course, change: dict | None,
                stage: str | None = None) -> dict:
    """The body of the observation a window is, `joe.heard/1`."""
    return {
        "format": FORMAT,
        "kind": "window",
        "job": job["id"],
        "machine": machine_of(job),
        "stage": stage,
        "source": source,
        "window": {"number": window, "from": start.isoformat(timespec="seconds"),
                   "to": end.isoformat(timespec="seconds"),
                   "seconds": round((end - start).total_seconds(), 1)},
        "heard": measures,
        "baseline": course.baseline,
        "change_db": change,
        "units": UNITS,
        "said": said(measures, change, course.in_stage, end),
    }


def summary_body(job: dict, source: str, course: Course, at: datetime) -> dict:
    """The body of the observation that closes a job, `joe.heard/1`."""
    ended = job.get("outcome")
    count = len(course.windows)
    return {
        "format": FORMAT,
        "kind": "summary",
        "job": job["id"],
        "machine": machine_of(job),
        "source": source,
        "ended": {"outcome": ended,
                  "at": job.get("finished_at") or at.isoformat(timespec="seconds")},
        "heard": course.summary(),
        "units": UNITS,
        "said": (f"heard {count} window{'s' if count != 1 else ''} while the job ran" if count
                 else "heard nothing while the job ran"),
    }


# --- the sources -----------------------------------------------------------------------------


class Microphone:
    """joe's microphone, a window at a time. It is its own capability: while that
    is off, `read` raises `SourceOff` saying so, before anything is opened.

    `chosen` is the input a person chose on the page (`{index, name, hostapi}`),
    found by name and host API each window, as devices are renumbered when one is
    plugged in or out. A chosen input that is not there now is `SourceOff` saying so:
    joe never falls back to another input, which would be another room's sound, or
    a camera's. None is the audio backend's default input."""

    name = "microphone"

    def __init__(self, chosen: dict | None = None):
        self.chosen = chosen

    def read(self, seconds: float, stop=None) -> np.ndarray:
        if not Access.allowed("microphone"):
            raise SourceOff(Access.refusal("microphone"))
        from Modules import Voice

        index = None
        if self.chosen is not None:
            index = Voice.device_now(self.chosen)
            if index is None:
                raise SourceOff(f"the microphone chosen, {self.chosen.get('name')} "
                                f"({self.chosen.get('hostapi')}), is not among this machine's "
                                f"inputs now: plug it in, or choose another")
        try:
            samples, _ = Voice._capture(seconds, index, target_rate=RATE)
        except Voice.NoMicrophoneError as error:
            raise SourceOff(f"no microphone could be recorded from: {error}") from error
        return np.asarray(samples, dtype=np.float32)


class File:
    """A recording played through in windows, round and round, at the pace of
    a live source: each `read` takes as long as the window it returns."""

    name = "file"

    def __init__(self, path: Path, pace=True):
        data, rate = sf.read(str(path), dtype="float32", always_2d=True)
        mono = data.mean(axis=1)
        if rate != RATE:
            from scipy.signal import resample_poly

            factor = math.gcd(int(rate), RATE)
            mono = resample_poly(mono, RATE // factor, int(rate) // factor).astype(np.float32)
        if mono.size == 0:
            raise SourceOff(f"{path} holds no sound")
        self._samples = mono
        self._at = 0
        self._pace = pace

    def read(self, seconds: float, stop=None) -> np.ndarray:
        count = int(seconds * RATE)
        started = time.monotonic()
        taken = np.take(self._samples, np.arange(self._at, self._at + count), mode="wrap")
        self._at = (self._at + count) % self._samples.size
        if self._pace:
            wait = max(0.0, seconds - (time.monotonic() - started))
            if stop is not None:
                stop.wait(wait)
            else:
                time.sleep(wait)
        return taken
