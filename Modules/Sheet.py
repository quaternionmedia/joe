"""Sheet music: what joe hears in a recording, on the bars it hears, and a
score the recording is of, on the score's own.

Each says when in the recording its bars begin, so the two can be read side by
side while either is heard.
"""

from collections import Counter, deque
from collections.abc import Container
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

import numpy as np
from music21 import bar, chord, clef, expressions, key, layout, metadata, meter, note, pitch, stream, tempo, tie
from music21.instrument import Instrument

from Modules.Scoring import Played
from Modules.Sections import PLAYERS
from Modules.Transcribe import Music
from Modules.Written import SAME_MOMENT

# A note the score has and joe missed, or joe has and the score does not: a
# vermilion that stands apart from black however its colour is seen.
ASTRAY = "#C43302"

MIDDLE_C = 60
FASTEST = 0.09  # seconds: joe's rhythms are written in nothing shorter
HALVES = [Fraction(1, 2 ** power) for power in range(4)]  # of a quarter note
THIRDS = [Fraction(1, 3), Fraction(1, 6)]
# What a stretch of time is written in, the longest that fits first.
LENGTHS = [Fraction(length) for length in (4, 3, 2, 1)] + [
    Fraction(3, 4), Fraction(2, 3), Fraction(1, 2), Fraction(3, 8), Fraction(1, 3), Fraction(1, 4), Fraction(1, 6),
    Fraction(1, 8)]


@dataclass(frozen=True)
class Bar:
    number: int
    second: float  # of the recording, when it begins


@dataclass(frozen=True)
class Mark:
    """Where a phrase begins: its passage's letter, and after the passage's
    first phrase which of its phrases it is, as A, A2, A3, B."""

    name: str
    bar: int  # the number of the bar it begins
    second: float  # of the recording, when it begins
    passage: bool  # whether a passage begins with it


@dataclass(frozen=True)
class Sheet:
    music: stream.Score
    bars: list[Bar]
    marks: list[Mark] = field(default_factory=list)  # of what joe hears: a score's own are in it

    def write(self, path: str | Path) -> None:
        """As MusicXML."""
        self.music.write("musicxml", fp=path)


def written(music: stream.Score, quarters: list, times: list, seconds: float, due: list[Played] = (),
            caught: Container[int] = ()) -> Sheet:
    """A score, as far as a recording's first `seconds` go: `quarters` of its
    quarter notes and the `times` they fall at in the recording, in step. The
    notes due that were not caught are coloured."""
    score = _opening(music, float(np.interp(seconds, times, quarters)))
    if any(one.sharps for one in score.recurse().getElementsByClass(key.KeySignature)):
        _agree_on_key(score)
    else:
        _find_key(score)
    _colour(score, quarters, times, due, caught)
    measures = list(score.parts[0].getElementsByClass(stream.Measure))
    return Sheet(score, [Bar(one.number, round(float(np.interp(one.offset, quarters, times)), 3)) for one in measures])


def heard(music: Music, title: str = "", right: Container[int] | None = None) -> Sheet:
    """What joe hears, on the bars and in the key it hears: a stave above
    middle C and one below for each of the players there. When it is said
    which notes are right, by their places, the others are coloured."""
    beats = _throughout(music)
    beat = Fraction(3, 2) if beats.thirds else Fraction(1)
    quarters = [float(beat * place) for place in range(len(beats.seconds))]
    edges = beats.bars()
    ruled = [(beat * since, beat * until) for since, until in zip(edges, edges[1:])]
    pickup = beat * beats.places[0]  # what the first bar is without
    first = 0 if pickup else 1

    score = stream.Score()
    if title:
        score.insert(0, metadata.Metadata(title=title))
    for section in PLAYERS:
        staves = []
        for high in (True, False):
            notes = [(*np.interp([one.start, one.end], beats.seconds, quarters).tolist(), one.pitch,
                      right is None or place in right)
                     for place, one in enumerate(music.notes)
                     if one.section == section and (one.pitch >= MIDDLE_C) == high]
            if notes:
                line = _rhythm(notes, quarters, beats.seconds, quarters[-1])
                staves.append(_stave(ruled, first, pickup, beats.thirds, music.key.sharps, line, high))
                _name(staves[-1], f"{section}-{'high' if high else 'low'}")
        for place, stave in enumerate(staves):
            stave.partName = section.capitalize() if place == 0 else ""
            score.insert(0, stave)
        if len(staves) == 2:
            score.insert(0, layout.StaffGroup(staves, symbol="brace", barTogether=True))
    if not score.parts:
        score.insert(0, _stave(ruled, first, pickup, beats.thirds, music.key.sharps, [], True))
        _name(score.parts[0], "silence")
    marks = marks_heard(music)
    measures = {one.number: one for one in score.parts[0].getElementsByClass(stream.Measure)}
    for mark in marks:
        # A passage's letter in a box, as a rehearsal mark is; a phrase's mark plain.
        said = expressions.RehearsalMark(mark.name) if mark.passage else expressions.TextExpression(mark.name)
        said.placement = "above"
        measures[mark.bar].insert(0, said)
    return Sheet(score, bars_heard(music), marks)


def bars_heard(music: Music) -> list[Bar]:
    """The bars joe hears, which `heard` writes its notes on, and when each begins."""
    beats = _throughout(music)
    first = 0 if beats.places[0] else 1  # a first bar that is not whole has no number
    return [Bar(first + place, round(beats.seconds[edge], 3)) for place, edge in enumerate(beats.bars()[:-1])]


def marks_heard(music: Music) -> list[Mark]:
    """The phrases joe hears, by their marks, and the bar each begins."""
    beats = _throughout(music)
    first, edges = 0 if beats.places[0] else 1, beats.bars()[:-1]
    return [Mark(name, first + edges.index(place), round(beats.seconds[place], 3), name.isalpha())
            for place, name in beats.marks() if place in edges]


def _throughout(music: Music):
    """Its beats, from the recording's start to the end of the bar its last note ends in."""
    return music.beats.through(max((one.end for one in music.notes), default=0.0))


def _opening(music: stream.Score, until: float) -> stream.Score:
    """The bars that begin before a quarter note, of the parts that play in them."""
    opening = stream.Score()
    for part in music.parts:
        count = sum(one.offset < until for one in part.getElementsByClass(stream.Measure))
        kept = part.measures(0, count, indicesNotNumbers=True)
        bars = list(kept.getElementsByClass(stream.Measure))
        first = 0 if bars[0].number == 0 else 1
        for place, one in enumerate(bars):
            one.number = first + place
            one.leftBarline = one.rightBarline = None
        # It is at the pitch it sounds, and would be written out at another.
        for instrument in kept.recurse().getElementsByClass(Instrument):
            instrument.transposition = None
        for mark in list(kept.recurse().getElementsByClass(tempo.MetronomeMark)):
            if not mark.text or mark.textImplicit:  # a speed is the file's, and not the recording's
                kept.remove(mark, recurse=True)
        if kept.recurse().notes:
            opening.insert(0, kept)
    return opening


def _agree_on_key(score: stream.Score) -> None:
    """Give every part the key most of them are in. They sound in one key
    however they were written, but a clarinet's or a horn's may still say
    another."""
    staves = [list(part.getElementsByClass(stream.Measure)) for part in score.parts]
    for across in zip(*staves):
        said = [(measure, one) for measure in across for one in measure.getElementsByClass(key.KeySignature)]
        if said:
            sharps = Counter(one.sharps for _, one in said).most_common(1)[0][0]
            for measure, one in said:
                if one.sharps != sharps:
                    measure.replace(one, key.KeySignature(sharps))
    for part in score.parts:
        part.makeAccidentals(inPlace=True, overrideStatus=True)


def _find_key(score: stream.Score) -> None:
    """Give a score that says no key, as a `.mid` does not, the one it sounds
    in, and spell it so."""
    sharps = score.analyze("key").sharps
    if not sharps and score.recurse().getElementsByClass(key.KeySignature):
        return  # it says so, after all
    for part in score.parts:
        for said in list(part.recurse().getElementsByClass(key.KeySignature)):
            part.remove(said, recurse=True)
        part.getElementsByClass(stream.Measure)[0].insert(0, key.KeySignature(sharps))
        for one in part.recurse().notes:
            one.pitches = tuple(spelled(each.midi, sharps) for each in one.pitches)
        part.makeAccidentals(inPlace=True, overrideStatus=True)


def spelled(midi: int, sharps: int) -> pitch.Pitch:
    """A pitch as it is written in a key, which has so many sharps, or so many
    flats under nought: the names nearest the key's along the circle of fifths."""
    fifths = next(place for place in range(sharps - 3, sharps + 9) if place * 7 % 12 == midi % 12)
    name, accidental = "FCGDAEB"[(fifths + 1) % 7], (fifths + 1) // 7
    octave = (midi - accidental) // 12 - 1
    return pitch.Pitch(f"{name}{'#' * accidental if accidental > 0 else '-' * -accidental}{octave}")


def _colour(score: stream.Score, quarters: list, times: list, due: list[Played], caught: Container[int]) -> None:
    """Colour each note of a score that joe missed."""
    at: dict[int, list[tuple[float, bool]]] = {}
    for place, each in enumerate(due):
        at.setdefault(each.pitch, []).append((each.start, place in caught))
    for part in score.parts:
        held: dict[int, bool] = {}
        for one in part.recurse().notes:
            if one.duration.isGrace or not one.pitches:  # or it is a triangle's
                continue
            when = np.interp(float(one.getOffsetInHierarchy(part)), quarters, times)
            for sounding in one.notes if isinstance(one, chord.Chord) else [one]:
                midi = sounding.pitch.midi
                if sounding.tie is None or sounding.tie.type == "start":
                    near = min(at.get(midi, []), key=lambda each: abs(each[0] - when), default=(np.inf, True))
                    # Past the excerpt's end a bar may go on, unscored.
                    held[midi] = near[1] if abs(near[0] - when) <= 2 * SAME_MOMENT else True
                if not held.get(midi, True):
                    sounding.style.color = ASTRAY


def _rhythm(notes: list, quarters: list, times: list, end: float) -> list[tuple]:
    """Notes as a line of chords, (begins, ends, {pitch: whether it is right}),
    on a grid, each chord cut short where the next begins."""
    grids: dict[int, Fraction] = {}
    within: dict[int, list[float]] = {}
    for begins, *_ in notes:
        within.setdefault(int(begins), []).append(begins - int(begins))
    for beat, places in within.items():
        lasts = float(np.diff(np.interp([beat, beat + 1], quarters, times))[0])  # in seconds
        places = np.array(places)

        def finest(steps: list[Fraction]) -> Fraction:
            return next((step for step in reversed(steps) if step * lasts >= FASTEST), steps[0])

        def off(step: Fraction) -> float:
            """How far from its grid, as a share of its step."""
            return float(np.abs(places / float(step) - np.round(places / float(step))).mean())

        halves, thirds = finest(HALVES), finest(THIRDS)
        fits_thirds = len(places) > 1 and thirds * lasts >= FASTEST and off(thirds) < 0.6 * off(halves)
        grids[beat] = thirds if fits_thirds else halves

    def snap(quarter: float) -> Fraction:
        beat = int(quarter)
        step = grids.get(beat, Fraction(1, 4))
        return beat + round((quarter - beat) / float(step)) * step

    chords: dict[Fraction, list] = {}
    for begins, ends, midi, is_right in notes:
        begins = snap(begins)
        if begins < end:
            one = chords.setdefault(begins, [begins, {}])
            one[0] = max(one[0], snap(ends))
            one[1][midi] = one[1].get(midi, False) or is_right
    line, starts = [], sorted(chords)
    for begins, then in zip(starts, starts[1:] + [Fraction(end).limit_denominator(48)]):
        ends, pitches = chords[begins]
        ends = min(then, ends) if ends > begins else min(then, begins + grids.get(int(begins), Fraction(1, 4)))
        line.append((begins, ends, pitches))
    return line


def _stave(ruled: list[tuple], first: int, pickup: Fraction, thirds: bool, sharps: int, line: list[tuple],
           high: bool) -> stream.Part:
    """A line of chords on a stave, in bars from one quarter note to another."""
    stave, said, coming = stream.Part(), None, deque(line)
    for place, (begins, ends) in enumerate(ruled):
        measure = stream.Measure(number=first + place)
        lasts = ends - begins
        if place == 0:
            measure.insert(0, clef.TrebleClef() if high else clef.BassClef())
            measure.insert(0, key.KeySignature(sharps))
            measure.paddingLeft = pickup
            lasts += pickup
        if lasts != said:
            measure.insert(0, meter.TimeSignature(f"{2 * lasts}/8" if thirds else f"{lasts}/4"))
            said = lasts
        at = begins
        while coming and coming[0][0] < ends:
            since, until, pitches = coming[0]
            inside = max(since, begins), min(until, ends)
            _write(measure, begins, at, inside[0], {}, sharps)
            _write(measure, begins, *inside, pitches, sharps, tied=(since < begins, until > ends))
            at = inside[1]
            if until > ends:
                break  # and goes on in the next
            coming.popleft()
        _write(measure, begins, at, ends, {}, sharps)
        stave.append(measure)
    for measure in stave.getElementsByClass(stream.Measure):
        measure.makeBeams(inPlace=True)
    stave.makeAccidentals(inPlace=True, overrideStatus=True)
    stave.getElementsByClass(stream.Measure)[-1].rightBarline = bar.Barline("regular")
    return stave


def _name(stave: stream.Part, name: str) -> None:
    """Name a stave in its file, which would otherwise be named at random."""
    player = Instrument()
    player.partId = name
    stave.insert(0, player)


def _write(measure: stream.Measure, zero: Fraction, since: Fraction, until: Fraction, pitches: dict[int, bool],
           sharps: int, tied: tuple[bool, bool] = (False, False)) -> None:
    """Write a chord, or a rest of no pitches, from one quarter note to
    another: tied notes where one length will not do, and to the bars before
    and after if it is said to be."""
    lengths, at = [], since
    while at < until:
        room = until - at
        if at.denominator > 1:  # to the next beat, so the beats can be seen
            room = min(room, 1 - at % 1)
        length = next((each for each in LENGTHS if each <= room), room)
        lengths.append((at, length))
        at += length
    for place, (at, length) in enumerate(lengths):
        if not pitches:
            one = note.Rest(quarterLength=length)
        else:
            names = [note.Note(spelled(midi, sharps)) for midi in sorted(pitches)]
            for each, midi in zip(names, sorted(pitches)):
                if not pitches[midi]:
                    each.style.color = ASTRAY
            one = names[0] if len(names) == 1 else chord.Chord(names)
            one.quarterLength = length
            first = place == 0 and not tied[0]
            last = place == len(lengths) - 1 and not tied[1]
            if not (first and last):
                one.tie = tie.Tie("start" if first else "stop" if last else "continue")
        measure.insert(at - zero, one)
