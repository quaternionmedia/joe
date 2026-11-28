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
# What joe tells the hub of a job: its first window, then a window only when what is
# said of it changes, at most one each `TELL_GAP` seconds and `TELL_MOST` in a job, the
# first among them; a summary of each of its first `STAGES_TOLD` stages as it ends; and
# one of the job. Every window is still measured and shown on joe's own page.
TELL_GAP = 60.0
TELL_MOST = 48
# The most stages a job's summary lists, and the most told the hub one by one: a print
# goes through a handful (heating, homing, probing, first layer, printing), and one that
# goes back and forth is summarised, not told stage by stage, so a job is at most
# `TELL_MOST + STAGES_TOLD + 1` of what the hub keeps of joe.
STAGES_KEPT = 50
STAGES_TOLD = 12
# The least time between two listings of the inputs while a chosen one is missing.
RESCAN_EVERY = 10.0


class SourceOff(Exception):
    """A source that cannot be heard now, and the plain reason why."""


class Stopped(Exception):
    """A window ended early, as the listener was stopped while it was taken."""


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
        # The stage being heard: when its first window began and its last ended, and
        # its furthest change. Each stage that ended, summarised, oldest first; those
        # not yet told the hub wait in `closing`.
        self._stage_from: datetime | None = None
        self._stage_to: datetime | None = None
        self._stage_furthest: dict | None = None
        self.stages: list[dict] = []
        self.closing: list[dict] = []
        # What the stage is heard with: another microphone begins it again, for it
        # does not hear as the last did.
        self._with = None
        # What was told: the last change said, when, how many, and how many were not.
        self._said: tuple = QUIET
        self._told_at: datetime | None = None
        self.told = 0
        self.untold = 0
        self.stages_told = 0
        self.stages_untold = 0

    def add(self, measures: dict, at: datetime, stage: str | None = None,
            began: datetime | None = None, heard_with=None) -> dict | None:
        """Take a window heard in `stage`, from `began` to `at`; its change from the
        baseline, or None while the stage's baseline is still being heard (the window
        that completes it included). A stage that is not the last one's ends that one
        (`closing`) and begins a baseline again, as a window `heard_with` another
        source does."""
        if stage != self.stage or heard_with != self._with:
            self._with = heard_with
            if self._stage_windows:
                self.close()
            self.stage, self.in_stage, self._stage_windows, self.baseline = stage, 0, [], None
            self._stage_from, self._stage_furthest, self._said = began or at, None, QUIET
        index = len(self.windows) + 1
        self.windows.append(measures)
        self._stage_windows.append(measures)
        self.in_stage = len(self._stage_windows)
        self._stage_to = at
        if self._stage_from is None:
            self._stage_from = began or at
        if self.baseline is None:
            if self.in_stage == BASELINE_WINDOWS:
                self.baseline = self._baseline()
            return None
        change = {
            "rms_db": round(measures["rms_db"] - self.baseline["rms_db"], 2),
            "band_db": {name: round(measures["band_db"][name] - self.baseline["band_db"][name], 2)
                        for name in BANDS},
        }
        moved = {"rms_db": change["rms_db"], "at": at.isoformat(timespec="seconds"), "window": index}
        if self.furthest is None or abs(change["rms_db"]) > abs(self.furthest["rms_db"]):
            self.furthest = moved
        if self._stage_furthest is None or abs(change["rms_db"]) > abs(self._stage_furthest["rms_db"]):
            self._stage_furthest = moved
        return change

    def tell(self, change: dict | None, at: datetime) -> bool:
        """Whether the window just taken is told the hub: the job's first, and after a
        stage's baseline each whose said change differs from the last told, at most one
        each `TELL_GAP` seconds -- the first window's among them -- and `TELL_MOST` in the
        job, the first included. One not told for the gap or the most is counted in
        `untold`, and told once the gap allows if it lasts."""
        if len(self.windows) == 1:
            self._told_at = at
            self.told += 1
            return True
        key = said_key(change)
        if key is None or key == self._said:
            return False
        if self.told >= TELL_MOST or (
                self._told_at is not None and (at - self._told_at).total_seconds() < TELL_GAP):
            self.untold += 1
            return False
        self._said, self._told_at = key, at
        self.told += 1
        return True

    def tell_stage(self) -> bool:
        """Whether a stage that ended is told the hub: the job's first `STAGES_TOLD`.
        One past them is counted in `stages_untold`, and is in the job's summary."""
        if self.stages_told >= STAGES_TOLD:
            self.stages_untold += 1
            return False
        self.stages_told += 1
        return True

    def close(self) -> dict | None:
        """End the stage being heard: its summary, kept in `stages` and waiting in
        `closing` to be told. None when no window was heard in it."""
        heard = self._stage_windows
        if not heard:
            return None
        levels = [w["rms_db"] for w in heard]
        seconds = ((self._stage_to - self._stage_from).total_seconds()
                   if self._stage_from and self._stage_to else None)
        summary = {
            "stage": self.stage,
            "from": self._stage_from.isoformat(timespec="seconds") if self._stage_from else None,
            "to": self._stage_to.isoformat(timespec="seconds") if self._stage_to else None,
            "seconds": round(seconds, 1) if seconds is not None else None,
            "windows": len(heard),
            "rms_db": {"min": min(levels), "max": max(levels),
                       "mean": round(statistics.fmean(levels), 2)},
            "onsets": sum(w["onsets"] for w in heard),
            "baseline": self.baseline,
            "furthest_from_baseline": self._stage_furthest,
        }
        self.stages.append(summary)
        self.closing.append(summary)
        self._stage_windows = []
        return summary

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


# What is said of a window with no change from its stage's baseline.
QUIET = ("within", ())


def said_key(change: dict | None) -> tuple | None:
    """What a window's sentence says changed, without its numbers: the level's way
    (`rose`, `fell` or `within`) and each band that moved and its way. None while there
    is no baseline to change from."""
    if change is None:
        return None
    level = change["rms_db"]
    way = _rose(level) if abs(level) >= NOTICE_DB else "within"
    bands = tuple(sorted((name, _rose(moved)) for name, moved in change["band_db"].items()
                         if abs(moved) >= NOTICE_DB))
    return (way, bands)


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


def stage_body(job: dict, source: str, stage: dict) -> dict:
    """The body of the observation that closes one stage of a job, `joe.heard/1`."""
    name = stage["stage"] or "the job"
    count = stage["windows"]
    level = stage["rms_db"]
    return {
        "format": FORMAT,
        "kind": "stage",
        "job": job["id"],
        "machine": machine_of(job),
        "stage": stage["stage"],
        "source": source,
        "from": stage["from"],
        "to": stage["to"],
        "seconds": stage["seconds"],
        "heard": {key: stage[key] for key in ("windows", "rms_db", "onsets", "baseline",
                                              "furthest_from_baseline")},
        "units": UNITS,
        "said": (f"heard {name} in {count} window{'s' if count != 1 else ''}: level "
                 f"{level['min']:.1f} to {level['max']:.1f} dBFS, {stage['onsets']} "
                 f"onset{'s' if stage['onsets'] != 1 else ''}"),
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
        "stages": [{key: s[key] for key in ("stage", "from", "to", "windows")}
                   | {"rms_db": s["rms_db"]["mean"]} for s in course.stages[-STAGES_KEPT:]],
        "stages_total": len(course.stages),
        "told": {"windows": course.told, "untold": course.untold, "stages": course.stages_told,
                 "stages_untold": course.stages_untold},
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
    a camera's. None is the audio backend's default input.

    A window is recorded on a stream of its own (`Voice.record_window`) and ends
    within a tenth of a second of `stop` being set, as `Stopped`.

    PortAudio lists the inputs once, as it starts. A chosen input that is not among
    them has them listed again (`Voice.rescan`), so one plugged in after joe started is
    found; one that fails to open has them listed again too, so one pulled out is said
    as not plugged in; either at most each `RESCAN_EVERY` seconds. The chosen input is
    found by its name as the window opens, with PortAudio held, so a listing between
    can never have the window open another input."""

    name = "microphone"

    def __init__(self, chosen: dict | None = None):
        self.chosen = chosen

    def read(self, seconds: float, stop=None) -> np.ndarray:
        if not Access.allowed("microphone"):
            raise SourceOff(Access.refusal("microphone"))
        from Modules import Voice

        if self.chosen is not None and Voice.device_now(self.chosen) is None:
            # Plugged in since PortAudio listed the inputs, perhaps.
            Voice.rescan(RESCAN_EVERY)
            if Voice.device_now(self.chosen) is None:
                raise SourceOff(self._missing())
        try:
            # The chosen input is found by its name again as the window opens, with the
            # backend held: a listing between that look and this cannot renumber it.
            samples, _ = Voice.record_window(seconds, self.chosen, target_rate=RATE, stop=stop)
        except Voice.Stopped as stopped:
            raise Stopped() from stopped
        except Voice.DeviceGone as gone:
            raise SourceOff(self._missing()) from gone
        except Voice.NoMicrophoneError as error:
            # Pulled out since PortAudio listed it, perhaps -- it is listed until it looks
            # again -- or held by another program: looked at again no oftener than a
            # missing one, as each listing holds up joe's voice for its while.
            if (self.chosen is not None and Voice.rescan(RESCAN_EVERY) is None
                    and Voice.device_now(self.chosen) is None):
                raise SourceOff(self._missing(error)) from error
            raise SourceOff(f"no microphone could be recorded from: {error}") from error
        return np.asarray(samples, dtype=np.float32)

    def _missing(self, error=None) -> str:
        said = (f"the microphone chosen, {self.chosen.get('name')} ({self.chosen.get('hostapi')}), "
                f"is not among this machine's inputs now: plug it in, or choose another")
        # PortAudio's listing leaves out an input another program holds open.
        return said + (f" (it failed to open: {error}; one held by another program is not "
                       f"listed either)" if error is not None else "")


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
