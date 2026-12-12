import numpy as np
import librosa.display
import matplotlib.pyplot as plt
from Modules.MIDI import MIDI

HOP: int = 512      # samples from one column of a spectrum to the next, librosa's own
COLUMNS: int = 1200 # the most that are drawn: more than a picture has pixels across

def draw_spectrogram(stft:np.ndarray, sr:float, loudest:float, ax):
    """ Draw a spectrum on `ax`, in decibels under `loudest`, no finer than a picture shows. \n """
    together = int(np.ceil(stft.shape[1] / COLUMNS))
    shown = np.maximum.reduceat(np.abs(stft), np.arange(0, stft.shape[1], together), axis=1)
    librosa.display.specshow(librosa.amplitude_to_db(shown, ref=loudest), sr=sr,
                             hop_length=HOP * together, y_axis='log', x_axis='time', ax=ax)

class Chroma():
    """ Chroma class to store the chroma properties. \n
        Properties: \n
            file_path: str, path of chroma file. \n
            midi: the chroma's midi class. \n
            plot_image: np.ndarray, image of chroma data. \n
            sr: float, sampling rate. \n
            transform_type: str, type of transform. \n
            unfiltered: np.ndarray, unfiltered chroma data. \n
    """ 
    def __init__(self, file_path:str, unfiltered:np.ndarray, transform_type:str, sr:float):
        self.file_path: str = file_path
        self.transform_type: str = transform_type
        self.unfiltered: np.ndarray = unfiltered
        self.sr: float = sr
        self.midi: MIDI = None
        self.plot_image: np.ndarray = None
        self.title = f'{transform_type} Spectogram'
        self.process_single_chroma(self.title, self.unfiltered, self.file_path) 

    def process_single_chroma(self, title:str, stft:np.ndarray, file_path:str):
        """ Processes the chroma data. \n """

        fig, ax = plt.subplots(nrows=1, sharex=True, sharey=True) 
        draw_spectrogram(stft, self.sr, np.max(np.abs(stft)), ax)
        ax.set(title=title)
        ax.label_outer()
        plt.tight_layout()
        plt.savefig(file_path)  
        plt.close('all') 
