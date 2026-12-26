"""joe's sheet music and its chord chart, on paper: PDFs, to read from where
there is no joe, such as a sheet music reader on a stand.

`sheet` engraves a `Sheet`, and `chart` sets the chords joe hears on the bars
it hears them in. The two number their bars alike and letter their passages
alike, so either finds its place in the other.
"""

import json
from dataclasses import dataclass
from pathlib import Path

import typst
import verovio

from Modules import Sheet
from Modules.Chords import Chord, find_chords
from Modules.Transcribe import Music

ENGRAVER = {"pageWidth": 2100, "pageHeight": 2970, "scale": 45, "pageMarginTop": 220, "pageMarginBottom": 120,
            "pageMarginLeft": 100, "pageMarginRight": 100, "header": "none", "footer": "none", "breaks": "auto"}
ACROSS = 4  # bars to a line of the chart

# Typst's own fonts first, so a page is the same on every machine; a title in
# another script falls back on the machine's.
STYLE = """
#let said = json("said.json")
#set document(title: said.title, date: none)
#set text(font: ("Libertinus Serif",), size: 11pt)
"""

SHEET = STYLE + """
#set page(paper: "a4", margin: 0pt)
#for number in range(said.pages) {
  if number > 0 { pagebreak() }
  image(str(number + 1) + ".svg", width: 100%)
  if number == 0 {
    place(top + center, dy: 9mm, text(size: 18pt, said.title))
  }
  place(bottom + center, dy: -7mm, text(size: 8pt, fill: luma(90))[#said.foot, #(number + 1) of #said.pages])
}
"""

CHART = STYLE + """
#set page(paper: "a4", margin: (x: 15mm, top: 14mm, bottom: 16mm),
  footer: align(center, text(size: 8pt, fill: luma(90), context [#said.foot, #counter(page).display() of #counter(page).final().first()])))
#align(center, text(size: 18pt, said.title))
#align(center, text(size: 10pt, said.under))
#v(5mm)
#let cell(bar) = {
  let line = 0.8pt + black
  block(width: 100%, height: 15mm, stroke: (left: line, right: if bar.last { line }), inset: (x: 1.5mm, y: 0mm), {
    place(top + left, dx: -1.5mm, dy: -5mm, box(height: 4.5mm, align(horizon, {
      if bar.first { text(size: 7.5pt, fill: luma(90), str(bar.number)); h(1.5mm) }
      if bar.mark != "" { box(stroke: if bar.passage { 0.7pt + black }, inset: 1.5pt, text(size: 9pt, weight: "bold", bar.mark)) }
    })))
    let crowded = bar.beats.filter(beat => beat.root != "").len() > 2
    align(horizon, grid(columns: bar.beats.map(_ => 1fr), align: left,
      ..bar.beats.map(beat => if beat.root == "" { text(size: 12pt, fill: luma(120), "/") } else {
        text(size: if crowded { 9.5pt } else { 13pt }, weight: "bold",
          box(beat.root + beat.third + super(typographic: false, size: 0.65em, beat.more)))
      })))
  })
}
#for line in said.lines {
  block(breakable: false, above: 7mm, below: 0mm, grid(columns: (1fr,) * said.across, ..line.map(cell)))
}
"""

FOOT = "Heard by joe: check it against the recording"
# How each kind is written: beside its root, and raised after that.
KINDS = {"": ("", ""), "m": ("m", ""), "7": ("", "7"), "maj7": ("", "maj7"), "m7": ("m", "7"),
         "dim": ("\u00b0", ""), "dim7": ("\u00b0", "7"), "m7b5": ("m", "7\u266d5")}


def sheet(written: Sheet.Sheet, title: str, path: str | Path, foot: str = FOOT) -> None:
    """Write sheet music as a PDF."""
    pages = engraved(written)
    files = {f"{number}.svg": page.encode() for number, page in enumerate(pages, start=1)}
    _set(SHEET, {"title": title, "foot": foot, "pages": len(pages)}, path, files)


def engraved(written: Sheet.Sheet) -> list[str]:
    """Sheet music as its pages, each an SVG."""
    from music21.musicxml.m21ToXml import GeneralObjectExporter

    engraver = verovio.toolkit()
    engraver.setOptions(ENGRAVER)
    if not engraver.loadData(GeneralObjectExporter(written.music).parse().decode("utf-8")):
        raise ValueError("The sheet music could not be engraved.")
    return [engraver.renderToSVG(number) for number in range(1, engraver.getPageCount() + 1)]


@dataclass(frozen=True)
class Bar:
    """A bar of the chart: its number, the mark of a phrase that begins there
    and whether a passage does, and of each of its beats the chord that
    begins on it, if one does."""

    number: int
    mark: str
    passage: bool
    beats: tuple[Chord | None, ...]


def charted(music: Music) -> list[Bar]:
    """The bars joe hears, with their chords. The chord a line begins in is
    said again there."""
    beats = Sheet.throughout(music)
    chords = find_chords(music.notes, list(beats.seconds), list(beats.places))
    begins = {one.beat: one for one in chords}
    marks = {one.bar: one for one in Sheet.marks_heard(music)}
    edges, bars, sounding = beats.bars(), [], None
    for place, (bar, since, until) in enumerate(zip(Sheet.bars_heard(music), edges, edges[1:])):
        said = []
        for beat in range(since, until):
            begun = begins.get(beat)
            sounding = begun or sounding
            said.append(begun or (sounding if beat == since and place % ACROSS == 0 else None))
        mark = marks.get(bar.number)
        bars.append(Bar(bar.number, mark.name if mark else "", bool(mark and mark.passage), tuple(said)))
    return bars


def chart(music: Music, title: str, path: str | Path) -> None:
    """Write the chords joe hears as a PDF: four bars to a line, each chord on
    its beat, and a stroke for a beat the last one goes on through."""
    bars = charted(music)
    said = [{"number": bar.number, "mark": bar.mark, "passage": bar.passage, "first": place % ACROSS == 0,
             "last": place % ACROSS == ACROSS - 1 or place == len(bars) - 1,
             "beats": [_named(one, music.key.sharps) for one in bar.beats]} for place, bar in enumerate(bars)]
    lines = [said[since:since + ACROSS] for since in range(0, len(said), ACROSS)]
    _set(CHART, {"title": title, "under": _under(music), "foot": FOOT, "across": ACROSS, "lines": lines}, path)


def _named(one: Chord | None, sharps: int) -> dict[str, str]:
    """A chord as it is written in a key, in the parts it is set in."""
    if one is None:
        return {"root": "", "third": "", "more": ""}
    third, more = KINDS[one.kind]
    return {"root": _letter(one.root, sharps), "third": third, "more": more}


def _letter(pitch_class: int, sharps: int) -> str:
    """A pitch class by its name in a key."""
    return Sheet.spelled(60 + pitch_class, sharps).name.replace("-", "\u266d").replace("#", "\u266f")


def _under(music: Music) -> str:
    """The key, the beats of a bar and how fast they go."""
    tonic = (music.key.sharps * 7 + 9 * music.key.minor) % 12
    said = [f"{_letter(tonic, music.key.sharps)} {'minor' if music.key.minor else 'major'}", f"{music.beats.size} beats to a bar"]
    if len(music.beats.seconds) > 1:
        lasts = (music.beats.seconds[-1] - music.beats.seconds[0]) / (len(music.beats.seconds) - 1)
        said.append(f"about {round(60 / lasts)} beats a minute")
    return ", ".join(said)


def _set(template: str, said: dict, path: str | Path, files: dict[str, bytes] | None = None) -> None:
    """Set a page. What it says is handed over as data, never as Typst, so a
    title is its own letters whatever they are."""
    Path(path).write_bytes(typst.compile({"main": template.encode(), "said.json": json.dumps(said).encode(),
                                          **(files or {})}))
