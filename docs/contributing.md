# Contributing

## Local Setup

[`walkthrough/01-onboarding.md`](../walkthrough/01-onboarding.md) is the
setup, and it runs: what to install, in what order, and the failure modes,
each checked on the machine that reads it. This guide does not repeat it, so
the two cannot disagree.

## Dev Server Workflow

The `joe` CLI launches frontend and backend independently for easier troubleshooting:

```powershell
# Start everything, every capability on, on loopback (docs/security.md)
uv run joe dev

# Or start separately (useful for isolating issues):
uv run joe frontend                  # Vite only → http://localhost:3000/joe
uv run joe backend --allow library   # API, and the page as built → http://127.0.0.1:8000/joe/

# Run the pipeline
uv run joe run
```

**Data flow:**

1. Drop audio into `Data/Audio/`
2. `uv run joe run` → generates `Data/Output/<timestamp>/Process_Data_*.json`
3. In the browser: open the **Library** → click **Fetch Latest**
4. If "Fetch Latest" shows an error, check the API server is running and visit
   `http://localhost:8000/api/results/latest` directly to inspect the response.

See [api.md](api.md) for endpoint reference and `curl` examples.

Each user path, step by step -- the music page, the voice loop, joe as a
server -- is a page in [paths/](paths/README.md).

---

## UI Control Groups

The bottom transport bar has four groups, left to right:

| Group | Controls | Purpose |
| --- | --- | --- |
| **1. Audio context** | `Joe, go!` | Resumes the Web Audio context (required once per page load). Turns green when active. |
| **2. Live capture** | `Browser mic\|joe's mic` select + `Live` button + red dot | Sets where Live records from; `Live` starts/stops recording. Disabled until **Joe, go!** is clicked. |
| **3. Transport** | `LIVE\|RESULTS` badge + `Play` + `Stop` + scrub + time + filename + `×` | Plays back a loaded audio file; badge shows canvas mode. Play/Stop disabled while recording. `×` ejects the current source. |
| **4. Windows** | `Library` + `Voice` | Each opens its window beside the visualiser, or closes it when it is in front. [ui.md](ui.md) describes the dock and what each window holds. |

**Dependency chain:**

```text
Joe, go!  ->  enables Live  ->  recording  ->  stop  ->  Library: Process  ->  Results loads
  (user gesture              (disables                  (pipeline runs)     (canvas = RESULTS)
   for Web Audio)             transport)
```

**Canvas modes** shown by the badge in the transport bar:

- `LIVE` — real-time scrolling note detections from the mic (while recording)
- `RESULTS` — static piano roll from pipeline JSON (pitch x time, coloured by transform type)
- *(no badge)* — idle, or after eject with no active source; scrubber may scan frozen live layer

### Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `Live` button is greyed out | Web Audio not started | Click **Joe, go!** first |
| **Library** is greyed and says "The library is off." | joe was started with `uv run joe backend`, or `dev --allow` without `library` | `uv run joe dev`, or `--allow library` (`JOE_ALLOW_LIBRARY=1`); [security.md](security.md) says what each capability exposes |
| `Live` starts but no notes appear | Mic permission denied or wrong source | Check browser mic permissions; try **joe's mic** |
| `Play` button is greyed out | Live recording is active | Click **Stop** to end recording first |
| **Fetch Latest** returns 404 | No pipeline output yet | Run `uv run joe run` (or process a file via Library) |
| joe's mic capture fails silently | `sounddevice` not installed or no device | Check `uv sync` completed; verify audio input device |

---

## Branch Naming

Use short descriptive branch names with a scope prefix:

- `docs/<topic>`
- `fix/<topic>`
- `feat/<topic>`
- `chore/<topic>`

Examples:

- `docs/onboarding-hardening`
- `fix/test-import-path`

## Required Pre-PR Checks

Run before opening a PR. `tests.yml` runs the same suite, less the test marked
`local`, which opens this machine's audio and which the runners, with no audio
server, leave out; `deploy.yml` runs the same build ([CI](#ci)):

```powershell
uv run pytest tests walkthrough --doctest-glob=*.md
npm run build
```

The first runs the Python suite and every walkthrough page, the browser page
among them, and redraws the pictures in `walkthrough/media/`. They are
recorded, never compared: if one changed, look at it, and commit the redrawn
pictures with the change that redrew them.

The media tests skip without ffmpeg. With none on `PATH`, name one in
`JOE_FFMPEG`, so they run here as they do in CI on Linux.

If your change affects frontend behaviour, also run the E2E tests and the
lane check, as CI does:

```powershell
npm run check:paths
npm run test:e2e
```

A change to what a person or a program does starts on its lane's page in
[paths/](paths/README.md): the step, and the spec or test that will check it,
written before the change and red until it is made. `npm run check:paths`
fails while a spec is not a step of its lane's page.

If it affects runtime behaviour, also run the backend pipeline, which no CI
job runs:

```powershell
uv run python main.py
```

What no automated check reaches -- a real microphone, a real voice, the tones
-- is in [`docs/manual-test-plan.md`](manual-test-plan.md).

## Frontend Testing

E2E tests live in `tests/e2e/` and use [Playwright](https://playwright.dev/).
`playwright.config.js` starts the Vite dev server itself, or outside CI
reuses one already on port 3000.

```powershell
npm run test:e2e
```

`playwright.config.js` starts the specs' own servers and never reuses one: the
page on port 3100, and on 3199 a stand-in for joe's API and qmcp's queue
(`tests/e2e/no-backend.mjs`) that answers every request a spec has not
scripted with a 503. A joe, a qmcp or a dev page running on this machine never
answers a spec, and the specs run beside them.

Outside CI an HTML report is written to `playwright-report/` (git-ignored). To open it after a run:

```powershell
npx playwright show-report
```

Every spec is a step of a lane's page in [paths/](paths/README.md) and carries
that lane's tag, so one lane runs on its own:

```powershell
npx playwright test --grep @music-page
npx playwright test --grep @voice-loop
```

## Scoring the Transcription

A change to how the pipeline finds notes is scored before and after:

```powershell
uv run python -m evaluation
```

It runs the pipeline on the first minute of each piece in `evaluation/pieces.py`, from
one player to an orchestra, and scores the `.mid` against what was played: the notes
found that were right, the notes played that were found, and the two as one number, F1.
`sounding` is the same of every pitch sounding from moment to moment, which a listener
hears and which does not mind where a held note is said to begin. `beats` is the F1 of
where joe hears beats, which may be twice or three times as fast as the score's or half as,
and `bars` of where it begins each bar, which may not. `phrases` is how many of joe's
phrases begin within a second of where a part takes up a theme, and `its bars` how many of
its bars do, which a phrase is one of: the phrases are worth what they are above the bars.
Only a score that letters its themes under the notes has them, as the orchestras' do, so
the other pieces have neither. The last three columns are the F1 of each section's track
against what that section played.

`change` is how far F1 is from the baseline, `evaluation/baseline.json`, and the command
ends with status 1 when a piece's F1 is more than 0.02 under it. Nothing else fails it: a
change to the beats, the bars, the phrases or the sections is read from their columns. A change that is
meant to move the scores keeps the new ones, and commits them:

```powershell
uv run python -m evaluation --keep
```

A piece's name scores that piece alone. The weights in `Modules/Transcribe.py` are set on
the pieces `evaluation/pieces.py` calls `SET_ON`; how far that holds the others out is
below.

Four pieces are held out, one of each size: those `HELD_OUT` names in
`evaluation/pieces.py`. No setting of joe's was chosen by how it does on them, so they say
how it does on music it has not met. The command leaves them out, and `--held-out` scores
them and only them, as `python -m evaluation.show --held-out` alone writes them for Leo;
`evaluation.align` lines none of them up. Score them when a change is done, not while it
is being made, and keep what they come to as the others':

```powershell
uv run python -m evaluation --held-out --keep
```

The first run fetches the recordings and their scores, some 80 MB, into
`Data/Evaluation/`, which git ignores, and the held-out pieces some 25 MB more; the
recordings may all be copied and shared, and each says under what licence. A run of all
of them takes several minutes.

When each note of a score falls in its recording is published for the orchestral
movements and the Brandenburg, by Hauptstimme, and for the held-out sonata, sextet and
octet finale, by MusicNet, whose labels musicians checked; for the others it is joe's own
line-up of the two, kept in `evaluation/timings/`.

A published timing was taken of its makers' copy of the recording, which need not begin
where the one fetched here does. The piece's `delay` moves the timing by that much, and
this says what it is, by lining up the sound of the two copies:

```powershell
uv run python -m evaluation.delay <name> <their copy of the recording>
```

MusicNet's copies of the sonata and the octet finale begin 25 and 24 ms later than those
fetched here, and the sextet's where ours does. Hauptstimme's copy of the symphony was not
to be had, so its timing is as published.

### How far the scores can be trusted

- **The held-out pieces are the ones to quote.** No setting of joe's was chosen by how
  it does on them, and each is measured against a timing joe had no hand in. One is a
  compromise: the octet's finale is of a work, and by players, joe has been scored on, as
  `beethoven-octet` is its minuet. No new piece for eight to thirty-two players was found
  with a recording that may be shared, a score and a published timing of that recording.
- **Half the pieces are measured against joe's own line-up, which leans towards joe.**
  Where no timing is published, `evaluation/align.py` lines the score up with the
  recording, and `Modules/Lineup.py` then moves each moment towards where the spectrum
  rises at its pitches: the same evidence the transcriber begins a note by. When the
  line-up began to do this, those pieces' note scores rose and the published ones did not
  move. The orchestral movements, the Brandenburg and the held-out pieces are the ones
  measured against a timing joe had no hand in.
- **`beats` has a floor of about a half.** It is the best of several readings of joe's
  beats against the score's -- every beat, every second or third, at each phase, twice or
  three times as fast -- so a steady pulse at a tempo and phase chosen at random scores
  about a half against a score of steady beats. A piece near that floor says nothing of
  whether joe hears its beat.
- **Only the weights are held out.** `WEIGHTS` and `ENOUGH` in `Modules/Transcribe.py` are
  set on `SET_ON`. The rest of the transcriber's settings, and those of `Sections` and of
  the phrases, were each chosen with every piece scored, so no piece is music joe was
  wholly not set on.
- **`phrases` counts how many of joe's phrases begin near a theme,** so fewer phrases
  score no worse; it is read beside how many of joe's bars do, which the command prints
  with it.

A new piece wants a recording that may be shared and a score of it:

1. Add a `Piece` to `evaluation/pieces.py`: where its recording and score are fetched
   from, with their sha256 sums, its size of ensemble, who plays it, and its licence.
2. Give it a published timing, Hauptstimme's (`timing` and `column`) or MusicNet's labels
   (`timing` and `labels`), with the `delay` that `evaluation.delay` says where it was
   taken of another copy of the recording; or line it up, which writes joe's own:
   `uv run python -m evaluation.align <name>`.
3. Score it, and keep its score in the baseline: `uv run python -m evaluation --keep <name>`.

A piece with a published timing that no setting of joe's has been chosen by may be held
out instead: add it to `HELD_OUT` and score it with `--held-out`. A piece held out stays
so, and is not moved into the rest once joe has been set with it scored.

No CI job runs it. What CI runs is `tests/test_transcription.py`,
`tests/test_sections.py` and `tests/test_beats.py`, on notes they synthesize, and
`tests/test_evaluation.py`.

To hear and see a change rather than count it, each recording is put beside joe's `.mid`
of it, and each score beside joe's notes:

```powershell
uv run python -m evaluation.show
```

That writes the pieces into `Data/Pieces/`, which [Leo](https://github.com/quaternionmedia/leo)'s
Scores page shows while joe runs with its library on
([api.md](api.md#get-apipieces)); Leo's README says how to start the two. On the sheets,
a note the score has and joe missed is coloured, and so is one joe has that the score does
not. Any other recording is put beside joe's on that page, by hand.

## Pull Request Expectations

Each PR should include:

- Clear summary of what changed and why
- Testing notes (commands executed and result)
- Screenshots or short clips for frontend/UI changes
- Any known limitations or follow-ups

## Docs Policy

If you change commands, paths, setup flow, or contributor workflows, update:

- `README.md`
- `docs/modules.md` (if module behaviour/path details changed)
- `docs/contributing.md` (if process/checks changed)
- `docs/paths/` (if what a person or a program does changed: the step, and what checks it)
- `docs/ui.md` (if a window, or how the dock keeps them, changed)

## CI

GitHub Actions runs three workflows, none of them filtered by path:

| Workflow | When | Runs on | What it does |
| --- | --- | --- | --- |
| `tests.yml` | Every PR, and every push to `main` | `windows-latest` and `ubuntu-latest`, neither cancelled when the other fails | `uv sync --frozen`, then the suite and the hermetic walkthrough pages: `uv run --frozen pytest tests walkthrough/01-onboarding.md walkthrough/02-cookbook.md --doctest-glob=*.md -q -m "not local"`. Linux installs `ffmpeg` first and no audio library; Windows installs no ffmpeg, so the media tests that need one skip there |
| `e2e.yml` | Every PR, every push to `main`, and by hand | `windows-latest`, Node 22 | `npm ci`, `npx playwright install --with-deps chromium`, `npm run check:paths`, then `npm run test:e2e`; then `uv sync --frozen`, Python's own Chromium, and the browser walkthrough page, `walkthrough/03-in-the-browser.md`, keeping its pictures as a build artifact |
| `deploy.yml` | Every PR against `main`, every push to `main`, and by hand | `ubuntu-latest` | `npm ci` and `npm run build`; then, only for a push to `main` or a run by hand on `main`, publishes `dist/` to the `gh-pages` branch |

A PR's build is checked, never published. Only `deploy.yml`'s publish can
write, and it runs no project code: `npm ci` and the project's scripts run
in the first job, with a read-only token, and the publish takes its build
([security.md](security.md#the-deploy-workflow); `tests/test_workflows.py`
holds both). No CI job runs `main.py`. No runner has the whisper model
cached, so the `whisper_model` test skips in CI.

Dependabot opens update PRs every Wednesday for the workflows' actions and
for npm packages. npm's minor and patch updates are grouped: one PR for
production dependencies, one for development. It does not watch Python
dependencies: `uv.lock` changes only by hand.
