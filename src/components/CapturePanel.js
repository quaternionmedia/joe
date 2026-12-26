/**
 * CapturePanel — the Library window's recordings, and recording new ones. Its
 * Results are ResultsPanel's.
 *
 * Recording is started/stopped externally via toggleRecord() (called from
 * the bottom bar live toggle).  State changes are broadcast via the
 * 'joe:captureState' CustomEvent so the bar can update its indicator.
 *
 * After any recording stops and the audio file is saved, a 'joe:audioReady'
 * CustomEvent is dispatched so index.js can immediately load the file into
 * Transport — making the scrubber and FFT routing available without the user
 * having to open the Library panel.
 *
 * Library "Play" also dispatches 'joe:audioReady' (with autoPlay: true) so
 * ALL audio loading routes through the central _activateAudio() in index.js.
 *
 * Under the recordings are joe's pieces, the ones Leo's Scores page has joe
 * listen to and marks against their scores: a piece joe has listened to plays
 * here as a recording does, on the transport and the visualiser. The two are
 * kept apart, Data/Audio/ and Data/Pieces/; Leo's Scores page makes a piece of
 * a recording here.
 * CapturePanel never calls Transport directly.
 *
 * setActiveFile(name) is called by index.js to highlight the currently
 * loaded file in the library list.  Pass null to clear the highlight.
 *
 * Capture modes:
 *   Browser — MediaRecorder → .webm → POST /api/audio/upload
 *   Backend — POST /api/capture/start|stop → sounddevice .wav
 */

import { LiveAnalysis } from './LiveAnalysis.js';
import { offNote } from './Capabilities.js';

const MARKUP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

/** `text` as it may stand in markup, in an element or an attribute's quotes. */
function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, ch => MARKUP[ch]);
}

/** What a piece that cannot be played yet is doing, by its state. */
const PIECE_STATES = {
  running: 'joe is listening',
  waiting: 'waiting its turn',
  '':      'not listened to yet',
};

/** Seconds as minutes and seconds, 2:05. */
function minutes(seconds) {
  if (!Number.isFinite(seconds)) return '';
  const whole = Math.round(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
}

export class CapturePanel {
  /**
   * @param {HTMLElement} el         - The #capture-panel element
   * @param {MainCanvas}  mainCanvas
   */
  constructor(el, mainCanvas, window) {
    this._el         = el;
    this._mainCanvas = mainCanvas;
    this._window     = window;
    this._analysis   = new LiveAnalysis();
    this.isRecording = false;
    this._mode       = 'browser';
    this._active     = null;   // the recording loaded, highlighted in the list
    this._mediaRecorder = null;
    this._chunks        = [];
    this._stream        = null;
  }

  /** Set capture mode from the transport bar selector. */
  setMode(mode) { this._mode = mode; }

  mount() {
    const q = s => this._el.querySelector(s);

    q('[data-testid="capture-refresh"]')
      .addEventListener('click', () => this._loadLibrary());
    q('[data-testid="pieces-refresh"]')
      .addEventListener('click', () => this._loadPieces());
    // Read again whenever the window is shown: Leo's Scores page adds pieces
    // while it is away.
    this._el.addEventListener('joe:window', e => { if (e.detail.shown) this._loadPieces(); });

    this._loadLibrary();
    this._loadPieces();
  }

  toggle() { this._window.toggle(); }
  open()   { this._window.show(); }
  close()  { this._window.close(); }
  get isOpen() { return this._window.isOpen; }

  /** Called by the bottom-bar Live toggle button. */
  async toggleRecord() {
    this.isRecording ? await this._stopRecord() : await this._startRecord();
  }

  /**
   * Feed one sketch draw frame into live analysis while recording.
   * @param {number[]|Float32Array} energies - 88 FFT energy values (0–255)
   */
  pushFrame(energies) {
    this._analysis.pushFrame(energies);
    this._mainCanvas.tickLive(this._analysis.getNotes(), this._analysis.getActive());
  }

  // ─── Private ─────────────────────────────────────────────────────────────

  async _startRecord() {
    this.isRecording = true;
    this._analysis.reset();
    this._mainCanvas.startLive();
    this._notify();

    if (this._mode === 'backend') {
      await fetch('/api/capture/start', { method: 'POST' });
    } else {
      await this._startBrowserRecord();
    }
  }

  async _stopRecord() {
    this.isRecording = false;
    this._mainCanvas.stopLive();
    this._notify();

    if (this._mode === 'backend') {
      const res  = await fetch('/api/capture/stop', { method: 'POST' });
      const data = await res.json();
      this._dispatchAudioReady(data.filename);
      await this._loadLibrary();
    } else {
      this._stopBrowserRecord();
    }
  }

  /** Dispatch state change so the bottom bar can update its indicator/label. */
  _notify() {
    document.dispatchEvent(
      new CustomEvent('joe:captureState', { detail: { recording: this.isRecording } })
    );
  }

  /**
   * Dispatch joe:audioReady so index.js can immediately load the file into
   * Transport — connecting audio playback and FFT routing without requiring
   * the user to open the Library panel.
   */
  _dispatchAudioReady(name) {
    document.dispatchEvent(new CustomEvent('joe:audioReady', {
      detail: { name, url: `/api/audio/${encodeURIComponent(name)}` },
    }));
  }

  // ─── Browser capture ─────────────────────────────────────────────────────

  async _startBrowserRecord() {
    try {
      this._stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      console.error('[CapturePanel] Microphone access denied:', err);
      this.isRecording = false;
      this._notify();
      return;
    }
    this._chunks = [];
    this._mediaRecorder = new MediaRecorder(this._stream);
    this._mediaRecorder.ondataavailable = e => {
      if (e.data.size > 0) this._chunks.push(e.data);
    };
    this._mediaRecorder.start(100);
  }

  _stopBrowserRecord() {
    this._mediaRecorder.onstop = async () => {
      this._stream.getTracks().forEach(t => t.stop());
      const blob = new Blob(this._chunks, { type: 'audio/webm' });
      try {
        const res  = await fetch('/api/audio/upload', {
          method:  'POST',
          body:    blob,
          headers: { 'Content-Type': 'audio/webm' },
        });
        const data = await res.json();
        this._dispatchAudioReady(data.filename);   // ← auto-load into Transport
      } catch (err) {
        console.error('[CapturePanel] Upload failed:', err);
      }
      await this._loadLibrary();
    };
    this._mediaRecorder.stop();
  }

  // ─── Audio library ────────────────────────────────────────────────────────

  async _loadLibrary() {
    let res, files;
    try {
      res   = await fetch('/api/audio/files');
      files = await res.json();
    } catch {
      return;
    }

    const list = this._el.querySelector('[data-testid="capture-file-list"]');
    if (!res.ok) {
      // 403 is a joe serving no library: say so, and what turning it on exposes.
      const said = document.createElement('li');
      said.className = 'lib-empty';
      if (res.status === 403) {
        said.classList.add('lib-off');
        said.append(offNote('library'));
      }
      else said.textContent = `The library could not be read (HTTP ${res.status}).`;
      list.replaceChildren(said);
      return;
    }
    if (!files.length) {
      list.innerHTML = '<li class="lib-empty">No recordings yet.</li>';
      return;
    }

    // A name is whatever the folder holds, and this page can drive joe's API:
    // it goes into the markup as text, never as markup.
    list.innerHTML = files.map(f => {
      const kb   = (f.size / 1024).toFixed(0);
      const name = escapeHtml(f.name);
      return `<li data-name="${name}">
        <span class="lib-name" title="${name}">${name}</span>
        <span class="lib-size">${kb} KB</span>
        <button data-action="play"    data-name="${name}" type="button">Play</button>
        <button data-action="process" data-name="${name}" type="button">Process</button>
      </li>`;
    }).join('');
    this.setActiveFile(this._active);

    list.onclick = e => {
      const btn = e.target.closest('button[data-action]');
      if (!btn) return;
      if (btn.dataset.action === 'play')    this._playFile(btn.dataset.name);
      if (btn.dataset.action === 'process') this._processFile(btn.dataset.name);
    };
  }

  /** joe's pieces, each played here once joe has listened to it. */
  async _loadPieces() {
    const section = this._el.querySelector('[data-testid="pieces-section"]');
    const list    = this._el.querySelector('[data-testid="pieces-list"]');
    let res, body;
    try {
      res  = await fetch('/api/pieces');
      body = res.ok ? await res.json() : null;
    } catch {
      return;
    }
    // A joe serving no library says so once, in the recordings above.
    section.hidden = res.status === 403;
    if (!res.ok) {
      list.innerHTML = `<li class="lib-empty">The pieces could not be read (HTTP ${res.status}).</li>`;
      return;
    }
    // The pieces added on Leo's page first, the newest at the top, as Leo
    // lists them; then the evaluation's, in their order.
    const added  = p => p.size === 'added';
    const pieces = [...(body.pieces || [])].sort((a, b) =>
      added(b) - added(a) || (added(a) ? (b.place || 0) - (a.place || 0) : 0));
    if (!pieces.length) {
      list.innerHTML = '<li class="lib-empty">No pieces yet: Leo’s Scores page makes them, '
        + 'of the recordings above too.</li>';
      return;
    }

    // A title is whatever was typed on Leo's page: text, never markup.
    list.innerHTML = pieces.map(p => {
      const key   = escapeHtml(`piece:${p.name}`);
      const title = escapeHtml(p.title || p.name);
      const heard = typeof p.recording === 'string' ? p.recording.split('/').pop() : '';
      const play  = heard && p.state !== 'running'
        ? `<span class="lib-size">${minutes(p.lasts)}</span>
        <button data-action="play-piece" data-name="${key}" data-piece="${escapeHtml(p.name)}"
                data-file="${escapeHtml(heard)}" data-title="${title}" type="button">Play</button>
        ${this._paper(p)}`
        : `<span class="lib-size">${PIECE_STATES[p.state] || PIECE_STATES['']}</span>`;
      return `<li data-name="${key}">
        <span class="lib-name" title="${title}">${title}</span>
        ${play}
      </li>`;
    }).join('');
    this.setActiveFile(this._active);

    list.onclick = e => {
      const btn = e.target.closest('button[data-action="play-piece"]');
      if (!btn) return;
      const { name, piece, file, title } = btn.dataset;
      document.dispatchEvent(new CustomEvent('joe:audioReady', {
        detail: {
          name, label: title, autoPlay: true,
          url: `/api/pieces/${encodeURIComponent(piece)}/${encodeURIComponent(file)}`,
        },
      }));
    };
  }

  /** What joe wrote of a piece to read from: its sheet music and its chords, as PDFs. */
  _paper(piece) {
    const papers = [[piece.joe?.pdf, 'Sheet', 'sheet music'], [piece.joe?.chords, 'Chords', 'chord chart']];
    return papers.filter(([path]) => typeof path === 'string').map(([path, name, what]) => {
      const file = path.split('/').pop();
      const url  = `/api/pieces/${encodeURIComponent(piece.name)}/${encodeURIComponent(file)}`;
      return `<a class="lib-paper" href="${escapeHtml(url)}" target="_blank" rel="noopener"
           title="joe's ${what}, as a PDF">${name}</a>`;
    }).join('');
  }

  /**
   * Mark a library file as the active (loaded) source.
   * Called by index.js after _activateAudio(); pass null to clear. Kept, so a
   * list read again still marks it.
   * @param {string|null} name
   */
  setActiveFile(name) {
    this._active = name;
    const rows = '[data-testid="capture-file-list"] li[data-name], [data-testid="pieces-list"] li[data-name]';
    this._el.querySelectorAll(rows).forEach(li => {
      li.classList.toggle('lib-active', li.dataset.name === name);
    });
  }

  _playFile(name) {
    // Route through index.js _activateAudio by dispatching joe:audioReady.
    // autoPlay: true starts playback once the file is loaded.
    document.dispatchEvent(new CustomEvent('joe:audioReady', {
      detail: { name, url: `/api/audio/${encodeURIComponent(name)}`, autoPlay: true },
    }));
  }

  async _processFile(name) {
    if (!name) return;
    this._showError('');
    try {
      const res  = await fetch(`/api/run/${encodeURIComponent(name)}`, { method: 'POST' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (data.returncode !== 0) {
        const lastLine = data.stderr?.split('\n').map(s => s.trim()).filter(Boolean).pop();
        const msg = lastLine || data.stderr?.trim() || 'Pipeline failed';
        this._showError(msg);
        console.error('[CapturePanel] Pipeline returned non-zero:', data.stderr);
        return;   // do NOT fire resultsReady — stale JSON stays hidden
      }
      document.dispatchEvent(new CustomEvent('joe:resultsReady', { detail: { filename: name } }));
    } catch (err) {
      this._showError(err.message || 'Network error');
      console.error('[CapturePanel] Pipeline trigger failed:', err);
    }
  }

  _showError(msg) {
    const el = this._el.querySelector('[data-testid="capture-error"]');
    if (!el) return;
    el.textContent = msg;
    el.hidden = !msg;
  }
}
