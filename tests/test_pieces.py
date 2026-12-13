"""Pieces: a recording and its score given to joe, and what comes of them, by
the routes a page adds and runs them through."""

import json
import os
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager

import numpy as np
import pretty_midi
import pytest
import soundfile
from fastapi.testclient import TestClient
from music21 import meter, note, stream

import api
from Modules import Pieces, Sections, Sound
from Modules.Beats import Beats
from Modules.MIDI import MIDI
from Modules.Transcribe import Heard, Music

RATE = 22050
TUNE = [60, 64, 67, 72, 69, 65, 62, 67, 64, 60, 65, 69]


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(Pieces, "FOLDER", tmp_path / "Pieces")
    return tmp_path / "Pieces"


@pytest.fixture
def runner(monkeypatch):
    """A runner whose runs are only noted, until `let` says they may end."""
    runner = Pieces.Runner()
    runner.ran, runner.problem, runner.let = [], "", threading.Event()

    def run_one(piece):
        runner.ran.append(piece.name)
        runner.let.wait(5)
        return runner.problem

    runner._run_one = run_one
    monkeypatch.setattr(api, "pieces_runner", runner)
    yield runner
    runner.let.set()


@pytest.fixture
def client(folder, runner):
    return TestClient(api.app)


def played(path) -> None:
    """The tune, as a recording."""
    at = np.arange(int(0.5 * RATE)) / RATE
    sound = np.concatenate([0.2 * np.exp(-2 * at) * sum(
        np.sin(2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * partial * at) / partial for partial in (1, 2, 3))
        for pitch in TUNE])
    soundfile.write(path, sound, RATE)


def scored(path) -> None:
    """The tune, as a score."""
    part = stream.Part([note.Note(pitch, quarterLength=1) for pitch in TUNE])
    part.insert(0, meter.TimeSignature("4/4"))
    stream.Score([part]).write("musicxml", fp=path)


def added(client, title="A tune", file="tune.wav", content=b"RIFF....WAVE") -> str:
    answer = client.post("/api/pieces", params={"title": title, "file": file}, content=content)
    assert answer.status_code == 201, answer.text
    return answer.json()["name"]


def told(client, name) -> dict:
    return next(one for one in client.get("/api/pieces").json()["pieces"] if one["name"] == name)


def finished(runner) -> None:
    """Let whatever runs end, and wait until it has."""
    runner.let.set()
    for thread in threading.enumerate():
        if thread.name == "joe-pieces":
            thread.join(5)


# ─── Adding one ───────────────────────────────────────────────────────────────


def test_there_are_none_to_begin_with(client):
    answer = client.get("/api/pieces").json()
    assert answer["pieces"] == []
    assert ".wav" in answer["recordings"] and ".mxl" in answer["scores"] and "piano" in answer["players"]


def test_a_recording_becomes_a_piece(client, folder):
    name = added(client, "  Clair de  lune ")
    assert name == "clair-de-lune-1"
    assert (folder / name / "given.wav").read_bytes() == b"RIFF....WAVE"
    assert list((folder / ".incoming").iterdir()) == []
    one = told(client, name)
    assert (one["title"], one["size"], one["seconds"], one["state"]) == ("Clair de lune", "added", 60, "")


@pytest.mark.parametrize("title, name", [
    ("Für Elise", "fur-elise-1"), ("CON", "con-1"), ("../../etc", "etc-1"), ("春", "piece-1"), ("x" * 190, "x" * 48 + "-1")])
def test_a_piece_s_name_is_a_plain_one_whatever_its_title(client, title, name):
    assert added(client, title) == name


def test_two_pieces_of_one_title_are_two_pieces(client):
    assert [added(client), added(client)] == ["a-tune-1", "a-tune-2"]
    assert [one["name"] for one in client.get("/api/pieces").json()["pieces"]] == ["a-tune-1", "a-tune-2"]


@pytest.mark.parametrize("file", ["tune.exe", "tune", "tune.mxl", ".wav"])
def test_a_recording_is_of_a_kind_joe_takes(client, folder, file):
    assert client.post("/api/pieces", params={"title": "x", "file": file}, content=b"x").status_code == 415
    assert not folder.exists()


def test_a_piece_has_a_title(client, folder):
    assert client.post("/api/pieces", params={"title": "  ", "file": "a.wav"}, content=b"x").status_code == 422
    assert client.post("/api/pieces", params={"file": "a.wav"}, content=b"x").status_code == 422
    assert not folder.exists()


def test_a_recording_over_the_cap_is_refused_and_not_kept(client, folder, monkeypatch):
    monkeypatch.setattr(Pieces, "LARGEST", 10)
    answer = client.post("/api/pieces", params={"title": "x", "file": "a.wav"}, content=b"more than ten bytes")
    assert answer.status_code == 413
    answer = client.post("/api/pieces", params={"title": "x", "file": "a.wav"}, content=(b"four" for _ in range(9)))
    assert answer.status_code == 413
    assert client.get("/api/pieces").json()["pieces"] == []
    assert not folder.exists() or list((folder / ".incoming").iterdir()) == []


def test_a_piece_is_given_a_score_in_place_of_any_it_has(client, folder):
    name = added(client)
    for file in ("a.mxl", "b.MID"):
        assert client.post(f"/api/pieces/{name}/score", params={"file": file}, content=file.encode()).status_code == 200
    assert sorted(one.name for one in (folder / name).iterdir()) == ["given.mid", "given.wav", "piece.json"]
    assert client.post(f"/api/pieces/{name}/score", params={"file": "a.pdf"}, content=b"x").status_code == 415
    assert client.post("/api/pieces/no-such-1/score", params={"file": "a.mxl"}, content=b"x").status_code == 404


# ─── Running one ──────────────────────────────────────────────────────────────


def test_pieces_run_one_at_a_time_in_the_order_asked(client, runner):
    names = [added(client, title) for title in ("one", "two", "three")]
    for name in names:
        assert client.post(f"/api/pieces/{name}/run").status_code == 202
    assert [told(client, name)["state"] for name in names] == ["running", "waiting", "waiting"]
    finished(runner)
    assert runner.ran == names
    assert [told(client, name)["state"] for name in names] == ["", "", ""]


def test_a_run_is_as_it_was_asked(client, runner):
    name = added(client)
    assert client.post(f"/api/pieces/{name}/run", params={"players": "piano", "seconds": 180}).status_code == 202
    finished(runner)
    assert (told(client, name)["players"], told(client, name)["seconds"]) == ("piano", 180)
    for asked in ({"players": "kazoo"}, {"seconds": 17}):
        assert client.post(f"/api/pieces/{name}/run", params=asked).status_code == 422
    assert client.post("/api/pieces/no-such-1/run").status_code == 404


def test_what_went_wrong_is_said_until_it_is_run_again(client, runner):
    name = added(client)
    runner.problem = "The recording could not be read."
    runner.let.set()
    client.post(f"/api/pieces/{name}/run")
    finished(runner)
    assert told(client, name)["problem"] == "The recording could not be read."
    runner.problem = ""
    client.post(f"/api/pieces/{name}/run")
    finished(runner)
    assert "problem" not in told(client, name)


def test_a_run_is_not_over_until_what_came_of_it_is_there_to_see(client, runner, monkeypatch):
    name = added(client)
    runner.problem = "The recording could not be read."
    client.post(f"/api/pieces/{name}/run")
    looked = Pieces.looked

    def looked_as_it_ends():
        found = looked()
        finished(runner)
        return found

    monkeypatch.setattr(Pieces, "looked", looked_as_it_ends)
    one = told(client, name)
    assert one["state"] == "running" or "problem" in one


def test_a_piece_is_let_alone_while_it_runs(client, runner):
    name = added(client)
    client.post(f"/api/pieces/{name}/run")
    assert client.post(f"/api/pieces/{name}/run").status_code == 409
    assert client.post(f"/api/pieces/{name}/score", params={"file": "a.mxl"}, content=b"x").status_code == 409
    assert client.delete(f"/api/pieces/{name}").status_code == 409
    finished(runner)
    assert client.delete(f"/api/pieces/{name}").status_code == 204


def test_a_piece_that_was_added_can_be_removed_and_no_other(client, folder):
    name = added(client)
    Pieces.write(folder / "bach-flute", {"name": "bach-flute", "title": "Bach", "size": "solo", "place": 0})
    assert client.delete("/api/pieces/bach-flute").status_code == 409
    assert client.delete(f"/api/pieces/{name}").status_code == 204
    assert client.delete(f"/api/pieces/{name}").status_code == 404
    assert [one["name"] for one in client.get("/api/pieces").json()["pieces"]] == ["bach-flute"]


def test_a_piece_removed_is_gone_from_a_list_already_said(client):
    kept, name = added(client, "One"), added(client, "Another")
    before = client.get("/api/pieces")
    assert [one["name"] for one in before.json()["pieces"]] == [kept, name]
    assert client.delete(f"/api/pieces/{name}").status_code == 204
    after = client.get("/api/pieces", headers={"If-None-Match": before.headers["etag"]})
    assert after.status_code == 200 and [one["name"] for one in after.json()["pieces"]] == [kept]


def test_so_many_run_at_once_as_is_said(client, runner):
    runner._at_once = 2
    names = [added(client, title) for title in ("one", "two", "three")]
    for name in names:
        client.post(f"/api/pieces/{name}/run")
    assert [told(client, name)["state"] for name in names] == ["running", "running", "waiting"]
    finished(runner)
    assert set(runner.ran) == set(names) and runner.ran[2] == names[2]


def test_what_was_asked_for_is_run_when_joe_starts_again(client, runner, folder):
    names = [added(client, title) for title in ("one", "two", "three")]
    for name in reversed(names):
        client.post(f"/api/pieces/{name}/run")
    runner.stop()
    finished(runner)
    assert all("asked" in Pieces.read(folder / name) for name in names)

    again = Pieces.Runner()
    again.ran = []
    again._run_one = lambda piece: again.ran.append(piece.name) or ""
    assert again.resume() == 3
    for thread in threading.enumerate():
        if thread.name == "joe-pieces":
            thread.join(5)
    assert again.ran == names[::-1]
    assert not any("asked" in Pieces.read(folder / name) for name in names)
    assert again.resume() == 0


@pytest.mark.parametrize("given, said", [("1", []), ("8", []), ("0", ["JOE_PIECES_AT_ONCE='0'"]),
                                         ("many", ["JOE_PIECES_AT_ONCE='many'"])])
def test_a_setting_of_how_many_run_at_once_that_cannot_be_read_is_said(monkeypatch, given, said):
    monkeypatch.setenv("JOE_PIECES_AT_ONCE", given)
    assert [problem.split(" is ")[0] for problem in Pieces.problems()] == said
    assert Pieces.at_once() == (int(given) if not said else 1)


# ─── However many ─────────────────────────────────────────────────────────────


def test_the_list_leaves_out_each_bar_which_the_piece_itself_has(client, folder):
    name = added(client)
    bars = [{"number": 1, "second": 0.0}]
    its_own = {"bars": bars, "phrases": [{"name": "A", "bar": 1, "second": 0.0}], "beats": [0.0, 0.5], "parts": 2}
    Pieces.write(folder / name, Pieces.read(folder / name) | {"bars": bars, "joe": {"midi": "x"} | its_own})
    listed = told(client, name)
    assert "bars" not in listed and listed["joe"] == {"midi": "x"}
    whole = client.get(f"/api/pieces/{name}").json()
    assert whole["bars"] == bars and whole["joe"] == {"midi": "x"} | its_own and whole["state"] == ""
    assert client.get("/api/pieces/no-such-1").status_code == 404


def test_the_list_is_said_again_only_when_it_has_changed(client):
    first = client.get("/api/pieces")
    tag = first.headers["etag"]
    assert client.get("/api/pieces", headers={"If-None-Match": tag}).status_code == 304
    name = added(client)
    second = client.get("/api/pieces", headers={"If-None-Match": tag})
    assert second.status_code == 200 and second.headers["etag"] != tag
    client.post(f"/api/pieces/{name}/run")
    assert client.get("/api/pieces", headers={"If-None-Match": second.headers["etag"]}).status_code == 200


def test_the_list_is_gzipped_for_whoever_takes_it(client):
    for title in "abcdefghij":
        added(client, title)
    assert client.get("/api/pieces", headers={"Accept-Encoding": "gzip"}).headers["content-encoding"] == "gzip"
    assert "content-encoding" not in client.get("/api/pieces", headers={"Accept-Encoding": "identity"}).headers


def test_a_piece_is_read_again_only_when_it_has_changed(folder, monkeypatch):
    for place in range(300):
        Pieces.write(folder / f"piece-{place}", {"name": f"piece-{place}", "title": "x", "size": "added",
                                                 "place": place})
    assert len(Pieces.listed()) == 300
    reads = []
    read = Pieces.read
    monkeypatch.setattr(Pieces, "read", lambda piece: reads.append(piece.name) or read(piece))
    monkeypatch.setattr(Pieces, "FRESH", 0.0)
    Pieces.listed()
    assert reads == []
    record = folder / "piece-7" / Pieces.RECORD
    record.write_text(json.dumps({"name": "piece-7", "title": "seven", "size": "added", "place": 7}))
    os.utime(record, ns=(1, 1))
    assert Pieces.listed()[7]["title"] == "seven" and reads == ["piece-7"]


def test_the_folder_is_looked_at_once_a_second_however_many_ask(folder, monkeypatch):
    Pieces.write(folder / "one-1", {"name": "one-1", "title": "x", "size": "added", "place": 1})
    _, changes = Pieces.looked()
    (folder / "two-1").mkdir()
    (folder / "two-1" / Pieces.RECORD).write_text(json.dumps({"name": "two-1", "title": "y", "size": "added",
                                                               "place": 2}))
    assert Pieces.looked()[1] == changes and len(Pieces.looked()[0]) == 1
    monkeypatch.setattr(Pieces, "FRESH", 0.0)
    assert len(Pieces.looked()[0]) == 2 and Pieces.looked()[1] == changes + 1


def test_no_piece_is_added_when_the_disk_is_nearly_full(client, folder, monkeypatch):
    monkeypatch.setattr(Pieces, "ROOM", 2**62)
    answer = client.post("/api/pieces", params={"title": "x", "file": "a.wav"}, content=b"RIFF")
    assert answer.status_code == 507 and "disk" in answer.json()["detail"]
    assert client.get("/api/pieces").json()["pieces"] == []


def test_the_pieces_may_be_kept_anywhere(tmp_path):
    shown = subprocess.run([sys.executable, "-c", "from Modules import Pieces; print(Pieces.FOLDER)"],
                           capture_output=True, text=True, env=os.environ | {"JOE_PIECES_DIR": str(tmp_path)},
                           cwd=Pieces.ROOT, check=True)
    assert shown.stdout.strip() == str(tmp_path)


# ─── What comes of it ─────────────────────────────────────────────────────────


def test_only_what_comes_of_a_piece_is_served(client, folder):
    name = added(client)
    (folder / name / "joe.mid").write_bytes(b"MThd")
    answer = client.get(f"/api/pieces/{name}/joe.mid")
    assert answer.content == b"MThd" and answer.headers["cache-control"] == "no-cache"
    for path in (f"{name}/given.wav", f"{name}/piece.json", f"{name}/joe.mp3", f"{name}/..%5Cpiece.json",
                 "..%5CPieces/joe.mid", ".incoming/joe.mid", "%2e%2e/joe.mid", f"{name.upper()}/joe.mid"):
        assert client.get(f"/api/pieces/{path}").status_code == 404, path


@pytest.fixture
def a_piece(folder, tmp_path):
    played(tmp_path / "tune.wav")
    scored(tmp_path / "tune.musicxml")
    piece = folder / Pieces.add("A tune", tmp_path / "tune.wav")
    Pieces.give_score(piece, tmp_path / "tune.musicxml")
    return piece


def test_a_piece_comes_to_its_sound_and_its_sheet_music_and_how_right_joe_is(a_piece):
    Pieces.run(a_piece)
    assert {one.name for one in a_piece.iterdir()} == {*Pieces.SERVED, "given.wav", "given.musicxml", "piece.json"}
    record = Pieces.read(a_piece)
    assert record["title"] == "A tune" and record["lasts"] == 6
    assert record["alike"] and record["notes"]["recall"] == 1
    assert [(one["number"], one["due"], one["right"]) for one in record["bars"]] == [(1, 4, 4), (2, 4, 4), (3, 4, 4)]
    assert [one["second"] for one in record["bars"]] == pytest.approx([0, 2, 4], abs=0.1)
    sound, rate = soundfile.read(a_piece / "joe.mp3")
    assert len(sound) / rate == pytest.approx(6 + Sound.TAIL, abs=0.2) and np.abs(sound).max() > 0.1


def test_a_run_says_what_it_has_as_it_goes(a_piece, monkeypatch):
    """Step by step, in the piece's folder: the notes as soon as they are
    found, and that the `.mid` is written, before its sound and its sheet
    music are made; and nothing once it is over."""
    said, say = [], Pieces.SoFar.__call__

    def noted(self, *step, **also):
        say(self, *step, **also)
        said.append(json.loads(Pieces.so_far(a_piece)) | {"mid": (a_piece / "joe.mid").is_file()})

    monkeypatch.setattr(Pieces.SoFar, "__call__", noted)
    Pieces.run(a_piece)

    steps = [one["step"] for one in said]
    assert sorted(set(steps), key=steps.index) == ["recording", "spectrum", "pitches", "sections", "beats", "score",
                                                   "sound", "sheet"]
    heard = next(one for one in said if one["notes"])
    assert heard["step"] == "pitches" and not heard["settled"] and not heard["bars"]
    assert heard["through"] == heard["of"] == 6 and {section for *_, section in heard["notes"]} == {""}
    written = pretty_midi.PrettyMIDI(str(a_piece / "joe.mid")).instruments
    notes = sorted((one.start, one.pitch) for track in written for one in track.notes)
    for one in said[steps.index("score"):]:
        assert one["settled"] and one["through"] == 6
        assert [pitch for _, _, pitch, _, _ in one["notes"]] == [pitch for _, pitch in notes]
        assert [start for start, *_ in one["notes"]] == pytest.approx([start for start, _ in notes], abs=0.01)
        assert len({section for *_, section in one["notes"]}) == 1 and one["notes"][0][4] in Sections.SECTIONS
        assert one["bars"] == [bar["second"] for bar in Pieces.read(a_piece)["joe"]["bars"]]
        for scale in ("phrases", "passages"):
            assert one[scale] == [begun["second"] for begun in Pieces.read(a_piece)["joe"][scale]]
    assert not said[steps.index("score")]["mid"]  # nothing is written of it until all of it is found
    assert Pieces.so_far(a_piece) is None and not list(a_piece.glob("*so-far*"))


def test_a_run_that_fails_leaves_nothing_said_of_how_far_it_got(folder, tmp_path):
    (tmp_path / "tune.wav").write_bytes(b"not a recording")
    piece = folder / Pieces.add("A tune", tmp_path / "tune.wav")
    with pytest.raises(Pieces.Unfit):
        Pieces.run(piece)
    assert Pieces.so_far(piece) is None


def test_what_joe_has_so_far_is_said_only_while_it_listens(client, runner, folder):
    name = added(client)
    assert client.get(f"/api/pieces/{name}/so-far").status_code == 404
    (folder / name / Pieces.SO_FAR).write_text('{"step": "sheet"}')  # as a run that was stopped leaves it
    client.post(f"/api/pieces/{name}/run")
    while name not in runner.ran:
        time.sleep(0.01)
    nothing = client.get(f"/api/pieces/{name}/so-far")  # it runs, and has said nothing yet
    assert nothing.status_code == 204 and not nothing.content

    Pieces.SoFar(folder / name)("pitches", 2.5, [Heard(0.5, 1.0, 60, 80)], of=6.0)
    answer = client.get(f"/api/pieces/{name}/so-far")
    assert answer.json() == {"step": "pitches", "through": 2.5, "of": 6.0, "settled": False,
                             "notes": [[0.5, 1.0, 60, 80, ""]], "bars": [], "phrases": [], "passages": []}
    assert answer.headers["cache-control"] == "no-cache"
    same = client.get(f"/api/pieces/{name}/so-far", headers={"If-None-Match": answer.headers["etag"]})
    assert same.status_code == 304 and not same.content

    Pieces.SoFar(folder / name)("sound", 6, [Heard(0.5, 1.0, 60, 80, "woodwinds")], bars=[0.0, 2.0])
    answer = client.get(f"/api/pieces/{name}/so-far", headers={"If-None-Match": answer.headers["etag"]})
    assert answer.status_code == 200 and answer.json()["notes"] == [[0.5, 1.0, 60, 80, "woodwinds"]]
    assert answer.json()["settled"] and answer.json()["bars"] == [0.0, 2.0]

    finished(runner)
    assert client.get(f"/api/pieces/{name}/so-far").status_code == 404 and not (folder / name / Pieces.SO_FAR).exists()
    assert client.get("/api/pieces/no-such-piece/so-far").status_code == 404


def test_a_piece_comes_to_the_same_each_time(a_piece):
    def came():
        Pieces.run(a_piece)
        return Pieces.read(a_piece), [(a_piece / file).read_bytes() for file in ("joe.mid", "joe.mp3", "recording.mp3")]

    assert came() == came()


def test_a_piece_with_no_score_is_heard_and_not_judged(folder, tmp_path):
    played(tmp_path / "tune.wav")
    piece = folder / Pieces.add("A tune", tmp_path / "tune.wav")
    Pieces.run(piece)
    record = Pieces.read(piece)
    assert record["joe"]["bars"] and not {"score", "notes", "bars", "alike"} & set(record)
    joe = record["joe"]
    assert joe["parts"] in (1, 2, 3) and joe["beats"] == sorted(joe["beats"])
    assert joe["passages"] == joe["phrases"][:1] and [one["name"] for one in joe["phrases"]][:1] == ["A"][:len(joe["beats"])]
    assert all({"number": one["bar"], "second": one["second"]} in joe["bars"] for one in joe["phrases"])
    assert not (piece / "score.musicxml").exists()


@pytest.mark.parametrize("file, why", [("tune.wav", "recording"), ("tune.musicxml", "score")])
def test_a_file_that_cannot_be_read_is_said_to_be(folder, tmp_path, file, why, capsys):
    played(tmp_path / "tune.wav")
    scored(tmp_path / "tune.musicxml")
    (tmp_path / file).write_text("not that at all")
    piece = folder / Pieces.add("A tune", tmp_path / "tune.wav")
    Pieces.give_score(piece, tmp_path / "tune.musicxml")
    assert Pieces.main([str(piece)]) == 1
    assert capsys.readouterr().err.strip() == f"The {why} could not be read."


def test_a_run_that_cannot_be_played_back_fails_before_joe_listens(a_piece, tmp_path, monkeypatch):
    monkeypatch.delenv("JOE_INSTRUMENTS")
    monkeypatch.setattr(Sound, "KEPT", tmp_path / "Instruments" / "FluidR3_GM.sf2")
    monkeypatch.setattr(Sound, "FONT_URL", (tmp_path / "gone.tar.gz").as_uri())
    steps = []
    monkeypatch.setattr(Pieces.SoFar, "__call__", lambda self, step, *_, **__: steps.append(step))
    with pytest.raises(Pieces.Unfit, match="^joe could not download the instruments it plays its notes on"):
        Pieces.run(a_piece)
    assert steps == ["instruments"]
    assert not {*Pieces.SERVED} & {one.name for one in a_piece.iterdir()}


def test_a_piece_whose_instruments_cannot_be_fetched_says_so_and_no_run_is_begun(folder, tmp_path, monkeypatch):
    """The runner fetches them itself, so however long that takes is not a run that took too long."""
    monkeypatch.delenv("JOE_INSTRUMENTS")
    monkeypatch.setattr(Sound, "KEPT", tmp_path / "Instruments" / "FluidR3_GM.sf2")
    monkeypatch.setattr(Sound, "FONT_URL", (tmp_path / "gone.tar.gz").as_uri())
    begun = []
    monkeypatch.setattr(Pieces.subprocess, "Popen", lambda *_, **__: begun.append(1))
    played(tmp_path / "tune.wav")
    piece = folder / Pieces.add("A tune", tmp_path / "tune.wav")
    runner = Pieces.Runner()
    runner.ask(piece)
    for thread in threading.enumerate():
        if thread.name == "joe-pieces":
            thread.join(120)
    assert runner.state(piece) == "" and not begun
    assert Pieces.read(piece)["problem"].startswith("joe could not download the instruments it plays its notes on")
    assert Pieces.so_far(piece) is None


def test_a_run_is_a_process_that_says_what_went_wrong(folder, tmp_path):
    (tmp_path / "tune.wav").write_text("not sound")
    piece = folder / Pieces.add("A tune", tmp_path / "tune.wav")
    runner = Pieces.Runner()
    runner.ask(piece)
    for thread in threading.enumerate():
        if thread.name == "joe-pieces":
            thread.join(120)
    assert runner.state(piece) == ""
    assert Pieces.read(piece)["problem"] == "The recording could not be read."


# ─── How it sounds ────────────────────────────────────────────────────────────


def test_whoever_may_be_said_to_play_it_is_known_to_play():
    assert set(Pieces.PLAYERS) - {""} == set(Sections.PLAYERS)


@pytest.mark.parametrize("players, program", [("piano", 0), ("organ", 19), ("brass", 61)])
def test_a_piece_said_to_be_played_by_someone_is(tmp_path, players, program):
    music = Music((Heard(0.0, 0.5, 60, 80), Heard(0.5, 1.0, 64, 80, Sections.WOODWINDS)), Beats())
    MIDI(str(tmp_path / "a.mid"), music.played_by(players)).write()
    track, = pretty_midi.PrettyMIDI(str(tmp_path / "a.mid")).instruments
    assert (track.name, track.program, [one.pitch for one in track.notes]) == (players, program, [60, 64])


def test_a_mid_is_performed_at_its_pitch_and_for_as_long_as_asked(tmp_path):
    MIDI(str(tmp_path / "a.mid"), Music((Heard(0.0, 2.0, 69, 100), Heard(5.0, 6.0, 81, 100))).played_by("organ")).write()
    sound = Sound.performed(tmp_path / "a.mid", 3.0)
    assert sound.shape == (4 * Sound.RATE, 2)
    shown = np.abs(np.fft.rfft(sound[: 2 * Sound.RATE].sum(axis=1)))
    pitches = shown[[round(440 * 2 ** (semitones / 12) * 2) for semitones in (-1, 0, 1)]]
    assert pitches.argmax() == 1
    assert json.dumps(sound.tolist()) == json.dumps(Sound.performed(tmp_path / "a.mid", 3.0).tolist())


# ─── When something goes wrong ────────────────────────────────────────────────


def test_a_run_that_breaks_is_its_piece_s_alone(client, runner):
    """Mutation: _work's try removed -- the worker dies, the first piece reads
    "running" for good and the second never runs, red."""
    names = [added(client, title) for title in ("one", "two")]

    def run_one(piece):
        runner.ran.append(piece.name)
        runner.let.wait(5)
        if piece.name == names[0]:
            raise OSError(28, "No space left on device")
        return ""

    runner._run_one = run_one
    for name in names:
        client.post(f"/api/pieces/{name}/run")
    finished(runner)
    assert runner.ran == names
    assert "No space left on device" in told(client, names[0])["problem"]
    assert [told(client, name)["state"] for name in names] == ["", ""]


def test_a_piece_whose_end_cannot_be_kept_gives_up_its_place(client, runner, monkeypatch):
    names = [added(client, title) for title in ("one", "two")]
    for name in names:
        client.post(f"/api/pieces/{name}/run")

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Pieces, "write", full)
    finished(runner)
    assert runner.ran == names
    assert api.pieces_runner.states() == {}


def test_a_score_that_arrives_once_its_piece_is_running_is_refused(client, runner, folder, monkeypatch):
    """The piece is asked after again once the score has come: it may have
    been set running while it came.

    Mutation: the second _own_piece removed -- the score is changed under the
    run, red."""
    name = added(client)
    arriving = api._incoming

    @asynccontextmanager
    async def slowly(request, *given):
        async with arriving(request, *given) as whole:
            api.pieces_runner.ask(folder / name)
            yield whole

    monkeypatch.setattr(api, "_incoming", slowly)
    answer = client.post(f"/api/pieces/{name}/score", params={"file": "tune.musicxml"}, content=b"<score/>")
    assert answer.status_code == 409
    assert not list((folder / name).glob("given.musicxml"))


def test_no_score_is_given_when_the_disk_is_nearly_full(client, folder, monkeypatch):
    name = added(client)
    monkeypatch.setattr(Pieces, "ROOM", 2**62)
    answer = client.post(f"/api/pieces/{name}/score", params={"file": "tune.musicxml"}, content=b"<score/>")
    assert answer.status_code == 507 and "disk" in answer.json()["detail"]


def test_what_was_arriving_when_joe_stopped_is_cleared_as_it_starts(folder, tmp_path, monkeypatch):
    monkeypatch.setattr(api, "AUDIO_DIR", tmp_path / "Audio")
    halves = [where / ".incoming" / "half.wav" for where in (folder, tmp_path / "Audio")]
    for half in halves:
        half.parent.mkdir(parents=True)
        half.write_bytes(b"RIFF")
    with TestClient(api.app):
        pass
    assert not [half for half in halves if half.parent.exists()]


def test_a_piece_added_halfway_leaves_nothing(folder, tmp_path, monkeypatch):
    (tmp_path / "tune.wav").write_bytes(b"RIFF")

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Pieces, "write", full)
    with pytest.raises(OSError):
        Pieces.add("A tune", tmp_path / "tune.wav")
    assert list(folder.iterdir()) == []


def test_a_silent_recording_with_a_score_is_said_to_be_silent(folder, tmp_path, capsys):
    soundfile.write(tmp_path / "quiet.wav", np.zeros(3 * RATE), RATE)
    scored(tmp_path / "tune.musicxml")
    piece = folder / Pieces.add("Quiet", tmp_path / "quiet.wav")
    Pieces.give_score(piece, tmp_path / "tune.musicxml")
    assert Pieces.main([str(piece)]) == 1
    assert capsys.readouterr().err.strip() == "The recording is silent: there is nothing to line its score up with."
