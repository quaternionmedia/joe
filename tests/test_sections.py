"""Which section of an orchestra a note is given to, and its track in the `.mid`."""

import numpy as np
import pytest
from music21 import midi

from evaluation.score import Played, read_midi
from Modules.MIDI import MIDI, instrument
from Modules.Sections import BRASS, SECTIONS, STRINGS, WOODWINDS, sections
from Modules.Transcribe import Heard, Music, transcribe

RATE = 22050


def tone(pitch: int, partials, seconds: float = 1.0) -> np.ndarray:
    """One note, its partials as strong as given."""
    t = np.arange(int(seconds * RATE)) / RATE
    hz = 440.0 * 2 ** ((pitch - 69) / 12)
    edges = np.minimum(1.0, np.minimum(t / 0.01, (seconds - t) / 0.05))
    return 0.1 * edges * sum(strength * np.sin(2 * np.pi * hz * (n + 1) * t) for n, strength in enumerate(partials))


BOWED = [n ** -0.5 for n in range(1, 11)]
BLOWN = [1, 0.15, 0.03, 0.01]
BRAZEN = [1, 1, 0.9, 0.9, 0.8, 0.8, 0.7, 0.6, 0.5, 0.4]


def heard(samples: np.ndarray) -> dict[int, str]:
    return {note.pitch: note.section for note in transcribe(samples, RATE)}


def test_a_high_note_of_few_partials_is_a_woodwind_s_and_of_many_the_strings():
    assert heard(tone(81, BLOWN))[81] == WOODWINDS
    assert heard(tone(81, BOWED))[81] == STRINGS


def test_bright_notes_are_the_brass_s_when_the_orchestra_is_loud():
    """The same bright notes, among six and after something quieter."""
    quiet = 0.1 * sum(tone(pitch, BOWED, 2.0) for pitch in (48, 64, 76))
    bright = sum(tone(pitch, BRAZEN) for pitch in (53, 58, 62, 65))
    tutti = bright + sum(tone(pitch, BOWED) for pitch in (41, 46, 74, 77))
    found = transcribe(np.concatenate([quiet, tutti]), RATE)
    assert BRASS in {note.section for note in found if note.start > 1.5}
    assert BRASS not in {note.section for note in found if note.start < 1.5}


def test_one_player_alone_is_not_the_brass():
    assert BRASS not in heard(tone(60, BOWED)).values()


def test_a_note_unlike_its_line_stays_with_it():
    """A note that alone would be the strings', in a woodwind's run."""
    run = [(79, BLOWN), (81, BLOWN), (83, BLOWN), (81, BOWED[:4]), (79, BLOWN), (81, BLOWN), (83, BLOWN)]
    found = transcribe(np.concatenate([tone(pitch, partials, 0.2) for pitch, partials in run]), RATE)
    assert len(found) >= 6
    assert {note.section for note in found} == {WOODWINDS}


def test_a_few_players_are_all_of_one_kind():
    """A violin's line, one of whose notes alone would be a woodwind's."""
    bowed = [tone(pitch, BOWED) for pitch in (60, 64, 67, 72)]
    found = heard(np.concatenate([*bowed, np.zeros(RATE), tone(81, BLOWN)]))
    assert 81 in found and set(found.values()) == {STRINGS}


@pytest.mark.parametrize("section, pitches, program", [
    (STRINGS, range(55, 90), 40), (STRINGS, range(36, 80), 48),
    (WOODWINDS, range(62, 90), 73), (WOODWINDS, range(50, 80), 71), (BRASS, range(60, 80), 61)])
def test_a_section_s_instrument_is_one_that_goes_so_low(section, pitches, program):
    assert instrument(section, [Heard(0, 1, pitch, 90, section) for pitch in pitches]) == program


def test_no_notes_are_in_no_section():
    assert sections([], np.zeros((300, 10))) == []


@pytest.mark.parametrize("playing", [(STRINGS,), (STRINGS, BRASS), SECTIONS])
def test_each_section_heard_has_a_track_of_its_own(tmp_path, playing):
    """Named for it, on a channel of its own, with an instrument of its kind."""
    notes = [Heard(0.5 * n, 0.5 * n + 0.5, 60 + n, 90, section) for n, section in enumerate(playing)]
    MIDI(str(tmp_path / "take.mid"), Music(tuple(notes))).write()

    assert read_midi(tmp_path / "take.mid") == [
        Played(0.5 * n, 0.5 * n + 0.5, 60 + n, section) for n, section in enumerate(playing)]

    file = midi.MidiFile()
    file.open(str(tmp_path / "take.mid"))
    file.read()
    file.close()
    programs = [event for track in file.tracks for event in track.events
                if event.type == midi.ChannelVoiceMessages.PROGRAM_CHANGE]
    assert len({event.data for event in programs}) == len({event.channel for event in programs}) == len(playing)
