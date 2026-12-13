"""What joe hears, played back; and sound kept to be listened to.

joe plays its notes on FluidR3_GM, Frank Wen's General MIDI soundfont, which
its licence, MIT, lets anyone copy and share. It is not committed: joe fetches
it the first time it plays, from the source Debian has kept unchanged since
2008, checks it against the sum here, and keeps it in `Data/Instruments/`,
which git ignores. `JOE_INSTRUMENTS` names a soundfont to play on instead.
"""

import hashlib
import http.client
import os
import shutil
import ssl
import tarfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pretty_midi
import soundfile
import tinysoundfont

RATE = 44100
LOUDNESS = 0.09  # every sound's, as the root of its mean square, so none is judged by how loud it is
TAIL = 1.0  # seconds a last note is left to die away

FONT_URL = "https://deb.debian.org/debian/pool/main/f/fluid-soundfont/fluid-soundfont_3.1.orig.tar.gz"
FONT_SUM = "2621acaa1c78e4abdb24bdd163230cc577e61276936d6aa6e3180582142f0343"  # sha256 of the archive
FONT_MEMBER = "fluid-soundfont-3.1/FluidR3_GM.sf2"
FONT_MEGABYTES = 135  # of the archive, said to whoever waits for it
ROOM_MEGABYTES = 300  # of disk the archive and the soundfont in it take together, while it is fetched
STRAY = 3600  # seconds after which a half-fetched file is no live fetch's, which writes to its own all the while
KEPT = Path(__file__).resolve().parents[1] / "Data" / "Instruments" / "FluidR3_GM.sf2"

_UNREACHED = (urllib.error.URLError, TimeoutError, ConnectionError, ssl.SSLError, http.client.HTTPException)
_fetching = threading.Lock()


class Unfetched(OSError):
    """There are no instruments to play on: what went wrong and what to do
    about it, in a line for whoever asked, with the cause last for whoever
    helps them."""


def instruments(tell: Callable[[str], None] = lambda step: None) -> Path:
    """The soundfont joe plays on: the one `JOE_INSTRUMENTS` names, or
    FluidR3_GM, fetched the first time it is wanted. `tell` is told
    "instruments" when it has to be fetched, which is the wait."""
    named = os.environ.get("JOE_INSTRUMENTS")
    if named:
        if not _is_soundfont(Path(named)):
            raise Unfetched(f"JOE_INSTRUMENTS names {named}, which is not a soundfont (an .sf2 file) joe can read.")
        return Path(named)
    if not _is_soundfont(KEPT):
        tell("instruments")
        with _fetching:  # one fetch at a time in a process: whoever waited finds it kept
            if not _is_soundfont(KEPT):
                _fetch(KEPT)
    return KEPT


def _is_soundfont(path: Path) -> bool:
    """Whether a file is there and begins as a soundfont does."""
    try:
        with open(path, "rb") as file:
            head = file.read(12)
    except OSError:
        return False
    return head[:4] == b"RIFF" and head[8:] == b"sfbk"


def _fetch(kept: Path) -> None:
    """Fetch the archive, check it by its sum, and keep the soundfont in it.
    Nothing is kept of a fetch that fails, so the next fetches again; and
    what a fetch that was stopped left half done, a later one clears."""
    archive = kept.with_name(f".{kept.name}.{os.getpid()}.tar.gz")
    partial = kept.with_name(f".{kept.name}.{os.getpid()}")
    source = urllib.parse.urlsplit(FONT_URL).hostname or FONT_URL
    could_not = f"joe could not download the instruments it plays its notes on ({FONT_MEGABYTES} MB, once)"
    try:
        kept.parent.mkdir(parents=True, exist_ok=True)
        _clear_strays(kept)
        digest = hashlib.sha256()
        request = urllib.request.Request(FONT_URL, headers={"User-Agent": "joe"})
        with urllib.request.urlopen(request, timeout=60) as answer, open(archive, "wb") as file:
            while chunk := answer.read(1 << 16):
                digest.update(chunk)
                file.write(chunk)
        if digest.hexdigest() != FONT_SUM:
            raise ValueError("its SHA-256 is not the one joe checks it by")
        with tarfile.open(archive) as files, open(partial, "wb") as file:
            shutil.copyfileobj(files.extractfile(FONT_MEMBER), file)
        if not _is_soundfont(kept):  # another run may have kept it meanwhile
            os.replace(partial, kept)
    except (urllib.error.HTTPError, ValueError, tarfile.TarError, KeyError, AttributeError) as problem:
        raise Unfetched(f"{could_not}: what came is not them, so none of it was kept. Have joe listen again; if it "
                        f"goes on, docs/security.md says where else joe can get them. (Asked of {source}: {problem})"
                        ) from problem
    except _UNREACHED as problem:
        raise Unfetched(f"{could_not}. See that this computer is online, then have joe listen again. "
                        f"(Asked of {source}: {problem})") from problem
    except OSError as problem:
        raise Unfetched(f"joe could not save the instruments it plays its notes on in {kept.parent} "
                        f"({problem.strerror or problem}). They take {ROOM_MEGABYTES} MB of room there while they "
                        "download; have joe listen again once they can be saved.") from problem
    finally:
        for left in (archive, partial):
            try:
                left.unlink(missing_ok=True)
            except OSError:
                pass  # another program has it open: a later fetch clears it


def _clear_strays(kept: Path) -> None:
    """Clear what a fetch that was stopped left half done beside the soundfont."""
    for stray in kept.parent.glob(f".{kept.name}.*"):
        try:
            if time.time() - stray.stat().st_mtime > STRAY:
                stray.unlink()
        except OSError:
            pass


def performed(midi: str | Path, seconds: float) -> np.ndarray:
    """The first `seconds` of a `.mid` as they sound, each track on its own
    instrument: two channels of samples, at `RATE`."""
    synth = tinysoundfont.Synth(samplerate=RATE)
    font = synth.sfload(str(instruments()))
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
