"""What the workshop tests share: a recorded stream, the hub as a stand-in
transport that records every request made of it, a clock that moves only as a
window is taken, and a source that plays a level a window.
"""

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import numpy as np

from Modules import Heard, Workshop

STREAM = (Path(__file__).parent / "workshop_stream.txt").read_text(encoding="utf-8")
# The same job on a hub that says its stages: in `detail` first, then as the job's own `stage`.
STAGES = (Path(__file__).parent / "workshop_stream_stages.txt").read_text(encoding="utf-8")
JOB = "20261116T120300000-ttyUSB0"
HUB = "http://127.0.0.1:6283"
WINDOW = 2.0
SETTINGS = Workshop.Settings(hub=HUB, source="microphone", file=None, window=WINDOW)


def job(progress=0.0, outcome="running", ident=JOB, port="/dev/ttyUSB0"):
    return {"id": ident, "kind": "print",
            "machine": {"kind": "printer", "port": port, "identity": None, "path": "garage/printer_1"},
            "site": "garage", "started_at": "2026-11-16T12:03:00+00:00",
            "finished_at": None if outcome == "running" else "2026-11-16T12:21:30+00:00",
            "outcome": outcome, "progress": progress}


class FakeHub:
    """The hub as docs/surfaces.md has it, over httpx's transport. Every request
    is recorded as `(method, path)`; each post's JSON is kept."""

    def __init__(self, stream=STREAM, jobs=(), posts=(201,)):
        self.stream = stream
        # The snapshots GET /surfaces/jobs answers in turn; the last repeats.
        self.snapshots = [list(jobs)]
        self.statuses = list(posts)
        self.requests: list[tuple[str, str]] = []
        self.headers: list[dict] = []
        self.posted: list[dict] = []
        self.unreachable = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, request.url.path))
        self.headers.append(dict(request.headers))
        if self.unreachable:
            raise httpx.ConnectError("refused", request=request)
        if (request.method, request.url.path) == ("GET", "/surfaces/jobs"):
            jobs = self.snapshots[0] if len(self.snapshots) == 1 else self.snapshots.pop(0)
            return httpx.Response(200, json={"surface": "jobs", "frame": "none", "words": {},
                                             "snapshot": {"jobs": jobs}})
        if (request.method, request.url.path) == ("GET", "/surfaces/events"):
            return httpx.Response(200, content=self.stream.encode(),
                                  headers={"content-type": "text/event-stream"})
        if (request.method, request.url.path) == ("POST", "/surfaces/contributed"):
            observation = json.loads(request.content)
            self.posted.append(observation)
            status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
            if status == 201:
                return httpx.Response(201, json={**observation, "format": "apothecary.contributed/1",
                                                 "recorded_at": "2026-11-16T12:04:00+00:00"})
            detail = {401: "this member's token is wanted",
                      403: "joe is not a member of this hub's family",
                      404: "no surface 'jobs'", 422: "frame is not one of the four"}.get(status, "no")
            return httpx.Response(status, json={"detail": detail})
        return httpx.Response(500, text="unexpected")

    def hub(self, token=None) -> Workshop.Hub:
        return Workshop.Hub(HUB, transport=httpx.MockTransport(self), token=token)

    def posts_made(self) -> list[tuple[str, str]]:
        return [r for r in self.requests if r[0] == "POST"]


class Clock:
    """The listener's clock: it moves only as a window is taken."""

    def __init__(self):
        self.now = datetime(2026, 11, 16, 12, 3, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


def tone(db: float, seconds: float = WINDOW, hz: float = 440.0) -> np.ndarray:
    """A sine whose RMS is `db` dBFS."""
    t = np.arange(int(seconds * Heard.RATE)) / Heard.RATE
    return (np.sqrt(2.0) * 10 ** (db / 20) * np.sin(2 * np.pi * hz * t)).astype(np.float32)


class Sound:
    """A source that plays a level a window, and moves the clock as a window does."""

    name = "synthesized"

    def __init__(self, clock, levels):
        self.clock, self.levels, self.reads = clock, list(levels), 0

    def read(self, seconds, stop=None):
        db = self.levels[min(self.reads, len(self.levels) - 1)]
        self.reads += 1
        self.clock.advance(seconds)
        return tone(db, seconds)


def listener(hub: FakeHub, levels=(-40.0,), settings=SETTINGS, yield_to=None):
    from Modules import Listener  # the listener's own tests alone need it

    clock = Clock()
    source = Sound(clock, levels)
    return Listener.Listener(settings, hub=hub.hub(token=settings.token), source=source, clock=clock,
                             backoff=(0.01, 0.04), yield_to=yield_to), source


def running(listening, *ids: str) -> None:
    """The hub says these jobs run."""
    listening.fold.seed({"jobs": [job(ident=i, port=f"/dev/ttyUSB{n}") for n, i in enumerate(ids)]})
    listening._transitions([Workshop.Transition("began", j) for j in listening.fold.running()])


def ended(listening, ident: str = JOB) -> None:
    """The hub says this job is over."""
    made = listening.fold.seed({"jobs": [job(1.0, "done", ident=ident)]})
    listening._transitions(made)


class Endless(FakeHub):
    """A hub whose stream never ends: a comment each moment, as the hub's does."""

    def __call__(self, request):
        if (request.method, request.url.path) == ("GET", "/surfaces/events"):
            self.requests.append((request.method, request.url.path))
            self.headers.append(dict(request.headers))

            def comments():
                while True:
                    time.sleep(0.01)
                    yield b": still here\n"

            return httpx.Response(200, content=comments(),
                                  headers={"content-type": "text/event-stream"})
        return super().__call__(request)


def _listener_that_hears_nothing(hub):
    def make():
        heard, _ = listener(hub)
        heard.source.read = lambda seconds, stop=None: (stop.wait(0.01), tone(-40.0, seconds))[1]
        return heard

    return make


class FakeSounddevice:
    """`sounddevice` as `Voice.record_window` uses it: an input stream whose callback is
    called with a block of silence every `every` seconds, from a thread of its own, as
    PortAudio's is. Its module-level recording (`rec`, `wait`, `stop`) is never to be
    used by a workshop window, and raises."""

    def __init__(self, every=0.01):
        self.every = every
        self.opened: list[dict] = []
        self.open = 0
        # What is plugged in, and what PortAudio lists: the inputs as they were when it
        # was last started, as PortAudio lists them once.
        self.plugged: list[dict] = []
        self.listed: list[dict] = []
        self.unopenable: set[int] = set()
        self._initialized = 1
        self.starts = 0
        # Starts that fail, as PortAudio's can, before one succeeds.
        self.failing_starts = 0

    def _terminate(self):
        assert self.open == 0, "PortAudio started again under an open stream"
        if self._initialized <= 0:
            raise RuntimeError("Error terminating PortAudio: PortAudio not initialized")
        self._initialized -= 1

    def _initialize(self):
        if self.failing_starts:
            self.failing_starts -= 1
            raise RuntimeError("Error initializing PortAudio: Unanticipated host error")
        self._initialized += 1
        self.listed = [dict(d) for d in self.plugged]
        self.starts += 1

    def InputStream(self, **kwargs):  # noqa: N802 -- sounddevice's own name
        fake = self
        fake.opened.append(kwargs)
        if kwargs.get("device") in fake.unopenable:
            raise RuntimeError("Error opening InputStream: Device unavailable [PaErrorCode -9985]")

        class Stream:
            def __enter__(self):
                self._stop = threading.Event()
                block = np.zeros((kwargs["blocksize"], kwargs["channels"]), np.float32)

                def run():
                    while not self._stop.wait(fake.every):
                        kwargs["callback"](block, kwargs["blocksize"], None, None)

                self._thread = threading.Thread(target=run, daemon=True)
                fake.open += 1
                self._thread.start()
                return self

            def __exit__(self, *exc):
                self._stop.set()
                self._thread.join()
                fake.open -= 1

        return Stream()

    def rec(self, *args, **kwargs):
        raise AssertionError("a workshop window never uses sounddevice's module-level recording")

    wait = stop = rec


def fake_sounddevice(monkeypatch, every=0.01) -> FakeSounddevice:
    """`sounddevice` replaced for `Modules/Voice.py`, at 22050 Hz mono on the default input."""
    import sys

    from Modules import Voice

    fake = FakeSounddevice(every)
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    monkeypatch.setattr(Voice, "_native_format", lambda index: (Heard.RATE, 1))
    monkeypatch.setattr(Voice, "list_input_devices", lambda: [dict(d) for d in fake.listed])
    monkeypatch.setattr(Voice, "_listed_at", 0.0)
    monkeypatch.setattr(Heard, "RESCAN_EVERY", 0.0)
    return fake
