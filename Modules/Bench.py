"""joe's audio at the bench: what `say` and `listen` do when a hub asks.

`speak` turns text into speech through vox's synthesizers -- the platform's own
voice, which plays as it speaks, or vox's formant synthesizer, which needs
nothing installed and is played here -- and `hear` records the bench's
microphone through `Voice` and transcribes it. Both are handed to
`Family.Member`; a joe started without them refuses say and listen.

vox is imported when first used: a joe without it still takes notes, and says
why it cannot speak in the state of the cue that asked.
"""

from __future__ import annotations

from pathlib import Path


def play(path: str) -> None:
    """Play a WAV on the default output, and return when it has finished."""
    import sounddevice as sd
    import soundfile

    data, rate = soundfile.read(path)
    sd.play(data, rate)
    sd.wait()


def speak(text: str, voice: str, out_dir: Path) -> dict:
    """Say `text` at the bench in one of vox's voices; the file it made."""
    out_dir.mkdir(parents=True, exist_ok=True)
    if voice == "system":
        from vox.adapters.pyttsx3 import Pyttsx3TTS

        path = Pyttsx3TTS(out_dir=str(out_dir), playback=True).speak(text)
    else:
        from vox.synth import FormantTTS

        path = FormantTTS(out_dir=str(out_dir)).speak(text)
        play(path)
    return {"file": Path(path).name}


def hear(seconds: float, hint: str | None, language: str | None, voice=None) -> dict:
    """Listen for `seconds` and transcribe it, the hint as the words expected."""
    from .Voice import Voice

    voice = voice or Voice()
    path = voice.record(duration=seconds)
    heard = voice.transcribe(path, hint=hint, language=language)
    return {"text": heard["text"], "language": heard.get("language"), "file": Path(path).name}
