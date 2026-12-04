# 02 — Cookbook

> **Runtime: hermetic.** No port, no network, no browser. Reads the CLI's,
> the API's and the code's own registries and starts nothing.

For somebody already set up. `01-onboarding.md` is the other document, and they
stay separate on purpose: one page trying to be both serves neither.
`docs/paths/` holds each user path, step by step.

## Commands

| Command | Does |
| --- | --- |
| `uv run pytest tests walkthrough --doctest-glob=*.md` | The suite and every walkthrough page. Run it before a pull request: it also redraws `walkthrough/media/`, and a picture that changed is committed with the change that changed it |
| `npm run test:e2e` | The Playwright specs under `tests/e2e/`, on servers of their own, with joe's API scripted in the browser |
| `npm run build` | The frontend, built into `dist/` |
| `uv run joe dev` | Vite on `localhost:3000` and the API on `localhost:8000`, every capability on; Ctrl+C stops both |
| `uv run joe frontend` | Vite alone |
| `uv run joe backend` | The API alone, serving the media API and nothing else until `--allow` names a capability (`docs/security.md`) |
| `uv run joe run` | The pipeline once, on the newest recording in `Data/Audio/`, those named, or every one with `--all` |
| `uv run joe serve --host H --port P --api-port A --state DIR` | `joe dev` on the addresses given: the API on `A`, every capability on, then Vite on `P` with `--strictPort`. Data stays in this checkout's `Data/` |
| `uv run joe check --url U --shots DIR` | `03-in-the-browser` against the joe already serving `U`, with its pictures written to `DIR` |
| `uv run joe voice setup` | Find the microphone while you talk, save it, and prove it with a transcribed sentence |
| `uv run joe voice listen` | Record until you stop talking, then transcribe |
| `uv run joe voice transcribe <path>` | Transcribe an audio file |
| `uv run joe voice devices` | The audio inputs, with the host API that tells same-named ones apart |
| `uv run joe voice level` | How loud an input is right now |

`serve` and `check` are the performing family's demo contract, which the qm
corpus declares once for every member.

That table and the CLI are checked against each other, so a command the CLI
grows and this page does not name is a failing build:

```python
>>> from pathlib import Path
>>> from typer.main import get_command
>>> import cli
>>> group = get_command(cli.app)
>>> sorted(group.commands)
['backend', 'check', 'dev', 'frontend', 'run', 'serve', 'voice']
>>> sorted(group.commands['voice'].commands)
['devices', 'level', 'listen', 'setup', 'transcribe']
>>> page = Path('walkthrough/02-cookbook.md').read_text(encoding='utf-8')
>>> [c for c in group.commands if c != 'voice' and f'`uv run joe {c}' not in page]
[]
>>> [c for c in group.commands['voice'].commands if f'`uv run joe voice {c}' not in page]
[]

```

## Routes

`docs/api.md` is the API's reference, with a `curl` for each route, and
`docs/media.md` is the media API's. Each route has a heading in one of them
of the form ``### `GET /api/health` ``, and the headings and the routes the
app serves are the same set, by method and path:

```python
>>> import api, re
>>> served = {(method, route.path) for route in api.app.routes
...           if route.path.startswith(('/api/', '/family/')) for method in route.methods}
>>> reference = ''.join(Path(name).read_text(encoding='utf-8')
...                     for name in ('docs/api.md', 'docs/media.md'))
>>> headed = set(re.findall(r'^#{2,4} `([A-Z]+) (/(?:api|family)/[^`]+)`', reference, flags=re.M))
>>> sorted(served - headed), sorted(headed - served)
([], [])

```

A substring search would not do: `/api/health` is inside `/api/healthz`.

### The performing family

A hub firing a show's cues reaches joe on four routes of the API's own port --
`--api-port` under `joe serve` -- outside `/api`, so the dev server does not
proxy them. They are the routes of the family contract, `family/1`:

```python
>>> sorted((method, path) for method, path in served if path.startswith('/family/'))
[('GET', '/family/events'), ('GET', '/family/identity'), ('GET', '/family/state'), ('POST', '/family/cue')]

```

| Route | Does |
| --- | --- |
| `POST /family/cue` | `{"cue": {...}, "action": {"take": {"notes": ["C4", "E4"], "seconds_per_note": 0.5}}}`: synthesizes the notes into `Data/Audio/` and runs the pipeline on them. `202` with the state and this joe's `instance` at once; `422 {"ok": false, "error": ...}` for anything else, changing nothing |
| `GET /family/state` | `{"member": "joe", "cue": <the last cue accepted>, "state": {"latest": {"file", "events"} or null, "busy", "error"}}` |
| `GET /family/events` | That answer as server-sent `state` events: at once, then at every change |
| `GET /family/identity` | `{"member", "family", "version", "contract": "family/1", "conformance", "verbs", "instance", "pid"}` |

All four belong to the `family` capability, off in a fresh joe: `joe serve`
turns it on with the rest, and `JOE_ALLOW_FAMILY=1` or `joe backend --allow
family` does for an API started alone. `tests/test_family.py` holds them to
those answers, and runs one take through the real API and the real pipeline;
`tests/test_family_conformance.py` replays the contract's own cases, the ones
`hearth check` asks of a running joe. `docs/api.md` has the details.

## Environment

| Variable | Read by | Does |
| --- | --- | --- |
| `JOE_API_URL` | `vite.config.js` | Where the dev server sends `/api`; `http://localhost:8000` unless set |
| `QMCP_URL` | `vite.config.js` | Where the dev server sends `/v1`, qmcp's API; `http://localhost:3141` unless set |
| `JOE_ALLOW_` and a capability's name | `Modules/Access.py` | `1` turns that capability of the API on and `0` off: `JOE_ALLOW_MEDIA`, `_MICROPHONE`, `_TRANSCRIPTS`, `_LIBRARY`, `_FAMILY`, `_WORKSHOP` (`docs/security.md`) |
| `JOE_ALLOWED_HOSTS` | `Modules/Access.py` | Host names joe answers to besides loopback names, IP addresses and `host.docker.internal` |
| `JOE_ALLOWED_ORIGINS` | `Modules/Access.py` | Pages, besides joe's own, that may send state-changing requests and read the answers |
| `JOE_WORKSHOP_HUB` | `Modules/Workshop.py` | Where the workshop listener finds apothecary, the hub whose jobs it listens to; `http://127.0.0.1:6283` unless set, and on this machine's loopback unless the name is in `JOE_WORKSHOP_HOSTS` |
| `JOE_WORKSHOP_HOSTS` | `Modules/Workshop.py` | Host names, beyond loopback, the listener may call as the hub, comma-separated and without a port |
| `JOE_WORKSHOP_SOURCE` | `Modules/Workshop.py` | What the listener hears: `microphone`, which needs `JOE_ALLOW_MICROPHONE=1` as well, or `file` |
| `JOE_WORKSHOP_FILE` | `Modules/Workshop.py` | The recording `JOE_WORKSHOP_SOURCE=file` plays through as if live |
| `JOE_WORKSHOP_WINDOW` | `Modules/Workshop.py` | Seconds of sound measured and posted at a time, 2 to 60; ten unless set |
| `JOE_WORKSHOP_TOKEN` | `Modules/Workshop.py` | The secret from the hub's table for member `joe`, sent as a bearer header with each post to the hub; never logged or shown |
| `JOE_WORKSHOP_START` | `Modules/Workshop.py` | `1` starts the listener with the API |
| `JOE_FFMPEG` | `Modules/Media.py` | The ffmpeg binary, when it is not the one on `PATH` |
| `JOE_MEDIA_DIR` | `Modules/Media.py` | Where uploads to the media API are kept; `Data/Media/` unless set |
| `JOE_MEDIA_TTL` | `Modules/Media.py` | Seconds an upload is kept after its last use |
| `JOE_MEDIA_MAX_BYTES` | `Modules/Media.py` | The largest upload taken |
| `JOE_MEDIA_MAX_SECONDS` | `Modules/Media.py` | The longest sound taken |
| `JOE_INPUT_DEVICE` | `Modules/Voice.py` | The microphone, overriding the one `joe voice setup` saved |
| `JOE_LANGUAGE` | `Modules/Voice.py` | The language a take is decoded as; `en` unless set, `auto` to detect |
| `JOE_CUES` | `Modules/Cue.py` | `0` silences the turn tones |
| `JOE_OUTPUT_DEVICE` | `Modules/Cue.py` | The output the tones play on, by a fragment of its name |
| `VOX_OUTPUT_DEVICE` | `Modules/Cue.py` | The same, when `JOE_OUTPUT_DEVICE` is unset: the output qmcp's voice is heard on |
| `JOE_DATAPOINTS` | `Modules/Transcript.py` | `0` writes no segment datapoints |
| `JOE_BARGE_IN` | `Modules/Watch.py` | `0` leaves only the keys to interrupt a question |
| `JOE_BARGE_FACTOR` | `Modules/Watch.py` | How much louder than the question's echo speech must be to interrupt it |
| `JOE_WALKTHROUGH_PORTS` | `walkthrough/support.py` | A `lo-hi` range the browser page, and the family's end-to-end test, take their ports from; the system picks unless set |
| `JOE_WALKTHROUGH_URL` | `walkthrough/support.py` | A joe already up for the browser page to attach to instead of starting one; `joe check` sets it |
| `JOE_WALKTHROUGH_SHOTS` | `walkthrough/support.py` | Where the browser page writes its pictures instead of `walkthrough/media/`; `joe check` sets it |

Every variable the code reads is in that table, and every one in the table is
read somewhere. A capability's setting is made from its name, so the one row
stands for each of them:

```python
>>> import subprocess
>>> tracked = subprocess.run(['git', 'ls-files', '*.py', '*.js'], capture_output=True,
...                          text=True, check=True).stdout.split()
>>> sources = [name for name in tracked if not name.startswith('tests/')]
>>> read = set()
>>> for name in sources:
...     read |= set(re.findall(r'\b(?:JOE|VOX|QMCP)_[A-Z_]+\b', Path(name).read_text(encoding='utf-8')))
>>> read = {'JOE_ALLOW_' if name.startswith('JOE_ALLOW_') else name for name in read}
>>> tabled = set(re.findall(r'^\| `((?:JOE|VOX|QMCP)_[A-Z_]+)`', page, flags=re.M))
>>> sorted(read - tabled), sorted(tabled - read)
([], [])

```

## What cannot run here

A microphone, a voice and a pair of ears. `docs/manual-test-plan.md` is the
written plan for those, and says which automated check stands nearest each.
