import librosa 
import numpy as np
import matplotlib
import matplotlib.pyplot as plt 
from Modules.Chroma import Chroma, draw_spectrogram
from Modules import Paper, Sheet
from Modules.MIDI import MIDI
from Modules.Transcribe import Music, listen

# The spectrograms are drawn to files: no window is opened, and no Tk is needed.
matplotlib.use('Agg')

class Audio():
    """ Audio class to store the audio properties. \n
        Properties: \n
            chroma_dir: str, chroma folder. \n
            ear: str, whose ear the notes are heard by, one of Ears.EARS. \n
            chromas: dict, dictionary of chroma classes. \n
            data_dir: str, audio data folder. \n
            file_path: str, path of audio file. \n
            full_chroma_name: str, full chroma file name. \n
            midi_dir: str, midi folder. \n 
            name: str, name of audio file. \n 
            sr: float, sampling rate. \n
            y: np.ndarray, audio data. \n
    """
    def __init__(self, name:str, file_path:str, data_dir:str, chroma_dir:str, midi_dir:str,
                 min_duration:float, ear:str|None=None):
        self.name: str = name
        self.file_path: str = file_path
        self.data_dir:str = data_dir  
        self.midi_dir: str = midi_dir  
        self.chroma_dir: str = chroma_dir  
        self.min_duration: float = min_duration
        self.ear: str | None = ear
        self.full_chroma_name: str = f'{self.chroma_dir}{self.name}'
        self.full_chroma_path: str = f'{self.full_chroma_name}_all.png'
        self.chromas: dict[str, Chroma] = {}
        self.sr: float = 0
        self.y: np.ndarray = np.array([])
        self.process_audio()

    def process_audio(self):
        """ Process audio file. \n """
        # load audio files 
        channels, self.sr = librosa.load(self.file_path, sr=None, mono=False)
        self.y = librosa.to_mono(channels)
        raw = librosa.stft(self.y)
        D_harmonic, D_percussive = librosa.decompose.hpss(raw, margin=8)   
        # transform   
        transforms:dict[str, np.ndarray] = {}
        transforms['Raw'] = raw
        transforms['Harmonic'] = D_harmonic
        transforms['Percussive'] = D_percussive
        chroma_file_name = f'{self.chroma_dir}{self.name}'
        # the notes are the recording's, so they are the raw transform's alone
        midi_file_path = f'{self.midi_dir}{self.name}_r.mid'
        heard = MIDI(midi_file_path, listen(channels, self.sr, self.min_duration, ear=self.ear))
        heard.write()
        sheet = Sheet.heard(heard.music, self.name)
        sheet.write(f'{self.midi_dir}{self.name}_r.musicxml')
        Paper.sheet(sheet, self.name, f'{self.midi_dir}{self.name}_r.pdf')
        Paper.chart(heard.music, self.name, f'{self.midi_dir}{self.name}_chords.pdf')
        for transform_type, stft in transforms.items():
            # create chroma class 
            first_letter = transform_type[0].lower()
            file_path = f'{chroma_file_name}_{first_letter}.png'
            chroma:Chroma = Chroma(file_path, stft, transform_type, self.sr)  
            chroma.midi = heard if transform_type == 'Raw' else MIDI(midi_file_path, Music())
            self.chromas[transform_type] = chroma 
        # create combined chroma
        self.full_chroma_path = f'{chroma_file_name}_full.png'
        self.process_combined_chroma(self.chromas, self.full_chroma_path)

    def process_combined_chroma(self, chromas:dict[str,Chroma], full_path:str=None):
        """ Processes the combined chroma data. \n """ 
        # loop through each chroma and add to subplot 
        rp = np.max(np.abs(chromas['Raw'].unfiltered))
        fig, ax = plt.subplots(nrows=3, sharex=True, sharey=True) 
        fig.set_size_inches(8, 7)
        for i, (transform_type, chroma) in enumerate(chromas.items()):
            draw_spectrogram(chroma.unfiltered, self.sr, rp, ax[i])
            ax[i].set(title=chroma.title)
            ax[i].label_outer()
        plt.tight_layout()
        plt.savefig(full_path)
        plt.close('all')
