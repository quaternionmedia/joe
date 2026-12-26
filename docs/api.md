# Joe API Reference

The Joe FastAPI server (`api.py`) provides endpoints for pipeline results, audio capture,
the audio library, and speech analysis. The media API a video editor uses for captions and
analysis, under `/api/media`, has its own page: [media.md](media.md).

**Base URL (local dev):** `http://localhost:8000`

The Vite dev server proxies `/api/*` to this address, so the browser can call all endpoints
directly when both servers are running via `joe dev`. The same server serves the page at
[`/joe/`](#the-page), where the endpoints need no proxy.

> **joe has no authentication.** Whatever reaches its port can use every route that is
> on: run it on loopback, on one machine you trust. [security.md](security.md) is the
> threat model.

## Capabilities

Every route but the health check, the vocabulary and FastAPI's own `/openapi.json`,
`/docs` and `/redoc`, and the page, belongs to a **capability**, named under its heading below. A
route whose capability is off answers `403`, with a `detail` naming the setting that
turns it on, before judging anything it was asked:

```json
{"detail": "the audio library is off on this joe: JOE_ALLOW_LIBRARY=1 turns it on, for whatever can reach this port -- joe has no authentication (docs/security.md)"}
```

| Capability | Setting | In a fresh joe | Routes |
| --- | --- | --- | --- |
| `media` | `JOE_ALLOW_MEDIA` | on | `/api/media/*` ([media.md](media.md)) |
| `microphone` | `JOE_ALLOW_MICROPHONE` | off | `/api/capture/*`, `/api/voice/devices`, `listen`, `watch`, `unwatch`, `level`, `answer`, `hold`, `strike`, `control`, and `POST /api/voice/conversation`; `/v1/*` ([the page](#the-page)) |
| `transcripts` | `JOE_ALLOW_TRANSCRIPTS` | off | `GET /api/voice/conversation`, `/conversation/state`, `/history`, `/transcript`, `/takes/{take}/audio` |
| `library` | `JOE_ALLOW_LIBRARY` | off | `/api/audio/*`, `/api/voice/transcribe`, `/api/run`, `/api/run/{filename}`, `/api/results/latest`, `/api/pieces/*` |
| `family` | `JOE_ALLOW_FAMILY` | off | `/family/*` ([the performing family](#the-performing-family)) |

Set them in the API's environment, or start it with `uv run joe backend --allow
microphone` (`--allow all` for every one); `uv run joe dev` turns every one on unless
`--allow` names fewer. The server lists what is on as it starts, warning for each.

## Refused before routing

Whatever is on, joe refuses what a page on another site can make a browser send
([security.md](security.md#requests-from-a-browser)):

| Status | When |
| --- | --- |
| `400` | The `Host` is not `localhost`, a `*.localhost` name, an IP address, `host.docker.internal`, or a name in `JOE_ALLOWED_HOSTS` |
| `403` | A POST or DELETE whose `Origin` is not the page joe served, its dev page on port 3000, or one in `JOE_ALLOWED_ORIGINS`; or anything marked `Sec-Fetch-Site: cross-site` but following a link |
| `415` | A body sent to `answer`, `hold`, `strike` or `POST /api/voice/conversation` whose `Content-Type` is not `application/json` |

A page in `JOE_ALLOWED_ORIGINS` may `GET` and `POST` and read the answers; the browser's
preflight of its `DELETE` is refused ([security.md](security.md#requests-from-a-browser)).

curl, vox and alfred send none of those headers, and reach joe at names it answers to.

---

## Endpoints

### `GET /api/health`

Returns `200 OK` when the server is up, with which capabilities are on. Always served. joe's
page reads it once to grey what is off.

**Response**

```json
{ "status": "ok", "allowed": { "media": true, "microphone": false, "transcripts": false, "library": false, "family": false } }
```

**curl**

```bash
curl http://localhost:8000/api/health
```

---

### `GET /api/results/latest`

**Capability:** `library`.

Returns the content of the most recently written `Process_Data_*.json` file from
`Data/Output/`, sorted by file modification time.

**Response** — `200 OK`

The full `Process_Data` JSON object (same schema as the file on disk). See
[modules.md](modules.md) for the field reference.

**Errors**

| Status | Reason |
| --- | --- |
| `404` | No `Data/Output/` directory, or no JSON files found yet |

**curl**

```bash
curl http://localhost:8000/api/results/latest
```

**Troubleshooting**

- Got `404`? Make sure you've run `joe run` (or `python main.py`) at least once and that
  `Data/Audio/` contains at least one audio file.
- Got `connection refused`? The API server isn't running — start it with `joe backend` or
  `joe dev`.

---

### `POST /api/run`

**Capability:** `library`.

Runs the pipeline, `python main.py`, on recordings in `Data/Audio/` and returns its
output: the newest, unless `files` names others or `all` asks for every one. Blocks
until the pipeline completes, which takes minutes for a long recording, and stops it
after half an hour.

**Query params**

| Name | Type | Default | Description |
| --- | --- | --- | --- |
| `files` | str, repeated | — | recordings in `Data/Audio/`, by file name, analysed in the order named |
| `all` | bool | `false` | every recording in `Data/Audio/`, by name |

A name that is not a recording in `Data/Audio/` -- absent, not audio, or not a bare
file name -- is a `404`, and naming `files` with `all=true` a `400`, before anything
runs.

**Response** — `200 OK`

```json
{
  "returncode": 0,
  "stdout": "...",
  "stderr": ""
}
```

A non-zero `returncode` means the pipeline failed. Check `stderr` for the Python traceback.

**curl**

```bash
curl -X POST http://localhost:8000/api/run                                  # the newest
curl -X POST "http://localhost:8000/api/run?files=a.wav&files=b.wav"        # those two
curl -X POST "http://localhost:8000/api/run?all=true"                       # every one
```

---

### `POST /api/run/{filename}`

**Capability:** `library`.

Run the pipeline on one file in `Data/Audio/`, named to `main.py`.

**Path parameter**

| Parameter | Description |
| --- | --- |
| `filename` | Name of an audio file in `Data/Audio/` (e.g. `capture_20240101_120000.wav`) |

**Response** — `200 OK` — same shape as `POST /api/run`

| Status | Reason |
| --- | --- |
| `404` | File not found in `Data/Audio/`, or `filename` is not a bare name (contains a path separator, `..` or a NUL byte, or ends in a dot or space) |
| `200` + `returncode: 1` | Unsupported format — check `stderr` for details |
| `200` + `returncode: -1` | Subprocess failed to start or communicate, or was stopped after half an hour — check `stderr` |
| `200` + `returncode != 0` | Pipeline crashed — check `stderr` for Python traceback |

Supported pipeline formats: `.wav`, `.webm`, `.mp3`, `.ogg`, `.flac`. WebM decoding requires **ffmpeg** to be installed and on `PATH` (librosa uses it via audioread). WAV, MP3, OGG, and FLAC work without ffmpeg.

**curl**

```bash
curl -X POST http://localhost:8000/api/run/capture_20240101_120000.wav
```

---

### `POST /api/capture/start`

**Capability:** `microphone`.

Start recording from the default system audio input via sounddevice. The WAV file is written
live to `Data/Audio/`.

**Response** — `200 OK`

```json
{ "status": "recording", "filename": "capture_20240101_120000.wav" }
```

**Errors**

| Status | Reason |
| --- | --- |
| `400` | Already recording |

**curl**

```bash
curl -X POST http://localhost:8000/api/capture/start
```

---

### `POST /api/capture/stop`

**Capability:** `microphone`.

Stop the active backend recording and flush the WAV file to disk.

**Response** — `200 OK`

```json
{ "status": "stopped", "filename": "capture_20240101_120000.wav" }
```

**Errors**

| Status | Reason |
| --- | --- |
| `400` | Not currently recording |

**curl**

```bash
curl -X POST http://localhost:8000/api/capture/stop
```

---

### `POST /api/audio/upload`

**Capability:** `library`.

Accept a raw audio blob from the browser (recorded via `MediaRecorder`) and save it to
`Data/Audio/`. Content-Type determines the file extension: `.wav`, `.webm`, `.mp3`, `.ogg`
or `.flac`. The name carries the time to the microsecond, so two uploads never share one.

The headers are judged before the body is read: `415` for a `Content-Type` other than
`audio/wav`, `audio/wave`, `audio/webm`, `audio/mpeg`, `audio/ogg` or `audio/flac`, then
`413` for a declared `Content-Length` over 100 MB. The body is written as it arrives under
`Data/Audio/.incoming/`, which no route reaches; it is refused (`413`) the moment it passes
100 MB, and moved into the library only when whole.

**Request body** — raw audio bytes

**Headers**

```http
Content-Type: audio/wav or audio/wave  ->  saves as capture_<timestamp>.wav
Content-Type: audio/webm               ->  saves as capture_<timestamp>.webm
Content-Type: audio/mpeg               ->  saves as capture_<timestamp>.mp3
Content-Type: audio/ogg                ->  saves as capture_<timestamp>.ogg
Content-Type: audio/flac               ->  saves as capture_<timestamp>.flac
```

**Response** — `200 OK`

```json
{ "filename": "capture_20240101_120000_123456.webm" }
```

**curl**

```bash
curl -X POST http://localhost:8000/api/audio/upload \
  -H "Content-Type: audio/webm" \
  --data-binary @recording.webm
```

---

### `GET /api/audio/files`

**Capability:** `library`.

List all audio files in `Data/Audio/`, sorted by modification time (newest first).

**Response** — `200 OK`

```json
[
  { "name": "capture_20240101_120000.wav", "size": 2097152, "mtime": 1704067200.0 },
  { "name": "capture_20231231_235900.webm", "size": 512000, "mtime": 1704067140.0 }
]
```

Supported extensions: `.wav`, `.webm`, `.mp3`, `.ogg`, `.flac`

**curl**

```bash
curl http://localhost:8000/api/audio/files
```

---

### `GET /api/audio/{filename}`

**Capability:** `library`.

Serve an audio file from `Data/Audio/` for browser playback. Returns the file with the
appropriate `Content-Type` for the browser's `<audio>` element.

**Path parameter**

| Parameter | Description |
| --- | --- |
| `filename` | Name of a file in `Data/Audio/` |

**Errors**

| Status | Reason |
| --- | --- |
| `404` | File not found in `Data/Audio/`, or `filename` is not a bare name (contains a path separator, `..` or a NUL byte, or ends in a dot or space) |

**curl**

```bash
curl -o recording.wav http://localhost:8000/api/audio/capture_20240101_120000.wav
```

---

### `GET /api/pieces`

**Capability:** `library`.

Pieces: recordings beside what joe hears in them, and beside their scores
([modules.md](modules.md#pieces)). Leo's Scores page is made of these routes, which
Leo's development server passes on from its own `/compared`.

Every piece, without what only the piece itself has: when each of its beats, bars,
phrases and passages begins, which [`GET /api/pieces/{name}`](#get-apipiecesname) has. The list is said again only
when it has changed: it has an `ETag`, and `If-None-Match` with that tag is answered
`304` with no body, so a page may look as often as it likes. It is gzipped for a caller
that takes that.

**Response** -- `200 OK`

```json
{
  "players": ["", "piano", "organ", "strings", "woodwinds", "brass"],
  "lengths": [60, 180, 0],
  "recordings": [".wav", ".mp3", ".ogg", ".oga", ".flac"],
  "scores": [".mxl", ".musicxml", ".xml", ".mid", ".midi"],
  "ears": ["joe", "basic-pitch"],
  "pieces": [
    {
      "name": "clair-de-lune-1", "title": "Clair de lune", "size": "added", "place": 14,
      "players": "piano", "seconds": 60, "state": "", "lasts": 60.0,
      "recording": "clair-de-lune-1/recording.mp3", "score": "clair-de-lune-1/score.musicxml",
      "joe": { "audio": "clair-de-lune-1/joe.mp3", "midi": "clair-de-lune-1/joe.mid",
               "score": "clair-de-lune-1/joe.musicxml",
               "pdf": "clair-de-lune-1/joe.pdf", "chords": "clair-de-lune-1/chords.pdf" },
      "alike": true, "notes": { "f1": 0.79, "precision": 0.86, "recall": 0.73 }, "sounding": 0.81
    }
  ]
}
```

| Key | Meaning |
| --- | --- |
| `state` | `"waiting"` or `"running"`, or `""` for neither |
| `asked` | When it was asked to run, while it waits or runs, in nanoseconds since 1970 |
| `problem` | Why the last run came to nothing; absent when it did not |
| `joe`, `recording`, `lasts` | What came of a run, as paths under `/api/pieces/`, and the seconds listened to; absent until there is one |
| `joe.pdf`, `joe.chords` | joe's sheet music and chord chart as PDFs; absent from a piece run before joe wrote them |
| `score`, `notes`, `sounding` | Of a piece with a score alone: how many of its notes joe has |
| `alike` | `false` when the score does not look to be of the recording |
| `size` | `"added"`, or the size of ensemble of one of the evaluation's, which these routes neither run nor remove |

### `GET /api/pieces/{name}`

**Capability:** `library`.

All that is said of a piece, as the list says it, with when each of its bars begins:
`joe.bars` of joe's, and `bars` of the score's, with how many of its notes each has and
how many of those joe has. `404` for a piece there is not.

```json
{
  "name": "clair-de-lune-1", "state": "",
  "joe": {
    "midi": "clair-de-lune-1/joe.mid",
    "parts": 2, "beats": [0.41, 0.86],
    "bars": [{ "number": 1, "second": 0.41 }],
    "phrases": [{ "name": "A", "bar": 1, "second": 0.41 }, { "name": "A2", "bar": 5, "second": 7.6 }],
    "passages": [{ "name": "A", "bar": 1, "second": 0.41 }]
  },
  "bars": [{ "number": 1, "second": 0.41, "due": 9, "found": 10, "right": 8 }]
}
```

What joe hears of the music's pulse is under `joe`, at each scale
([modules.md](modules.md#beats)), each one's own among those of the one before:

| Field | Meaning |
| --- | --- |
| `parts` | How many parts a beat divides in: `2`, `3`, or `1` where none is heard |
| `beats` | The seconds its beats fall at |
| `bars` | Each bar it begins, by its number on joe's sheet and the second |
| `phrases` | Each phrase, by its mark, the bar it begins at and the second: a passage's letter, then which of its phrases it is |
| `passages` | Those of the phrases that begin a passage |

### `GET /api/pieces/{name}/so-far`

**Capability:** `library`.

What joe has of a piece while it listens to it, for a page that shows the notes as they
are found. It is said again only when it has changed, as the list is. `204` while joe
listens and has nothing to say yet, and `404` for a piece it is not listening to.

```json
{
  "step": "pitches", "through": 95.1, "of": 180.0, "settled": false,
  "notes": [[0.41, 0.93, 60, 84, ""]], "bars": [], "phrases": [], "passages": []
}
```

| Field | Meaning |
| --- | --- |
| `step` | What joe is doing: `recording`, `spectrum`, `pitches`, `sections`, `beats`, `score`, `sound` or `sheet`, in that order; `score` only of a piece with one |
| `through`, `of` | The seconds of the recording whose notes it has, and how many it listens to |
| `notes` | Each as `[start, end, pitch, velocity, section]`, in seconds and as a MIDI pitch; the section is `""` until joe has told who plays |
| `settled` | `false` while the pitches are heard: the notes are those of what is heard so far, and the rest of the recording may change a few. `true` once they are the notes its `.mid` has |
| `bars` | The seconds joe's bars begin at, once it has counted them |
| `phrases`, `passages` | The seconds its phrases and its passages begin at, said when the bars are |

### `POST /api/pieces`

**Capability:** `library`.

Makes a piece of a recording, the request's raw body. `title` is what it is called, and
`file` the recording's file name, whose suffix says its kind. `201` with the piece's
`name`; `415` for a kind joe does not take, `413` over 1 GiB, `422` with no title, and
`507` when joe's disk has less than 2 GiB left.

```bash
curl --data-binary @take.mp3 "http://localhost:8000/api/pieces?title=Clair%20de%20lune&file=take.mp3"
```

### `POST /api/pieces/{name}/score`

**Capability:** `library`.

Gives a piece its score, the raw body, in place of any it has; `file` is its file name.
`409` while the piece is being run, or for one of the evaluation's, asked as the request
comes and again once the whole score has; `404` for a piece removed meanwhile. `507`
when joe's disk has less than 2 GiB left.

### `POST /api/pieces/{name}/run`

**Capability:** `library`.

Has joe listen to a piece, once those asked for before it are done: `202` with its
`state`. `seconds` is how much of it (one of `lengths`; `0` is all, up to half an hour)
and `players` who is said to play it (one of `players`; `""` leaves joe to judge each
note's section). `ear` is whose notes they are, one of `ears`: `joe` or `basic-pitch`, or
`JOE_EAR`'s for `""`. `GET /api/pieces` says when it is done, and
[`so-far`](#get-apipiecesnameso-far) what joe has meanwhile. As many run at once as
`JOE_PIECES_AT_ONCE` says, one by default, and those asked for and not run when joe
stops are run when it starts again.

### `DELETE /api/pieces/{name}`

**Capability:** `library`.

Removes a piece that was added, with its recording and its score: `204`.

### `GET /api/pieces/{name}/{file}`

**Capability:** `library`.

What came of a piece: `recording.mp3`, `joe.mp3`, `joe.mid`, `joe.musicxml`,
`score.musicxml`, `joe.pdf`, joe's sheet music, or `chords.pdf`, its chord chart.

---

### `GET /api/voice/devices`

**Capability:** `microphone`.

Lists the audio input devices *the server's machine* can see, and which one
is default. Query this before relying on `/api/voice/listen` — recording
happens wherever `joe backend` is running, not wherever the caller is, so
"is there a microphone" is a question about that machine.

**Response** — `200 OK`

```json
{
  "devices": [
    { "index": 1, "name": "USB Microphone", "channels": 2, "default": true,
      "hostapi": "Windows WASAPI" }
  ],
  "microphone_available": true
}
```

An empty `devices` list (and `microphone_available: false`) means the server
has no usable input device, or its audio backend itself couldn't be reached
— both report the same way rather than one of them crashing.

**curl**

```bash
curl http://localhost:8000/api/voice/devices
```

---

### `POST /api/voice/transcribe`

**Capability:** `library`.

Transcribes an audio file already present under `Data/Voice/` or `Data/Audio/` using
whisper. `filename` is a name relative to one of those two directories — paths that
resolve outside them are rejected. `Data/Voice/` is looked in first, so a name in both
is the voice folder's file: the one a voice tool such as `vox loop` wrote.

**Query params**

| Name | Type | Default | Description |
| --- | --- | --- | --- |
| `filename` | str | — | required; filename under `Data/Audio/` or `Data/Voice/` |

**Response** — `200 OK`

```json
{ "text": "...", "segments": [...], "language": "en" }
```

**Errors**

| Status | Reason |
| --- | --- |
| `404` | No such file under `Data/Audio/` or `Data/Voice/` |

**curl**

```bash
curl -X POST "http://localhost:8000/api/voice/transcribe?filename=clip.wav"
```

---

### `POST /api/voice/listen`

**Capability:** `microphone`.

Records `duration` seconds (default `5.0`, max `60`) from an input device,
writes it to `Data/Voice/`, and transcribes the result.

The device is opened at *its* native sample rate and channel count, and the
audio is downmixed and resampled to 16 kHz mono afterwards: many devices
refuse to open at 16 kHz (WASAPI answers "Invalid sample rate").
[modules.md](modules.md#voice) says how a device is chosen, opened and read.

**Query params**

| Name | Type | Default | Description |
| --- | --- | --- | --- |
| `duration` | float | `5.0` | the most seconds to record, `0 < duration <= 60` |
| `until_silence` | bool | `true` | stop when the speaker stops: sustained speech starts the take and `silence_ms` of quiet after it ends it. `false` records the whole `duration` |
| `silence_ms` | int | `800` | trailing quiet that ends an endpointed take, `100..5000` |
| `device` | string | *see below* | an input index, or a fragment of a device name. A fragment matching several devices is a `503` rather than a guess. Omitted: `JOE_INPUT_DEVICE` if set, else the microphone `joe voice setup` saved, else the backend default. |
| `hint` | string | none | the words a short answer is expected to be, comma-separated (`approve, hold`), handed to the transcriber as its prompt. It biases and never constrains: what was heard is what comes back. At most 500 characters |

A take is transcribed as English (`JOE_LANGUAGE` names another; `auto`
detects), as one utterance, and, when it is short, with a beam search: a
one-word answer gives whisper's language detection nothing to go on and a
greedy first guess nothing to recover from. The expected words matter most
where the first syllable was clipped. A prompt that is echoed back on unclear
audio names every option, which a dialog reads as no match and asks again.

**Response** — `200 OK`

```json
{ "text": "...", "segments": [...], "language": "en", "audio_path": "C:\\...\\Data\\Voice\\capture_...wav", "speech_detected": true }
```

`audio_path` is the take's recording, the absolute path of a file under `Data/Voice/`.

`confidence` says how sure the transcriber was, from 0 to 1: the lowest of its
segments' mean token probabilities (whisper's `exp(avg_logprob)`), struck
segments left out, `1.0` for an answer given by key, and `null` when nothing
was weighed. A dialog can skip asking for confirmation above a threshold of its
own.

`speech_detected` is `true` or `false` for an endpointed take and `null` for a
fixed one. When the endpointer heard no speech, the transcriber is not run and
`text` is empty -- no speech is a known answer, which a caller can report as
"heard nothing" rather than as a failed transcription.

**Errors**

| Status | Reason |
| --- | --- |
| `400` | `duration` outside `0 < duration <= 60`, `silence_ms` outside `100..5000`, or a `hint` over 500 characters |
| `503` | No microphone available, no device matching `device`, several devices matching it, or a device that opened and returned samples outside `[-1, 1]` |

**curl**

```bash
curl -X POST "http://localhost:8000/api/voice/listen?duration=5"
curl -X POST "http://localhost:8000/api/voice/listen?duration=5&device=USB"
```

---

### `POST /api/voice/level`

**Capability:** `microphone`.

How loud one input device is right now. Records briefly and keeps nothing.

This is the route for choosing between devices whose names do not
distinguish them — the same microphone appears once per host API under the
same name, and no listing says which one a voice actually arrives on. Speak,
and read the peaks.

**Query params**

| Name | Type | Default | Description |
| --- | --- | --- | --- |
| `duration` | float | `1.0` | seconds to record, `0 < duration <= 10` |
| `device` | string | *the backend default* | as for `/api/voice/listen` |

**Response** — `200 OK`

```json
{ "device": 12, "name": "USB Microphone", "peak": 0.0812, "rms": 0.0091, "silent": false }
```

`silent` says whether anything arrived: a device returning digital silence
is either the wrong one or muted, and a device list cannot tell those apart.

**Errors**

| Status | Reason |
| --- | --- |
| `400` | `duration` outside `0 < duration <= 10` |
| `503` | No such device, an ambiguous name, or a device that opened and returned samples outside `[-1, 1]` |

**curl**

```bash
curl -X POST "http://localhost:8000/api/voice/level?device=12"
```

---

### `GET /api/voice/conversation`

**Capability:** `transcripts`.

The conversation's states as they happen, as server-sent events. The front
end's voice panel reads this stream.

The states follow the polite conversation protocol, in the order a turn moves
through them:

| State | Meaning | Reported by |
| --- | --- | --- |
| `speaking` | the question is being asked; the microphone is closed | the dialog |
| `listening` | the microphone is open; nobody has started talking | joe |
| `holding` | a key is held: the turn stays open through pauses until it is released | joe |
| `transcript` | the take as it is written: `take`, `segments` (`index`, `start`, `end`, `text`, `words`, `struck`, `pending`) and `text`; not a turn of its own | joe |
| `hearing` | speech is sustained; the listener does not interrupt | joe |
| `pausing` | the speech stopped; the turn is held open a moment longer | joe |
| `transcribing` | the turn has ended; the words are being read | joe |
| `heard` | what was said, in `text` | joe |
| `no_speech` | the turn ran to its cap and nobody spoke | joe |
| `recorded` | an answer was accepted, in `text` | the dialog |
| `gave_up` | no usable answer; nothing recorded | the dialog |
| `idle` | nothing is happening | the dialog, or joe when the microphone fails |

Each event is `{"seq", "state", "text", "at"}`, plus `reason` (`noinput` or
`nomatch`) on a `speaking` event that re-asks. A connection first receives the
recent events, then each new one; a reconnect sending `Last-Event-ID` resumes
after it. The microphone's level arrives as its own event type, `level`, with
`{"rms", "threshold", "seq"}`; `threshold` is null while the room is measured.

```bash
curl -N http://localhost:8000/api/voice/conversation
```

### `GET /api/voice/conversation/state`

**Capability:** `transcripts`.

The current state, the recent events and the level, once:
`{"state", "events": [...], "level": {...}}`.

### `POST /api/voice/conversation`

**Capability:** `microphone`.

A dialog's own state, posted by the program asking the question.

**Body** — `{"state": "speaking", "text": "Voice check. Say approve or hold.", "reason": null, "options": ["approve", "hold"]}`

Only `speaking`, `recorded`, `gave_up` and `idle` are accepted. The other
states are the microphone's, and joe reports them itself while
`/api/voice/listen` records. A `speaking` state may carry the question's
`options`, at most nine, in the order it says them; the page offers each as a
button and a number key.

**Errors**

| Status | Reason |
| --- | --- |
| `400` | A body that is not JSON, a state the dialog may not post, or `options` on another state, over nine, or not all non-empty strings |
| `415` | A body not sent as `application/json` |

### `POST /api/voice/answer`

**Capability:** `microphone`.

An answer given without speaking -- a button or a key on the page -- taken as
if it had been said. The take in progress ends at once and `/api/voice/listen`
returns the answer as its `text`, with `"source": "key"` and an empty
`audio_path`; with no take in progress, the next one returns it without opening
the microphone, if it starts within fifteen seconds.

**Body** — `{"text": "approve"}`, at most 100 characters, sent as `application/json`
(`415` otherwise, as for `hold`, `strike` and `POST /api/voice/conversation`).

**Response** — `200 OK`, the control's state: `{"held": false, "answer_waiting": true, "interrupted": true}`

### `POST /api/voice/hold`

**Capability:** `microphone`.

A held key. **Body** — `{"held": true}` when pressed, `{"held": false}` when
released. While held, a take neither ends on a pause nor at its `duration`
(it may run to sixty seconds), and the release ends it as speech: the person
said they were speaking. The take reports `holding` when it sees the hold.

**Response** — `200 OK`, the control's state: `{"held": true, "answer_waiting": false, "interrupted": true}`

### `GET /api/voice/control`

**Capability:** `microphone`.

`{"held", "answer_waiting", "interrupted"}`, once. `interrupted` is true while
an answer is waiting, a key is held, or a watch has heard someone speak over
the question: what a question being said asks, to stop.

### `POST /api/voice/watch`

**Capability:** `microphone`.

Opens a take while a question is still being asked, so a person who answers
over it is heard from their first word. Takes `/api/voice/listen`'s parameters
and returns at once, `{"watching": true, "voice": true}`. Until someone begins,
nothing is published and nothing counts toward the cap; speech begins it only
when it is twice as loud as the question's own echo -- its loudest block over
the first second and a half, held -- and a held talk key begins it whatever
the level. The next `/api/voice/listen` returns a begun take when it ends, keeping
its onset and nothing said before it, and closes one nobody began to record
afresh; its datapoint carries `over_question: true`. A new watch closes the
last. `JOE_BARGE_IN=0` leaves only the keys to interrupt, and the response says
`"voice": false`; `JOE_BARGE_FACTOR` sets the margin. **Errors** as for
`/api/voice/listen`'s bounds.

### `POST /api/voice/unwatch`

**Capability:** `microphone`.

Closes a watch that will not be listened to, begun or not. `{"watching": false}`.

### The live transcript

An endpointed take is cut into segments at the half-second pauses inside it,
held or not, and each segment is transcribed as soon as it ends, with the
take's hint and earlier words as the prompt; a `transcript` event carries each
step. `/api/voice/listen` returns the take's text as the segments' words minus
any struck, and a `take` naming it.

**Some words are said to joe.** A segment saying one of joe's own phrases --
declared in `Modules/vocabulary.toml`, served at `GET /api/voice/vocabulary` --
is struck, since it was said to joe and not to the question, and acted on:

| Say | joe |
| --- | --- |
| "scratch that", "strike that", "delete that", "undo that" | strikes it and the segment before |
| "start over", "clear that", "from the top" | strikes the whole take so far |
| "flag that", "that was wrong", "you misheard" | marks the take before this one `misheard` -- a `label` datapoint -- and says so in a `note` event |
| "that was right", "mark that right" | marks it `heard right` |
| "how loud am I", "check my level" | says in a `note` how far the voice peaked over the threshold it was judged by: clear at twice or more, faint above it, or under it |

A `note` event is no turn of its own: `{"state": "note", "text", ...}`, logged on
the page.

### `GET /api/voice/history`

**Capability:** `transcripts`.

The whole transcript, oldest first, read from the datapoints:
`{"entries": [...], "kept": true}`. An entry is `{"kind": "said", "text",
"reason", "at"}` for a sentence the program asking said, or `{"kind": "take",
"take", "text", "source", "confidence", "audio", "over_question", "at",
"segments": [{"index", "words", "struck", "start", "end"}], "label",
"outcome"}` for a take joe heard. A take's `audio` is its recording's path relative
to `Data/Voice/`, so the folder can be moved or copied whole; a record kept before
names the path it was written at. A take whose recording never ended -- a watch
closed before anyone spoke -- is no entry, and a line cut short is skipped.
`limit` (default 200, at most 2000) keeps the last entries. `kept` is false
under `JOE_DATAPOINTS=0`, when nothing is written to read back.

### `GET /api/voice/takes/{take}/audio`

**Capability:** `transcripts`.

One take's recording, `audio/wav`, by the take's hex id, for the visualiser to
play with the take's words on its timeline. Only a recording under joe's own
voice folder is served, whatever the take's record names; a record that names
where the folder was before it moved is found by its file name there. `400` for an
id that is not hex, `404` for a take with no recording kept.

### `GET /api/voice/vocabulary`

Always served.

joe's own spoken words: `{"phrases": [{"key", "says", "phrases"}]}`.

### `POST /api/voice/strike`

**Capability:** `microphone`.

Strike a word of the take being transcribed, or restore a struck one.
**Body** -- `{"take": "...", "segment": 0, "word": 2}`, or `{"take": "...",
"last": true}` for the last word still standing. **Response** -- the take's
transcript. `400` for a malformed body, `404` for no such word, `409` for a take
that is no longer the current one.

### `GET /api/voice/transcript`

**Capability:** `transcripts`.

The take being transcribed, or the last one: `{"take", "segments", "text"}`.

### Datapoints

Every segment is written as `Data/Voice/segments/<take>/<index>.wav`, its index in three
digits (`000.wav`), and as a
line of `Data/Voice/segments.jsonl`, one JSON object per line with a `kind`:

| `kind` | Carries |
| --- | --- |
| `segment` | `take`, `index`, `audio`, `start_s`, `end_s`, `duration_s`, `peak_rms`, `mean_rms`, `threshold`, `noise_floor`, `hint`, `prompt`, `model`, `language`, `beam_size`, `avg_logprob`, `no_speech_prob`, `compression_ratio`, `text`, `transcribe_s` |
| `edit` | `take`, `index`, `word`, `text`, `action` (`strike` or `restore`) |
| `take` | `take`, `audio`, `source` (`voice` or `key`), `hint`, `text`, `confidence`, `segments`, `struck`, `over_question` (said over the question, from a watch) |
| `outcome` | `take`, `state` (`recorded` or `gave_up`), `text` -- what the dialog asking made of the last take, from its post to the conversation route |
| `label` | `take` (the take marked), `label` (`misheard` or `heard right`), `by` (the take that said so) -- the ground truth a tuning pass needs most |
| `said` | `text`, `reason`, `options` -- a sentence the program asking said, from its `speaking` post, so the transcript read back holds both sides |

Each also carries `at`, seconds since the epoch. `JOE_DATAPOINTS=0` writes none,
and nothing deletes them.

### Cues

Before a listen that answers a question -- the last conversation state is
`speaking` -- joe plays two rising notes and only then opens the microphone,
so the tone is never recorded; not when the answer is already waiting by key,
nor for a take begun over the question. Once a take has ended and is being read, or an
answer by key was taken, it plays one lower note. A listen that follows a
silent one plays nothing. `JOE_CUES=0` turns both off; a cue that cannot play
is skipped. They play on the default output unless `JOE_OUTPUT_DEVICE`, or
`VOX_OUTPUT_DEVICE`, names another by a fragment of its name; of an output
listed under several host APIs, MME's is played to, and a fragment naming two
different outputs is refused.

### Media for the video pipeline

Audio or video uploaded once, then transcribed and analysed by id: a video
editor's captions, beats and waveforms. [media.md](media.md) is the reference;
in short:

| Route | Answers |
| --- | --- |
| `GET /api/media/capabilities` | `{"formats", "features", "speech_model", "word_timestamps", "max_bytes", "max_seconds", "ttl_seconds"}` |
| `POST /api/media` | Raw audio or video body, typed by `Content-Type` -> `201 {"media_id", "duration", "sample_rate", "channels", "has_audio"}`; `415`, `413`, `422`, `503` |
| `POST /api/media/{media_id}/transcribe?language=&words=true` | `{"text", "language", "segments": [{"start", "end", "text", "words"}], "info"}` |
| `POST /api/media/{media_id}/analyze?features=...` | `{"duration", "tempo", "beats", "onsets", "loudness", "silences", "peaks"}` |
| `DELETE /api/media/{media_id}` | `204`; `404` for one that is not here |

Its capability is `media`, on in a fresh joe. Every failure there is `{"detail": str}`.
It needs ffmpeg; [media.md](media.md#running-it-beside-alfred) has the settings and how
to run it beside alfred.

---

## The page

`GET /joe/` is [joe's page](ui.md), from the `dist/` that `npm run build` makes; `GET /`
leads there. Until it is built, `/joe/` answers `503` with the commands that build it, and a
page built while joe runs is served at once. `GET /joe/voice/` is its Voice window alone, for
another program to show in a frame. Other pages on this machine may show either in a frame,
and no other may (`Content-Security-Policy: frame-ancestors`).

### `/v1/*`

Capability: `microphone`

What the page's Voice window asks of qmcp, passed on to the qmcp at `QMCP_URL`
(`http://127.0.0.1:3141`) with its query alone, and qmcp's answer passed back:

| Route | What it asks |
| --- | --- |
| `GET /v1/human/requests` | What is waiting on a person |
| `POST /v1/human/requests/{request_id}/voice`, `GET /v1/human/voice` | To ask one of them aloud, and how that is going |
| `POST /v1/instructions/voice`, `GET /v1/instructions/voice` | To take an instruction aloud, and how that is going |
| `GET /v1/instructions` | The instructions recorded |
| `GET /v1/voice/vocabulary` | qmcp's own spoken words |

`403` for a caller beyond this machine's loopback; `502` when qmcp does not answer. No other
route of qmcp's is passed on: an answer or an instruction in text is qmcp's own to take.

## The performing family

A hub -- ShowRunner, firing a show's cues -- delivers joe its part of a cue's
`family` block, and joe says what it is and how its takes stand. These are the
four routes of the family contract, `family/1`, which hearth publishes
(`docs/contract.md` in quaternionmedia/hearth). They are on this API's own
port, beside `/api`, so under `joe serve` the hub reaches them at `--api-port`.
The Vite dev server does not proxy them.

Their capability is `family`, off in a fresh joe: `joe serve` turns it on with
the rest, and `JOE_ALLOW_FAMILY=1` or `joe backend --allow family` does for an
API started alone. While it is off all four answer `403`, as every capability's
routes do.

The three `GET` routes answer with `Access-Control-Allow-Origin: *`, as the
contract asks, so a follower's page served on another port of this machine
reads them. A request a browser marks as sent from another site is still
refused before routing, as it is for every route
([security.md](security.md#requests-from-a-browser)).

`hearth check <url> --action '{"take": {"notes": ["C4"], "seconds_per_note": 0.25}}'`
is the contract's own test of a running joe. `tests/test_family_conformance.py`
replays the same cases in joe's suite, at the version of hearth's vector set
that joe's identity names.

### `POST /family/cue`

A cue, and the take it asks for: joe synthesizes the notes as a recording in
`Data/Audio/`, named `cue-<number>_<timestamp>.wav`, and runs the pipeline on
it as `POST /api/run/{filename}` would. That takes seconds, so the answer comes
at once and the take finishes after it. Takes run one at a time, in the order
their cues came.

**Body**

```json
{"cue": {"number": "3", "name": "Second tune", "fired_at": "2026-10-10T20:00:00+00:00"},
 "action": {"take": {"notes": ["C4", "E4", "G4", "C5"], "seconds_per_note": 0.5}}}
```

`notes` is 1 to 16 note names (`C4`, `F#3`, `Bb2`; C4 is MIDI 60).
`seconds_per_note` is 0.1 to 4, and 0.5 when left out.

**Response** — `202 Accepted`, with the state as it stands, busy, and the
running joe that took the cue, as its identity names it:

```json
{"ok": true, "state": {"latest": null, "busy": true, "error": null}, "instance": "3f9a1c0b7e2d"}
```

| Status | Reason |
| --- | --- |
| `422` | `{"ok": false, "error": "..."}`: a body that is not a JSON object, a `cue` that is not an object, or an action that is not exactly a `take` joe can play. Nothing changes, not even the last cue |
| `500` | `{"ok": false, "error": "..."}`: the cue was understood and joe failed taking it. Nothing changes. A take that fails after the answer is in the state's `error` instead |

**curl**

```bash
curl -X POST http://localhost:8000/family/cue -H "Content-Type: application/json" \
  -d '{"cue": {"number": "3", "name": "Second tune", "fired_at": "2026-10-10T20:00:00Z"}, "action": {"take": {"notes": ["C4", "E4", "G4", "C5"], "seconds_per_note": 0.5}}}'
```

### `GET /family/state`

The last cue joe accepted, and how its takes stand.

**Response** — `200 OK`

```json
{"member": "joe",
 "cue": {"number": "3", "name": "Second tune", "fired_at": "2026-10-10T20:00:00+00:00"},
 "state": {"latest": {"file": "cue-3_20261010_200000_123456.wav", "events": 4},
           "busy": false, "error": null}}
```

`cue` is `null` until a cue is accepted. `latest` is the newest take the
pipeline finished, by its file in `Data/Audio/` and the note events found in it
-- the count the page's results panel shows -- and `null` until one has. `busy` is true while a take is waiting or
running. `error` is the last take's failure, if it failed, and `latest` then
keeps the take before it.

**curl**

```bash
curl http://localhost:8000/family/state
```

### `GET /family/events`

`GET /family/state`'s answer as server-sent events, so a follower needs no
polling: a `state` event at once, then one whenever a cue is taken and
whenever its take finishes or fails.

**Response** — `200 OK`, `text/event-stream`

```text
event: state
data: {"member": "joe", "cue": {"number": "3", ...}, "state": {"latest": null, "busy": true, "error": null}}

: still here
```

A follower that falls behind is sent the newest state, never a backlog. A
comment every fifteen seconds keeps a quiet stream open.

**curl**

```bash
curl -N http://localhost:8000/family/events
```

### `GET /family/identity`

What this joe is, so a hub can tell it from anything else answering the port.

**Response** — `200 OK`

```json
{"member": "joe", "family": "performer-display", "version": "0.1.0", "contract": "family/1",
 "conformance": "0.0.1", "verbs": ["take"], "instance": "3f9a1c0b7e2d", "pid": 41234}
```

`verbs` are the keys of the actions joe takes. `instance` is new each time the
API starts, and each answer to a cue carries it, so a hub never credits a
delivery to the joe before a restart. `conformance` is the version of hearth's
vector set joe's suite replays, and `version` the API's own.

**curl**

```bash
curl http://localhost:8000/family/identity
```

---

## Interactive docs

FastAPI auto-generates an interactive API explorer at the addresses below. Both load
their scripts from a CDN into joe's own origin, so opening them trusts that CDN with
whatever is on ([security.md](security.md#findings), F13):

- Swagger UI: <http://localhost:8000/docs>
- ReDoc:      <http://localhost:8000/redoc>

## Typical workflows

```bash
# 1. Start both servers, with the library -- and, for 2b, the microphone -- on
uv run joe dev --allow library --allow microphone

# 2a. Record from the browser
#     Open http://localhost:3000/joe
#     Click "Joe, go!" -> select "Browser mic" -> click "Live" -> speak -> click "Stop"
#     Recording auto-loads into the transport bar; open "Library" -> click "Process"

# 2b. Record from the backend
curl -X POST http://localhost:8000/api/capture/start
# ... wait ...
curl -X POST http://localhost:8000/api/capture/stop

# 3. Process a specific recording
curl -X POST http://localhost:8000/api/run/capture_20240101_120000.wav

# 4. View results — "Library" -> "Fetch Latest"
#    (shown there by themselves after clicking "Process")

# 5. Drop audio into Data/Audio/ and run the pipeline on every recording there
curl -X POST "http://localhost:8000/api/run?all=true"
```
