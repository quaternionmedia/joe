"""joe listening to the workshop: follow the hub's jobs, hear while one runs,
tell the hub what was heard. **Monitoring and analysis only.**

joe drives nothing here. It sends no command to any machine and adds no verb
to the family contract (`Modules/Family.py` still takes `take` alone): the
hub is asked for its surfaces, and one thing is posted to it, an observation
(`Modules/Workshop.py`'s `Hub` refuses every other request).

Two threads, neither of them the pipeline's nor a conversation's:

- **follow** reads the hub's `jobs` surface, then its server-sent changes,
  folding them into which jobs run on which machine, since when. A stream
  that ends or fails is followed again after a wait that doubles from a
  second to half a minute and starts over once a stream delivers anything,
  and it opens with the last event id it saw; the jobs are read whole again
  whenever the reader may have missed a change.
- **listen** takes the source a window at a time while at least one job runs,
  and none otherwise. It measures the window (`Modules/Heard.py`) for each job
  that ran through the whole of it, and tells the hub what `Heard.Course.tell`
  says is worth telling: the job's first window, then a window whose said change
  differs from the last told, no oftener than a minute after the last told and no
  more than `Heard.TELL_MOST` in a job; a summary of each of the job's first
  `Heard.STAGES_TOLD` stages as it ends; and one of the job. Every window is in the state, told or not. Windows are not contiguous: a
  window is measured before the next is taken.

**What an observation says** is what was heard, in units, never what it
means. **What joe does when the hub refuses** is in `state()` for a person to
read, not retried: a `401` (the hub wants this member's token, `JOE_WORKSHOP_TOKEN`,
which joe sends as a bearer header and never shows) or `403` (the hub's table
does not list joe) or `404` (it has no such surface) stops posting; a `422` is that observation's alone, and three
in a row stop posting; a hub not reached loses that observation and the next
window tries again. Posting stops until the listener is started again, or a token
is kept on the page (`retune`).

**A job's stage** (`heating`, `printing`, ...), when the hub says it on the stream,
is in the state and in each observation, and a job's baseline begins again with
each stage. A hub that says none is read as before: the jobs are read again on
every connection, as the hub does not replay what was said while joe was away.

**The microphone is at one machine.** A person chooses it on the page
(`Modules/Workshop.py`'s `keep`): the jobs of that machine are heard, and the
others are counted in the state and not heard, as a microphone by the printer
does not hear the router. None chosen hears every machine's.

**The microphone has one holder.** While a voice conversation, a backend
recording, a watch or a test of its level has it (`yield_to` and `turn`, which
`api.py` gives), the listener takes no window and says so in its state, and asks
again a second later.

**The microphone is a capability of its own** (`Modules/Access.py`). While it
is off the listener follows the hub and says in its state, in the capability's
own words, that it is listening to nothing.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import datetime

import httpx

from Modules import Heard, Workshop
from Modules.Workshop import (TOKEN_SETTING, Answer, Changes, Hub, HubError, Parser, Settings, StreamError,
                              SURFACE, Transition)

MEMBER = "joe"
# Waits before a stream is followed again: the first, and the most.
BACKOFF = (1.0, 30.0)
# How long the listener waits for a job when none runs.
IDLE = 0.5
# How long the listener waits before it asks again whether the microphone is free.
YIELD = 1.0
# `422`s in a row after which posting stops.
UNTAKEN = 3


def _now() -> datetime:
    return datetime.now().astimezone()


class Listener:
    """The listener: `start` and `stop` it, `state` reads it. A test gives it a
    `hub` over a stand-in transport and a `source` that plays a signal, and
    drives `step` and `follow_once` itself."""

    def __init__(self, settings: Settings, *, hub: Hub | None = None, source=None,
                 clock: Callable[[], datetime] = _now, backoff: tuple[float, float] = BACKOFF,
                 yield_to: Callable[[], str | None] | None = None,
                 turn: threading.Lock | None = None):
        self.settings = settings
        self.hub = hub
        self.source = source
        self._clock = clock
        self._backoff = backoff
        # Says why the microphone is another's just now, or None when it is free.
        self._yield_to = yield_to
        # Held while a window is taken from the microphone, and by a test of its level
        # (`api.py`), so the two never record at once.
        self._turn = turn
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._changed = threading.Event()
        # Set once the analysis is loaded and the listener can hear a window at once.
        self.ready = threading.Event()
        self._threads: list[threading.Thread] = []
        self._stream = None
        self._parser = Parser()
        self.fold = Changes()
        self._courses: dict[str, Heard.Course] = {}
        self._ended: list[dict] = []
        self.started = False
        # What the listener makes itself, and so closes and makes again: what it was not given.
        self._own = {"hub": hub is None, "source": source is None}
        # What `state` says.
        self._following = {"connected": False, "error": None, "reconnects": 0}
        self._listening = {"on": False, "why": "not started", "yielded": False}
        self._posting = {"on": True, "why": None}
        self._counts = {"windows": 0, "posted": 0, "accepted": 0, "refused": 0, "failed": 0}
        self._untaken = 0
        self._heard: dict | None = None
        self._last: dict | None = None
        # Counts the microphones listened with; another begins each stage again.
        self._heard_with = 0

    # --- starting and stopping --------------------------------------------------------------

    def start(self) -> None:
        """Begin following and listening, once; a started listener is left as it is."""
        with self._lock:
            if self.started:
                return
            self._own = {"hub": self.hub is None, "source": self.source is None}
            if self.hub is None:
                self.hub = Hub(self.settings.hub, token=self.settings.token)
            if self.source is None:
                self.source = (Heard.File(self.settings.file) if self.settings.source == "file"
                               else Heard.Microphone(self.settings.device))
            self._stop.clear()
            self._posting = {"on": True, "why": None}
            self._untaken = 0
            self._listening = {"on": False, "why": "loading the analysis, then waiting for a job",
                               "yielded": False}
            self.ready.clear()
            self._threads = [
                threading.Thread(target=self._follow, name="joe-workshop-follow", daemon=True),
                threading.Thread(target=self._listen, name="joe-workshop-listen", daemon=True),
            ]
            self.started = True
        for thread in self._threads:
            thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """End both threads and close the hub. A window being recorded ends within a
        tenth of a second, and the hub's stream at once; neither thread posts
        anything once a stop is asked. The threads are daemons: one that has not
        ended by `timeout` keeps the hub and the source it was using, ends on its
        own, and holds nothing open past the process."""
        with self._lock:
            if not self.started:
                return
            self._stop.set()
            self._changed.set()
            stream = self._stream
        if stream is not None:
            stream.close()
        for thread in self._threads:
            thread.join(timeout)
        ended = not any(thread.is_alive() for thread in self._threads)
        with self._lock:
            self._threads = []
            self.started = False
            self._following["connected"] = False
            self._listening = {"on": False, "why": "stopped", "yielded": False}
            hub = self.hub if ended else None
            if ended and self._own["hub"]:
                self.hub = None
            if ended and self._own["source"]:
                self.source = None
        if hub is not None:
            hub.close()

    def not_started(self, why: str) -> None:
        """Say why a listener that was to start did not."""
        self._listening_is(False, why)

    def retune(self, settings: Settings) -> bool:
        """Listen on `settings` from the next window, each job's course kept -- its
        windows, baseline, stages and what was told: True. False when they name another
        hub, another kind of source or another recording, which is a listener of its
        own, to be stopped and started again.

        Another machine is heard from the next window. Another microphone begins each
        job's stage, and its baseline, again, for it does not hear as the last did. A
        token that changed is sent from the next post, and posting that a refusal
        stopped begins again."""
        with self._lock:
            old = self.settings
            if (settings.hub, settings.source, settings.file) != (old.hub, old.source, old.file):
                return False
            self.settings = settings
            if settings.device != old.device and settings.source == "microphone":
                # A recording played through (`file`) is not heard with an input at all.
                self._heard_with += 1
                if self._own["source"] and self.source is not None:
                    self.source = Heard.Microphone(settings.device)
            if settings.token != old.token:
                if self.hub is not None:
                    self.hub.token = settings.token
                self._posting = {"on": True, "why": None}
                self._untaken = 0
        self._changed.set()
        return True

    # --- following the hub ------------------------------------------------------------------

    def _read_jobs(self) -> None:
        snapshot = self.hub.read(SURFACE)
        with self._lock:
            made = self.fold.seed(snapshot)
        self._transitions(made)

    def _transitions(self, made: list[Transition]) -> None:
        with self._lock:
            for transition in made:
                job = transition.job
                if transition.kind == "began":
                    self._courses.setdefault(job["id"], Heard.Course(job["id"]))
                elif transition.kind == "ended":
                    self._ended.append(job)
                # A "stage" is in the fold's job already, and read at the next window.
        if made:
            self._changed.set()

    def follow_once(self) -> bool:
        """Read the jobs, open the stream after the last id seen, and read it to
        its end. Whether it delivered anything. Raises when the hub cannot be
        read or the stream breaks."""
        self._read_jobs()
        stream = self.hub.follow([SURFACE], self._parser.last_id)
        self._parser.reset()
        delivered = False
        with self._lock:
            if self._stop.is_set():
                # Stopped while the stream was being opened, after `stop` looked for one.
                stream.close()
                return False
            self._stream = stream
            self._following.update(connected=True, error=None)
        try:
            for line in stream.lines():
                if self._stop.is_set():
                    break
                try:
                    message = self._parser.feed(line)
                except StreamError as error:
                    raise HubError(str(error)) from error
                if line.startswith(":"):
                    delivered = True
                if message is None:
                    continue
                delivered = True
                with self._lock:
                    made = self.fold.apply(message)
                    stale = self.fold.stale
                self._transitions(made)
                if stale:
                    self._read_jobs()
        finally:
            stream.close()
            with self._lock:
                self._stream = None
                self._following["connected"] = False
        return delivered

    def _follow(self) -> None:
        first, most = self._backoff
        delay = first
        while not self._stop.is_set():
            try:
                delivered = self.follow_once()
                error = "the hub closed the stream"
            except (HubError, httpx.HTTPError, OSError) as failure:
                delivered, error = False, str(failure) or type(failure).__name__
            if self._stop.is_set():
                return
            with self._lock:
                self._following["error"] = error
                self._following["reconnects"] += 1
            if delivered:
                delay = first
            self._stop.wait(delay)
            if not delivered:
                delay = min(delay * 2, most)

    # --- listening --------------------------------------------------------------------------

    def _listening_is(self, on: bool, why: str | None = None, yielded: bool = False) -> None:
        with self._lock:
            self._listening = {"on": on, "why": why, "yielded": yielded}

    def step(self) -> str:
        """One turn of listening. `idle`: no job runs, so nothing was taken.
        `off`: the source cannot be heard, and `state` says why. `yield`: the microphone
        is a conversation's just now, and `state` says so. `heard`: one
        window was taken, measured and posted for each job that ran through it.
        `stopped`: the listener was stopped, and the window being taken is dropped."""
        with self._lock:
            # The source and the microphone count as the window begins: a window taken while
            # the microphone is changed was heard with the one it began with.
            source, heard_with = self.source, self._heard_with
        if self._stop.is_set() or source is None:
            return "stopped"
        self._flush_summaries(source.name)
        with self._lock:
            began = {job["id"]: job for job in self._here()}
            elsewhere = len(self.fold.running()) - len(began)
        if not began:
            if elsewhere:
                self._listening_is(False, f"no job is running on {self._machine_name()}: "
                                          f"{elsewhere} running elsewhere, not heard by this "
                                          f"microphone")
            else:
                self._listening_is(False, "no job is running on the hub")
            return "idle"
        if self._yield_to is not None and source.name == "microphone":
            held = self._yield_to()
            if held:
                self._listening_is(False, f"yielding the microphone: {held}", yielded=True)
                return "yield"
        turn = self._turn if source.name == "microphone" else None
        if turn is not None and not turn.acquire(blocking=False):
            self._listening_is(False, "yielding the microphone: its level is being tested",
                               yielded=True)
            return "yield"
        start = self._clock()
        try:
            samples = source.read(self.settings.window, self._stop)
        except Heard.Stopped:
            return "stopped"
        except Heard.SourceOff as off:
            self._listening_is(False, str(off))
            return "off"
        except Exception as failure:  # noqa: BLE001 -- said in the state, tried again next window
            self._listening_is(False, f"the source failed: {type(failure).__name__}: {failure}")
            return "off"
        finally:
            if turn is not None:
                turn.release()
        end = self._clock()
        if self._stop.is_set():
            return "stopped"
        try:
            measures = Heard.measure(samples)
        except Exception as failure:  # noqa: BLE001 -- said in the state, tried again next window
            self._listening_is(False, f"a window could not be measured: {failure}")
            return "off"
        self._listening_is(True)
        with self._lock:
            ran_through = [job for job_id, job in began.items() if self.fold.is_running(job_id)]
        for job in ran_through:
            self._heard_in(job, start, end, measures, source.name, heard_with)
        return "heard"

    def _here(self) -> list[dict]:
        """The running jobs on the machine the microphone is at: every machine's, when
        none is chosen."""
        return [job for job in self.fold.running()
                if Workshop.at_machine(job.get("machine"), self.settings.machine)]

    def _machine_name(self) -> str:
        chosen = self.settings.machine or {}
        return chosen.get("path") or chosen.get("identity") or chosen.get("port") or "every machine"

    def _heard_in(self, job: dict, start: datetime, end: datetime, measures: dict,
                  source: str, heard_with: int) -> None:
        with self._lock:
            course = self._courses.setdefault(job["id"], Heard.Course(job["id"]))
            stage = (self.fold.jobs.get(job["id"]) or job).get("stage")
            change = course.add(measures, end, stage, start, heard_with)
            closed = [summary for summary in course.closing if course.tell_stage()]
            course.closing = []
            told = course.tell(change, end)
            number = len(course.windows)
            self._counts["windows"] += 1
            body = Heard.window_body(job, source, start, end, number, measures, course, change,
                                     stage)
            self._heard = {"job": job["id"], "machine": body["machine"], "window": number,
                           "at": end.isoformat(timespec="seconds"), "heard": measures,
                           "baseline": course.baseline, "change_db": change, "said": body["said"],
                           "stage": stage, "told": told}
        for summary in closed:
            self._post(Heard.stage_body(job, source, summary), end)
        if told:
            self._post(body, end)

    def _flush_summaries(self, source: str) -> None:
        with self._lock:
            ended, self._ended = self._ended, []
        for job in ended:
            with self._lock:
                course = self._courses.pop(job["id"], None)
            if course is not None and course.windows:
                at = self._clock()
                with self._lock:
                    course.close()
                    closed = [summary for summary in course.closing if course.tell_stage()]
                    course.closing = []
                for summary in closed:
                    self._post(Heard.stage_body(job, source, summary), at)
                self._post(Heard.summary_body(job, source, course, at), at)

    def _listen(self) -> None:
        try:
            Heard.warm()
        except Exception:  # noqa: BLE001 -- a window that cannot be measured says so itself
            pass
        self.ready.set()
        while not self._stop.is_set():
            result = self.step()
            if result == "idle":
                self._changed.wait(IDLE)
                self._changed.clear()
            elif result == "off":
                self._stop.wait(self.settings.window)
            elif result == "yield":
                self._stop.wait(YIELD)

    # --- telling the hub --------------------------------------------------------------------

    def _post(self, body: dict, at: datetime) -> None:
        """Post one observation, and keep what became of it. Never retried, and never
        once the listener is stopping."""
        with self._lock:
            if self._stop.is_set():
                return
            if body["kind"] == "window" and not self.fold.is_running(body["job"]):
                # A window is about a job that is running; once it has ended,
                # its summary is what is left to say.
                return
            if not self._posting["on"]:
                self._last = {"body": body, "at": at.isoformat(timespec="seconds"),
                              "accepted": None, "status": None,
                              "detail": f"not posted: {self._posting['why']}"}
                return
            hub = self.hub
        observation = {"by": MEMBER, "at": at.isoformat(timespec="seconds"), "surface": SURFACE,
                       "frame": "none", "key": body["job"], "body": body}
        answer: Answer | None = None
        failure: str | None = None
        try:
            answer = hub.contribute(observation)
        except HubError as error:
            failure = str(error)
        except ValueError as error:
            failure = str(error)
        with self._lock:
            self._counts["posted"] += 1
            self._last = {"body": body, "at": observation["at"], "accepted": None, "status": None,
                          "detail": failure}
            if answer is None:
                self._counts["failed"] += 1
                return
            self._last.update(status=answer.status, detail=answer.detail or None)
            if answer.status == 201:
                self._counts["accepted"] += 1
                self._untaken = 0
                self._last["accepted"] = True
                return
            self._last["accepted"] = False
            if answer.status in (401, 403, 404, 422):
                self._counts["refused"] += 1
                self._refused(answer)
            else:
                self._counts["failed"] += 1

    def _refused(self, answer: Answer) -> None:
        said = f"the hub answered {answer.status}" + (f": {answer.detail}" if answer.detail else "")
        if answer.status == 401:
            asked = ("the token joe sent was not taken" if self.settings.token
                     else f"{TOKEN_SETTING} is not set")
            self._posting = {"on": False, "why": f"{said} -- the hub wants this member's token, and "
                                                 f"{asked}"}
        elif answer.status == 403:
            self._posting = {"on": False, "why": f"{said} -- its table of members does not list "
                                                 f"{MEMBER}"}
        elif answer.status == 404:
            self._posting = {"on": False, "why": f"{said} -- it has no surface {SURFACE!r}"}
        else:
            self._untaken += 1
            if self._untaken >= UNTAKEN:
                self._posting = {"on": False, "why": f"{said} -- {UNTAKEN} observations in a row "
                                                     f"were not taken"}

    # --- what a person reads ----------------------------------------------------------------

    def state(self) -> dict:
        """The listener as a page or a person reads it, JSON all the way down."""
        with self._lock:
            return {
                "started": self.started,
                "hub": self.settings.hub,
                "source": self.settings.source,
                "machine": self.settings.machine,
                "device": self.settings.device,
                "window_seconds": self.settings.window,
                "following": {**self._following, "last_id": self._parser.last_id,
                              "events": self.fold.events, "missed": self.fold.missed,
                              "ignored": self.fold.ignored},
                "listening": dict(self._listening),
                "posting": {**self._posting, "counts": dict(self._counts)},
                "token": {"set": bool(self.settings.token)},
                "jobs": [{key: job[key] for key in ("id", "kind", "machine", "site", "started_at",
                                                    "stage", "progress")}
                         for job in self._here()],
                "elsewhere": len(self.fold.running()) - len(self._here()),
                "heard": self._heard,
                "last_observation": self._last,
            }
