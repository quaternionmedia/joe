# joe's page

The page joe serves at `/joe/` on its API's port (`uv run joe backend --allow
all`), or from the dev server at `http://localhost:3000/joe/` (`uv run joe
dev`): a dock of windows, and below it the first-run hint and the transport.

## Where each job is done

Each job a person does with joe has one place it is done, and a program that
needs it there shows that place rather than building its own:

| The job | Where it is done | Shown or reached from |
| --- | --- | --- |
| Hearing a recording, its spectrum and its notes as it plays; recording live | joe's page: the visualiser and the Library | -- |
| Answering what qmcp asks, aloud; an instruction spoken; what was heard | joe's Voice window | codecartographer's Voice panel, which shows `/joe/voice/` in a frame |
| Typing an answer or an instruction to qmcp | codecartographer's Harness panel | -- |
| Transcribing recordings by hand, and hearing and reading each beside its score | Leo's Scores page, through joe's pieces (`/api/pieces`) | -- |
| Cutting video with what joe hears | alfred, through joe's media API | -- |

joe's Library and Leo's Scores page are two ways in to one transcriber with
two stores, kept apart and each reached from the other: the Library's
recordings are the files in `Data/Audio/`, and the Scores page's pieces are
joe's `Data/Pieces/`. The Library lists the pieces too, and plays any joe has
listened to on the visualiser. Leo's **Add** page makes a piece of a Library
recording (**From joe's Library**), with its title, its score and who plays it,
as it makes one of a file.

## The window

**The dock.** The visualiser and every panel are windows of one GoldenLayout
(`src/layout/`). The first-run hint and the transport sit below the dock, not in
it, so nothing is drawn over the piano roll's last lines.

**The default arrangement** is the visualiser alone. The other windows open in
one column to the right of it, as tabs of one stack.

**Opening and closing.** The transport's **Library** and **Voice** buttons, or
`L` and `V`, each open their window, bring it to the front when another tab is
over it, and close it when it is in front. `Esc` closes both, which is the
default arrangement again.

**Windows that come forward.** The Library comes forward when the pipeline
finishes (**Process**), its results in it. Voice opens when a conversation
starts, and when something new waits on a person in qmcp, unless it is open
already: a tab put in front of it stays in front. A Voice window opened this
way closes once the exchange is over and nothing in it is waiting; one opened
by its button or its key stays.

**Arranging.** A tab dragged to another stack joins it, and dragged to an edge
splits it; a splitter between windows resizes them; **Maximise** gives a stack
the dock. A tab's ✕, or `Delete` on a focused tab, closes its window. With a tab
focused, `Enter` or `Space` shows it, and the arrow keys, `Home` and `End` move
along its stack's tabs. The visualiser cannot be closed.

**The first-run hint** above the transport names the first steps; its ×
dismisses it for good in this browser (`joe-hint-dismissed`), and the dock takes
its room.

**The saved arrangement** is kept in this browser's localStorage under
`joe.layout.v1`, a quarter of a second after a change and as the page goes. It
is read before the dock is built: a window this version does not have is left
out of it, and one that is not JSON, shows a window twice or not under its id,
has windows popped out, or has no visualiser is dropped for the default, and a
note at the top of the page says why. A Voice
window that opened itself is left out of it, so a reload does not bring it back
empty; one the person opened is kept.

## Windows

### Visualiser

Id `visualiser`. The spectrum the microphone or the playing file draws, the
piano roll over it -- live notes while recording, the pipeline's notes once
loaded -- and the era panel at the top. A take shown from the transcript lays
its words along the bottom, the word under the playhead lit. It cannot be
closed, and its canvases take the window's size.

### Library

Id `library`. Three sections, the first two scrolling so the last stays in view:

- **Recordings**, the files in `Data/Audio/`, newest first, each with **Play**
  and **Process**; the one loaded on the transport is highlighted. **Refresh**
  reads them again, and a file that could not be processed says why. While
  joe's library is off it says so, with a link to [security.md](security.md).
- **Pieces**, joe's pieces in `Data/Pieces/`, the ones Leo's Scores page has
  joe listen to: those added there first, the newest at the top, then the
  evaluation's. Each one joe has listened to has **Play**, which loads its
  recording on the transport as Recordings' does, shown by its title; one not
  listened to yet, or being listened to, says so. They are read again whenever
  the window is shown, and by **Refresh**.
- **Results**, what the pipeline found: the track, its note count, and the
  legend of the piano roll's colours. **Fetch Latest** shows the newest there
  is, and **Load JSON** one from a file.

### Voice

Id `voice`. Talking with whatever asks, and reading back what was said:

- whose turn it is, and the microphone's level;
- the whole spoken exchange, oldest first: each question as it was asked and
  each take as it was heard, its struck words crossed out, with how sure the
  transcriber was and how it was labelled. The words of a take still being
  written are struck by a click, the last of them by `Backspace`. **Show** puts
  a take on the visualiser;
- **What can be said**, the words the conversation and joe listen for;
- the question's options as buttons, **Repeat** (`R`), **Stop** (`Shift`+`Esc`)
  and the held `~` that keeps the turn open;
- what waits on a person in qmcp, with **Answer by voice**;
- **Instruct by voice**, one spoken instruction into qmcp's inbox, and what came
  of it.

**On its own.** `/joe/voice/` is this window alone, the size of the browser's,
for another program on this machine to show in a frame. It has no visualiser,
so a take has no **Show**. The microphone is the one on the machine joe runs
on, so a frame needs no permission for one. Its keys work while it has the
focus.

## The transport

The bar along the bottom, left to right:

- **Joe, go!** starts the browser's audio, once a page load, before **Live**
  can record; it then reads **Joe, stop!**, and a second press stops it, unless
  a recording is running.
- **Browser mic** or **joe's mic** sets where **Live** records from, and
  **Live** starts and stops a recording, its dot pulsing while it runs. Play and
  Stop are greyed while it does.
- The canvas's mode -- `LIVE` while recording, `RESULTS` once notes are loaded --
  then **Play**, **Stop**, the scrubber, the time, the name of what is loaded,
  and **×** to eject it. joe plays one recording at a time: Library → Play, a
  recording stopping, and the pipeline finishing each load theirs, and the
  Library highlights it.
- **Library** and **Voice**, the windows.

In a browser window narrower than 1024 px, playback takes a row of its own under
the rest, and the dock gives up the room.

## What the window does not have

- **No popouts.** Each window holds an element of this page, and a window of its
  own would open empty.
- **No second copy of a window.** Opening one that is open brings it to the
  front.
