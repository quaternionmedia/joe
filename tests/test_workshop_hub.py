"""joe against a hub that is not a stand-in: apothecary's own simulated server.

`JOE_APOTHECARY_CHECKOUT` names a checkout of apothecary (with its own `.venv`),
one whose hub keeps member tokens. These tests start `python -m apothecary serve
--simulated` from it as a child of the test, on a port of its own and folders of
its own in a temp folder, and stop it when they end. That server seeds a table
naming `alfred` and `joe` with the published test token `simulated-joe-token`;
one test replaces the table with one that does not name joe. They
touch no real machine and no running apothecary: the simulated printer is the
hub's own pretend Marlin, and ports 6283 and 6289 are never used. Without the
variable they are skipped, and a skip is not a pass.
"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import numpy as np
import pytest
import soundfile

from Modules import Heard, Listener, Workshop

CHECKOUT = os.environ.get("JOE_APOTHECARY_CHECKOUT", "").strip()
PRINTER = "/dev/ttyFAKE1"  # the simulated server's pretend Ender


def _python() -> Path | None:
    for relative in ("bin/python", "Scripts/python.exe"):
        found = Path(CHECKOUT) / ".venv" / relative
        if CHECKOUT and found.is_file() and (Path(CHECKOUT) / "apothecary").is_dir():
            return found
    return None


needs_a_checkout = pytest.mark.skipif(
    _python() is None,
    reason="JOE_APOTHECARY_CHECKOUT does not name an apothecary checkout with a .venv: these tests "
           "start its simulated server, and cannot without one")


def _free_port() -> int:
    while True:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        if port not in (6283, 6289):
            return port


TOKEN = "simulated-joe-token"  # the one the simulated server publishes for joe


def _serve(tmp_path, listed: bool):
    """apothecary's simulated server, on the table it seeds or one that does not
    name joe: its url."""
    folders = {name: tmp_path / name for name in ("state", "tools", "cache")}
    # `serve --simulated` keeps its state under $APOTHECARY_CACHE_DIR/simulated.
    table = folders["cache"] / "simulated" / "state"
    table.mkdir(parents=True)
    if not listed:
        (table / "family.json").write_text(
            json.dumps({"members": {"alfred": "http://127.0.0.1:8123"}}), encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("APOTHECARY_", "FAKE_")) and k != "VIRTUAL_ENV"}
    env.update(APOTHECARY_STATE_DIR=str(folders["state"]), APOTHECARY_TOOLS_DIR=str(folders["tools"]),
               APOTHECARY_CACHE_DIR=str(folders["cache"]), PYTHONUNBUFFERED="1")
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    log = (tmp_path / "hub.log").open("w")
    server = subprocess.Popen(
        [str(_python()), "-m", "apothecary", "serve", "--simulated", "--port", str(port)],
        cwd=CHECKOUT, env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        deadline = time.monotonic() + 90
        while True:
            if server.poll() is not None:
                pytest.fail(f"the simulated server exited:\n{(tmp_path / 'hub.log').read_text()}")
            try:
                if httpx.get(f"{url}/health", timeout=1).status_code == 200:
                    break
            except httpx.TransportError:
                pass
            if time.monotonic() > deadline:
                pytest.fail("the simulated server did not answer within 90 s")
            time.sleep(0.25)
        yield url
    finally:
        server.terminate()
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
        log.close()


@pytest.fixture
def hub_that_lists_joe(tmp_path):
    yield from _serve(tmp_path, listed=True)


@pytest.fixture
def hub_that_does_not(tmp_path):
    yield from _serve(tmp_path, listed=False)


def _print(url: str) -> str:
    """A simulated print of about six seconds, started as the Machine window starts one:
    its file kept, the port's control armed, the file sent. The job's id."""
    gcode = "G28\n" + "G4 P500\n" * 12 + "M105\n"
    kept = httpx.post(f"{url}/firmware/printers/prints", params={"name": "wait.gcode", "machine": "printer"},
                      content=gcode, timeout=10)
    assert kept.status_code == 201, kept.text
    armed = httpx.post(f"{url}/firmware/printers/control",
                       json={"port": PRINTER, "armed": True, "ttl_s": 120}, timeout=10)
    assert armed.json()["armed"] is True
    started = httpx.post(f"{url}/firmware/printers/print",
                         json={"port": PRINTER, "file_id": kept.json()["id"]}, timeout=10)
    assert started.status_code == 202, started.text
    return started.json()["job_id"]


def _joe(url: str, tmp_path: Path, token: str | None = TOKEN) -> Listener.Listener:
    """joe's listener, as `JOE_WORKSHOP_SOURCE=file` makes it: a synthesised recording
    played through in two-second windows."""
    t = np.arange(3 * Heard.RATE) / Heard.RATE
    wav = tmp_path / "shop.wav"
    soundfile.write(str(wav), (0.05 * np.sin(2 * np.pi * 440 * t)).astype(np.float32), Heard.RATE)
    return Listener.Listener(Workshop.settings({
        "JOE_WORKSHOP_HUB": url, "JOE_WORKSHOP_SOURCE": "file", "JOE_WORKSHOP_FILE": str(wav),
        "JOE_WORKSHOP_WINDOW": "2", **({"JOE_WORKSHOP_TOKEN": token} if token else {})}))


def _wait(until, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        found = until()
        if found:
            return found
        time.sleep(0.2)
    return None


@needs_a_checkout
def test_joe_listens_to_a_simulated_print_on_a_real_hub(hub_that_lists_joe, tmp_path):
    url = hub_that_lists_joe
    heard = _joe(url, tmp_path)
    heard.start()
    try:
        assert _wait(lambda: heard.state()["following"]["connected"], 30), heard.state()
        assert heard.ready.wait(60), "the analysis did not load"
        job = _print(url)

        def kept():
            seen = httpx.get(f"{url}/surfaces/contributed", params={"surface": "jobs", "by": "joe"}).json()
            observations = seen["snapshot"]["observations"]
            return observations if any(o["body"]["kind"] == "summary" for o in observations) else None

        observations = _wait(kept, 60)
        state = heard.state()
        assert observations, (state, httpx.get(f"{url}/surfaces/jobs").json())
    finally:
        heard.stop()

    kinds = [o["body"]["kind"] for o in observations]
    assert "window" in kinds and kinds.count("summary") == 1, kinds
    for o in observations:
        assert (o["by"], o["surface"], o["frame"], o["key"]) == ("joe", "jobs", "none", job)
        assert o["body"]["job"] == job and o["body"]["source"] == "file"
        assert o["body"]["machine"]["port"] == PRINTER
        assert "recorded_at" in o
    window = next(o["body"] for o in observations if o["body"]["kind"] == "window")
    assert window["heard"]["rms_db"] == pytest.approx(20 * np.log10(0.05 / np.sqrt(2)), abs=1.0)
    assert window["heard"]["dominant_hz"] == pytest.approx(440, abs=6)
    # The hub says a job's stage on the stream (`detail.stage`), and joe puts it in what it heard.
    assert window["stage"] in {"starting", "printing", "running"}, window["stage"]
    summary = next(o["body"] for o in observations if o["body"]["kind"] == "summary")
    assert summary["ended"]["outcome"] == "done"
    counts = state["posting"]["counts"]
    # Every one joe posted, the hub took: and the stream, not a poll, told joe.
    assert counts["posted"] == len(observations) and counts["accepted"] == counts["posted"]
    assert counts["refused"] == counts["failed"] == 0
    assert state["following"]["events"] >= 2 and state["following"]["error"] is None


@needs_a_checkout
def test_a_real_hub_that_does_not_list_joe_refuses_it_and_joe_stops_asking(hub_that_does_not, tmp_path):
    url = hub_that_does_not
    heard = _joe(url, tmp_path)
    heard.start()
    try:
        assert _wait(lambda: heard.state()["following"]["connected"], 30)
        assert heard.ready.wait(60), "the analysis did not load"
        _print(url)
        state = _wait(lambda: heard.state() if heard.state()["posting"]["on"] is False else None, 60)
    finally:
        heard.stop()

    assert state, "joe never stopped posting"
    assert "403" in state["posting"]["why"] and "no member" in state["posting"]["why"]
    assert state["posting"]["counts"]["refused"] == 1
    assert httpx.get(f"{url}/surfaces/contributed", params={"by": "joe"}).json()["snapshot"][
        "observations"] == []


@needs_a_checkout
def test_a_real_hub_wants_joe_s_token_and_joe_says_so_and_stops_asking(hub_that_lists_joe, tmp_path):
    url = hub_that_lists_joe
    heard = _joe(url, tmp_path, token=None)
    heard.start()
    try:
        assert _wait(lambda: heard.state()["following"]["connected"], 30)
        assert heard.ready.wait(60), "the analysis did not load"
        _print(url)
        state = _wait(lambda: heard.state() if heard.state()["posting"]["on"] is False else None, 60)
    finally:
        heard.stop()

    assert state, "joe never stopped posting"
    assert "401" in state["posting"]["why"] and "JOE_WORKSHOP_TOKEN is not set" in state["posting"]["why"]
    assert state["posting"]["counts"]["refused"] == 1
    assert httpx.get(f"{url}/surfaces/contributed", params={"by": "joe"}).json()["snapshot"][
        "observations"] == []
