import { offNote } from './Capabilities.js';
import { WorkshopSettings } from './WorkshopSettings.js';

/**
 * WorkshopPanel — the Workshop window: joe listening to a hub's jobs.
 *
 * While a job runs on apothecary, joe measures this machine's sound and tells
 * the hub what it heard (docs/api.md, "Listening to the workshop"). This window
 * shows `GET /api/workshop`: whether joe follows the hub, which jobs it hears,
 * why it is not listening when it is not, the newest window's measures, and the
 * last observation with whether the hub took it. **Start listening** and **Stop
 * listening** post to the same route's `start` and `stop`. Above them, what the
 * listener listens with is chosen as a person would (`WorkshopSettings.js`): the
 * machine, the microphone, the window, the hub and its token. joe drives nothing,
 * and this window has no control that does.
 *
 * It reads the state while it is open and the page is shown, and not otherwise.
 * Everything it writes is text, never markup.
 */
const POLL_MS = 2000;

const UNITS = { rms_db: 'dBFS', peak_db: 'dBFS', dominant_hz: 'Hz' };
const LABELS = { rms_db: 'level', peak_db: 'peak', dominant_hz: 'dominant frequency', onsets: 'onsets' };

const clock = iso => (typeof iso === 'string' && iso.length >= 19 ? iso.slice(11, 19) : '');

export class WorkshopPanel {
  /**
   * @param {HTMLElement} el      - #workshop-panel
   * @param {object} [opts]
   * @param {object} opts.window  - the dock's window for this panel
   * @param {typeof fetch} [opts.fetchImpl]
   */
  constructor(el, { window, fetchImpl = (...args) => fetch(...args), doc = document } = {}) {
    this._el     = el;
    this._window = window;
    this._fetch  = fetchImpl;
    this._doc    = doc;
    this._timer  = null;
    this._button = el.querySelector('[data-testid="workshop-toggle"]');
    this._part = name => el.querySelector(`[data-testid="${name}"]`);
    this.state = null;
    this.settings = new WorkshopSettings(this._part('workshop-settings'), {
      fetchImpl, doc, listening: () => this.state?.started === true, changed: () => this.refresh(),
    });
  }

  mount() {
    this._button.addEventListener('click', () => this.toggle());
    this._doc.addEventListener('visibilitychange', () => {
      if (this._doc.visibilityState === 'visible') this._poll();
    });
    this._poll();
    this.settings.mount();
  }

  destroy() { clearTimeout(this._timer); }

  /** Start listening, or stop it, then read the state. */
  async toggle() {
    const path = this.state?.started ? 'stop' : 'start';
    this._button.disabled = true;
    try {
      const res = await this._fetch(`/api/workshop/${path}`, { method: 'POST' });
      if (res.ok) this.render(await res.json());
      else await this.refresh();
    } catch {
      this._unreachable();
    } finally {
      this._button.disabled = false;
    }
  }

  /** Read the state once and show it. */
  async refresh() {
    try {
      const res = await this._fetch('/api/workshop', { cache: 'no-store' });
      if (res.status === 403) return this._off();
      if (!res.ok) return this._unreachable(`joe answered ${res.status}`);
      this.render(await res.json());
    } catch {
      this._unreachable();
    }
  }

  async _poll() {
    clearTimeout(this._timer);
    if (this._window.isOpen && this._doc.visibilityState !== 'hidden') await this.refresh();
    this._timer = setTimeout(() => this._poll(), POLL_MS);
  }

  _say(name, text) { this._part(name).textContent = text; }

  _off() {
    this.state = null;
    this._button.hidden = true;
    this._part('workshop-settings').hidden = true;
    for (const name of ['workshop-listening', 'workshop-said', 'workshop-observation', 'workshop-heard-job',
                        'workshop-stop-note']) {
      this._say(name, '');
    }
    this._part('workshop-following').replaceChildren(offNote('workshop', this._doc));
    this._part('workshop-jobs').replaceChildren();
    this._part('workshop-measures').hidden = true;
  }

  _unreachable(why = 'joe cannot be reached') {
    this._say('workshop-following', `${why}.`);
  }

  /** Show a state as `GET /api/workshop` answers it. */
  render(state) {
    this.state = state;
    this._button.hidden = false;
    this._part('workshop-settings').hidden = false;
    this._button.textContent = state.started ? 'Stop listening' : 'Start listening';
    const following = state.following || {};
    this._say('workshop-following', !state.started
      ? `Not listening. The hub is ${state.hub}.`
      : following.connected
        ? `Following ${state.hub}.`
        : `Not following ${state.hub}${following.error ? `: ${following.error}` : ''}.`);
    const listening = state.listening || {};
    const heardBy = state.source !== 'microphone' ? state.source
      : state.device ? `the microphone ${state.device.name}` : "this machine's default input";
    const at = state.machine ? ` at ${state.machine.path || state.machine.identity || state.machine.port}` : '';
    this._say('workshop-listening', !state.started ? '' : listening.on
      ? `Listening to ${heardBy}${at}, ${state.window_seconds} s at a time.`
      : `Hearing nothing: ${listening.why}`);

    const jobs = this._part('workshop-jobs');
    jobs.replaceChildren(...(state.jobs || []).map(job => {
      const li = this._doc.createElement('li');
      const where = job.machine?.path || job.machine?.port || 'a machine';
      const stage = job.stage ? ` (${job.stage})` : '';
      li.textContent = `${job.kind || 'job'} on ${where}${stage}, since ${clock(job.started_at)} (${job.id})`;
      return li;
    }));
    if (state.started && !(state.jobs || []).length) {
      const li = this._doc.createElement('li');
      const where = state.machine ? (state.machine.path || state.machine.identity || state.machine.port) : 'the hub';
      li.textContent = state.elsewhere
        ? `No job is running on ${where}; ${state.elsewhere} elsewhere, not heard by this microphone.`
        : `No job is running on ${where}.`;
      jobs.append(li);
    }

    // A window being recorded from a microphone cannot be cut short.
    this._say('workshop-stop-note', state.started && state.source === 'microphone'
      ? `Stopping takes effect when the window being recorded ends, up to ${state.window_seconds} s.` : '');
    this._measures(state.heard);
    const posting = state.posting || {};
    const last = state.last_observation;
    const verdict = !last ? '' : last.accepted === true ? `accepted by the hub (${last.status})`
      : last.accepted === false ? `refused by the hub (${last.status}${last.detail ? `: ${last.detail}` : ''})`
        : last.detail || 'not sent';
    const said = [
      last && `Last observation, ${clock(last.at)}, ${last.body?.kind} of ${last.body?.job}: ${verdict}`,
      posting.on === false && posting.why && `Not posting: ${posting.why}`,
    ].filter(Boolean);
    this._say('workshop-observation', said.join('. '));
  }

  _measures(heard) {
    const table = this._part('workshop-measures');
    if (!heard) {
      table.hidden = true;
      this._say('workshop-said', '');
      this._say('workshop-heard-job', '');
      return;
    }
    table.hidden = false;
    this._say('workshop-heard-job', `Job ${heard.job}, window ${heard.window}, ${clock(heard.at)}`);
    const rows = [];
    const row = (label, value, change) => {
      const tr = this._doc.createElement('tr');
      for (const text of [label, value, change]) {
        const td = this._doc.createElement('td');
        td.textContent = text;
        tr.append(td);
      }
      rows.push(tr);
    };
    const sign = n => `${n > 0 ? '+' : ''}${n.toFixed(1)} dB`;
    const measures = heard.heard || {};
    for (const key of ['rms_db', 'peak_db', 'dominant_hz', 'onsets']) {
      const value = measures[key];
      const shown = value === null || value === undefined ? 'none'
        : key === 'onsets' ? `${value} ${value === 1 ? 'onset' : 'onsets'}`
          : `${key.endsWith('_db') ? value.toFixed(1) : value} ${UNITS[key]}`;
      row(LABELS[key], shown,
          key === 'rms_db' && heard.change_db ? sign(heard.change_db.rms_db) : '');
    }
    for (const [band, db] of Object.entries(measures.band_db || {})) {
      row(`${band} band`, `${db.toFixed(1)} dBFS`, heard.change_db ? sign(heard.change_db.band_db[band]) : '');
    }
    table.querySelector('tbody').replaceChildren(...rows);
    this._say('workshop-said', heard.said || '');
  }
}
