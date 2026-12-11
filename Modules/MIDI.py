from music21 import midi, pitch
from Modules.Note import Note
from Modules.Sections import BRASS, SECTIONS, STRINGS, WOODWINDS
from Modules.Transcribe import Heard

TICKS_PER_BEAT = 480
TICKS_PER_SECOND = 2 * TICKS_PER_BEAT  # 120 beats a minute, a .mid file's tempo when it states none
# General MIDI's string ensemble, clarinet and brass section, counted from nought.
INSTRUMENTS = {STRINGS: 48, WOODWINDS: 71, BRASS: 61}
# A section that goes no lower than a pitch, but for a few notes, is one of
# these: a violin, or a flute.
HIGH = {STRINGS: (55, 40), WOODWINDS: (60, 73)}


class MIDI():
    """ The notes found in a recording. \n
        Properties: \n
            file_path: str, path of the .mid file. \n
            heard: list[Heard], the notes, in the order they begin. \n
            notes: list[Note], the same by pitch, as save_json() writes them. \n
    """
    def __init__(self, file_path: str, heard: list[Heard]):
        self.file_path: str = file_path
        self.heard: list[Heard] = heard
        self.notes: list[Note] = self.by_pitch()

    def by_pitch(self) -> list[Note]:
        """ One Note for each pitch heard, with the start and duration in seconds of each time it was. \n """
        notes: dict[int, Note] = {}
        for one in self.heard:
            if one.pitch not in notes:
                notes[one.pitch] = Note()
                notes[one.pitch].pitch = one.pitch
                notes[one.pitch].note = pitch.Pitch(midi=one.pitch).nameWithOctave
            notes[one.pitch].start_dur.append([round(one.start, 3), round(one.end - one.start, 3)])
        return [notes[number] for number in sorted(notes)]

    def write(self):
        """ Write the notes to the .mid file, each when it was heard, a track to each section heard. \n """
        tempo = midi.MidiTrack(0)
        _fill(tempo, [(0, midi.MetaEvents.SET_TEMPO, {'data': midi.putNumber(500_000, 3)})])
        tracks = [tempo]
        for number, section in enumerate(SECTIONS, start=1):
            notes = [one for one in self.heard if one.section == section]
            if notes:
                tracks.append(midi.MidiTrack(number))
                _fill(tracks[-1], _section_events(section, notes), channel=number)

        file = midi.MidiFile()
        file.ticksPerQuarterNote = TICKS_PER_BEAT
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


def _section_events(section: str, notes: list[Heard]) -> list[tuple]:
    """ A section's track: its name, its instrument and its notes, as (tick, kind, fields). \n """
    edges = []
    for one in notes:
        begins, ends = round(one.start * TICKS_PER_SECOND), round(one.end * TICKS_PER_SECOND)
        edges.append((begins, 1, one.pitch, one.velocity))
        edges.append((max(ends, begins + 1), 0, one.pitch, 0))
    events = [(0, midi.MetaEvents.SEQUENCE_TRACK_NAME, {'data': section.encode()}),
              (0, midi.ChannelVoiceMessages.PROGRAM_CHANGE, {'data': instrument(section, notes)})]
    # sorted, so a pitch that ends as it begins again ends first
    for tick, sounds, number, velocity in sorted(edges):
        kind = midi.ChannelVoiceMessages.NOTE_ON if sounds else midi.ChannelVoiceMessages.NOTE_OFF
        events.append((tick, kind, {'pitch': number, 'velocity': velocity}))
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
