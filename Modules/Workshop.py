"""The workshop's hub, as joe reads it: apothecary's surfaces, and its jobs.

apothecary drives a 3D printer and a CNC router and publishes what it keeps as
*surfaces*. joe reads two things of it and posts one:

- `GET /surfaces/jobs`, once and again whenever a reader may have missed a
  change: `{"surface", "frame", "words", "snapshot": {"jobs": [...]}}`;
- `GET /surfaces/events?names=jobs`, server-sent events: `event: surfaces` on
  open, `id:` + `event: change` for each change (`apothecary.surface-change/1`,
  `key` the job's id, `body` the job as the hub keeps it), `event: missed` when
  a reader fell behind, and a `: still here` comment every 15 seconds;
- `POST /surfaces/contributed`, an observation (`Modules/Listener.py`).

Nothing else is ever asked of the hub: `Hub` refuses any other method or path
before a byte is sent, so no request of joe's can reach a machine's route.

**Where the hub may be.** joe's host rules (`Modules/Access.py`) are about who
may ask joe; they say nothing of whom joe asks. The hub is apothecary's, on this
machine: `JOE_WORKSHOP_HUB`, `http://127.0.0.1:6283` by default, and its host
must be a loopback name or address, or a name listed in `JOE_WORKSHOP_HOSTS`.
Redirects are never followed, so a hub cannot send joe elsewhere.

Everything here is plain and synchronous; the threads that use it are
`Modules/Listener.py`'s.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import httpx

HUB_SETTING = "JOE_WORKSHOP_HUB"
HOSTS_SETTING = "JOE_WORKSHOP_HOSTS"
SOURCE_SETTING = "JOE_WORKSHOP_SOURCE"
FILE_SETTING = "JOE_WORKSHOP_FILE"
WINDOW_SETTING = "JOE_WORKSHOP_WINDOW"
START_SETTING = "JOE_WORKSHOP_START"
TOKEN_SETTING = "JOE_WORKSHOP_TOKEN"
WORKSHOP_SETTINGS = (HUB_SETTING, HOSTS_SETTING, SOURCE_SETTING, FILE_SETTING, WINDOW_SETTING,
                     START_SETTING, TOKEN_SETTING)
DEFAULT_HUB = "http://127.0.0.1:6283"
SOURCES = ("microphone", "file")
DEFAULT_SOURCE = "microphone"
DEFAULT_WINDOW = 10.0
WINDOW_SECONDS = (2.0, 60.0)

SURFACE = "jobs"
CHANGE_FORMAT = "apothecary.surface-change/1"
# The hub's own limit on an observation's body; joe keeps well under it.
BODY_LIMIT = 16 * 1024
# The most data one event may carry before the stream is not believed.
EVENT_LIMIT = 1024 * 1024
# How many ended jobs the fold keeps, newest last.
ENDED_KEPT = 50

_ON = ("1", "true", "yes", "on")
_OFF = ("0", "false", "no", "off", "")


def _environ(environ: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if environ is None else environ


# --- the settings -----------------------------------------------------------------------------


def _hosts(environ: Mapping[str, str]) -> list[str]:
    raw = environ.get(HOSTS_SETTING) or ""
    return [item.strip().lower() for item in raw.split(",") if item.strip()]


def _loopback(name: str) -> bool:
    if name == "localhost" or name.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    return ip.is_loopback or (mapped is not None and mapped.is_loopback)


def hub_problem(url: str, environ: Mapping[str, str] | None = None) -> str | None:
    """Why `url` cannot be the hub, in a sentence, or None when it can: an
    origin (`scheme://host[:port]`) whose host is loopback or listed."""
    parts = urlsplit(url)
    try:
        host = (parts.hostname or "").lower()
        parts.port  # noqa: B018 -- raises for a port that is not a number
    except ValueError:
        return f"{HUB_SETTING}={url!r} has a port that is not a number"
    if parts.scheme not in ("http", "https") or not host:
        return f"{HUB_SETTING}={url!r} is not an origin: give http://host[:port]"
    if parts.username or parts.password or parts.path.strip("/") or parts.query or parts.fragment:
        return f"{HUB_SETTING}={url!r} is not an origin: give http://host[:port], with no path"
    if not _loopback(host) and host not in _hosts(_environ(environ)):
        return (f"{HUB_SETTING}={url!r} is not on this machine's loopback: joe calls the hub "
                f"only there, unless its name {host!r} is listed in {HOSTS_SETTING}")
    return None


@dataclass(frozen=True)
class Settings:
    """Where joe finds the hub, what it listens to, and in what windows."""

    hub: str
    source: str
    file: Path | None
    window: float
    # The member's secret from the hub's table. Never in a repr, a log or a state.
    token: str | None = field(default=None, repr=False, compare=False)
    # The machine the microphone is at, as the hub names it: its node `path`, the
    # board's `identity`, its `port`, its `kind`. None hears every machine's jobs.
    machine: dict | None = None
    # The input the workshop records from, as `Modules/Voice.py` keeps one:
    # `{index, name, hostapi}`. None is the audio backend's default input.
    device: dict | None = None
    # Whether the listener starts with the API.
    start: bool = False
    # Where each setting came from: "page", "environment" or "default".
    came_from: dict = field(default_factory=dict, compare=False)
    # The hub the token kept on the page is for, or None when none is kept. A token
    # is sent to the hub it was kept for, and to no other.
    token_kept_for: str | None = field(default=None, compare=False)


def _header_value(text: str) -> bool:
    return text.isascii() and text.isprintable() and " " not in text


def settings_problems(environ: Mapping[str, str] | None = None) -> list[str]:
    """Each workshop setting that cannot be read as it stands, in a sentence."""
    env = _environ(environ)
    found = []
    for host in _hosts(env):
        if any(c in host for c in "/:@ "):
            found.append(f"{HOSTS_SETTING} lists {host!r}, which is not a host name: give names "
                         f"without a scheme or a port")
    hub = (env.get(HUB_SETTING) or DEFAULT_HUB).strip().rstrip("/")
    problem = hub_problem(hub, env)
    if problem:
        found.append(problem)
    source = (env.get(SOURCE_SETTING) or DEFAULT_SOURCE).strip().lower()
    if source not in SOURCES:
        found.append(f"{SOURCE_SETTING}={env[SOURCE_SETTING]!r} is not a source: there are "
                     f"{', '.join(SOURCES)}")
    elif source == "file":
        named = (env.get(FILE_SETTING) or "").strip()
        if not named:
            found.append(f"{SOURCE_SETTING}=file needs {FILE_SETTING}, a recording to play through")
        elif not Path(named).is_file():
            found.append(f"{FILE_SETTING}={named!r} is not a file")
    raw = env.get(WINDOW_SETTING)
    if raw is not None and raw.strip():
        try:
            window = float(raw)
        except ValueError:
            window = float("nan")
        low, high = WINDOW_SECONDS
        if not low <= window <= high:
            found.append(f"{WINDOW_SETTING}={raw!r} is not a number of seconds from {low:g} to "
                         f"{high:g}")
    token = env.get(TOKEN_SETTING)
    if token is not None and token.strip() and not _header_value(token.strip()):
        # The value is not repeated: it is a secret.
        found.append(f"{TOKEN_SETTING} is not a value joe can send in a header: no spaces, line "
                     f"breaks or characters beyond ASCII")
    start = env.get(START_SETTING)
    if start is not None and start.strip().lower() not in _ON + _OFF:
        found.append(f"{START_SETTING}={start!r} is neither 1 nor 0")
    return found


def settings(environ: Mapping[str, str] | None = None) -> Settings:
    """The settings as they stand: what the page kept, else the environment, else the
    default. ValueError naming the first that cannot be read."""
    env = _environ(environ)
    problems = settings_problems(env) + kept_problems(env)
    if problems:
        raise ValueError(problems[0])
    return _chosen(env, _kept_read(), _token_read())


def as_they_stand(environ: Mapping[str, str] | None = None) -> tuple[Settings, list[str]]:
    """The settings as the page shows them, and each problem with them, in sentences:
    a kept value that cannot be read now, or a kept file that does not read, is left
    out and its setting is the environment's or the default; the rest are as
    `settings` has them. For saying what is kept; a listener starts on `settings`."""
    env = _environ(environ)
    problems = settings_problems(env) + kept_problems(env)
    if settings_problems(env):
        # A joe that started read these; one unreadable since (a recording removed)
        # leaves the workshop's environment out of what is shown.
        env = {k: v for k, v in env.items() if k not in WORKSHOP_SETTINGS}
    page = {name: value for name, value in _kept_read(quiet=True).items()
            if not _problems_of({name: value}, env)}
    try:
        kept = _token_read()
    except ValueError:
        kept = None
    return _chosen(env, page, kept), problems


def _chosen(env: Mapping[str, str], page: dict, kept: tuple[str, str] | None) -> Settings:
    named = (env.get(FILE_SETTING) or "").strip()
    raw = env.get(WINDOW_SETTING)
    came = {}

    def chosen(name, setting, from_env, default):
        if name in page:
            came[name] = "page"
            return page[name]
        if setting is not None and (env.get(setting) or "").strip():
            came[name] = "environment"
            return from_env
        came[name] = "default"
        return default

    hub = chosen("hub", HUB_SETTING, (env.get(HUB_SETTING) or "").strip().rstrip("/"), DEFAULT_HUB)
    window = chosen("window", WINDOW_SETTING,
                    float(raw) if raw is not None and raw.strip() else DEFAULT_WINDOW, DEFAULT_WINDOW)
    start = chosen("start", START_SETTING,
                   (env.get(START_SETTING) or "").strip().lower() in _ON, False)
    machine = chosen("machine", None, None, None)
    device = chosen("device", None, None, None)
    # A token goes to the hub it was given for: the page's to the hub it was kept for,
    # the environment's to the environment's hub. A hub changed since is sent neither.
    token, came["token"] = None, None
    if kept is not None and kept[0] == hub:
        token, came["token"] = kept[1], "page"
    elif (env.get(TOKEN_SETTING) or "").strip() and _env_hub(env) == hub:
        token, came["token"] = env[TOKEN_SETTING].strip(), "environment"
    came["source"] = "environment" if (env.get(SOURCE_SETTING) or "").strip() else "default"
    return Settings(
        hub=hub,
        source=(env.get(SOURCE_SETTING) or DEFAULT_SOURCE).strip().lower(),
        file=Path(named) if named else None,
        window=float(window),
        token=token,
        machine=machine,
        device=device,
        start=bool(start),
        came_from=came,
        token_kept_for=kept[0] if kept is not None else None,
    )


def _env_hub(env: Mapping[str, str]) -> str:
    return (env.get(HUB_SETTING) or DEFAULT_HUB).strip().rstrip("/")


def starts_with_the_api(environ: Mapping[str, str] | None = None) -> bool:
    """Whether the listener starts as the API does: the page's **Listen whenever joe
    starts**, else `JOE_WORKSHOP_START=1`."""
    page = _kept_read(quiet=True)
    if "start" in page:
        return page["start"] is True
    return (_environ(environ).get(START_SETTING) or "").strip().lower() in _ON


# --- what the page keeps ------------------------------------------------------------------------
#
# A person chooses the workshop's hub, machine, microphone, window and token on joe's
# page (the Workshop window). The choices are kept under Data/, which is ignored, as
# `Modules/Voice.py` keeps the voice microphone: they are facts about one machine, not
# the project. The token is a file of its own, readable by this account alone, written
# and removed but never read back by any route. What the page kept wins over the
# environment; the environment is what a joe started with no page uses.

DATA = Path(__file__).resolve().parents[1] / "Data"
TOKEN_FORMAT = "joe.workshop-token/1"
KEPT = DATA / "workshop.json"
TOKEN_FILE = DATA / "workshop-token"
# Where a kept file that does not read is moved when a person next keeps a choice.
SET_ASIDE = ".unreadable"
KEPT_FORMAT = "joe.workshop-settings/1"
KEPT_NAMES = ("hub", "window", "start", "machine", "device")
MACHINE_KEYS = ("kind", "port", "path", "identity")
DEVICE_KEYS = ("index", "name", "hostapi")


def _kept_read(quiet: bool = False) -> dict:
    """What the page kept, or nothing when it kept nothing. A file that does not read
    -- not JSON, not UTF-8, not readable by this account -- is a ValueError, a
    problem (`kept_problems`), and with `quiet` read as nothing kept."""
    try:
        text = KEPT.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as error:
        if quiet:
            return {}
        raise ValueError(f"it cannot be read: {getattr(error, 'strerror', None) or error}") from error
    try:
        data = json.loads(text)
        if not isinstance(data, dict) or not isinstance(data.get("settings"), dict):
            raise ValueError("it holds no settings")
        return {k: v for k, v in data["settings"].items() if k in KEPT_NAMES}
    except ValueError:
        if quiet:
            return {}
        raise


def _token_read() -> tuple[str, str] | None:
    """The kept token and the hub it was kept for, `(hub, token)`, or None when none is
    kept. ValueError for a file that cannot be read, whose message never holds what is
    in it."""
    try:
        text = TOKEN_FILE.read_text(encoding="ascii")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f"{TOKEN_FILE} cannot be read ({type(error).__name__}): forget the "
                         f"token on the page and keep it again") from None
    try:
        data = json.loads(text)
        hub, token = data["hub"], data["token"]
        if data.get("format") != TOKEN_FORMAT or not isinstance(hub, str) or not isinstance(token, str):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise ValueError(f"{TOKEN_FILE} cannot be read (it names no hub it is for): forget the "
                         f"token on the page and keep it again") from None
    return (hub, token) if token.strip() else None


def _machine_problem(value) -> str | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        return "a machine is the hub's machine: {kind, port, path, identity}, or null for every one"
    if not any(isinstance(value.get(k), str) and value[k] for k in ("path", "identity", "port")):
        return "a machine names its path, its identity or its port, as the hub's jobs do"
    if any(k in value and value[k] is not None and not isinstance(value[k], str)
           for k in MACHINE_KEYS):
        return "a machine's kind, port, path and identity are words"
    return None


def _device_problem(value) -> str | None:
    if value is None:
        return None
    if (not isinstance(value, dict) or not isinstance(value.get("name"), str)
            or not isinstance(value.get("hostapi"), str)
            or not isinstance(value.get("index"), int) or isinstance(value.get("index"), bool)):
        return ("a microphone is one of joe's inputs as it lists them: {index, name, hostapi}, "
                "or null for the default input")
    return None


def _problems_of(values: dict, environ: Mapping[str, str]) -> list[str]:
    found = []
    for name in values:
        if name not in KEPT_NAMES:
            found.append(f"{name!r} is no workshop setting; they are {', '.join(KEPT_NAMES)}")
    if "hub" in values:
        hub = values["hub"]
        problem = (hub_problem(hub.strip().rstrip("/"), environ) if isinstance(hub, str)
                   else "the hub is an address, http://host[:port]")
        if problem:
            found.append(problem.replace(f"{HUB_SETTING}=", "the hub "))
    if "window" in values:
        low, high = WINDOW_SECONDS
        window = values["window"]
        if (isinstance(window, bool) or not isinstance(window, (int, float))
                or not low <= window <= high):
            found.append(f"a window is a number of seconds from {low:g} to {high:g}")
    if "start" in values and not isinstance(values["start"], bool):
        found.append("whether joe listens whenever it starts is true or false")
    for problem in (_machine_problem(values.get("machine")), _device_problem(values.get("device"))):
        if problem:
            found.append(problem)
    return found


def kept_problems(environ: Mapping[str, str] | None = None) -> list[str]:
    """Each setting the page kept that cannot be read now, in a sentence."""
    found = []
    try:
        page = _kept_read()
    except ValueError as error:
        found.append(f"{KEPT} does not read ({error}): choose the workshop's settings again on "
                     f"the page, and it is set aside as {KEPT.name}{SET_ASIDE}")
        page = {}
    found += [f"{problem} (kept in {KEPT})" for problem in _problems_of(page, _environ(environ))]
    try:
        _token_read()
    except ValueError as error:
        found.append(str(error))
    return found


def keep(changes: dict, environ: Mapping[str, str] | None = None) -> Settings:
    """Keep what a person chose on the page, over what was kept; `null` takes a choice
    back to the environment's or the default. ValueError naming each that cannot be
    kept, and nothing is written then."""
    if not isinstance(changes, dict):
        raise ValueError("the settings are an object of the settings to change")
    env = _environ(environ)
    taken_back = {name for name, value in changes.items()
                  if value is None and name in ("hub", "window", "start")}
    values = {name: value for name, value in changes.items() if name not in taken_back}
    problems = _problems_of(values, env)
    if problems:
        raise ValueError("; ".join(problems))
    try:
        page = _kept_read()
    except ValueError:
        # Not read as fewer: what it holds is kept beside, and the choice made is the
        # first of the settings kept again.
        page = {}
        try:
            os.replace(KEPT, KEPT.with_name(KEPT.name + SET_ASIDE))
        except OSError as error:
            raise ValueError(f"{KEPT} does not read, and cannot be set aside: {error}") from error
    for name in taken_back:
        page.pop(name, None)
    for name, value in values.items():
        if name == "hub":
            value = value.strip().rstrip("/")
        elif name == "window":
            value = float(value)
        elif name == "machine" and value is not None:
            value = {k: value.get(k) for k in MACHINE_KEYS}
        elif name == "device" and value is not None:
            value = {k: value[k] for k in DEVICE_KEYS}
        page[name] = value
    DATA.mkdir(parents=True, exist_ok=True)
    _write_whole(KEPT, json.dumps({"format": KEPT_FORMAT, "settings": page}, indent=2) + "\n")
    return as_they_stand(env)[0]


def keep_token(token, hub: str) -> None:
    """Keep the token `hub` showed for joe, readable by this account alone. It is sent
    to that hub and no other: a hub chosen after is sent none until its own is kept.
    ValueError for a value joe could not send in a header; the message never repeats
    it."""
    if not isinstance(token, str) or not token.strip() or not _header_value(token.strip()):
        raise ValueError("a token is the one the hub showed for joe: no spaces, line breaks or "
                         "characters beyond ASCII")
    DATA.mkdir(parents=True, exist_ok=True)
    _write_whole(TOKEN_FILE, json.dumps({"format": TOKEN_FORMAT, "hub": hub.rstrip("/"),
                                         "token": token.strip()}) + "\n", mode=0o600)


def forget_token() -> None:
    """The kept token removed; the environment's, if any, is used again. ValueError for
    one that cannot be removed."""
    try:
        TOKEN_FILE.unlink(missing_ok=True)
    except OSError as error:
        raise ValueError(f"{TOKEN_FILE} cannot be removed ({type(error).__name__}): remove it "
                         f"where joe runs") from None


def _write_whole(path: Path, text: str, mode: int = 0o600) -> None:
    """`text` written beside `path` and moved over it, readable by this account alone."""
    temporary = path.with_name(f".{path.name}.writing")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        if hasattr(os, "fchmod"):  # not on Windows, where the mode given to os.open is all there is
            os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
            fd = -1
            out.write(text)
    finally:
        if fd != -1:
            os.close(fd)
    os.replace(temporary, path)


def described(chosen: Settings, environ: Mapping[str, str] | None = None) -> dict:
    """The settings as the page reads them: each value and where it came from, the
    token only as whether one is set. Nothing secret is in it."""
    return {
        "hub": chosen.hub,
        "machine": chosen.machine,
        "device": chosen.device,
        "window_seconds": chosen.window,
        "start": chosen.start,
        "source": chosen.source,
        "token": {"set": bool(chosen.token), "from": chosen.came_from.get("token"),
                  "kept_for": chosen.token_kept_for},
        "from": {name: chosen.came_from.get(name)
                 for name in ("hub", "machine", "device", "window", "start", "source")},
        "hosts": _hosts(_environ(environ)),
    }


def at_machine(machine: dict | None, chosen: dict | None) -> bool:
    """Whether a job's `machine` is the machine the microphone is at. Nothing chosen
    is every machine. They are the same machine by the node the port is pinned to when
    both name one, else by the board's identity, else by the port."""
    if chosen is None:
        return True
    machine = machine or {}
    for key in ("path", "identity", "port"):
        mine, theirs = chosen.get(key), machine.get(key)
        if mine and theirs:
            return mine == theirs
    return False


def machines_of(snapshot) -> list[dict]:
    """The machines a hub's `jobs` surface names, each once, by what names it: those that
    ran a job there, newest first."""
    jobs = ((snapshot or {}).get("snapshot") or {}).get("jobs") if isinstance(snapshot, dict) else None
    seen, found = set(), []
    for body in jobs if isinstance(jobs, list) else []:
        machine = body.get("machine") if isinstance(body, dict) else None
        if not isinstance(machine, dict):
            continue
        mine = {k: machine.get(k) if isinstance(machine.get(k), str) else None for k in MACHINE_KEYS}
        name = mine["path"] or mine["identity"] or mine["port"]
        if not name or name in seen:
            continue
        seen.add(name)
        found.append(mine)
    return found


# --- the stream -----------------------------------------------------------------------------


class StreamError(Exception):
    """A stream joe will not go on reading: an event larger than it will hold."""


@dataclass(frozen=True)
class Message:
    """One server-sent event: its `id` (None when it named none), its `event`
    name (`message` when it named none) and its `data`, lines joined by \\n."""

    id: str | None
    event: str
    data: str


@dataclass
class Parser:
    """Server-sent events, a line at a time, as the HTML living standard reads
    them: a blank line dispatches, a line starting `:` is a comment, a field
    has an optional space after its colon, and an `id` with a NUL in it is
    ignored. `last_id` is the newest id seen, kept across messages; `comments`
    counts the lines that said only that the stream is still there."""

    last_id: str | None = None
    comments: int = 0
    _id: str | None = field(default=None, repr=False)
    _event: str = field(default="", repr=False)
    _data: list[str] = field(default_factory=list, repr=False)
    _size: int = field(default=0, repr=False)

    def reset(self) -> None:
        """Forget a half-read event, as a new connection does; `last_id` stays."""
        self._id, self._event, self._data, self._size = None, "", [], 0

    def feed(self, line: str) -> Message | None:
        line = line.rstrip("\r\n")
        if line == "":
            message = None
            if self._data:
                message = Message(self._id, self._event or "message", "\n".join(self._data))
            self.reset()
            return message
        if line.startswith(":"):
            self.comments += 1
            return None
        name, _, value = line.partition(":")
        value = value[1:] if value.startswith(" ") else value
        if name == "data":
            self._size += len(value) + 1
            if self._size > EVENT_LIMIT:
                self.reset()
                raise StreamError(f"an event larger than {EVENT_LIMIT} bytes")
            self._data.append(value)
        elif name == "event":
            self._event = value
        elif name == "id" and "\0" not in value:
            self._id = value
            self.last_id = value
        return None


def lines(text: str) -> Iterator[str]:
    """`text` a line at a time, as a stream of it would be read."""
    yield from text.splitlines()


# --- the fold -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Transition:
    """A job that began running, ended, or changed stage while it ran, as the fold saw it."""

    kind: str  # "began", "ended" or "stage"
    job: dict


def _job(body) -> dict | None:
    """What the fold keeps of a job as the hub keeps it, or None for a body
    that is not one."""
    if not isinstance(body, dict) or not isinstance(body.get("id"), str):
        return None
    if not isinstance(body.get("outcome"), str):
        return None
    machine = body.get("machine") if isinstance(body.get("machine"), dict) else {}
    progress = body.get("progress")
    # A job's stage is its own or in its detail, as the hub says it; a hub that
    # says none leaves it unknown.
    detail = body.get("detail") if isinstance(body.get("detail"), dict) else {}
    stage = body.get("stage") if isinstance(body.get("stage"), str) else detail.get("stage")
    return {
        "id": body["id"],
        "kind": body.get("kind"),
        "machine": {key: machine.get(key) for key in ("kind", "port", "path", "identity")},
        "site": body.get("site"),
        "started_at": body.get("started_at"),
        "finished_at": body.get("finished_at"),
        "outcome": body["outcome"],
        "stage": stage if isinstance(stage, str) else None,
        "progress": progress if isinstance(progress, (int, float)) and not isinstance(progress, bool)
        else None,
    }


class Changes:
    """The hub's jobs, folded: which are running, on which machine, since when.

    `seed` takes the whole of the `jobs` surface; `apply` takes each message of
    the stream. Both answer the `Transition`s they made, a job counting as
    having begun when it is first seen running and as having ended when a job
    seen running is not. A message the fold cannot read is counted in
    `ignored` and changes nothing. After `missed`, `stale` is True until the
    next `seed`: some changes were let go, and the jobs must be read again.
    """

    def __init__(self):
        self.jobs: dict[str, dict] = {}
        self.following: list[str] = []
        self.last_seq: int | None = None
        self.events = 0
        self.missed = 0
        self.ignored = 0
        self.other: dict[str, int] = {}
        self.stale = False

    def running(self) -> list[dict]:
        """The jobs running now, the longest running first."""
        found = [job for job in self.jobs.values() if job["outcome"] == "running"]
        return sorted(found, key=lambda job: (job["started_at"] or "", job["id"]))

    def is_running(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        return job is not None and job["outcome"] == "running"

    def _set(self, job: dict) -> list[Transition]:
        before = self.jobs.get(job["id"])
        was = before is not None and before["outcome"] == "running"
        now = job["outcome"] == "running"
        self.jobs[job["id"]] = job
        self._trim()
        if now and not was:
            return [Transition("began", job)]
        if was and not now:
            return [Transition("ended", job)]
        if now and was and job["stage"] != before["stage"]:
            return [Transition("stage", job)]
        return []

    def _trim(self) -> None:
        ended = [job_id for job_id, job in self.jobs.items() if job["outcome"] != "running"]
        for job_id in ended[:-ENDED_KEPT]:
            del self.jobs[job_id]

    def seed(self, snapshot) -> list[Transition]:
        """The jobs surface read whole: `{"jobs": [...]}`, or the answer of
        `GET /surfaces/jobs`, whose `snapshot` holds it. A job running here that
        the snapshot does not hold running has ended."""
        if isinstance(snapshot, dict) and isinstance(snapshot.get("snapshot"), dict):
            snapshot = snapshot["snapshot"]
        listed = snapshot.get("jobs") if isinstance(snapshot, dict) else None
        if not isinstance(listed, list):
            self.ignored += 1
            return []
        read = [job for job in map(_job, listed) if job is not None]
        self.ignored += len(listed) - len(read)
        done: list[Transition] = []
        held = {job["id"] for job in read}
        for job_id, job in list(self.jobs.items()):
            if job["outcome"] == "running" and job_id not in held:
                gone = {**job, "outcome": "unknown"}
                self.jobs[job_id] = gone
                done.append(Transition("ended", gone))
        for job in read:
            done.extend(self._set(job))
        self.stale = False
        return done

    def apply(self, message: Message) -> list[Transition]:
        if message.event == "surfaces":
            data = self._data(message)
            if isinstance(data, dict) and isinstance(data.get("following"), list):
                self.following = [name for name in data["following"] if isinstance(name, str)]
            else:
                self.ignored += 1
            return []
        if message.event == "missed":
            data = self._data(message)
            count = data.get("missed") if isinstance(data, dict) else None
            self.missed += count if isinstance(count, int) and count > 0 else 0
            # Whatever it says, changes were let go: read the jobs again.
            self.stale = True
            return []
        if message.event != "change":
            return []
        data = self._data(message)
        if (not isinstance(data, dict) or data.get("format") != CHANGE_FORMAT
                or not isinstance(data.get("surface"), str)):
            self.ignored += 1
            return []
        self.events += 1
        seq = data.get("seq")
        if isinstance(seq, int) and not isinstance(seq, bool):
            self.last_seq = seq
        if data["surface"] != SURFACE:
            self.other[data["surface"]] = self.other.get(data["surface"], 0) + 1
            return []
        job = _job(data.get("body"))
        if job is None:
            self.ignored += 1
            return []
        return self._set(job)

    def _data(self, message: Message):
        try:
            return json.loads(message.data)
        except ValueError:
            return None


# --- the hub -----------------------------------------------------------------------------


class NotAskedOfAHub(Exception):
    """A request joe makes of no hub: only `GET /surfaces...` and `POST
    /surfaces/contributed` are ever sent."""


class HubError(Exception):
    """The hub could not be read: not reached, or answered with an error."""


@dataclass(frozen=True)
class Answer:
    """What the hub said to a post: its status, its words, and its body."""

    status: int
    detail: str
    body: dict | None = None


_ASKED = (("GET", re.compile(r"^/surfaces(/[a-z_]+)?$")),
          ("POST", re.compile(r"^/surfaces/contributed$")))


def _asked(method: str, path: str) -> None:
    for allowed, shape in _ASKED:
        if method == allowed and shape.match(path):
            return
    raise NotAskedOfAHub(f"{method} {path}: joe asks a hub for its surfaces and posts to "
                         f"/surfaces/contributed, and nothing else")


class Stream:
    """An open `GET /surfaces/events`; `lines` reads it, `close` ends it from
    any thread."""

    def __init__(self, response: httpx.Response):
        self._response = response

    def lines(self) -> Iterator[str]:
        yield from self._response.iter_lines()

    def close(self) -> None:
        """End the stream at once, even while another thread waits in `lines` for the
        hub's next line: the socket is shut down first, which wakes that wait, as
        closing it alone does not on Linux (the hub says something only every 15 s)."""
        network = self._response.extensions.get("network_stream")
        try:
            sock = network.get_extra_info("socket") if network is not None else None
            if sock is not None:
                sock.shutdown(socket.SHUT_RDWR)
        except (OSError, AttributeError):  # already shut, or not a socket of its own
            pass
        try:
            self._response.close()
        except Exception:  # noqa: BLE001 -- closing a stream that has gone is not an error
            pass


class Hub:
    """The hub, as joe asks it. `transport` stands in for the network, as
    httpx's own does, so a test needs no hub."""

    def __init__(self, base: str, *, transport: httpx.BaseTransport | None = None,
                 member: str = "joe", token: str | None = None):
        self.base = base.rstrip("/")
        self.member = member
        # The member's secret, sent with a post alone. Kept out of every message.
        self._token = token or None
        # No redirect is followed: the hub is where it was named, and nowhere else.
        self._client = httpx.Client(
            base_url=self.base, transport=transport, follow_redirects=False,
            timeout=httpx.Timeout(10.0, read=40.0))

    def close(self) -> None:
        self._client.close()

    @property
    def token(self) -> bool:
        """Whether a token is sent; the token itself is never read back."""
        return self._token is not None

    @token.setter
    def token(self, token: str | None) -> None:
        """The token sent from the next post on."""
        self._token = token or None

    def read(self, surface: str, **words: str) -> dict:
        """`GET /surfaces/{surface}`: `{"surface", "frame", "words", "snapshot"}`."""
        path = f"/surfaces/{surface}"
        _asked("GET", path)
        try:
            answer = self._client.get(path, params=words or None)
        except httpx.HTTPError as error:
            raise HubError(f"{self.base} did not answer: {error}") from error
        if answer.status_code != 200:
            raise HubError(f"GET {path} answered {answer.status_code}")
        try:
            body = answer.json()
        except ValueError as error:
            raise HubError(f"GET {path} did not answer JSON") from error
        if not isinstance(body, dict):
            raise HubError(f"GET {path} did not answer an object")
        return body

    def follow(self, names: list[str], last_id: str | None = None) -> Stream:
        """Open `GET /surfaces/events?names=`, after `last_id` when there is one."""
        path = "/surfaces/events"
        _asked("GET", path)
        headers = {"Accept": "text/event-stream", "Cache-Control": "no-cache"}
        if last_id is not None:
            headers["Last-Event-ID"] = last_id
        try:
            request = self._client.build_request(
                "GET", path, params={"names": ",".join(names)}, headers=headers)
            response = self._client.send(request, stream=True)
        except httpx.HTTPError as error:
            raise HubError(f"{self.base} did not answer: {error}") from error
        if response.status_code != 200:
            response.close()
            raise HubError(f"GET {path} answered {response.status_code}")
        return Stream(response)

    def contribute(self, observation: dict) -> Answer:
        """`POST /surfaces/contributed`. A status the hub answered is an
        `Answer`, whatever it is; a hub not reached is a `HubError`."""
        path = "/surfaces/contributed"
        _asked("POST", path)
        payload = json.dumps(observation)
        if len(payload.encode("utf-8")) > BODY_LIMIT:
            raise ValueError(f"an observation of more than {BODY_LIMIT} bytes is one the hub refuses")
        try:
            headers = {"Content-Type": "application/json"}
            if self._token:
                headers["Authorization"] = f"Bearer {self._token}"
            answer = self._client.post(path, content=payload, headers=headers)
        except httpx.HTTPError as error:
            raise HubError(f"{self.base} did not answer: {error}") from error
        body = None
        try:
            parsed = answer.json()
            body = parsed if isinstance(parsed, dict) else None
        except ValueError:
            pass
        detail = ""
        if body is not None and "detail" in body:
            detail = body["detail"] if isinstance(body["detail"], str) else json.dumps(body["detail"])
        elif body is None:
            detail = answer.text[:200]
        return Answer(answer.status_code, detail, body)
