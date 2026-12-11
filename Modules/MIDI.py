from music21 import midi, pitch
from Modules.Note import Note
from Modules.Transcribe import Heard

TICKS_PER_BEAT = 480
TICKS_PER_SECOND = 2 * TICKS_PER_BEAT  # 120 beats a minute, a .mid file's tempo when it states none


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
        """ Write the notes to the .mid file, each when it was heard. \n """
        track = midi.MidiTrack(1)
        now = 0

        def add(tick: int, kind, **fields):
            nonlocal now
            track.events.append(midi.DeltaTime(track, time=tick - now))
            event = midi.MidiEvent(track, type=kind, channel=1)
            for name, value in fields.items():
                setattr(event, name, value)
            track.events.append(event)
            now = tick

        # A pitch that ends as it begins again ends first.
        edges = []
        for one in self.heard:
            begins, ends = round(one.start * TICKS_PER_SECOND), round(one.end * TICKS_PER_SECOND)
            edges.append((begins, 1, one.pitch, one.velocity))
            edges.append((max(ends, begins + 1), 0, one.pitch, 0))
        add(0, midi.MetaEvents.SET_TEMPO, data=midi.putNumber(500_000, 3))
        for tick, sounds, number, velocity in sorted(edges):
            kind = midi.ChannelVoiceMessages.NOTE_ON if sounds else midi.ChannelVoiceMessages.NOTE_OFF
            add(tick, kind, pitch=number, velocity=velocity)
        add(now, midi.MetaEvents.END_OF_TRACK, data=b'')

        file = midi.MidiFile()
        file.ticksPerQuarterNote = TICKS_PER_BEAT
        file.tracks = [track]
        file.open(self.file_path, 'wb')
        try:
            file.write()
        finally:
            file.close()
