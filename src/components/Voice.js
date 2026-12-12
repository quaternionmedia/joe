/**
 * Voice — the Voice window, whole: talking with whatever asks, and reading
 * back what was said.
 *
 * One window for a spoken exchange: whose turn it is (VoicePanel), the whole
 * transcript (Transcript), answering by key or button (VoiceKeys), what waits
 * on a person in qmcp (VoiceQueue), and giving an instruction (VoiceInstruct).
 * joe's page holds it as a window of its dock; `/joe/voice/` is it alone, for
 * another program to show in a frame.
 *
 * Usage:
 *   const voice = new Voice(document.getElementById('voice-panel'), workspace.window('voice'));
 *   voice.mount();
 */
import markup from './voice.html?raw';
import { markOff } from './Capabilities.js';
import { Transcript } from './Transcript.js';
import { VoiceInstruct } from './VoiceInstruct.js';
import { VoiceKeys } from './VoiceKeys.js';
import { VoicePanel } from './VoicePanel.js';
import { VoiceQueue } from './VoiceQueue.js';

export class Voice {
  /**
   * @param {HTMLElement} el  - #voice-panel, empty
   * @param {object} window   - its window in the dock (Workspace.window)
   */
  constructor(el, window) {
    el.innerHTML = markup;
    this._instruct  = el.querySelector('[data-testid="voice-instruct"]');
    this.panel      = new VoicePanel(el, { window });
    this.transcript = new Transcript(el, this.panel);
    this._parts = [
      new VoiceQueue(el.querySelector('.voice-queue'), this.panel),
      new VoiceInstruct(this._instruct, el.querySelector('.voice-instruct-outcome'), this.panel),
      new VoiceKeys(el.querySelector('.voice-controls'), this.panel),
      this.transcript,
    ];
  }

  mount() {
    this.panel.mount();
    // While qmcp cannot be reached, Instruct by voice says so quietly rather
    // than the page failing loudly.
    document.addEventListener('joe:qmcp', e => {
      if (this._instruct.dataset.off) return;
      this._instruct.classList.toggle('is-unreachable', !e.detail.reachable);
      this._instruct.title = e.detail.reachable ? ''
        : 'qmcp is not reachable: start `qmcp serve`; QMCP_URL moves where joe looks';
    });
    for (const part of this._parts) part.mount();
  }

  /** Grey what needs a capability this joe has off, its tooltip naming the setting. */
  limit(capabilities) {
    const off = capabilities.off('microphone');
    if (!off.length) return;
    markOff(this._instruct, off);
    this._instruct.disabled = true;
  }
}
