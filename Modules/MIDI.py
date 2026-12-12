from typing import Callable

import numpy as np
from music21 import midi, pitch
from Modules.Beats import Beats
from Modules.Key import Key
from Modules.Note import Note
from Modules.Sections import BRASS, PLAYERS, STRINGS, WOODWINDS
from Modules.Transcribe import Heard, Music

TICKS_PER_QUARTER = 960  # fine enough that a note is within a millisecond of when it was heard
# General MIDI's string ensemble, clarinet, brass section, piano and church organ, counted from nought.
INSTRUMENTS = {STRINGS: 48, WOODWINDS: 71, BRASS: 61, "piano": 0, "organ": 19}
# A section that goes no lower than a pitch, but for a few notes, is one of
# these: a violin, or a flute.
HIGH = {STRINGS: (55, 40), WOODWINDS: (60, 73)}


class MIDI():
    """ What is heard in a recording, as a .mid file. \n
        Properties: \n
            file_path: str, path of the .mid file. \n
            music: Music, the notes in the order they begin, the beats and the key. \n
            notes: list[Note], the notes by pitch, as save_json() writes them. \n
    """
    def __init__(self, file_path: str, music: Music):
        self.file_path: str = file_path
        self.music: Music = music
        self.notes: list[Note] = self.by_pitch()

    def by_pitch(self) -> list[Note]:
        """ One Note for each pitch heard, with the start and duration in seconds of each time it was. \n """
        notes: dict[int, Note] = {}
        for one in self.music.notes:
            if one.pitch not in notes:
                notes[one.pitch] = Note()
                notes[one.pitch].pitch = one.pitch
                notes[one.pitch].note = pitch.Pitch(midi=one.pitch).nameWithOctave
            notes[one.pitch].start_dur.append([round(one.start, 3), round(one.end - one.start, 3)])
        return [notes[number] for number in sorted(notes)]

    def write(self):
        """ Write the .mid file: each note when it was heard, on a track for whoever plays it,
            and the tempo of each beat, so the ticks count beats and the bars fall where they were heard. \n """
        last = max((one.end for one in self.music.notes), default=0.0)
        beats = self.music.beats.through(last)
        ticks_per_beat = TICKS_PER_QUARTER * (3 if beats.thirds else 2) // 2
        ticks = np.arange(len(beats.seconds)) * ticks_per_beat

        def tick(second: float) -> int:
            return round(float(np.interp(second, beats.seconds, ticks)))

        tracks = [midi.MidiTrack(0)]
        _fill(tracks[0], _beat_events(beats, ticks, self.music.key))
        for number, section in enumerate(PLAYERS, start=1):
            notes = [one for one in self.music.notes if one.section == section]
            if notes:
                tracks.append(midi.MidiTrack(number))
                _fill(tracks[-1], _section_events(section, notes, tick), channel=number)

        file = midi.MidiFile()
        file.ticksPerQuarterNote = TICKS_PER_QUARTER
        file.tracks = tracks
        file.open(self.file_path, 'wb')
        try:
            file.write()
        finally:
            file.close()


def instrument(section: str, notes: list[Heard]) -> int:
    """ The General MIDI instrument for a section's notes, by how low they go. 
 """
    lowest, high = HIGH.get(section, (128, None))
    pitches = sorted(one.pitch for one in notes)
    return high if pitches[len(pitches) // 20] >= lowest else INSTRUMENTS[section]


def _beat_events(beats: Beats, ticks: np.ndarray, key: Key) -> list[tuple]:
    """ The first track's: the key, a time signature where a bar is not as long as the last, each beat's
        tempo, and a marker where each phrase begins, a letter where a passage does, as (tick, kind, fields). \n """
    events = [(0, 0, midi.MetaEvents.KEY_SIGNATURE, bytes([key.sharps % 256, key.minor]))]
    length = None
    bars = beats.bars()
    for first, then in zip(bars, bars[1:]):
        if then - first != length:
            length = then - first
            upper, lower, clocks = (3 * length, 3, 36) if beats.thirds else (length, 2, 24)
            events.append((ticks[first], 1, midi.MetaEvents.TIME_SIGNATURE, bytes([upper, lower, clocks, 8])))
    for place, lasts in enumerate(np.diff(beats.seconds)):
        tempo = round(1e6 * lasts * TICKS_PER_QUARTER / (ticks[1] - ticks[0]))
        events.append((ticks[place], 2, midi.MetaEvents.SET_TEMPO, midi.putNumber(tempo, 3)))
    for place, name in beats.marks():
        events.append((ticks[place], 3, midi.MetaEvents.MARKER, name.encode()))
    return [(int(tick), kind, {'data': data}) for tick, _, kind, data in sorted(events, key=lambda one: one[:2])]


def _section_events(section: str, notes: list[Heard], tick: Callable[[float], int]) -> list[tuple]:
    """ A section's track: its name, its instrument and its notes, as (tick, kind, fields). \n """
    edges = []
    for one in notes:
        begins, ends = tick(one.start), tick(one.end)
        edges.append((begins, 1, one.pitch, one.velocity))
        edges.append((max(ends, begins + 1), 0, one.pitch, 0))
    events = [(0, midi.MetaEvents.SEQUENCE_TRACK_NAME, {'data': section.encode()}),
              (0, midi.ChannelVoiceMessages.PROGRAM_CHANGE, {'data': instrument(section, notes)})]
    # sorted, so a pitch that ends as it begins again ends first
    for when, sounds, number, velocity in sorted(edges):
        kind = midi.ChannelVoiceMessages.NOTE_ON if sounds else midi.ChannelVoiceMessages.NOTE_OFF
        events.append((when, kind, {'pitch': number, 'velocity': velocity}))
    return events


def _fill(track: midi.MidiTrack, events: list[tuple], channel: int = 1):
    """ Put (tick, kind, fields) events on a track, in the order they come, and end it. \n """
    now = 0
    for tick, kind, fields in events + [(None, midi.MetaEvents.END_OF_TRACK, {'data': b''})]:
        tick = now if tick is None else tick
        track.events.append(midi.DeltaTime(track, time=tick - now))
        event = midi.MidiEvent(track, type=kind, channel=channel)
        for name, value in fields.items():
            setattr(event, name, value)
        track.events.append(event)
        now = tick
