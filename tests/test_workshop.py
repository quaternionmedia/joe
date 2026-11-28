"""joe reading a hub, and measuring a window: where the hub may be, the stream
of its jobs parsed and folded, a window's measures, and a recording played
through. None of it needs apothecary or a device: `tests/workshop_stream.txt` is
a recorded stream (a job begins, its machine is polled, its progress moves, a
reader is told it missed changes, comments keep it open, the job ends).
"""

import json

import httpx
import numpy as np
import pytest
import soundfile

from Modules import Heard, Workshop
from tests.workshop_fixtures import HUB, JOB, STREAM, WINDOW, job, tone


def test_the_hub_is_this_machine_s_unless_its_name_is_listed():
    for here in ("http://127.0.0.1:6283", "http://localhost:6289", "http://[::1]:6283",
                 "http://127.0.0.1", "http://apothecary.localhost:6283"):
        assert Workshop.hub_problem(here, {}) is None, here
    for beyond in ("http://192.168.1.20:6283", "http://shop.lan:6283", "http://example.com"):
        said = Workshop.hub_problem(beyond, {})
        assert said and "JOE_WORKSHOP_HOSTS" in said and "loopback" in said, beyond
    assert Workshop.hub_problem("http://shop.lan:6283", {"JOE_WORKSHOP_HOSTS": "Shop.LAN, other"}) is None
    for not_an_origin in ("ftp://127.0.0.1", "127.0.0.1:6283", "http://127.0.0.1:6283/surfaces",
                          "http://127.0.0.1:port", "http://user:pw@127.0.0.1"):
        assert "origin" in Workshop.hub_problem(not_an_origin, {}) or "port" in Workshop.hub_problem(
            not_an_origin, {}), not_an_origin
    assert Workshop.settings({}).hub == "http://127.0.0.1:6283"
    assert Workshop.settings({"JOE_WORKSHOP_HUB": "http://127.0.0.1:6289/"}).hub == "http://127.0.0.1:6289"


def test_a_hub_that_redirects_is_not_followed():
    def redirect(request):
        return httpx.Response(302, headers={"location": "http://example.com/surfaces/jobs"})

    hub = Workshop.Hub(HUB, transport=httpx.MockTransport(redirect))
    with pytest.raises(Workshop.HubError, match="302"):
        hub.read("jobs")


def test_the_stream_is_read_as_events_ids_and_comments():
    parser = Workshop.Parser()
    messages = [m for m in map(parser.feed, Workshop.lines(STREAM)) if m]

    assert [(m.event, m.id) for m in messages] == [
        ("surfaces", None), ("change", "41"), ("change", "42"), ("change", "43"),
        ("missed", None), ("change", "47")]
    assert json.loads(messages[0].data) == {"following": ["jobs", "machine_status"]}
    assert json.loads(messages[-1].data)["body"]["outcome"] == "done"
    assert parser.comments == 2
    assert parser.last_id == "47"

    # The wire's own forms: CRLF, a field with no space, data over lines, an id
    # with a NUL, a block with no data, and a first block with no event name.
    raw = Workshop.Parser()
    wire = "id:7\r\ndata:one\r\ndata: two\r\n\r\nid: 8\x00\nevent: change\n\nevent: x\n\n: c\n\n"
    got = [m for m in (raw.feed(line) for line in wire.split("\n")) if m]
    assert got == [Workshop.Message("7", "message", "one\ntwo")]
    assert raw.last_id == "7" and raw.comments == 1

    with pytest.raises(Workshop.StreamError):
        raw.feed("data: " + "x" * (Workshop.EVENT_LIMIT + 1))


def test_the_jobs_are_folded_into_which_run_on_which_machine_since_when():
    fold, parser = Workshop.Changes(), Workshop.Parser()
    seen = []
    for line in Workshop.lines(STREAM):
        message = parser.feed(line)
        if message:
            seen.append((message.id, [(t.kind, t.job["id"]) for t in fold.apply(message)]))

    # Began at 41; its machine polled at 42 and its progress moved at 43 say
    # nothing new of which jobs run; it ended at 47.
    assert seen == [(None, []), ("41", [("began", JOB)]), ("42", []), ("43", []), (None, []),
                    ("47", [("ended", JOB)])]
    assert fold.following == ["jobs", "machine_status"]
    assert fold.other == {"machine_status": 1}
    assert fold.missed == 3 and fold.stale is True and fold.last_seq == 47
    assert fold.running() == []
    assert fold.jobs[JOB]["outcome"] == "done" and fold.jobs[JOB]["progress"] == 1.0

    # Part way, it is the machine, and since when.
    part = Workshop.Changes()
    p = Workshop.Parser()
    for line in Workshop.lines(STREAM.split("id: 47")[0]):
        m = p.feed(line)
        if m:
            part.apply(m)
    assert [(j["id"], j["machine"]["path"], j["machine"]["port"], j["started_at"], j["progress"])
            for j in part.running()] == [
        (JOB, "garage/printer_1", "/dev/ttyUSB0", "2026-11-16T12:03:00+00:00", 0.4)]


def test_what_the_fold_cannot_read_changes_nothing():
    fold = Workshop.Changes()
    for message in (
            Workshop.Message("1", "change", "not json"),
            Workshop.Message("2", "change", json.dumps({"format": "other/1", "surface": "jobs"})),
            Workshop.Message("3", "change", json.dumps(
                {"format": Workshop.CHANGE_FORMAT, "surface": "jobs", "body": {"id": 7}})),
            Workshop.Message("4", "wat", "{}")):
        assert fold.apply(message) == []
    assert fold.jobs == {} and fold.ignored == 3
    assert fold.seed({"nonsense": True}) == [] and fold.ignored == 4


def test_a_seed_ends_the_jobs_the_hub_no_longer_holds_running():
    fold = Workshop.Changes()
    assert [t.kind for t in fold.seed({"jobs": [job(), job(ident="b", port="/dev/ttyUSB1")]})] == [
        "began", "began"]
    made = fold.seed({"snapshot": {"jobs": [job(1.0, "done"), job(ident="b", port="/dev/ttyUSB1")]}})
    assert [(t.kind, t.job["id"]) for t in made] == [("ended", JOB)]
    assert [j["id"] for j in fold.running()] == ["b"]


@pytest.mark.parametrize("hz, band", [(100.0, "low"), (440.0, "mid"), (4000.0, "high")])
def test_the_measures_of_a_signal_with_a_known_level_change(hz, band):
    quiet = Heard.measure(tone(-40.0, hz=hz))
    loud = Heard.measure(tone(-31.0, hz=hz))

    assert quiet["rms_db"] == pytest.approx(-40.0, abs=0.05)
    assert loud["rms_db"] - quiet["rms_db"] == pytest.approx(9.0, abs=0.05)
    assert quiet["peak_db"] - quiet["rms_db"] == pytest.approx(3.01, abs=0.05)
    assert quiet["dominant_hz"] == pytest.approx(hz, abs=6.0)
    # The band the tone is in holds all of it, and the others almost none.
    assert quiet["band_db"][band] == pytest.approx(quiet["rms_db"], abs=0.3)
    assert loud["band_db"][band] - quiet["band_db"][band] == pytest.approx(9.0, abs=0.1)
    for other in set(Heard.BANDS) - {band}:
        assert quiet["band_db"][other] < quiet["rms_db"] - 30
    assert isinstance(quiet["onsets"], int)

    silent = Heard.measure(np.zeros(Heard.RATE * 2, dtype=np.float32))
    assert silent["rms_db"] == -120.0 and silent["dominant_hz"] is None


def test_a_window_that_is_not_a_window_is_refused():
    with pytest.raises(ValueError):
        Heard.measure(np.zeros(100, dtype=np.float32))
    with pytest.raises(ValueError):
        Heard.measure(tone(-40.0), rate=16000)


def test_a_recording_is_played_through_in_windows_and_looped(tmp_path):
    path = tmp_path / "shop.wav"
    t = np.arange(int(44100 * 3)) / 44100
    soundfile.write(str(path), (0.1 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), 44100)

    played = Heard.File(path, pace=False)
    first, second, third = (played.read(WINDOW) for _ in range(3))

    assert first.shape == second.shape == (int(WINDOW * Heard.RATE),)
    # Three seconds at joe's rate, so the second window wraps to the start.
    assert np.array_equal(second[-Heard.RATE:], first[:Heard.RATE])
    assert Heard.measure(first)["dominant_hz"] == pytest.approx(220.0, abs=6.0)
    assert Heard.measure(third)["rms_db"] == pytest.approx(20 * np.log10(0.1 / np.sqrt(2)), abs=0.5)


def test_a_stream_waiting_for_the_hub_s_next_line_ends_at_once_when_closed():
    # A real socket, as a stand-in transport has no wait to wake: the hub answers the
    # stream's head and one comment, then says nothing, as it does for 15 s at a time.
    import socket
    import threading
    import time

    server = socket.create_server(("127.0.0.1", 0))
    port = server.getsockname()[1]
    held = []

    def answer():
        conn, _ = server.accept()
        held.append(conn)
        conn.recv(65536)
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                     b"Transfer-Encoding: chunked\r\n\r\nd\r\n: still here\n\r\n")

    threading.Thread(target=answer, daemon=True).start()
    hub = Workshop.Hub(f"http://127.0.0.1:{port}")
    stream = hub.follow([Workshop.SURFACE])
    read, ended = [], []

    def follow():
        try:
            read.extend(stream.lines())
        except Exception as error:  # noqa: BLE001 -- how it ended is not the question
            ended.append(error)

    reader = threading.Thread(target=follow, daemon=True)
    reader.start()
    time.sleep(0.3)
    assert reader.is_alive()  # waiting for the hub's next line

    began = time.monotonic()
    stream.close()
    reader.join(2.0)

    assert not reader.is_alive() and time.monotonic() - began < 1.0
    hub.close()
    for conn in held:
        conn.close()
    server.close()
