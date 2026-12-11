"""A score, and what joe heard of it, as two pieces of sheet music with the
same bars.

joe's `.mid` says when a note sounds in seconds, and nothing of beats or bars.
They are the score's here, through the piece's timing, so the two can be read
side by side: what joe's sheet shows of rhythm is joe's, and its barlines,
metre and key are not.
"""

import copy
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction

import numpy as np
from music21 import bar, chord, clef, key, layout, meter, note, pitch, stream, tempo, tie
from music21.instrument import Instrument

from evaluation.piece import SAME_MOMENT, Piece
from evaluation.score import Played, matches
from Modules.Sections import SECTIONS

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
    begins: float  # in quarter notes
    lasts: float
    second: float  # of the recording, when it begins
    due: int  # the notes the score has in it
    found: int  # the notes joe has
    right: int  # the notes joe has that the score does


@dataclass(frozen=True)
class Sheets:
    score: stream.Score
    heard: stream.Score
    bars: list[Bar]


def sheets(piece: Piece, found: list[Played], seconds: float) -> Sheets:
    """The bars of the recording's first `seconds`: the score's, and joe's."""
    quarters, times = piece.clock()
    score = _opening(piece.music(), float(np.interp(seconds, times, quarters)))
    if any(one.sharps for one in score.recurse().getElementsByClass(key.KeySignature)):
        _agree_on_key(score)
    else:
        _find_key(score)

    due = piece.played(seconds)
    pairs = matches(due, found)
    caught, right = {place for place, _ in pairs}, {place for _, place in pairs}
    _colour(score, quarters, times, due, caught)

    measures = list(score.parts[0].getElementsByClass(stream.Measure))
    edges = [float(one.offset) for one in measures] + [float(score.parts[0].highestTime)]
    starts = np.interp(edges, quarters, times)
    in_bar = [np.searchsorted(starts, [each.start for each in notes], side="right") - 1
              for notes in (due, found, [found[place] for place in sorted(right)])]
    bars = [Bar(one.number, edges[place], edges[place + 1] - edges[place], round(float(starts[place]), 3),
                *(int((which == place).sum()) for which in in_bar)) for place, one in enumerate(measures)]
    return Sheets(score, _heard(measures, bars, found, right, quarters, times), bars)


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


def _colour(score: stream.Score, quarters: list, times: list, due: list[Played], caught: set[int]) -> None:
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


def _heard(measures: list, bars: list[Bar], found: list[Played], right: set[int],
           quarters: list, times: list) -> stream.Score:
    """joe's notes on the score's bars: a stave above middle C and one below
    for each section that plays there."""
    heard = stream.Score()
    by_second = np.array(times) + np.arange(len(times)) * 1e-9  # so no two are the same
    for section in SECTIONS:
        theirs = [(place, one) for place, one in enumerate(found) if one.section == section]
        staves = []
        for high in (True, False):
            notes = [(float(np.interp(one.start, by_second, quarters)), float(np.interp(one.end, by_second, quarters)),
                      one.pitch, place in right) for place, one in theirs if (one.pitch >= MIDDLE_C) == high]
            end = bars[-1].begins + bars[-1].lasts
            notes = [one for one in notes if one[0] < end]
            if notes:
                staves.append(_stave(measures, bars, _rhythm(notes, quarters, times, end), high))
        for place, stave in enumerate(staves):
            stave.partName = section.capitalize() if place == 0 else ""
            heard.insert(0, stave)
        if len(staves) == 2:
            heard.insert(0, layout.StaffGroup(staves, symbol="brace", barTogether=True))
    return heard


def _rhythm(notes: list, quarters: list, times: list, end: float) -> list[tuple]:
    """Notes as a line of chords, (begins, ends, {pitch: whether it is right}),
    on a grid, each chord cut short where the next begins."""
    grids: dict[int, Fraction] = {}
    for beat in {int(begins) for begins, *_ in notes}:
        lasts = float(np.diff(np.interp([beat, beat + 1], quarters, times))[0])  # in seconds
        places = np.array([begins - beat for begins, *_ in notes if int(begins) == beat])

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


def _stave(measures: list, bars: list[Bar], line: list[tuple], high: bool) -> stream.Part:
    """A line of chords on a stave with the score's bars."""
    stave, sharps = stream.Part(), 0
    for place, (like, one) in enumerate(zip(measures, bars)):
        measure = stream.Measure(number=one.number)
        if place == 0:
            measure.insert(0, clef.TrebleClef() if high else clef.BassClef())
        for kind in (key.KeySignature, meter.TimeSignature):
            for said in like.getElementsByClass(kind):
                measure.insert(0, copy.deepcopy(said))
                sharps = said.sharps if kind is key.KeySignature else sharps
        begins = Fraction(one.begins).limit_denominator(48)
        ends = Fraction(one.begins + one.lasts).limit_denominator(48)
        at = begins
        for since, until, pitches in line:
            if since < ends and until > begins:
                inside = max(since, begins), min(until, ends)
                _write(measure, begins, at, inside[0], {}, sharps)
                _write(measure, begins, *inside, pitches, sharps, tied=(since < begins, until > ends))
                at = inside[1]
        _write(measure, begins, at, ends, {}, sharps)
        stave.append(measure)
    for measure in stave.getElementsByClass(stream.Measure):
        measure.makeBeams(inPlace=True)
    stave.makeAccidentals(inPlace=True, overrideStatus=True)
    stave.getElementsByClass(stream.Measure)[-1].rightBarline = bar.Barline("regular")
    return stave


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
