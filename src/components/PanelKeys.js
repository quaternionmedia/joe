/**
 * PanelKeys — the windows by key: L the Library, A the analysis Results, V the
 * Voice window, and Esc closes whichever of them are open.
 *
 * R is not one of them: it asks the voice loop to say its question again
 * (VoiceKeys), and Shift+Esc stops listening. Keys are ignored while typing
 * in a field, and with a modifier held.
 *
 * Usage:
 *   new PanelKeys({ library: capturePanel, results: resultsPanel, voice: workspace.window('voice') }).mount();
 */
export class PanelKeys {
  /**
   * @param {object} panels
   * @param {{ isOpen: boolean, toggle(): void, close(): void }} panels.library
   * @param {{ isOpen: boolean, toggle(): void, close(): void }} panels.results
   * @param {{ isOpen: boolean, toggle(): void, close(): void }} panels.voice
   * @param {Document} [doc]
   */
  constructor({ library, results, voice }, doc = document) {
    this._library = library;
    this._results = results;
    this._voice   = voice;
    this._doc     = doc;
  }

  mount() {
    this._doc.addEventListener('keydown', e => this._key(e));
  }

  _key(e) {
    const t = e.target;
    if (t && (t.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName))) return;
    if (e.repeat || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
    if (e.code === 'KeyL') {
      e.preventDefault();
      this._library.toggle();
    } else if (e.code === 'KeyA') {
      e.preventDefault();
      this._results.toggle();
    } else if (e.code === 'KeyV') {
      e.preventDefault();
      this._voice.toggle();
    } else if (e.code === 'Escape') {
      // Only what is open: a closed window is not opened to be closed.
      if (this._library.isOpen) this._library.close();
      if (this._results.isOpen) this._results.close();
      if (this._voice.isOpen) this._voice.close();
    }
  }
}
