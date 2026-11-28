"""joe listening to the workshop: apothecary's jobs followed, a window heard
while a job runs, and what was heard told back to the hub.

None of these needs apothecary, a microphone or a device. The hub is a stand-in
transport that answers as apothecary's docs/surfaces.md says it does and records
every request made of it; the sound is a synthesised sine whose level each window
is told; the clock moves only as a window is taken (`tests/workshop_fixtures.py`).
"""

import json
import threading
import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import api
from Modules import Access, Family, Heard, Listener, Workshop
from tests.workshop_fixtures import (HUB, JOB, SETTINGS, STAGES, STREAM, WINDOW, Endless, FakeHub, Clock,
                                     _listener_that_hears_nothing, ended, fake_sounddevice, job, listener,
                                     running, tone)


@pytest.fixture
def every_window_told(monkeypatch):
    """Every window told the hub, for the tests of how a post is made and what becomes
    of it; what is worth telling has tests of its own."""
    monkeypatch.setattr(Heard.Course, "tell", lambda self, change, at: True)


def test_a_workshop_setting_joe_cannot_read_stops_it_starting(monkeypatch, tmp_path):
    bad = {
        "JOE_WORKSHOP_HUB": "http://192.168.1.20:6283",
        "JOE_WORKSHOP_SOURCE": "radio",
        "JOE_WORKSHOP_WINDOW": "0",
        "JOE_WORKSHOP_START": "maybe",
        "JOE_WORKSHOP_HOSTS": "http://shop.lan",
    }
    found = Access.problems(bad)
    assert len(found) == 5
    assert any("JOE_WORKSHOP_HUB" in p and "JOE_WORKSHOP_HOSTS" in p for p in found)
    assert any("JOE_WORKSHOP_SOURCE='radio'" in p for p in found)
    assert any("JOE_WORKSHOP_WINDOW='0'" in p for p in found)
    assert any("JOE_WORKSHOP_START='maybe'" in p for p in found)
    secret = Access.problems({"JOE_WORKSHOP_TOKEN": "a secret\nwith a break"})
    assert len(secret) == 1 and "JOE_WORKSHOP_TOKEN" in secret[0] and "secret" not in secret[0]
    assert Access.problems({"JOE_WORKSHOP_TOKEN": "s3cret-Token_1.x"}) == []
    assert any("not a host name" in p for p in found)
    assert any("needs JOE_WORKSHOP_FILE" in p for p in Access.problems({"JOE_WORKSHOP_SOURCE": "file"}))
    assert any("is not a file" in p for p in Access.problems(
        {"JOE_WORKSHOP_SOURCE": "file", "JOE_WORKSHOP_FILE": str(tmp_path / "nope.wav")}))
    assert Access.problems({"JOE_WORKSHOP_WINDOW": "10", "JOE_WORKSHOP_SOURCE": "microphone"}) == []

    monkeypatch.setenv("JOE_WORKSHOP_WINDOW", "0")
    with pytest.raises(RuntimeError, match="will not start"):
        with TestClient(api.app):
            pass


def test_a_missed_event_has_the_jobs_read_again():
    hub = FakeHub(stream="event: missed\ndata: {\"missed\": 12}\n\n",
                  jobs=[job()])
    hub.snapshots = [[job()], [job(1.0, "done")]]
    heard, _ = listener(hub)

    heard.follow_once()

    assert hub.requests == [("GET", "/surfaces/jobs"), ("GET", "/surfaces/events"),
                            ("GET", "/surfaces/jobs")]
    assert heard.fold.missed == 12 and heard.fold.stale is False
    # The change it missed was the job's end, and the second read found it.
    assert heard.fold.running() == []
    assert [j["id"] for j in heard._ended] == [JOB]


def test_a_stream_that_drops_is_followed_again_from_its_last_id():
    hub = FakeHub()
    heard, _ = listener(hub)

    assert heard.follow_once() is True
    heard.follow_once()

    events = [h for (m, p), h in zip(hub.requests, hub.headers) if p == "/surfaces/events"]
    assert "last-event-id" not in events[0]
    assert events[1]["last-event-id"] == "47"
    # The jobs are read as each stream opens, and again at the `missed` in it.
    assert hub.requests.count(("GET", "/surfaces/jobs")) == 4


def test_a_hub_that_is_not_there_is_waited_for_with_a_doubling_wait():
    hub = FakeHub()
    hub.unreachable = True
    heard, _ = listener(hub)
    heard._backoff = (1.0, 30.0)
    waits = []

    class Waits(threading.Event):
        def wait(self, timeout=None):
            waits.append(timeout)
            if len(waits) == 7:
                self.set()
            return self.is_set()

    heard._stop = Waits()
    heard._follow()

    assert waits == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 30.0]
    state = heard.state()
    assert "did not answer" in state["following"]["error"]
    assert state["following"]["connected"] is False and state["following"]["reconnects"] == 7
    assert hub.requests == [("GET", "/surfaces/jobs")] * 7


def test_a_level_change_over_the_baseline_is_said_plainly():
    hub = FakeHub()
    heard, source = listener(hub, levels=[-40, -40, -40, -31, -39, -50])
    running(heard, JOB)

    said = []
    for _ in range(6):
        assert heard.step() == "heard"
        said.append(heard.state()["heard"]["said"])

    assert said[0] == "building the job's baseline, window 1 of 3: level -40.0 dBFS at 12:03:02"
    assert said[2].startswith("building the job's baseline, window 3 of 3")
    # The ninth decibel, at the fourth window's end -- and the band it is in.
    assert said[3] == ("level rose 9 dB over the job's baseline at 12:03:08; "
                       "the mid band rose 9 dB")
    assert said[4] == "level within 6 dB of the job's baseline at 12:03:10"
    assert said[5] == "level fell 10 dB under the job's baseline at 12:03:12; the mid band fell 10 dB"
    state = heard.state()["heard"]
    assert state["change_db"]["rms_db"] == pytest.approx(-10.0, abs=0.05)
    assert state["baseline"]["rms_db"] == pytest.approx(-40.0, abs=0.05)
    assert state["baseline"]["windows"] == 3
    assert "fault" not in " ".join(said) and "wrong" not in " ".join(said)


def test_nothing_is_heard_while_no_job_runs():
    hub = FakeHub()
    heard, source = listener(hub)

    assert heard.step() == "idle"
    ended(heard)  # a job the hub says is over is no job running
    assert heard.step() == "idle"

    assert source.reads == 0
    assert hub.posts_made() == []
    state = heard.state()
    assert state["listening"] == {"on": False, "why": "no job is running on the hub", "yielded": False}
    assert state["heard"] is None and state["posting"]["counts"]["windows"] == 0


def test_a_window_is_never_posted_for_a_job_that_is_not_running():
    hub = FakeHub()
    heard, _ = listener(hub)
    running(heard, JOB)
    heard.step()
    posts = len(hub.posted)

    ended(heard)
    window = Heard.window_body(job(), "synthesized", heard._clock(), heard._clock(), 9,
                               Heard.measure(tone(-40.0)), Heard.Course(JOB), None)
    heard._post(window, heard._clock())

    assert len(hub.posted) == posts


def test_a_microphone_that_is_off_is_said_and_never_listened_through(monkeypatch):
    from Modules import Voice

    monkeypatch.setenv("JOE_ALLOW_MICROPHONE", "0")
    monkeypatch.setattr(Voice, "record_window", lambda *a, **k: pytest.fail("opened a microphone"))
    hub = FakeHub()
    heard = Listener.Listener(SETTINGS, hub=hub.hub(), source=Heard.Microphone(), clock=Clock())
    running(heard, JOB)

    assert heard.step() == "off"

    state = heard.state()
    assert state["listening"] == {"on": False, "why": Access.refusal("microphone"), "yielded": False}
    assert "JOE_ALLOW_MICROPHONE=1" in state["listening"]["why"]
    assert hub.posts_made() == [] and state["heard"] is None

    # With it on, a window is what Voice's own recording hands back, at joe's rate.
    monkeypatch.setenv("JOE_ALLOW_MICROPHONE", "1")
    taken = []

    def capture(seconds, device, target_rate, stop=None):
        taken.append((seconds, device, target_rate))
        return tone(-40.0, seconds), 0

    monkeypatch.setattr(Voice, "record_window", capture)
    assert heard.step() == "heard"
    assert taken == [(WINDOW, None, Heard.RATE)]
    assert heard.state()["listening"] == {"on": True, "why": None, "yielded": False}

    # A microphone that fails to open is a reason, in the same words as the voice routes use.
    def broken(*args, **kwargs):
        raise Voice.NoMicrophoneError("no device")

    monkeypatch.setattr(Voice, "record_window", broken)
    assert heard.step() == "off"
    assert heard.state()["listening"]["why"] == "no microphone could be recorded from: no device"


def test_a_job_s_first_window_each_change_said_and_its_summaries_are_told():
    hub = FakeHub()
    heard, _ = listener(hub, levels=[-40, -40, -40, -31, -31, -40])
    running(heard, JOB)

    assert heard.step() == "heard"
    heard._clock.advance(60)  # the next windows come a minute after the first was told
    for _ in range(5):
        assert heard.step() == "heard"
    ended(heard)
    assert heard.step() == "idle"

    # The first window; the fourth, whose level rose; not the fifth, which says the same;
    # not the sixth, back within the baseline before a minute passed; the job's one stage;
    # and the job.
    assert [(p["body"]["kind"], p["body"].get("window", {}).get("number")) for p in hub.posted] == [
        ("window", 1), ("window", 4), ("stage", None), ("summary", None)]
    for post in hub.posted:
        assert (post["by"], post["surface"], post["frame"], post["key"]) == (
            "joe", "jobs", "none", JOB)
        assert post["body"]["job"] == JOB
        assert len(json.dumps(post).encode()) < 4096 < Workshop.BODY_LIMIT
        datetime.fromisoformat(post["at"])
    stage = hub.posted[2]["body"]
    assert stage["stage"] is None and stage["heard"]["windows"] == 6
    assert (stage["from"], stage["to"]) == ("2026-11-16T12:03:00+00:00", "2026-11-16T12:04:12+00:00")
    assert stage["said"] == "heard the job in 6 windows: level -40.0 to -31.0 dBFS, 6 onsets"
    summary = hub.posted[-1]["body"]
    assert summary["heard"]["windows"] == 6
    assert summary["heard"]["rms_db"]["max"] == pytest.approx(-31.0, abs=0.05)
    assert summary["heard"]["furthest_from_baseline"]["rms_db"] == pytest.approx(9.0, abs=0.05)
    assert summary["ended"]["outcome"] == "done"
    assert summary["told"] == {"windows": 2, "untold": 1, "stages": 1, "stages_untold": 0}
    assert summary["stages_total"] == 1 and summary["stages"][0]["windows"] == 6
    assert heard.state()["posting"]["counts"] == {
        "windows": 6, "posted": 4, "accepted": 4, "refused": 0, "failed": 0}
    # Every window is in the state, told or not.
    assert heard.state()["heard"]["window"] == 6 and heard.state()["heard"]["told"] is False
    # And that is all: a job heard is summarised once.
    assert heard.step() == "idle" and len(hub.posted) == 4


def test_a_change_is_told_no_oftener_than_a_minute_and_no_more_than_the_most(monkeypatch):
    monkeypatch.setattr(Heard, "TELL_MOST", 3)
    course = Heard.Course(JOB)
    at = datetime.fromisoformat("2026-11-16T12:00:00+00:00")
    quiet = {"rms_db": 0.0, "band_db": {"low": 0.0, "mid": 0.0, "high": 0.0}}
    loud = {"rms_db": 9.0, "band_db": {"low": 0.0, "mid": 9.0, "high": 0.0}}
    course.windows = [{}]
    assert course.tell(None, at) is True  # the job's first window, told: the minute starts
    course.windows = [{}, {}]

    def told(change, seconds):
        return course.tell(change, at + timedelta(seconds=seconds))

    assert told(None, 10) is False      # the baseline is still being heard
    assert told(quiet, 20) is False     # nothing changed from it
    assert told(loud, 30) is False      # the level rose, within a minute of the first: counted
    assert told(loud, 61) is True       # still risen, a minute on: told
    assert told(loud, 70) is False      # the same, said again: not told
    assert told(quiet, 80) is False     # back within it, before the minute: counted
    assert told(quiet, 122) is True     # still back within it, a minute on: told
    assert told(loud, 300) is False     # the most in a job, the first among them, were told
    assert (course.told, course.untold) == (3, 3)


def test_a_job_that_goes_back_and_forth_between_stages_tells_the_first_few_and_counts_the_rest(
        monkeypatch):
    monkeypatch.setattr(Heard, "STAGES_TOLD", 3)
    hub = FakeHub()
    heard, _ = listener(hub)
    running(heard, JOB)

    for stage in ["heating", "paused", "first layer"] * 3:
        heard.fold.jobs[JOB]["stage"] = stage
        heard.step()
    ended(heard)
    heard.step()

    kinds = [p["body"]["kind"] for p in hub.posted]
    assert kinds.count("stage") == 3 and kinds[-1] == "summary"
    summary = hub.posted[-1]["body"]
    assert summary["stages_total"] == 9 and len(summary["stages"]) == 9
    assert summary["told"]["stages"] == 3 and summary["told"]["stages_untold"] == 6


def test_a_stage_that_ends_is_told_before_the_next_stage_s_first_window(every_window_told):
    hub = FakeHub()
    heard, _ = listener(hub, levels=[-40, -40, -50, -50])
    running(heard, JOB)
    stages = ["heating", "heating", "homing", "homing"]

    for stage in stages:
        heard.fold.jobs[JOB]["stage"] = stage
        heard.step()

    # Every window told, so the next stage's first is among the posts, after the summary.
    assert [(p["body"]["kind"], p["body"].get("stage"), p["body"].get("window", {}).get("number"))
            for p in hub.posted] == [
        ("window", "heating", 1), ("window", "heating", 2), ("stage", "heating", None),
        ("window", "homing", 3), ("window", "homing", 4)]
    told = hub.posted[2]["body"]
    assert told["from"] == "2026-11-16T12:03:00+00:00" and told["to"] == "2026-11-16T12:03:04+00:00"
    assert told["seconds"] == 4.0 and told["heard"]["windows"] == 2
    assert told["heard"]["baseline"] is None  # two windows are no baseline


def test_every_running_job_is_told_the_same_window_under_its_own_key():
    hub = FakeHub()
    heard, _ = listener(hub)
    running(heard, "job-a", "job-b")

    heard.step()

    assert sorted(p["key"] for p in hub.posted) == ["job-a", "job-b"]
    assert hub.posted[0]["body"]["heard"] == hub.posted[1]["body"]["heard"]
    assert {p["body"]["machine"]["port"] for p in hub.posted} == {"/dev/ttyUSB0", "/dev/ttyUSB1"}


def test_a_job_that_ended_and_was_never_heard_is_not_summarised():
    hub = FakeHub()
    heard, _ = listener(hub)
    running(heard, JOB)
    ended(heard)
    assert heard.step() == "idle"
    assert hub.posted == []


def test_the_observation_is_exactly_this(every_window_told):
    hub = FakeHub()
    heard, _ = listener(hub, levels=[-40, -40, -40, -31])
    running(heard, JOB)
    for _ in range(4):
        heard.step()

    post = hub.posted[3]
    body = post["body"]
    assert set(post) == {"by", "at", "surface", "frame", "key", "body"}
    assert post["at"] == "2026-11-16T12:03:08+00:00"
    assert set(body) == {"format", "kind", "job", "machine", "stage", "source", "window", "heard", "baseline",
                         "change_db", "units", "said"}
    assert body["format"] == "joe.heard/1" and body["kind"] == "window"
    assert body["machine"] == {"kind": "printer", "port": "/dev/ttyUSB0", "path": "garage/printer_1"}
    assert body["source"] == "synthesized"
    assert body["window"] == {"number": 4, "from": "2026-11-16T12:03:06+00:00",
                              "to": "2026-11-16T12:03:08+00:00", "seconds": 2.0}
    assert set(body["heard"]) == {"rms_db", "peak_db", "dominant_hz", "band_db", "onsets"}
    assert set(body["heard"]["band_db"]) == {"low", "mid", "high"}
    assert set(body["baseline"]) == {"windows", "rms_db", "band_db", "dominant_hz"}
    assert set(body["change_db"]) == {"rms_db", "band_db"}
    assert body["change_db"]["rms_db"] == pytest.approx(9.0, abs=0.05)
    assert body["units"] == {"rms_db": "dBFS", "peak_db": "dBFS", "dominant_hz": "Hz",
                             "band_db": "dBFS", "onsets": "count"}
    assert body["said"].startswith("level rose 9 dB over the job's baseline at 12:03:08")
    # A window in its baseline has no baseline yet, and no change from one.
    first = hub.posted[0]["body"]
    assert first["baseline"] is None and first["change_db"] is None


def test_the_hub_refuses_a_body_over_its_limit_and_joe_does_not_send_it():
    hub = FakeHub()
    with pytest.raises(ValueError, match="16384"):
        hub.hub().contribute({"body": {"said": "x" * Workshop.BODY_LIMIT}})
    assert hub.requests == []


@pytest.mark.parametrize("status, stops_after", [(401, 1), (403, 1), (404, 1), (422, 3)])
def test_a_hub_that_refuses_is_asked_no_more_and_the_state_says_why(status, stops_after, every_window_told):
    hub = FakeHub(posts=(status,))
    heard, _ = listener(hub)
    running(heard, JOB)

    for _ in range(6):
        heard.step()

    assert len(hub.posted) == stops_after
    state = heard.state()
    assert state["posting"]["on"] is False
    assert f"the hub answered {status}" in state["posting"]["why"]
    assert state["last_observation"]["accepted"] is None
    assert state["last_observation"]["detail"].startswith("not posted: the hub answered")
    assert state["posting"]["counts"]["refused"] == stops_after
    assert state["posting"]["counts"]["windows"] == 6
    # The listening itself goes on, and the window is still measured.
    assert state["heard"]["window"] == 6
    if status == 403:
        assert "does not list joe" in state["posting"]["why"]
        assert "joe is not a member" in state["posting"]["why"]


def test_the_refusal_of_the_last_post_is_in_the_state():
    hub = FakeHub(posts=(403,))
    heard, _ = listener(hub)
    running(heard, JOB)
    heard.step()

    last = heard.state()["last_observation"]
    assert (last["accepted"], last["status"]) == (False, 403)
    assert last["detail"] == "joe is not a member of this hub's family"
    assert last["body"]["job"] == JOB


def test_a_422_that_is_followed_by_a_taken_one_does_not_stop_posting(every_window_told):
    hub = FakeHub(posts=(422, 422, 201, 422, 422, 201))
    heard, _ = listener(hub)
    running(heard, JOB)
    for _ in range(6):
        heard.step()
    assert len(hub.posted) == 6 and heard.state()["posting"]["on"] is True


def test_a_hub_that_cannot_be_reached_loses_that_observation_and_the_next_window_tries(every_window_told):
    hub = FakeHub()
    heard, _ = listener(hub)
    running(heard, JOB)
    heard.step()
    hub.unreachable = True
    heard.step()
    hub.unreachable = False
    heard.step()

    counts = heard.state()["posting"]["counts"]
    assert counts == {"windows": 3, "posted": 3, "accepted": 2, "refused": 0, "failed": 1}
    assert heard.state()["posting"]["on"] is True
    assert len(hub.posted) == 2  # the stand-in never saw the one that was not reached


def test_a_hub_that_fails_is_a_failure_not_a_refusal(every_window_told):
    hub = FakeHub(posts=(500,))
    heard, _ = listener(hub)
    running(heard, JOB)
    for _ in range(3):
        heard.step()
    state = heard.state()
    assert len(hub.posted) == 3 and state["posting"]["on"] is True
    assert state["posting"]["counts"]["failed"] == 3 and state["posting"]["counts"]["refused"] == 0


def test_nothing_but_surfaces_is_ever_asked_of_the_hub(every_window_told):
    hub = FakeHub(stream=STREAM.split("id: 42")[0], jobs=[job()])
    heard, _ = listener(hub, levels=[-40, -40, -40, -31])
    heard.follow_once()
    assert [j["id"] for j in heard.fold.running()] == [JOB]
    for _ in range(4):
        assert heard.step() == "heard"
    ended(heard)
    heard.step()

    # Four windows, the job's one stage and the job.
    assert len(hub.posted) == 6
    assert set(hub.requests) == {("GET", "/surfaces/jobs"), ("GET", "/surfaces/events"),
                                 ("POST", "/surfaces/contributed")}

    # Anything else is refused before a byte is sent.
    for method, path in (("POST", "/surfaces/jobs"), ("GET", "/machines/printer_1/command"),
                         ("POST", "/printers/send"), ("DELETE", "/surfaces/contributed"),
                         ("GET", "/surfaces/../machines"), ("POST", "/surfaces/contributed/x")):
        with pytest.raises(Workshop.NotAskedOfAHub):
            Workshop._asked(method, path)
    before = len(hub.requests)
    with pytest.raises(Workshop.NotAskedOfAHub):
        hub.hub().read("../machines")
    assert len(hub.requests) == before


def test_no_verb_and_no_route_is_added_to_the_family():
    assert Family.VERBS == ("take",)
    family = sorted(route.path for route in api.app.routes if route.path.startswith("/family"))
    assert family == ["/family/cue", "/family/events", "/family/identity", "/family/state"]


def test_the_listener_stops_cleanly():
    hub = Endless(jobs=[job()])
    heard, _ = listener(hub)
    heard.source.read = lambda seconds, stop=None: (stop.wait(0.01), tone(-40.0, seconds))[1]

    heard.start()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not heard.state()["following"]["connected"]:
        time.sleep(0.01)
    threads = list(heard._threads)
    assert heard.state()["started"] and len(threads) == 2 and all(t.daemon for t in threads)
    assert heard.state()["following"]["connected"] is True
    assert [j["id"] for j in heard.state()["jobs"]] == [JOB]

    began = time.monotonic()
    heard.stop()

    assert time.monotonic() - began < 5
    assert not any(t.is_alive() for t in threads)
    state = heard.state()
    assert state["started"] is False and state["following"]["connected"] is False
    assert state["listening"] == {"on": False, "why": "stopped", "yielded": False}
    heard.stop()  # a second stop is nothing


def test_a_microphone_window_ends_within_a_tenth_of_a_second_of_a_stop(monkeypatch):
    # Blocks arrive five times faster than the sound they hold, so a ten-second window
    # would take two seconds to fill.
    fake = fake_sounddevice(monkeypatch, every=0.02)
    stop = threading.Event()

    whole = Heard.Microphone().read(0.5, stop)
    assert whole.size == int(0.5 * Heard.RATE) and fake.open == 0

    threading.Timer(0.2, stop.set).start()
    began = time.monotonic()
    with pytest.raises(Heard.Stopped):
        Heard.Microphone().read(10.0, stop)
    assert time.monotonic() - began < 0.6 and fake.open == 0
    # Each window is a stream of its own (the fake refuses `sd.rec`, `sd.wait` and
    # `sd.stop`, which a level test's recording would stop or be stopped by).
    assert len(fake.opened) == 2


def test_a_listener_stopped_while_a_window_is_taken_drops_it_and_tells_the_hub_nothing():
    hub = Endless(jobs=[job()])
    heard, _ = listener(hub)
    reading = threading.Event()

    def read(seconds, stop=None):
        reading.set()
        stop.wait(30)
        raise Heard.Stopped()

    heard.source.read = read
    heard.start()
    assert reading.wait(30)
    threads = list(heard._threads)

    began = time.monotonic()
    heard.stop()

    assert time.monotonic() - began < 1.0
    assert not any(t.is_alive() for t in threads)
    assert hub.posts_made() == [] and heard.state()["posting"]["counts"]["windows"] == 0


def test_a_window_that_outlasts_a_stop_is_dropped_and_its_thread_ends_cleanly(monkeypatch):
    failures = []
    monkeypatch.setattr(threading, "excepthook", lambda args: failures.append(args.exc_value))
    reading = threading.Event()

    class Deaf:
        """A microphone the listener makes itself, whose window does not end on a stop."""

        name = "microphone"

        def __init__(self, chosen=None):
            pass

        def read(self, seconds, stop=None):
            reading.set()
            time.sleep(0.5)
            return tone(-40.0, seconds)

    monkeypatch.setattr(Heard, "Microphone", Deaf)
    hub = Endless(jobs=[job()])
    heard = Listener.Listener(SETTINGS, hub=hub.hub(), clock=Clock(), backoff=(0.01, 0.04))
    heard.start()
    assert reading.wait(30)
    threads = list(heard._threads)

    heard.stop(timeout=0.1)

    assert heard.state()["started"] is False
    for thread in threads:
        thread.join(5)
    assert not any(t.is_alive() for t in threads)
    assert failures == [] and hub.posts_made() == []


def test_a_recording_played_through_is_kept_when_an_input_is_chosen(tmp_path):
    # With JOE_WORKSHOP_SOURCE=file, an input chosen on the page changes nothing heard: the
    # listener goes on playing the recording, and its state says so.
    import dataclasses

    import soundfile

    path = tmp_path / "workshop.wav"
    soundfile.write(str(path), tone(-40.0, 3.0), Heard.RATE)
    played = Workshop.Settings(hub=HUB, source="file", file=path, window=WINDOW)
    heard = Listener.Listener(played, hub=FakeHub().hub())
    heard.source = Heard.File(path, pace=False)  # as start() makes it

    chosen = {"index": 3, "name": "USB PnP Sound Device: Audio", "hostapi": "ALSA"}
    assert heard.retune(dataclasses.replace(played, device=chosen)) is True

    assert isinstance(heard.source, Heard.File) and heard.state()["source"] == "file"


def test_a_window_recorded_as_the_microphone_changes_is_the_old_microphone_s(every_window_told):
    # The microphone is changed while a window is being recorded: that window was heard
    # with the old one and goes on its course; the next, the new one's first, begins the
    # stage's baseline again.
    import dataclasses

    hub = FakeHub()
    heard, source = listener(hub, levels=[-40.0] * 6)
    running(heard, JOB)
    read = source.read
    chosen = {"index": 3, "name": "USB PnP Sound Device: Audio", "hostapi": "ALSA"}

    def changed_while_recording(seconds, stop=None):
        if source.reads == 3:
            heard.retune(dataclasses.replace(SETTINGS, device=chosen))
        return read(seconds, stop)

    source.read = changed_while_recording
    for _ in range(4):
        heard.step()
    assert heard.state()["heard"]["baseline"] is not None  # window 4: the old one's course
    assert [p["body"]["kind"] for p in hub.posted].count("stage") == 0

    heard.step()  # window 5, the new microphone's first
    assert heard.state()["heard"]["baseline"] is None
    assert [p["body"]["kind"] for p in hub.posted][-2:] == ["stage", "window"]
    assert hub.posted[-2]["body"]["heard"]["windows"] == 4


def test_the_state_route_serves_the_listener(monkeypatch):
    hub = FakeHub()
    heard, _ = listener(hub, levels=[-40])
    running(heard, JOB)
    heard.step()
    monkeypatch.setattr(api, "_workshop", heard)

    body = TestClient(api.app).get("/api/workshop").json()

    assert body["hub"] == HUB and body["source"] == "microphone" and body["window_seconds"] == WINDOW
    assert body["jobs"][0]["id"] == JOB and body["jobs"][0]["machine"]["path"] == "garage/printer_1"
    assert body["heard"]["window"] == 1 and body["heard"]["heard"]["rms_db"] == pytest.approx(-40, abs=0.1)
    assert body["last_observation"]["accepted"] is True and body["last_observation"]["status"] == 201
    assert body["posting"]["counts"]["accepted"] == 1
    assert body["listening"] == {"on": True, "why": None, "yielded": False}
    json.dumps(body)


def test_the_routes_start_and_stop_a_listener(monkeypatch):
    make = _listener_that_hears_nothing(Endless(jobs=[]))
    monkeypatch.setattr(api, "_make_listener", make)
    monkeypatch.setattr(api, "_workshop", make())
    client = TestClient(api.app)
    try:
        first = client.post("/api/workshop/start").json()
        started = api._workshop
        assert first["started"] is True
        assert client.post("/api/workshop/start").json()["started"] is True
        assert api._workshop is started  # started again, it is the same one
        assert client.post("/api/workshop/stop").json()["started"] is False
        assert not any(t.is_alive() for t in started._threads)
    finally:
        api._workshop.stop()


def test_a_setting_joe_cannot_read_is_422_from_the_start_route(monkeypatch):
    monkeypatch.setenv("JOE_WORKSHOP_WINDOW", "0")
    monkeypatch.setattr(api, "_workshop", Listener.Listener(SETTINGS))

    response = TestClient(api.app).post("/api/workshop/start")

    assert response.status_code == 422 and "JOE_WORKSHOP_WINDOW" in response.json()["detail"]
    assert api._workshop.started is False


def test_the_listener_starts_with_the_api_when_it_is_told_to(monkeypatch):
    make = _listener_that_hears_nothing(Endless(jobs=[]))
    monkeypatch.setattr(api, "_make_listener", make)
    monkeypatch.setattr(api, "_workshop", make())

    with TestClient(api.app):
        assert api._workshop.started is False  # nothing told it to
    monkeypatch.setenv("JOE_WORKSHOP_START", "1")
    with TestClient(api.app):
        assert api._workshop.started is True
    assert api._workshop.started is False  # and it stops with the API


# ─── The token, the stages, and the microphone's other holders ────────────────

TOKEN = "t0ken-s3cret-value"


def test_a_token_is_sent_when_set_and_never_shown(monkeypatch, capsys):
    settings = Workshop.Settings(hub=HUB, source="microphone", file=None, window=WINDOW, token=TOKEN)
    hub = FakeHub()
    heard, _ = listener(hub, settings=settings)
    running(heard, JOB)
    heard.hub.read("jobs")
    heard.step()

    posts = [h for (m, p), h in zip(hub.requests, hub.headers) if m == "POST"]
    gets = [h for (m, p), h in zip(hub.requests, hub.headers) if m == "GET"]
    assert posts and all(h["authorization"] == f"Bearer {TOKEN}" for h in posts)
    assert gets and not any("authorization" in h for h in gets)
    # Nowhere joe says anything: the state, the page's route, a repr, what it prints.
    monkeypatch.setattr(api, "_workshop", heard)
    shown = json.dumps(heard.state()) + TestClient(api.app).get("/api/workshop").text
    shown += repr(settings) + repr(heard.settings) + capsys.readouterr().out + capsys.readouterr().err
    assert TOKEN not in shown
    assert heard.state()["token"] == {"set": True}
    assert Workshop.settings({"JOE_WORKSHOP_TOKEN": f" {TOKEN} "}).token == TOKEN

    # Without one, none is sent.
    bare = FakeHub()
    unset, _ = listener(bare)
    running(unset, JOB)
    unset.step()
    assert not any("authorization" in h for h in bare.headers)
    assert unset.state()["token"] == {"set": False}


@pytest.mark.parametrize("token, said", [
    (None, "JOE_WORKSHOP_TOKEN is not set"), (TOKEN, "the token joe sent was not taken")])
def test_a_401_says_which_it_is_and_never_the_token(token, said):
    hub = FakeHub(posts=(401,))
    heard, _ = listener(hub, settings=Workshop.Settings(
        hub=HUB, source="microphone", file=None, window=WINDOW, token=token))
    running(heard, JOB)
    for _ in range(3):
        heard.step()

    state = heard.state()
    assert len(hub.posted) == 1 and state["posting"]["on"] is False
    assert "the hub answered 401" in state["posting"]["why"] and said in state["posting"]["why"]
    assert TOKEN not in json.dumps(state)


def test_a_stage_change_on_the_stream_is_folded_and_a_hub_without_stages_is_still_read():
    fold, parser = Workshop.Changes(), Workshop.Parser()
    seen = []
    for line in Workshop.lines(STAGES):
        message = parser.feed(line)
        if message:
            seen.append((message.id, [(t.kind, t.job["stage"]) for t in fold.apply(message)]))

    # Said in the job's detail at first, then as its own `stage`; progress between says nothing new.
    assert seen == [(None, []), ("10", [("began", "starting")]), ("11", [("stage", "heating")]),
                    ("12", [("stage", "printing")]), ("13", []), ("14", []), ("15", [("ended", "done")])]

    # A hub with no stages: none is made up, and no change of one is said.
    plain, p = Workshop.Changes(), Workshop.Parser()
    kinds = []
    for line in Workshop.lines(STREAM):
        message = p.feed(line)
        if message:
            kinds += [(t.kind, t.job["stage"]) for t in plain.apply(message)]
    assert kinds == [("began", None), ("ended", None)]


def test_a_baseline_starts_again_with_each_stage_the_stream_says(every_window_told):
    hub = FakeHub()
    heard, _ = listener(hub, levels=[-40, -40, -40, -31, -31, -31, -25])
    running(heard, JOB)
    parser = Workshop.Parser()
    stages = [m for m in (parser.feed(line) for line in Workshop.lines(STAGES)) if m and m.event == "change"]
    by_stage = {m.id: m for m in stages}
    heard._transitions(heard.fold.apply(by_stage["11"]))  # heating
    for _ in range(3):
        heard.step()
    heard._transitions(heard.fold.apply(by_stage["12"]))  # printing
    assert [j["stage"] for j in heard.state()["jobs"]] == ["printing"]
    said = []
    for _ in range(4):
        heard.step()
        said.append(heard.state()["heard"]["said"])

    # The first printing windows build a baseline of their own, at -31, though the
    # job's level had been -40: nothing is said of a change a stage makes.
    assert said[0].startswith("building the job's baseline, window 1 of 3")
    assert said[2].startswith("building the job's baseline, window 3 of 3")
    assert said[3].startswith("level rose 6 dB over the job's baseline")
    windows = [p["body"] for p in hub.posted if p["body"]["kind"] == "window"]
    assert [w["stage"] for w in windows] == ["heating"] * 3 + ["printing"] * 4
    assert windows[5]["baseline"]["rms_db"] == pytest.approx(-31.0, abs=0.05)
    assert windows[3]["baseline"] is None
    # Heating ended as printing began, and was told before printing's first window.
    assert [p["body"]["kind"] for p in hub.posted][3:5] == ["stage", "window"]
    assert hub.posted[3]["body"]["stage"] == "heating"
    assert hub.posted[3]["body"]["heard"]["baseline"]["rms_db"] == pytest.approx(-40.0, abs=0.05)
    assert heard.state()["heard"]["stage"] == "printing"


def test_the_listener_yields_the_microphone_to_a_voice_conversation_and_says_so():
    hub = FakeHub()
    held = ["a voice conversation is using it (listening)"]
    heard, source = listener(hub, yield_to=lambda: held[0] if held else None)
    source.name = "microphone"
    running(heard, JOB)

    assert heard.step() == "yield"

    assert source.reads == 0 and hub.posted == []
    assert heard.state()["listening"] == {
        "on": False, "why": "yielding the microphone: a voice conversation is using it (listening)",
        "yielded": True}
    held.clear()
    assert heard.step() == "heard"
    assert source.reads == 1 and heard.state()["listening"]["yielded"] is False

    # A recording played through is nobody's microphone, and is never yielded.
    other, played = listener(FakeHub(), yield_to=lambda: "held")
    running(other, JOB)
    assert other.step() == "heard" and played.reads == 1


def test_the_backend_says_when_the_microphone_is_a_conversation_s_a_recording_s_or_a_watch(monkeypatch):
    from Modules.Conversation import Conversation

    monkeypatch.setattr(api, "conversation", Conversation())
    assert api._microphone_held() is None
    for state in ("listening", "hearing", "pausing", "transcribing", "holding"):
        api.conversation.publish(state)
        assert state in api._microphone_held()
    for state in ("heard", "recorded", "idle", "speaking"):
        api.conversation.publish(state)
        assert api._microphone_held() is None, state
    monkeypatch.setattr(type(api._capture), "is_recording", property(lambda self: True))
    assert "recording" in api._microphone_held()
    monkeypatch.setattr(type(api._capture), "is_recording", property(lambda self: False))
    monkeypatch.setattr(api, "watching", object())
    assert "watch" not in api._microphone_held() and "question" in api._microphone_held()
