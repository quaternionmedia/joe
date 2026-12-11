"""What joe hears, played back; and sound kept to be listened to."""

from pathlib import Path

import numpy as np
import pretty_midi
import soundfile
import tinysoundfont

RATE = 44100
LOUDNESS = 0.09  # every sound's, as the root of its mean square, so none is judged by how loud it is
TAIL = 1.0  # seconds a last note is left to die away
INSTRUMENTS = Path(pretty_midi.__file__).parent / "TimGM6mb.sf2"


def performed(midi: str | Path, seconds: float) -> np.ndarray:
    """The first `seconds` of a `.mid` as they sound, each track on its own
    instrument: two channels of samples, at `RATE`."""
    synth = tinysoundfont.Synth(samplerate=RATE)
    font = synth.sfload(str(INSTRUMENTS))
    events = []  # when, whether a note begins, and which
    for channel, instrument in enumerate(pretty_midi.PrettyMIDI(str(midi)).instruments):
        synth.program_select(channel, font, 0, instrument.program)
        for note in instrument.notes:
            if note.start < seconds:
                events.append((note.start, True, channel, note.pitch, note.velocity))
                events.append((min(note.end, seconds), False, channel, note.pitch, 0))
    sound, at = [], 0

    def sounds_until(second: float) -> None:
        nonlocal at
        until = round(second * RATE)
        if until > at:
            sound.append(np.frombuffer(bytes(synth.generate(until - at)), dtype=np.float32).reshape(-1, 2))
            at = until

    # sorted, so a pitch that ends as it begins again ends first
    for when, begins, channel, pitch, velocity in sorted(events):
        sounds_until(when)
        if begins:
            synth.noteon(channel, pitch, velocity)
        else:
            synth.noteoff(channel, pitch)
    sounds_until(seconds + TAIL)
    return np.concatenate(sound)


def keep(samples: np.ndarray, path: str | Path) -> None:
    """Keep samples, by channel, at `RATE`, as an `.mp3` as loud as any other."""
    samples = samples * (LOUDNESS / max(float(np.sqrt((samples ** 2).mean())), 1e-6))
    soundfile.write(path, samples / max(1.0, float(np.abs(samples).max())), RATE, format="MP3")
