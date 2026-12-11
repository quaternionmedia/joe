"""The recordings joe's transcription is scored on, and what is played in each.

The recordings are Musopen's, in the public domain. The scores are OpenScore's,
under CC0, from the Hauptstimme dataset, which also says when each note of a
score falls in its recording. None of it is committed: it is fetched into
`Data/Evaluation/`, which git ignores, and checked against the sums here.
"""

import csv
import hashlib
import json
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from evaluation.score import Played
from Modules.Sections import BRASS, STRINGS, WOODWINDS

FOLDER = Path(__file__).resolve().parent.parent / "Data" / "Evaluation"
SCORES = ("https://raw.githubusercontent.com/MarkGotham/Hauptstimme/"
          "9309b15c44b8e1e8c5ebce5b88173a16f72dd243/data/")
RECORDINGS = "https://archive.org/download/MusopenCollectionAsFlac/"
RECORDED_BYTES = 3_500_000  # fetched of each recording: some two and a half minutes
SAME_MOMENT = 0.03  # seconds within which two players of a pitch are one note
# Whose part it is, by a word in its name: the first that is there, so a
# contrabassoon is not a contrabass. The timpani are in no section.
PLAYERS = {"bassoon": WOODWINDS, "flute": WOODWINDS, "piccolo": WOODWINDS, "oboe": WOODWINDS, "clarinet": WOODWINDS,
           "horn": BRASS, "trumpet": BRASS, "trombone": BRASS, "tuba": BRASS,
           "viol": STRINGS, "cello": STRINGS, "bass": STRINGS}


@dataclass(frozen=True)
class Piece:
    title: str
    score: str  # the score and its alignment, under SCORES, less their endings
    recording: str  # under RECORDINGS
    column: str  # the alignment's, for that recording
    sums: dict[str, str]  # sha256 of each file, by the name it is kept under
    bar: float | None = None  # the F1 it must reach, or None for one only watched

    @property
    def folder(self) -> Path:
        return FOLDER / self.score.rsplit("/", 1)[-1]

    @property
    def audio(self) -> Path:
        return self.folder / "recording.mp3"

    def fetch(self) -> None:
        """Fetch whatever of it is not here yet."""
        for name, url in {"score.mxl": f"{SCORES}{self.score}.mxl",
                          "alignment.csv": f"{SCORES}{self.score}_alignment.csv",
                          "recording.mp3": f"{RECORDINGS}{self.recording}"}.items():
            path = self.folder / name
            if path.is_file():
                continue
            print(f"fetching {url}", flush=True)
            part = {"Range": f"bytes=0-{RECORDED_BYTES - 1}"} if name == "recording.mp3" else {}
            with urllib.request.urlopen(urllib.request.Request(url, headers=part), timeout=120) as answer:
                body = answer.read(RECORDED_BYTES)
            if hashlib.sha256(body).hexdigest() != self.sums[name]:
                raise ValueError(f"{url} is not the file its sum was taken from")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)

    def played(self, seconds: float, section: str | None = None) -> list[Played]:
        """The notes beginning in the recording's first `seconds`, all of them
        or a section's, a pitch that several players begin together counted
        once."""
        notes: list[Played] = []
        for pitch, start, end, plays in sorted((pitch, start, end, plays) for start, end, pitch, plays in self._notes()):
            if not 0 <= start < seconds or (section and plays != section):
                continue
            end = max(end, start + 0.05)
            if notes and notes[-1].pitch == pitch and start - notes[-1].start <= SAME_MOMENT:
                notes[-1] = Played(notes[-1].start, max(end, notes[-1].end), pitch, section or "")
            else:
                notes.append(Played(start, end, pitch, section or ""))
        return notes

    def _notes(self) -> list[list]:
        """Every note of the score, as [start, end, pitch, section], by the
        recording's clock. Reading a score is slow, so each is read once."""
        kept = self.folder / "played.json"
        if kept.is_file():
            return json.loads(kept.read_text(encoding="utf-8"))

        import numpy as np
        from music21 import converter

        with open(self.folder / "alignment.csv", encoding="utf-8", newline="") as lines:
            rows = [row for row in csv.DictReader(lines) if row[self.column]]
        beats = [float(row["score_qstamp"]) for row in rows]
        times = [float(row[self.column]) for row in rows]
        notes = []
        for part in converter.parse(str(self.folder / "score.mxl")).toSoundingPitch().parts:
            name = (part.partName or "").lower()
            if "triangle" in name:
                continue  # it has no pitch to find
            plays = next((section for word, section in PLAYERS.items() if word in name), "")
            for note in part.flatten().stripTies().notes:
                if note.duration.quarterLength == 0:
                    continue  # a grace note, which the alignment does not time
                span = np.interp([float(note.offset), float(note.offset + note.duration.quarterLength)],
                                 beats, times)
                notes.extend([float(span[0]), float(span[1]), pitch.midi, plays] for pitch in note.pitches)
        kept.write_text(json.dumps(notes), encoding="utf-8")
        return notes


# The pieces with a bar are the ones the transcription's weights are set on;
# the others say how it does on music it was not set on.
PIECES = [
    Piece("Brahms, Symphony 4, first movement",
          "Brahms,_Johannes/Symphony_No.4,_Op.98/1/Brahms_Op.98_1",
          "Brahms_SymphonyNo.4inEMinor/JohannesBrahms-SymphonyNo.4InEMinorOp.98-01-AllegroNonTroppo.mp3",
          "246966_tstamp",
          {"score.mxl": "d97637c4b1e9f130a49754c93e8e8fa174d9a474eab64db4978c5af8ea11cb09",
           "alignment.csv": "c02d9446fb2b3b86aec1cf77c248f9f652b9bbcb898b17cce10926df93117958",
           "recording.mp3": "104ba4d52f80de910491814903acf6a0f06611e27fae23da9f62e44f0298b9bf"},
          bar=0.5),
    Piece("Brahms, Symphony 4, third movement",
          "Brahms,_Johannes/Symphony_No.4,_Op.98/3/Brahms_Op.98_3",
          "Brahms_SymphonyNo.4inEMinor/JohannesBrahms-SymphonyNo.4InEMinorOp.98-03-AllegroGiocoso.mp3",
          "246968_tstamp",
          {"score.mxl": "bc130f8c3b9245572c96865a404c4f1c3d7c63e5c8554d8fb7a826ffe18ce889",
           "alignment.csv": "f66b285cd4744cb7a16ea1ecdf5c054077d9028ca7e837ffea0dff03e377837f",
           "recording.mp3": "f66bf96c4fb1e920c823e3304d09952fcdc023a5a882da2e6caa6b76bc76e888"},
          bar=0.5),
    Piece("Brahms, Symphony 2, finale",
          "Brahms,_Johannes/Symphony_No.2,_Op.73/4/Brahms_Op.73_4",
          "Brahms_SymphonyNo.2inDMajor/JohannesBrahms-SymphonyNo.2InDMajorOp.73-04-AllegroConSpirito.mp3",
          "246961_tstamp",
          {"score.mxl": "9cdfd35659aeaf0068efb3872e114d1d39cf4b2f7f07cdb9f234564f2b12fb5f",
           "alignment.csv": "cac79e8174542429ce9daf2d86be928935322bf2bf3218fc79c512d8f6febb89",
           "recording.mp3": "bddca37a82e4d1eeda98c9963106f0bf4baeeee5a1f927bd1bf81c1a187ca2aa"}),
    Piece("Beethoven, Symphony 3, funeral march",
          "Beethoven,_Ludwig_van/Symphony_No.3,_Op.55/2/Beethoven_Op.55_2",
          "Beethoven_SymphonyNo.3Eroica/"
          "LudwigVanBeethoven-SymphonyNo.3InEFlatMajorEroicaOp.55-02-MarciaFunebreAdagioAssai.mp3",
          "246971_tstamp",
          {"score.mxl": "35f77448c9d43e8ab5a234186ebd5dd5f9c759e87be61cc42b4604382285fb12",
           "alignment.csv": "00bc75ffaadacabb34d0af55122a876df5773f974647a6e5d64aef4368d85e2a",
           "recording.mp3": "1104f93e8a0449df15d774773f36ce844867073096becb284b1514bab32d1e84"}),
]
