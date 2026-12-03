"""The workshop's settings as a person chooses them on joe's page: the hub, the
machine the microphone is at, the microphone, the window, whether joe listens
whenever it starts, and the hub's token.

None of these needs apothecary or a microphone: the hub is the stand-in of
`tests/workshop_fixtures.py`, and the inputs are a listing the test gives.
Every test keeps its choices in a folder of its own (`tests/conftest.py`).
"""

import asyncio
import json
import os
import stat
import threading
import time

import httpx

import pytest
from fastapi.testclient import TestClient

import api
from Modules import Heard, Voice, Workshop
from tests.workshop_fixtures import (HUB, JOB, SETTINGS, FakeHub, ended, fake_sounddevice, job, listener,
                                     running, tone)

PRINTER = {"kind": "printer", "port": "/dev/ttyUSB0", "path": "garage/printer_1", "identity": None}
ROUTER = {"kind": "router", "port": "/dev/ttyUSB1", "path": "garage/router_1", "identity": None}
INPUTS = [
    {"index": 0, "name": "HDA Intel PCH: CS4206 Analog", "channels": 2, "default": True, "hostapi": "ALSA"},
    {"index": 3, "name": "USB PnP Sound Device: Audio", "channels": 1, "default": False, "hostapi": "ALSA"},
]


@pytest.fixture
def client():
    with TestClient(api.app) as c:
        yield c
    api._workshop.stop()


def test_what_the_page_keeps_wins_over_the_environment_and_null_takes_it_back(monkeypatch):
    monkeypatch.setenv("JOE_WORKSHOP_WINDOW", "5")
    assert Workshop.settings().window == 5.0
    assert Workshop.settings().came_from["window"] == "environment"

    kept = Workshop.keep({"window": 20, "machine": PRINTER, "start": True})

    assert kept.window == 20.0 and kept.machine == PRINTER and kept.start is True
    assert kept.came_from["window"] == "page" and kept.came_from["hub"] == "default"
    assert json.loads(Workshop.KEPT.read_text())["format"] == "joe.workshop-settings/1"
    assert Workshop.starts_with_the_api() is True

    back = Workshop.keep({"window": None, "start": None})
    assert back.window == 5.0 and back.came_from["window"] == "environment"
    assert back.machine == PRINTER and back.start is False


def test_a_choice_that_cannot_be_kept_is_said_and_nothing_is_written():
    Workshop.keep({"window": 12})
    before = Workshop.KEPT.read_text()

    with pytest.raises(ValueError) as said:
        Workshop.keep({"hub": "http://192.168.1.20:6283", "window": 600, "machine": {"kind": "printer"},
                       "device": {"name": "USB"}, "colour": "red"})

    message = str(said.value)
    for part in ("'colour' is no workshop setting", "not on this machine's loopback",
                 "seconds from 2 to 60", "names its path, its identity or its port",
                 "{index, name, hostapi}"):
        assert part in message
    assert Workshop.KEPT.read_text() == before


def test_a_kept_file_that_does_not_read_is_a_problem_and_never_read_as_fewer():
    Workshop.DATA.mkdir(parents=True)
    Workshop.KEPT.write_text("{not json")

    assert "does not read" in Workshop.kept_problems()[0]
    with pytest.raises(ValueError, match="does not read"):
        Workshop.settings()


def test_the_token_is_kept_for_this_account_alone_and_never_answered_back(client):
    secret = "s3cret-Token_1.x"

    answer = client.put("/api/workshop/token", json={"token": secret})

    assert answer.status_code == 200
    assert answer.json()["token"] == {"set": True, "from": "page", "kept_for": HUB}
    assert secret not in answer.text
    if os.name == "posix":  # Windows has no owner-only mode bits: the account's own folder is what keeps it
        assert stat.S_IMODE(Workshop.TOKEN_FILE.stat().st_mode) == 0o600
    assert Workshop.settings().token == secret
    settings = client.get("/api/workshop/settings")
    assert secret not in settings.text and settings.json()["token"]["set"] is True

    refused = client.put("/api/workshop/token", json={"token": "a secret with spaces"})
    assert refused.status_code == 422 and "secret" not in refused.json()["detail"]
    assert Workshop.settings().token == secret

    assert client.delete("/api/workshop/token").json()["token"] == {"set": False, "from": None,
                                                                     "kept_for": None}
    assert not Workshop.TOKEN_FILE.exists()


def test_a_kept_token_goes_to_the_hub_it_was_kept_for_and_to_no_other(client, monkeypatch):
    client.put("/api/workshop/token", json={"token": "joe-s-token"})
    assert Workshop.settings().token == "joe-s-token"

    # Whatever reaches joe's port can move the hub to another port on this machine.
    moved = client.put("/api/workshop/settings", json={"hub": "http://127.0.0.1:9999"}).json()

    assert moved["token"] == {"set": False, "from": None, "kept_for": HUB}
    assert Workshop.settings().token is None
    client.put("/api/workshop/settings", json={"hub": None})
    assert Workshop.settings().token == "joe-s-token"

    # The environment's token is the environment's hub's.
    client.delete("/api/workshop/token")
    monkeypatch.setenv("JOE_WORKSHOP_TOKEN", "env-token")
    assert Workshop.settings().token == "env-token"
    client.put("/api/workshop/settings", json={"hub": "http://127.0.0.1:9999"})
    assert Workshop.settings().token is None

    # A token kept before it named its hub is not sent anywhere, and is said.
    Workshop.TOKEN_FILE.write_text("joe-s-token\n")
    assert "names no hub it is for" in " ".join(Workshop.kept_problems())


def test_the_settings_route_keeps_a_choice_and_says_where_each_came_from(client):
    answer = client.put("/api/workshop/settings", json={"machine": PRINTER, "device": INPUTS[1]})

    assert answer.status_code == 200
    body = answer.json()
    assert body["machine"] == PRINTER
    assert body["device"] == {"index": 3, "name": "USB PnP Sound Device: Audio", "hostapi": "ALSA"}
    assert body["from"]["machine"] == "page" and body["from"]["hub"] == "default"
    assert body["problems"] == [] and body["listener"] == {"started": False}
    assert client.get("/api/workshop/settings").json()["device"]["name"] == INPUTS[1]["name"]

    refused = client.put("/api/workshop/settings", json={"window": "ten"})
    assert refused.status_code == 422 and "seconds from 2 to 60" in refused.json()["detail"]


def test_a_listener_that_runs_takes_a_change_at_its_next_window_and_keeps_the_job_s_course(
        client, monkeypatch):
    # Every window told, so each is a post to count; the listener is the real one, made
    # as api.py makes it, and its windows are taken here, a step at a time.
    monkeypatch.setattr(Heard.Course, "tell", lambda self, change, at: True)
    hub = FakeHub(posts=(201, 401, 201))
    heard, _ = listener(hub, levels=[-40.0] * 12, settings=Workshop.settings())
    running(heard, JOB)
    heard.started = True
    monkeypatch.setattr(api, "_workshop", heard)
    for _ in range(4):
        heard.step()
    assert heard.state()["posting"]["on"] is False  # the second post was answered 401

    # The machine, listening whenever joe starts, the window and a token: none of them
    # is a listener of its own, and each is heard from the next window.
    for change in ({"machine": PRINTER}, {"start": True}, {"window": 4}):
        assert client.put("/api/workshop/settings", json=change).status_code == 200
        assert api._workshop is heard
    assert client.put("/api/workshop/token", json={"token": "joe-s-token"}).status_code == 200
    assert api._workshop is heard and heard.state()["posting"]["on"] is True
    heard.step()

    windows = [p["body"]["window"]["number"] for p in hub.posted if p["body"]["kind"] == "window"]
    assert windows == [1, 2, 5]  # posting stopped at the 401, and began again with the token
    assert hub.headers[-1]["authorization"] == "Bearer joe-s-token"
    assert hub.posted[-1]["body"]["window"]["seconds"] == 4.0
    assert heard.settings.machine == PRINTER and heard.settings.start is True

    # Another microphone begins the stage again: what was heard so far is summarised.
    client.put("/api/workshop/settings", json={"device": INPUTS[1]})
    heard.step()
    assert [p["body"]["kind"] for p in hub.posted[-2:]] == ["stage", "window"]
    assert hub.posted[-2]["body"]["heard"]["windows"] == 5
    assert heard.state()["heard"]["baseline"] is None

    # The job's summary is of every window it was heard in.
    ended(heard)
    heard.step()
    assert hub.posted[-1]["body"]["kind"] == "summary"
    assert hub.posted[-1]["body"]["heard"]["windows"] == 6

    # Another hub is a listener of its own.
    made = []

    class Stand:
        def __init__(self):
            self.started = False
            made.append(self)

        def start(self):
            self.started = True

        def stop(self, timeout=5.0):
            self.started = False

    monkeypatch.setattr(api, "_make_listener", Stand)
    heard.started = True
    client.put("/api/workshop/settings", json={"hub": "http://127.0.0.1:6284"})
    assert api._workshop is made[0] and made[0].started and heard.started is False


USB = {"index": 6, "name": "USB PnP Sound Device: Audio (hw:2,0)", "channels": 1, "default": False,
       "hostapi": "ALSA"}
CHOSEN = {k: USB[k] for k in ("index", "name", "hostapi")}


def test_a_microphone_plugged_in_after_joe_started_is_heard_once_the_inputs_are_listed_again(
        monkeypatch):
    fake = fake_sounddevice(monkeypatch)
    fake.plugged = fake.listed = [dict(INPUTS[0], name=INPUTS[0]["name"] + " (hw:0,0)")]
    fake.plugged = fake.plugged + [USB]  # plugged in; PortAudio still lists what it found

    window = Heard.Microphone(CHOSEN).read(0.5, threading.Event())

    assert fake.starts == 1 and window.size == int(0.5 * Heard.RATE)
    assert fake.opened[-1]["device"] == 6


def test_a_microphone_pulled_out_is_said_as_not_plugged_in(monkeypatch):
    fake = fake_sounddevice(monkeypatch)
    fake.listed = [dict(USB)]       # PortAudio listed it when it started
    fake.unopenable = {6}           # and it has been pulled out since

    with pytest.raises(Heard.SourceOff, match="is not among this machine's inputs now: plug it in"):
        Heard.Microphone(CHOSEN).read(0.5, threading.Event())
    assert fake.starts == 1


def test_an_alsa_card_that_moved_number_is_the_same_microphone(monkeypatch):
    moved = dict(USB, index=4, name="USB PnP Sound Device: Audio (hw:1,0)")
    monkeypatch.setattr(Voice, "list_input_devices", lambda: [INPUTS[0], moved])
    assert Voice.device_now(CHOSEN) == 4
    # Two of the same name are not guessed between.
    twin = dict(moved, index=5, name="USB PnP Sound Device: Audio (hw:3,0)")
    monkeypatch.setattr(Voice, "list_input_devices", lambda: [moved, twin])
    assert Voice.device_now(CHOSEN) is None


def test_the_inputs_are_not_listed_again_while_a_stream_of_joe_s_is_open(monkeypatch):
    fake = fake_sounddevice(monkeypatch, every=0.05)
    stop = threading.Event()

    def record():
        with pytest.raises(Voice.Stopped):
            Voice.record_window(30.0, None, stop=stop)

    recording = threading.Thread(target=record, daemon=True)
    recording.start()
    deadline = time.monotonic() + 5
    while not fake.open and time.monotonic() < deadline:
        time.sleep(0.01)

    assert fake.open == 1
    assert "a stream of joe's is open" in Voice.rescan()
    assert fake.starts == 0

    stop.set()
    recording.join(5)
    assert Voice.rescan() is None and fake.starts == 1


def test_every_function_that_opens_a_stream_holds_the_backend():
    # PortAudio started again ends every stream it has open, so each function of joe's
    # that opens one is `holds_the_backend`, or is inside one that is.
    import ast
    from pathlib import Path

    root = Path(api.__file__).parent
    opens = {"rec", "play", "playrec", "InputStream", "OutputStream", "Stream", "RawInputStream",
             "RawOutputStream", "RawStream"}
    found, bare = 0, []
    for path in [*root.glob("*.py"), *(root / "Modules").glob("*.py")]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        # sounddevice under whatever name a file imports it, and its openers imported bare.
        names = {alias.asname or alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                 for alias in node.names if alias.name == "sounddevice"}
        bare += [f"{path.name}:{node.lineno} from sounddevice import {alias.name}"
                 for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
                 and node.module == "sounddevice" for alias in node.names if alias.name in opens]

        def visit(node, held):
            nonlocal found
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                held = held or any("holds_the_backend" in ast.unparse(d) for d in node.decorator_list)
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name) and node.func.value.id in names
                    and node.func.attr in opens):
                found += 1
                if not held:
                    bare.append(f"{path.name}:{node.lineno} {node.func.value.id}.{node.func.attr}")
            for child in ast.iter_child_nodes(node):
                visit(child, held)

        visit(tree, False)
    assert found >= 5 and bare == []


def test_a_level_test_and_the_listener_take_turns_with_the_microphone(client):
    class Mic:
        name = "microphone"

        def read(self, seconds, stop=None):
            return tone(-40.0, seconds)

    hub = FakeHub()
    heard = api.Listener.Listener(SETTINGS, hub=hub.hub(), source=Mic(), turn=api._microphone_turn)
    running(heard, JOB)

    with api._microphone_turn:  # a level test is recording
        assert heard.step() == "yield"
        assert heard.state()["listening"]["why"] == "yielding the microphone: its level is being tested"
    assert heard.step() == "heard"

    with api._microphone_turn:  # the listener is recording a window
        refused = client.post("/api/voice/level?duration=1")
    assert refused.status_code == 409 and "stop listening to test it" in refused.json()["detail"]


def test_a_microphone_is_found_by_its_name_when_its_window_opens(monkeypatch):
    # The inputs are listed again between the window's look for the microphone and its
    # opening (a ↻, a microphone plugged in): the window opens the chosen one where it is
    # now, found by its name with PortAudio held, never the number it had a moment before.
    fake = fake_sounddevice(monkeypatch)
    fake.listed = [dict(INPUTS[0], index=6, name="HDA Intel PCH: CS4206 Analog (hw:0,0)"), dict(USB, index=7)]
    seen = Voice.device_now

    def renumbered(record):
        found = seen(record)
        fake.listed = [dict(USB, index=9), dict(INPUTS[0], index=7, name="HDA Intel PCH: CS4206 Analog (hw:0,0)")]
        return found

    monkeypatch.setattr(Voice, "device_now", renumbered)
    Heard.Microphone(CHOSEN).read(0.5, threading.Event())
    monkeypatch.setattr(Voice, "device_now", seen)

    assert fake.opened[-1]["device"] == 9


def test_a_failed_start_of_portaudio_is_recovered_at_the_next_listing(monkeypatch):
    fake = fake_sounddevice(monkeypatch)
    fake.plugged = [dict(USB)]
    fake.failing_starts = 1

    assert "could not be started again" in Voice.rescan()
    assert fake._initialized == 0
    assert Voice.rescan() is None
    assert fake._initialized == 1 and fake.listed == [USB]


def test_a_microphone_that_will_not_open_has_the_inputs_listed_again_no_oftener_than_the_list_is(
        monkeypatch):
    # Held by another program: it is listed, it fails to open, and the inputs are listed
    # again once in RESCAN_EVERY, not at every window, as each listing holds up joe's voice.
    fake = fake_sounddevice(monkeypatch)
    monkeypatch.setattr(Heard, "RESCAN_EVERY", 10.0)
    fake.plugged = fake.listed = [dict(USB)]
    fake.unopenable = {6}

    for _ in range(3):
        with pytest.raises(Heard.SourceOff, match="no microphone could be recorded from"):
            Heard.Microphone(CHOSEN).read(0.5, threading.Event())

    assert fake.starts == 1


def test_the_machines_are_those_the_hub_s_jobs_name_each_once():
    snapshot = {"snapshot": {"jobs": [
        {"id": "a", "machine": PRINTER}, {"id": "b", "machine": ROUTER},
        {"id": "c", "machine": dict(PRINTER, port="/dev/ttyUSB4")}, {"id": "d"}]}}

    assert Workshop.machines_of(snapshot) == [PRINTER, ROUTER]
    assert Workshop.machines_of({}) == []


def test_a_job_is_at_the_machine_by_its_node_then_its_board_then_its_port():
    assert Workshop.at_machine(PRINTER, None) is True
    assert Workshop.at_machine(dict(PRINTER, port="/dev/ttyUSB7"), PRINTER) is True
    assert Workshop.at_machine(ROUTER, PRINTER) is False
    by_board = {"kind": "printer", "port": "/dev/ttyUSB2", "path": None, "identity": "A106ZTEU"}
    assert Workshop.at_machine(dict(by_board, port="/dev/ttyUSB5"), by_board) is True
    assert Workshop.at_machine({"port": "/dev/ttyUSB2"}, {"port": "/dev/ttyUSB2"}) is True
    assert Workshop.at_machine({"port": "/dev/ttyUSB2"}, {"path": "garage/printer_1"}) is False


def test_the_microphone_hears_only_the_machine_it_is_at():
    hub = FakeHub()
    at_router = Workshop.Settings(hub=HUB, source="microphone", file=None, window=2.0,
                                   machine={"kind": "printer", "port": None,
                                            "path": "garage/router_1", "identity": None})
    heard, _ = listener(hub, settings=at_router)
    heard.fold.seed({"jobs": [job()]})  # on garage/printer_1

    assert heard.step() == "idle"
    state = heard.state()
    assert state["jobs"] == [] and state["elsewhere"] == 1
    assert state["listening"]["why"] == ("no job is running on garage/router_1: 1 running "
                                         "elsewhere, not heard by this microphone")
    assert hub.posted == []

    heard.settings = SETTINGS  # every machine
    assert heard.step() == "heard"
    assert [p["key"] for p in hub.posted] == [JOB]


def test_a_chosen_microphone_that_is_not_plugged_in_is_said_and_no_other_is_opened(monkeypatch):
    opened = []
    monkeypatch.setattr(Voice, "list_input_devices", lambda: INPUTS[:1])
    monkeypatch.setattr(Voice, "record_window", lambda *a, **k: opened.append(a) or ([0.0] * 10, 0))
    chosen = {"index": 3, "name": "USB PnP Sound Device: Audio", "hostapi": "ALSA"}

    with pytest.raises(Heard.SourceOff, match="is not among this machine's inputs now"):
        Heard.Microphone(chosen).read(2.0)
    assert opened == []

    # Plugged in again under another number, it is found by its name: the window is handed
    # the choice as kept, found as it opens (test_a_microphone_is_found_by_its_name_...).
    monkeypatch.setattr(Voice, "list_input_devices", lambda: [INPUTS[0], dict(INPUTS[1], index=5)])
    Heard.Microphone(chosen).read(2.0)
    assert opened[-1][1] == chosen and Voice.resolve_input_device(chosen) == 5


def test_changing_a_setting_while_listening_holds_up_none_of_joe_s_other_answers(monkeypatch):
    class Slow:
        """A listener whose stop takes a second, as one would whose window is ending."""

        def __init__(self):
            self.started = True

        def start(self):
            self.started = True

        def stop(self, timeout=5.0):
            time.sleep(1.0)
            self.started = False

        def retune(self, settings):
            return False

        def state(self):
            return {"started": self.started}

    monkeypatch.setattr(api, "_workshop", Slow())
    monkeypatch.setattr(api, "_make_listener", Slow)

    async def both():
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            changing = asyncio.create_task(
                client.put("/api/workshop/settings", json={"hub": "http://127.0.0.1:6284"}))
            # Timed from before the change is let run: a change that held the event loop
            # holds this wait, and the answer after it, until the listener has stopped.
            began = time.monotonic()
            await asyncio.sleep(0.2)
            health = await client.get("/api/health")
            return health, time.monotonic() - began, await changing

    health, took, changed = asyncio.run(both())

    assert health.status_code == 200 and took < 0.7
    assert changed.status_code == 200 and changed.json()["hub"] == "http://127.0.0.1:6284"


def test_starts_and_changes_that_overlap_leave_one_listener_running(monkeypatch):
    made = []

    class Stand:
        def __init__(self):
            self.started = False
            made.append(self)

        def start(self):
            time.sleep(0.05)
            self.started = True

        def stop(self, timeout=5.0):
            time.sleep(0.05)
            self.started = False

        def retune(self, settings):
            return False

    monkeypatch.setattr(api, "_make_listener", Stand)
    monkeypatch.setattr(api, "_workshop", Stand())
    turns = [threading.Thread(target=call) for call in [api._start_workshop] * 3 + [api._again_if_started] * 3]

    for turn in turns:
        turn.start()
    for turn in turns:
        turn.join()

    assert sum(listening.started for listening in made) == 1


def test_kept_files_that_cannot_be_read_are_said_on_the_page_and_joe_still_starts(monkeypatch):
    Workshop.DATA.mkdir(parents=True)
    # Listening whenever joe starts, then the file no longer UTF-8; and a token "file"
    # that cannot be read, which a directory is, for any account.
    Workshop.KEPT.write_bytes(b'{"format": "joe.workshop-settings/1", "settings": {"start": true}}\xff')
    Workshop.TOKEN_FILE.mkdir()

    with TestClient(api.app) as client:
        settings = client.get("/api/workshop/settings")
        machines = client.get("/api/workshop/machines")
        started = client.post("/api/workshop/start")
        state = client.get("/api/workshop").json()

    assert settings.status_code == 200
    problems = " ".join(settings.json()["problems"])
    assert "workshop.json does not read" in problems and "set aside" in problems
    assert "workshop-token cannot be read" in problems
    assert machines.status_code == 200 and "does not read" in machines.json()["error"]
    assert started.status_code == 422 and "does not read" in started.json()["detail"]
    assert state["started"] is False


def test_a_listener_kept_to_start_with_joe_on_a_setting_it_cannot_read_says_why_and_joe_starts():
    Workshop.keep({"start": True})
    Workshop.KEPT.write_text(Workshop.KEPT.read_text().replace(
        '"start": true', '"start": true, "hub": "http://shop.lan:6283"'))

    with TestClient(api.app) as client:
        state = client.get("/api/workshop").json()

    assert state["started"] is False
    assert state["listening"]["why"].startswith("it did not start with joe: the hub ")
    assert "shop.lan" in state["listening"]["why"]


def test_a_kept_value_that_no_longer_holds_is_said_and_every_other_is_still_shown_and_kept(
        client, monkeypatch):
    monkeypatch.setenv("JOE_WORKSHOP_HOSTS", "shop.lan")
    Workshop.keep({"hub": "http://shop.lan:6283", "window": 12})
    Workshop.keep_token("joe-s-token", "http://shop.lan:6283")
    monkeypatch.delenv("JOE_WORKSHOP_HOSTS")  # joe started again without it

    shown = client.get("/api/workshop/settings").json()

    assert "shop.lan" in " ".join(shown["problems"])
    assert shown["window_seconds"] == 12.0 and shown["from"]["window"] == "page"
    # The token is still kept, for the hub that no longer holds, and sent to no other.
    assert shown["token"] == {"set": False, "from": None, "kept_for": "http://shop.lan:6283"}

    kept = client.put("/api/workshop/settings", json={"window": 20})

    assert kept.status_code == 200 and kept.json()["window_seconds"] == 20.0
    assert json.loads(Workshop.KEPT.read_text())["settings"]["hub"] == "http://shop.lan:6283"


def test_keeping_a_choice_over_a_kept_file_that_does_not_read_sets_that_file_aside():
    Workshop.DATA.mkdir(parents=True)
    Workshop.KEPT.write_text("{not json")

    kept = Workshop.keep({"window": 12})

    assert kept.window == 12.0 and Workshop.kept_problems() == []
    assert (Workshop.DATA / "workshop.json.unreadable").read_text() == "{not json"
    # A choice that cannot be kept sets nothing aside and writes nothing.
    Workshop.KEPT.write_text("{not json either")
    with pytest.raises(ValueError):
        Workshop.keep({"window": 600})
    assert Workshop.KEPT.read_text() == "{not json either"
    assert (Workshop.DATA / "workshop.json.unreadable").read_text() == "{not json"
