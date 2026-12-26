# Joe.Modules

## Runtime Flow

`main.py` -> `Audio` -> `Transcribe` -> `MIDI` -> `Chroma` -> `utilities.save_json()`

- `main.py` analyses recordings in `Data/Audio/` -- the newest, those named on its command
  line, or every one with `--all` (`Modules.utilities.audio_files`) -- into a timestamped
  output folder.
- `Audio` loads audio and orchestrates transform-specific chroma processing.
- `Transcribe` finds the recording's notes, `Sections` the section of the orchestra that plays
  each, `Beats` where the beats fall, and the bars, phrases and passages they make, and `Key`
  the key.
- `MIDI` keeps them by pitch and writes the `.mid` file, a track to each section.
- `Sheet` writes the same as sheet music.
- `Chroma` draws each transform's spectrogram.
- `save_json()` writes run metadata and note details to a process JSON file.

## utilities

Generic helper functions used across modules (directory creation, file discovery, serialization helpers, and shared math utilities).

## Audio

`Audio` takes an audio file, gathers metadata, performs processing, and stores results on class fields.

It creates multiple `Chroma` instances for different transform types and handles combined chromagram plotting.

## Chroma

`Audio` does the analysis: the STFT of the recording, its split into harmonic and
percussive parts (HPSS), giving three transform types (Raw, Harmonic, Percussive). For
each it builds a `Chroma` and a `MIDI`. The notes are the recording's, so Raw's `MIDI`
has them and the other two have none.

`Chroma` holds a transform's spectrum and plots its spectrogram, no finer than the image
shows, so a long recording is drawn as fast as a short one. The image is written to:
- `Data/Output/<timestamp>/Chroma/`

## Transcribe

`Transcribe.listen(audio, rate)` answers with what is heard in a recording: its notes, and
its beats and key. Of each note it says when it begins and ends in seconds, its MIDI pitch,
a velocity, and its section. It is signal processing, with nothing trained,
unless [another ear](#ears) is asked for:

1. **The spectrum** has three bins to a semitone, at the pitch the players are tuned to,
   which is worked out first. The channels are summed in power, so what is out of phase
   between them, as the two sides of an orchestra are, is kept.
2. **Each pitch's level** in each frame comes from explaining that spectrum as a sum of
   harmonic series, one for each pitch from C1 to C8, a piano's top key (non-negative
   matrix factorisation). A note's overtones are so counted as that note's. How strong each
   overtone is, the recording says: a series starts as an ordinary one and is fitted to
   what is heard.
3. **A note begins** where a pitch's level rises and the evidence for it is enough. The
   evidence is a sum in decibels: how loud the pitch is in its passage, how far its
   partials stand out, how much of the sound where they are is its own, how strong its
   octave and twelfth are, how suddenly it comes, and how near it is to the middle of the
   keyboard. The note's start is where its pitch comes near its level, drawn a little
   towards where its own first partials do in the spectrum itself; a pitch struck again
   while it sounds begins no sooner than the note before it ends. The note ends when its
   level has fallen well below that. A note shorter than the shortest asked for is left
   out, but for those above C7, which die away at once.
   No note begins in the hush left when the music has stopped, far under the recording's
   loud: a quiet moment speaks for a note, and what is left of a recording would speak
   loudest of all.
4. **Each note's section** is what `Sections` makes of its tone.
5. **The beats, bars, phrases, passages and key** are what `Beats` and `Key` make of the notes.

`listen` takes a `tell` to call at each of these steps with how far through the recording
it is and the notes it has. While the pitches are heard, a stretch of the recording at a
time, those are the notes of what is heard so far, which the rest may change a little;
from the sections on they are the notes. What is told changes nothing of what is heard.

The weights of the evidence are constants, set on some of the pieces `python -m evaluation`
scores, which is what says what a change to them does ([contributing.md](contributing.md#scoring-the-transcription)).
The same recording gives the same notes each time.

One player, or a few instruments together, it hears well: most of the notes, and most of
what it writes is right. Three things are the exception. An organ's pipes sound octaves and
twelfths that are in no score. A pitch struck again within a fifth of a second, as a
pianist's hammered octaves are, or a measured tremolo, is seldom heard as struck again: of
the evaluation's song, whose right hand is all such notes, it finds most of what is sung
and of what the left hand plays, and few of those. Such a stroke shows only in the pitch's
upper partials, where the beginning of every note that shares them shows too. And a singer
is heard less surely than an instrument: while that song's piano plays alone, most of what
joe writes is right, and once the voice comes in most is not, much of it the semitone
beside a note that is sounding, or one of its partials.

Of a full orchestra it finds under half of the notes, and over half of what it writes is a
note that was played, begun when it was played. Most of the rest is a right pitch begun at
the wrong moment. Which pitches sound, and about when, it hears nearly as well as in an
octet; but an orchestra's notes swell in, and a third of those it finds it begins over a
tenth of a second from where the score has them, as often before as after. A held note it
begins again is right about as often as not, however far its level rose. It is at its
worst in slow, quiet music. It finds no pitch under C1: a piano's lowest keys, or a
contrabassoon's, it hears an octave up, or not at all.

How it scores on each piece of the evaluation is in `evaluation/baseline.json`. Those
scores flatter it: most pieces are measured against joe's own line-up of score and
recording, which leans towards what joe hears, and only some of its settings were held out
of the pieces it is scored on. [docs/contributing.md](contributing.md#how-far-the-scores-can-be-trusted)
says how far to trust each.

## Ears

`listen(..., ear="basic-pitch")` takes its notes from
[Basic Pitch](https://github.com/spotify/basic-pitch), Spotify's trained model, in place of
steps 2 and 3. The sections, beats, bars, phrases, passages and key are joe's either way, and
so is everything written from them. The model comes with its package and runs on this machine
with ONNX Runtime: nothing is downloaded, and nothing is sent. It says no notes until it has
heard the whole recording.

joe's own ear is the usual one. `joe run --ear`, `ear` of
[a piece's run](api.md#post-apipiecesnamerun) and `python -m evaluation --ear` name the other
for once, and `JOE_EAR=basic-pitch` for always.

Of the first minute of each, by the evaluation's measure of notes, where 1 is every note and no
other:

| Piece | joe | Basic Pitch |
| --- | --- | --- |
| Bach, solo violin | 0.74 | 0.79 |
| Haydn, string quartet | 0.74 | 0.69 |
| Brahms, Symphony 4, first movement | 0.47 | 0.41 |
| Brahms, Symphony 4, third movement | 0.55 | 0.37 |
| Brahms, Symphony 2, finale | 0.50 | 0.37 |
| Beethoven, Symphony 3, funeral march | 0.29 | 0.30 |

joe's settings were chosen with these pieces in view, and
[the measure leans towards it](contributing.md#how-far-the-scores-can-be-trusted) on the first
two. The evaluation's other eight, a singer, a piano, a flute and an organ among them, are yet
to be scored by Basic Pitch.

## Sections

`Sections.sections(notes, spectrum)` answers with who plays each note: the strings, the
woodwinds or the brass. It is a rule, not an ear for instruments:

- **woodwinds** where a note's upper partials are weak, the more readily the higher it is,
  or where a low note's fundamental is;
- **brass** where the orchestra is near its loudest, several notes sound, and the note is
  bright and in the middle of the keyboard;
- **strings** otherwise, the timpani's notes among them.

Notes near each other in time and pitch are judged together, so a line keeps to one track.
Where only a few notes sound at once, a few players are playing, and all of them are of one
kind: the strings, unless they sound much more like another.

About two thirds of the notes the pipeline gets right go to a section that plays them. It
is readiest to hear the woodwinds, and misses most brass that is not loud. It does not know one
woodwind from another, a pitch two sections play together goes to one of them, and it has
no section for a keyboard: a piano alone, or an organ, is the strings' or the woodwinds'.

## Beats

`Beats.find_beats(notes, spectrum)` answers with the music's pulse at every scale, each
one's own among those of the one before: the parts a beat divides in, when each beat falls,
its place in its bar and how many beats a bar has, the bars that begin a phrase, and the
phrases that begin a passage. `Beats.scales()` says when each of them falls, in seconds, and
`Beats.marks()` names the phrases.

1. **A beat is heard** where new sound begins, notes begin, long ones the more, and the
   harmony changes.
2. **The beats** are the run of them that hears the most of that, at a tempo that changes
   little from each to the next. They are the music's quick pulse, a fifth of a second to
   a little over a half and a third of a second sooner than either, which is what a
   recording holds to most closely: where a score counts slower, its beat is two or three
   of joe's. A pulse under a quarter of a second is too quick to be a beat. It is a part
   of one, and the beats are every second or third of them, chosen as a bar's first beat is.
3. **Bars begin**, of two, three or four beats, where the harmony changes most, new sound
   and long notes begin, the bass does, and it is louder than about it.
4. **A beat divides** in three where it is three such parts, or where notes begin at its
   thirds; in two where they begin at its half; and not at all where few begin anywhere
   but on it, which is also what is said where the notes are found too poorly to tell.
5. **A phrase begins** at the bar where what is heard for a few seconds after is unlike what
   was heard for a few seconds before, in its harmony, in where the sound lies from low to
   high, and in how loud it is, and where the music had come to rest: nothing new begun
   just before, and the sound died away. Phrases are about eight seconds long, and the
   better marked a bar is, the further from that a phrase may be.
6. **A passage begins** at the phrase where the harmony, where the sound lies and the
   loudness of the long stretch after are well unlike those of the long stretch before. A
   passage is no shorter than a few phrases, and as long as the music stays alike.

A phrase's mark is its passage's letter and which of its phrases it is, as a conductor's
score is lettered: `A`, `A2`, `A3`, `B`.

Most music it counts as a listener tapping quickly would: where a score counts slowly it
hears two beats for each one written, and a bar of its four may be half of the score's.
Bars are harder. Where the bass or the harmony marks them, as in a solo dance, a string
quartet, a wind quintet or the opening of a symphony, most begin where the score's do. In
other music about as many begin on the wrong beat as on the right one, or a bar is twice
as long as the score's or half, which a listener could not say either. In a free tempo, as
an organ's toccata has, or a slow orchestral movement, it cannot be relied on for either.

Phrases and passages are a first hearing of the music's form, and are to be read as that.
Of an orchestra's music, joe's phrases begin where a part takes up a theme more often than
its bars do, which is all that is measured of them: against the themes a few scores letter.
Its passages are not measured against anything. A phrase can only begin where joe begins a
bar, so where its bars are wrong its phrases are.

## Key

`Key.find_key(notes)` answers with the key signature, and whether the key is minor, by how
long each pitch class sounds. It is one key for the whole recording.

## MIDI

`MIDI` keeps the notes by pitch, as `Note` objects for `save_json()`, and writes them to:
- `Data/Output/<timestamp>/MIDI/<recording>_r.mid`

A note is at the moment it was heard, to the millisecond, and the ticks count the beats: the
tempo changes at each, so the bars and beats of whatever opens the file are the music's. Its
first track has the tempos, the time signature and the key, and a marker where each phrase
begins, named by its mark, so a sequencer can go to `B` or to `A3`. A beat is a quarter
note, or a dotted one where beats divide in three; with no beats to be heard, it is half a
second.

The file holds a track for each section that plays, named for it (`strings`, `woodwinds`,
`brass`), on a channel and with a General MIDI instrument of its own: strings that stay in
a violin's range are a violin, and woodwinds in a flute's are a flute.

## Sheet

`Sheet.heard(music)` is what joe hears as sheet music, and the pipeline writes it beside the
`.mid`, as MusicXML:
- `Data/Output/<timestamp>/MIDI/<recording>_r.musicxml`

It is on the bars joe hears, in the key it hears: a stave above middle C and one below for
each section that plays. Each note is moved to the nearest place its beat divides into, so
the sheet can be read, where the `.mid` keeps each note's own moment. Over the top stave,
a passage's first bar has its letter as a rehearsal mark, and a phrase's first bar its mark.

`Sheet.written(score, ...)` is a score the recording is of, as far as the recording goes. Either
can colour the notes the other does not have. Both say when in the recording each of their
bars begins, and joe's which of its bars begin a phrase or a passage.

## Chords

`Chords.find_chords(notes, seconds, places)` is the chords a recording goes through, each on
the beat it begins: major and minor, with their sevenths, and diminished. It reads joe's notes
and not the sound: how much of each beat each pitch class sounds, and which is in the bass. A
change of chord costs something, and less on the first beat of a bar, so a passing note
seldom makes one.

Measured against the chords people wrote for scores of the When in Rome corpus, the scores
performed by `Sound` on a piano and heard by joe, it has the root and the triad on some six
beats in ten: seven in ten on the seven pieces its settings were set on, and under six on
seven others. Of the scores' own notes it has little more, so most of what is wrong is the
chord finder's and not the ear's. No recording of players has been measured. The chart is a
first draft for a person to correct.

## Paper

`Paper.sheet` writes a `Sheet` as a PDF, engraved by Verovio, and `Paper.chart` writes the
chords joe hears as another: four bars to a line, a chord on the beat it begins and a stroke
for each beat it goes on through, and said again where a line begins. The two number their bars
and letter their passages alike, so either finds its place in the other.

They are for reading where there is no joe: a sheet music reader such as
[Sheetopia](https://github.com/juho05/sheetopia), which opens PDFs alone. Typst sets the
pages, given what they say as data, so a title's own characters are never taken for markup.

## Written

`Written.read(path)` reads a score, MusicXML or a `.mid`, at the pitch it sounds, and
`Written.by_clock` answers with its notes by a recording's clock: as they are played, so
a note written with a slash or two through its stem, to be struck again and again, is
each of its strokes. Three slashes are a shimmer, and one note.

## Lineup

`Lineup.line_up(score, recording)` answers with when each moment of a score falls in a
recording of it. It is told nothing: how fast the music is played, whether in the score's
key or another, and whether with its repeats, are whichever of those it tries fits best. It
does not follow a recording that leaves bars out, or one whose score is a `.mid` that says
nothing of the repeats it takes.

`alike` is whether the score is of that recording at all, judged by how well the two fit.
Of a recording a few seconds long, it cannot be relied on.

## Pieces

A piece is a recording beside what joe hears in it, and beside its score when there is
one: a folder of `Data/Pieces/`, which git ignores, or of the folder `JOE_PIECES_DIR`
names. `Pieces.run` writes, into it:

| File | What it is |
| --- | --- |
| `recording.mp3`, `joe.mp3` | The recording, and joe's `.mid` of it as `Sound.performed` plays it, as loud as each other |
| `joe.mid`, `joe.musicxml` | What joe hears, and its sheet music, as any run of the pipeline writes them |
| `joe.pdf`, `chords.pdf` | That sheet music, and joe's chord chart, [on paper](#paper) |
| `score.musicxml` | The score, as far as what was listened to goes, as the recording plays it |
| `piece.json` | What the piece is, when each beat, bar, phrase and passage begins, and how many of its notes joe has |

While it runs it keeps `so-far.json` there too: the step it is at and the notes it has,
which [the API](api.md#get-apipiecesnameso-far) says to a page that shows them as they
come. joe listens before it reads the score, which is the slower of the two, so the
notes are there to see within seconds; the file is gone when the run is over.

Pieces are added, run and removed [by the API](api.md#get-apipieces), which Leo's
Scores page (`/scores/`) does by hand, reaching it at `/compared`; `uv run python -m Modules.Pieces Data/Pieces/<piece>` runs one
too. The first minute is listened to, or three, or all of it, up to half an hour. joe
judges which section plays each note unless it is said that a piano, an organ or one of
the sections plays them all. The same recording and score come to the same each time.

A run takes some 20 seconds and a gigabyte of memory for a minute of music, and four
minutes and two and a half gigabytes for half an hour.
`JOE_PIECES_AT_ONCE` says how many run at once: one by default. A piece asked for is
marked `asked` in its `piece.json` until its run is over, so what joe was stopped before
running is run when it starts again. However many pieces there are, `Pieces.looked`
reads a `piece.json` again only when it has changed, and looks at the folder once a
second at most, however many ask.

## Scoring

`Scoring` counts notes against notes, and beats against beats, and reads both from a `.mid`.

## Note

`Note` is a lightweight data container for note identity, pitch, and timing segments used during MIDI serialization.

## Voice

`Modules/Voice.py` records from an input device and transcribes with whisper;
the `/api/voice/*` routes and `joe voice` use it. Recording happens on the
machine `joe backend` runs on. The routes' behaviour is in [api.md](api.md);
this is how the module chooses, opens and reads a device.

- **A device is chosen by index or by a fragment of its name.** A fragment
  matching several devices is refused rather than guessed. The same
  microphone can be listed once per host API under a byte-identical name, so
  every listing carries the host API, and the saved choice
  (`Data/voice-device.json`) keeps the name and host API beside the index,
  because PortAudio renumbers devices when one is plugged in or out. With no
  device given, a recording takes `JOE_INPUT_DEVICE`, then the microphone
  `joe voice setup` saved, then the backend's default, which is not always a
  microphone.
- **`joe voice setup` chooses by listening.** It records briefly from every
  input while a person talks (`input_level`), ranks microphones by the
  loudest of their entries and each microphone's entries by host API
  (`HOSTAPI_PREFERENCE`; WDM-KS last, since it bypasses the system mixer and
  reads loudest), and saves the first that records a test sentence.
- **A device opens on its own terms.** It is opened at its native sample rate
  and channel count, and the audio is downmixed and resampled to 16 kHz mono
  afterwards: many devices refuse to open at 16 kHz.
- **Samples no microphone produced are refused.** Some inputs open without
  error and return uninitialised memory -- values far outside [-1, 1], or
  NaN -- which a level meter would read as the loudest device; those raise
  `NoMicrophoneError`. A stream that delivers no block for `STALL_SECONDS`
  is abandoned the same way.
- **Blocks arrive through a stream callback.** The WDM-KS host API does not
  implement blocking reads, and `sd.rec`, which the level sweep records
  with, is callback-driven; the endpointed recorder reads blocks the same
  way, so it records from any device the sweep heard.
- **An endpointed take ends on the speaker's pause.** Speech must be
  sustained to start a take, judged against a floor that tracks the room,
  and `silence_after` of quiet after it (the route's `silence_ms`) ends the
  take. A take opened over a question (`Modules.Watch`) judges speech
  against the question's own echo instead, learned once over the watch's
  first `ECHO_SECONDS` and then held, because a tracked level would climb
  ahead of a voice rising into its first word.

The other voice modules, each documented through the routes that use it in
[api.md](api.md):

| Module | Holds |
| --- | --- |
| `Transcript` | A take's segments, transcribed as they arrive and struck on request, and every segment kept as a datapoint |
| `Watch` | A take opened while a question is still being asked |
| `Control` | An answer given by key, and a held key |
| `Conversation` | The exchange's live states and the microphone's level |
| `History` | The whole transcript, read back from the datapoints |
| `Cue` | The tones that let a turn be followed by ear |
| `Vocabulary` | joe's own spoken phrases, declared in `vocabulary.toml` |

## Final Artifacts

Each run of `main.py` writes, under `Data/Output/<timestamp>/`:
- `MIDI/<name>_r.mid` and `MIDI/<name>_r.musicxml`, what joe heard in each recording, as
  a `.mid` and as sheet music, `MIDI/<name>_r.pdf`, that sheet music to read from, and
  `MIDI/<name>_chords.pdf`, its chord chart
- `Chroma/`, each transform's spectrogram
- `Process_Data_<timestamp>.json`, from `utilities.save_json()`: the run's metadata and
  each note, which the page's Results window loads

## Access (who may ask for what)

joe has no authentication; `Access` stands in for it ([security.md](security.md)):

- **Capabilities.** Every route of `api.py` but the health check and the
  vocabulary belongs to `media`, `microphone`, `transcripts` or `library`,
  turned on by `JOE_ALLOW_<NAME>`. A fresh joe has `media` alone; a route
  whose capability is off answers 403 naming its setting. `banner` is what
  the server prints as it starts, warning for each one on; `problems` stops
  it starting on a setting it cannot read.
- **The guard.** `Guard`, the API's outermost middleware, refuses a `Host`
  joe does not answer to (DNS rebinding), a state-changing request from
  another site's page (`Origin`), and anything a browser marks cross-site
  except a followed link. It announces each address beyond loopback it
  answers. `PageCORS` lets the pages joe takes requests from read the
  answers.

## Media and Analysis (the video pipeline's audio engine)

Beside the pipeline above, two modules answer a video editor over `/api/media`
([media.md](media.md)):

`api.py /api/media` -> `Media.extract` (ffmpeg) -> `MediaStore` -> `Media.transcribe` (whisper) | `Analysis.analyze` (librosa, ffmpeg)

- `Media` decodes an upload's first audio stream once with ffmpeg into three
  WAVs -- the sound at its own rate and channels, 16 kHz mono for whisper,
  22050 Hz mono for librosa -- and keeps them in a private directory under
  `Data/Media/` named by a random id (`MediaStore`), until `JOE_MEDIA_TTL`
  seconds after their last use. It transcribes with segment and word times on
  its own whisper model (`MediaSpeech`), loaded through `Voice._load_model`
  but never shared with the voice loop.
- `Analysis` measures tempo, beats and onsets (librosa's beat tracker and onset
  detector), RMS and peak level and integrated LUFS (ffmpeg's `ebur128`),
  silent spans and a waveform's peaks. It reads a block at a time, so an hour
  of sound is never held whole, and gives the results librosa gives on the
  whole signal.
