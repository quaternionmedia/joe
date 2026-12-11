"""A written score: what it sounds, when, and who plays it."""

import copy
from collections.abc import Callable
from pathlib import Path

import numpy as np
from music21 import bar, chord, clef, converter, expressions, key, meter, note, spanner, stream

from Modules.Scoring import Played
from Modules.Sections import BRASS, STRINGS, WOODWINDS

SUFFIXES = {".mxl", ".musicxml", ".xml", ".mid", ".midi"}  # of the files a score is read from

SAME_MOMENT = 0.03  # seconds within which two players of a pitch are one note
# Slashes through a note's stem say to strike it again and again: one, in
# quavers, two, in semiquavers, and each stroke is a note. Three or more are a
# shimmer, and one note.
MEASURED = 2
FLAGS = {"eighth": 1, "16th": 2, "32nd": 3}  # what a note has of its own, which slashes add to
# Whose part it is, by a word in its name: the first that is there, so a
# contrabassoon is not a contrabass. The timpani are in no section.
PLAYERS = {"bassoon": WOODWINDS, "flute": WOODWINDS, "piccolo": WOODWINDS, "oboe": WOODWINDS, "clarinet": WOODWINDS,
           "horn": BRASS, "trumpet": BRASS, "trombone": BRASS, "tuba": BRASS,
           "viol": STRINGS, "cello": STRINGS, "bass": STRINGS}


def read(path: Path) -> stream.Score:
    """A score, every part at the pitch it sounds."""
    music = converter.parse(str(path), forceSource=True)
    if not isinstance(music, stream.Score) or not music.parts:
        raise ValueError(f"{path.name} is no score of parts")
    return music.toSoundingPitch()


def section(name: str | None) -> str:
    """The section a part is in, by its name."""
    return next((section for word, section in PLAYERS.items() if word in (name or "").lower()), "")


def by_clock(music: stream.Score, quarters: list, times: list,
             plays: Callable[[int, str | None], str] = lambda index, name: section(name)) -> list[Played]:
    """Every note of a score, by a recording's clock: its quarter notes, and
    the seconds they fall at, in step. `plays` says the section of a part, by
    its place and its name."""
    notes = []
    for index, part in enumerate(music.parts):
        if "triangle" in (part.partName or "").lower():
            continue  # it has no pitch to find
        theirs = plays(index, part.partName)
        for begins, ends, pitches in sounded(part):
            if quarters[0] <= begins <= quarters[-1]:  # the clock says no more
                start, end = np.interp([begins, ends], quarters, times)
                notes.extend(Played(float(start), float(end), pitch, theirs) for pitch in pitches)
    return notes


def played(notes: list[Played], seconds: float, section: str | None = None) -> list[Played]:
    """The notes beginning in the first `seconds`, all of them or a section's,
    a pitch that several players begin together counted once."""
    once: list[Played] = []
    for one in sorted(notes, key=lambda one: (one.pitch, one.start, one.end, one.section)):
        if not 0 <= one.start < seconds or (section and one.section != section):
            continue
        end = max(one.end, one.start + 0.05)
        if once and once[-1].pitch == one.pitch and one.start - once[-1].start <= SAME_MOMENT:
            once[-1] = Played(once[-1].start, max(end, once[-1].end), one.pitch, section or "")
        else:
            once.append(Played(one.start, end, one.pitch, section or ""))
    return once


def sounded(part: stream.Part):
    """Each note or chord of a part, tied ones joined, as the quarter notes it
    begins and ends at and its pitches: as it is played, so a note written
    with a slash or two through its stem is each of its strokes. Grace notes,
    whose moment a score does not say, are left out."""
    for one in part.flatten().stripTies().notes:
        if one.duration.quarterLength and one.pitches:
            begins, lasts = float(one.offset), float(one.duration.quarterLength)
            pitches = [pitch.midi for pitch in one.pitches]
            strokes = max(1, round(lasts / stroke)) if (stroke := _stroke(one)) else 1
            for place in range(strokes):
                yield begins + lasts * place / strokes, begins + lasts * (place + 1) / strokes, pitches


def _stroke(one: note.NotRest) -> float:
    """The quarter notes each stroke of a note lasts, where slashes through
    its stem say it is struck again and again in time; or nought."""
    slashes = next((mark.numberOfMarks for mark in one.expressions if isinstance(mark, expressions.Tremolo)), 0)
    if not 0 < slashes <= MEASURED:
        return 0.0
    kind = one.duration.components[0].type if one.duration.components else one.duration.type
    # In a triplet, its strokes are a triplet's.
    within = float(one.duration.tuplets[0].tupletMultiplier()) if one.duration.tuplets else 1.0
    return 4 / 2 ** (2 + FLAGS.get(kind, 0) + slashes) * within


def beaten(part: stream.Part) -> tuple[list[float], list[float]]:
    """The quarter notes a part's beats fall at, and its bars begin at."""
    beats, bars, time = [], [], meter.TimeSignature("4/4")
    for place, measure in enumerate(part.getElementsByClass(stream.Measure)):
        time = next(iter(measure.getElementsByClass(meter.TimeSignature)), time)
        begins, lasts = float(measure.offset), float(measure.duration.quarterLength)
        whole, step = float(time.barDuration.quarterLength), float(time.beatDuration.quarterLength)
        missing = max(0.0, whole - lasts) if place == 0 else 0.0  # a pickup is the end of a bar
        if not missing:
            bars.append(begins)
        beats += [begins + beat * step - missing for beat in range(time.beatCount)
                  if -1e-6 < beat * step - missing < lasts - 1e-6]
    return beats, bars


def begun_later(music: stream.Score, rests: float) -> stream.Score:
    """A score with so many quarter notes of rest before it, in bars anew."""
    later = stream.Score()
    for part in music.parts:
        moved = stream.Part()
        moved.partName, moved.partAbbreviation = part.partName, part.partAbbreviation
        for one in part.flatten():
            if isinstance(one, (note.Note, chord.Chord)):
                moved.insert(one.offset + rests, one)
            elif one.offset == 0 and not isinstance(one, note.Rest):
                moved.insert(0, one)
        moved.makeMeasures(inPlace=True)
        for measure in moved.getElementsByClass(stream.Measure):
            measure.makeRests(inPlace=True, fillGaps=True, timeRangeFromBarDuration=True)
        moved.makeTies(inPlace=True)
        later.insert(0, moved)
    return later


def played_through(music: stream.Score, order: tuple[tuple[float, float], ...]) -> stream.Score:
    """A score's bars in the order they are played, each stretch from one
    quarter note to another, so a repeat is written out."""
    through = stream.Score()
    for part in music.parts:
        bars = list(part.getElementsByClass(stream.Measure))
        played = stream.Part()
        played.partName, played.partAbbreviation = part.partName, part.partAbbreviation
        for since, until in order:
            for number, measure in enumerate(one for one in bars if since <= one.offset < until):
                again = copy.deepcopy(measure)
                again.leftBarline = again.rightBarline = None
                if number == 0:  # it says what the bars before it would have
                    for kind in (clef.Clef, key.KeySignature, meter.TimeSignature):
                        said = measure.getContextByClass(kind)
                        if said is not None and not again.getElementsByClass(kind):
                            again.insert(0, copy.deepcopy(said))
                again.number = len(played.getElementsByClass(stream.Measure)) + 1
                played.append(again)
        through.insert(0, played)
    return through


def repeated(part: stream.Part) -> tuple[tuple[float, float], ...]:
    """A part's quarter notes in the order they are played with its repeats:
    each stretch between repeat marks, as often as it is played, in the bars
    for that time through."""
    measures = list(part.getElementsByClass(stream.Measure))
    places = {id(one): place for place, one in enumerate(measures)}
    endings: dict[int, list[int]] = {}
    for bracket in part.recurse().getElementsByClass(spanner.RepeatBracket):
        for one in bracket.getSpannedElements():
            if id(one) in places:
                endings[places[id(one)]] = bracket.getNumberList()

    def marked(place: int, side: str, direction: str) -> bool:
        line = getattr(measures[place], f"{side}Barline")
        return isinstance(line, bar.Repeat) and line.direction == direction

    played, start, time, place = [], 0, 1, 0
    while place < len(measures):
        if place in endings and time not in endings[place]:
            place += 1
            continue
        if marked(place, "left", "start") and place != start:
            start, time = place, 1
        played.append(place)
        if marked(place, "right", "end"):
            if time == 1:
                time, place = 2, start
                continue
            start, time = place + 1, 1
        elif place in endings and place + 1 not in endings:
            start, time = place + 1, 1
        place += 1

    edges = [float(one.offset) for one in measures] + [float(part.highestTime)]
    stretches: list[list[int]] = []
    for place in played:
        if stretches and stretches[-1][1] == place:
            stretches[-1][1] = place + 1
        else:
            stretches.append([place, place + 1])
    return tuple((edges[since], edges[until]) for since, until in stretches)
