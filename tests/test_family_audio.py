"""joe as the family's audio at the bench: say and listen, taken from a hub's cue."""

import threading
import time
import wave

import pytest

from Modules import Bench, Family

CUE = {"number": "6", "name": "Its next form", "fired_at": "2026-12-01T10:00:00+00:00"}


def member(tmp_path, speak=None, hear=None):
    return Family.Member(audio_dir=tmp_path, output_dir=tmp_path, run=lambda path: 0,
                         speak=speak, hear=hear)


def settled(m, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        state = m.state()
        if not state["busy"]:
            return state
        time.sleep(0.01)
    raise AssertionError("joe is still busy")


def test_say_is_said_through_the_voice_joe_was_given(tmp_path):
    said = []
    m = member(tmp_path, speak=lambda text, voice: said.append((text, voice)) or {"file": "x.wav"})
    assert m.receive(CUE, {"say": {"text": "Point it at a cup", "voice": "formant"}})["busy"]
    state = settled(m)
    assert said == [("Point it at a cup", "formant")]
    assert state["latest"] == {"said": "Point it at a cup", "voice": "formant", "file": "x.wav"}
    assert state["error"] is None and m.cue == CUE


def test_listen_says_what_was_heard_and_whether_the_hint_was(tmp_path):
    asked = []

    def hear(seconds, hint, language):
        asked.append((seconds, hint, language))
        return {"text": "Koppen!"}

    m = member(tmp_path, hear=hear)
    m.receive(CUE, {"listen": {"seconds": 3, "hint": "koppen", "language": "sv"}})
    state = settled(m)
    assert asked == [(3.0, "koppen", "sv")]
    assert state["latest"] == {"heard": "Koppen!", "hint": "koppen", "language": "sv",
                               "seconds": 3.0, "matched": True}

    m.hear = lambda seconds, hint, language: {"text": "en kopp"}
    m.receive(CUE, {"listen": {"seconds": 3, "hint": "koppen"}})
    assert settled(m)["latest"]["matched"] is False


def test_listening_with_no_hint_judges_nothing(tmp_path):
    m = member(tmp_path, hear=lambda *a: {"text": "hello"})
    m.receive(CUE, {"listen": {"seconds": 1}})
    assert settled(m)["latest"]["matched"] is None


@pytest.mark.parametrize("action,says", [
    ({"say": {}}, "say.text must be words"),
    ({"say": {"text": "  "}}, "say.text must be words"),
    ({"say": {"text": "hi", "voice": "robot"}}, "say.voice must be one of system, formant"),
    ({"say": {"text": "hi", "loud": True}}, "say has keys joe does not know: ['loud']"),
    ({"say": "hi"}, "say must be an object"),
    ({"listen": {"seconds": 0}}, "listen.seconds must be a number from 0.5 to 30.0"),
    ({"listen": {"seconds": True}}, "listen.seconds must be a number"),
    ({"listen": {"hint": ""}}, "listen.hint must be the words expected"),
    ({"listen": {"language": "Swedish"}}, "listen.language must be a language code"),
    ({"take": {}, "say": {"text": "hi"}}, "joe understands one action"),
])
def test_a_say_or_listen_joe_cannot_act_on_is_refused_and_changes_nothing(tmp_path, action, says):
    m = member(tmp_path, speak=lambda *a: {}, hear=lambda *a: {})
    with pytest.raises(Family.NotUnderstood, match=None) as refused:
        m.receive(CUE, action)
    assert says in str(refused.value)
    assert m.cue is None and m.state() == {"latest": None, "busy": False, "error": None}


def test_a_joe_with_no_voice_out_or_microphone_refuses_say_and_listen(tmp_path):
    m = member(tmp_path)
    with pytest.raises(Family.NotUnderstood, match="no voice out"):
        m.receive(CUE, {"say": {"text": "hi"}})
    with pytest.raises(Family.NotUnderstood, match="no microphone in"):
        m.receive(CUE, {"listen": {"seconds": 1}})
    assert m.cue is None


def test_work_runs_in_the_order_the_cues_came(tmp_path):
    done, gate = [], threading.Event()

    def speak(text, voice):
        gate.wait(2)
        done.append(("say", text))
        return {}

    m = member(tmp_path, speak=speak, hear=lambda s, h, l: done.append(("listen", h)) or {"text": h})
    m.receive(CUE, {"say": {"text": "first"}})
    m.receive(CUE, {"listen": {"seconds": 1, "hint": "second"}})
    gate.set()
    settled(m)
    assert done == [("say", "first"), ("listen", "second")]


def test_a_failed_say_is_the_states_error_and_keeps_the_last_good_result(tmp_path):
    m = member(tmp_path, speak=lambda *a: {"file": "a.wav"})
    m.receive(CUE, {"say": {"text": "one"}})
    assert settled(m)["latest"]["said"] == "one"

    def broken(*a):
        raise RuntimeError("no output device")

    m.speak = broken
    m.receive(CUE, {"say": {"text": "two"}})
    state = settled(m)
    assert state["error"] == "RuntimeError: no output device" and state["latest"]["said"] == "one"


def test_heard_all_reads_words_not_letters():
    assert Family.heard_all("en kopp", "En kopp.") and Family.heard_all("koppen", "...koppen")
    assert not Family.heard_all("kopp", "koppen") and not Family.heard_all("en kopp", "kopp")


def test_the_bench_speaks_through_vox_s_formant_voice_and_plays_it(tmp_path, monkeypatch):
    pytest.importorskip("vox")
    played = []
    monkeypatch.setattr(Bench, "play", played.append)
    made = Bench.speak("koppen", "formant", tmp_path)
    path = tmp_path / made["file"]
    with wave.open(str(path)) as w:
        assert w.getnframes() / w.getframerate() > 0.1
    assert played == [str(path)]


def test_the_bench_hears_through_joe_s_own_voice(tmp_path):
    class Stand:
        def record(self, duration):
            self.duration = duration
            return str(tmp_path / "take.wav")

        def transcribe(self, path, hint=None, language=None):
            self.asked = (path, hint, language)
            return {"text": "koppen", "language": "sv"}

    voice = Stand()
    heard = Bench.hear(2.5, "koppen", "sv", voice=voice)
    assert heard == {"text": "koppen", "language": "sv", "file": "take.wav"}
    assert voice.duration == 2.5 and voice.asked[1:] == ("koppen", "sv")
