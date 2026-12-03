import { offNote } from './Capabilities.js';

/**
 * WorkshopSettings — what the Workshop window listens with, chosen as a person
 * would: the machine the microphone is at, the microphone, the window, whether joe
 * listens whenever it starts, the hub, and the hub's token for joe.
 *
 * It reads `GET /api/workshop/settings`, the hub's machines from
 * `GET /api/workshop/machines` and joe's inputs from `GET /api/voice/devices`, and
 * keeps each choice as it is made (`PUT /api/workshop/settings`): a listener that
 * runs listens on it from its next window. **Test** records one second from the
 * microphone chosen (`POST /api/voice/level`) and says how loud it was; nothing is
 * kept, it waits while the listener holds the microphone, and a chosen microphone
 * that is not plugged in is said, never swapped for the default. ↻ beside the
 * microphone has joe list its inputs again, for one plugged in since it started. The token is written once
 * (`PUT /api/workshop/token`), for the hub as it then stands, and never shown again:
 * the window says only whether one is kept, and for which hub when it is not this
 * one's. Everything it writes is text, never markup.
 */

const label = machine => machine?.path || machine?.identity || machine?.port || '';
const sameMachine = (a, b) => {
  if (!a || !b) return !a && !b;
  for (const key of ['path', 'identity', 'port']) if (a[key] && b[key]) return a[key] === b[key];
  return false;
};
const sameDevice = (a, b) => !!a && !!b && a.name === b.name && a.hostapi === b.hostapi;
const decibels = level => (level > 0 ? `${(20 * Math.log10(level)).toFixed(1)} dBFS` : 'silence');

export class WorkshopSettings {
  /**
   * @param {HTMLElement} el - the window's form, [data-testid="workshop-settings"]
   * @param {object} [opts]
   * @param {typeof fetch} [opts.fetchImpl]
   * @param {() => boolean} [opts.listening] - whether the listener runs just now
   * @param {() => void} [opts.changed] - called after a choice is kept
   */
  constructor(el, { fetchImpl = (...args) => fetch(...args), doc = document,
                    listening = () => false, changed = () => {} } = {}) {
    this._el = el;
    this._fetch = fetchImpl;
    this._doc = doc;
    this._listening = listening;
    this._changed = changed;
    this._part = name => el.querySelector(`[data-testid="${name}"]`);
    this.settings = null;
    this.machines = [];
    this.devices = null;
  }

  mount() {
    this._el.addEventListener('submit', event => event.preventDefault());
    this._part('workshop-machine').addEventListener('change', () => this._keepMachine());
    this._part('workshop-device').addEventListener('change', () => this._keepDevice());
    this._part('workshop-window').addEventListener('change', () => {
      // Emptied, the window is taken back to where joe was started's, or the default
      // (Number('') would be 0, which no window is).
      const raw = String(this._part('workshop-window').value).trim();
      if (raw === '') return this.keep({ window: null });
      const seconds = Number(raw);
      if (!Number.isFinite(seconds)) {
        return this._say('workshop-settings-said', 'Not kept: a window is a number of seconds from 2 to 60.');
      }
      return this.keep({ window: seconds });
    });
    this._part('workshop-start').addEventListener('change', () =>
      this.keep({ start: this._part('workshop-start').checked }));
    this._part('workshop-hub').addEventListener('change', () => {
      const hub = this._part('workshop-hub').value.trim();
      this.keep({ hub: hub || null }).then(() => this.loadMachines());
    });
    this._part('workshop-machines-again').addEventListener('click', () => this.loadMachines());
    this._part('workshop-devices-again').addEventListener('click', () => this.loadDevices({ again: true }));
    this._part('workshop-level').addEventListener('click', () => this.testLevel());
    this._part('workshop-token-keep').addEventListener('click', () => this.keepToken());
    this._part('workshop-token-forget').addEventListener('click', () => this.forgetToken());
    return this.load();
  }

  /** The settings, the hub's machines and joe's inputs, read once and shown. */
  async load() {
    await this.loadSettings();
    await Promise.all([this.loadMachines(), this.loadDevices()]);
  }

  async loadSettings() {
    try {
      const res = await this._fetch('/api/workshop/settings', { cache: 'no-store' });
      if (!res.ok) return this._say('workshop-settings-said', `The settings could not be read: joe answered ${res.status}.`);
      this.render(await res.json());
    } catch {
      this._say('workshop-settings-said', 'The settings could not be read: joe cannot be reached.');
    }
  }

  async loadMachines() {
    let answer = { machines: [], error: 'joe cannot be reached' };
    try {
      const res = await this._fetch('/api/workshop/machines', { cache: 'no-store' });
      answer = res.ok ? await res.json() : { machines: [], error: `joe answered ${res.status}` };
    } catch { /* said below */ }
    this.machines = Array.isArray(answer.machines) ? answer.machines : [];
    this._machineError = answer.error || null;
    this._drawMachines();
  }

  /** joe's inputs; `again` has the audio backend list them afresh first, for one
   * plugged in or out since joe started. */
  async loadDevices({ again = false } = {}) {
    this._devicesOff = null;
    let body = null;
    try {
      const res = await this._fetch(`/api/voice/devices${again ? '?again=true' : ''}`, { cache: 'no-store' });
      if (res.status === 403) {
        this.devices = [];
        this._devicesOff = true;
      } else {
        body = res.ok ? await res.json() : null;
        this.devices = body ? (body.devices || []) : null;
      }
    } catch {
      this.devices = null;
    }
    this._drawDevices();
    if (again && body?.again && !body.again.listed) {
      this._say('workshop-level-said', `joe's inputs were not listed again: ${body.again.why}.`);
    }
  }

  /** Keep `changes`; the settings as they then stand are shown, or why they were not kept. */
  async keep(changes) {
    try {
      const res = await this._fetch('/api/workshop/settings', {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(changes),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        this._say('workshop-settings-said', `Not kept: ${typeof body.detail === 'string' ? body.detail : `joe answered ${res.status}`}.`);
        return false;
      }
      this.render(body);
      this._say('workshop-settings-said', body.listener?.started
        ? 'Kept. The listener listens with it now.' : 'Kept.');
      this._changed();
      return true;
    } catch {
      this._say('workshop-settings-said', 'Not kept: joe cannot be reached.');
      return false;
    }
  }

  _keepMachine() {
    const value = this._part('workshop-machine').value;
    const machine = value === '' ? null
      : value === 'kept' ? this.settings?.machine : this.machines[Number(value)];
    return this.keep({ machine: machine ?? null });
  }

  _keepDevice() {
    const value = this._part('workshop-device').value;
    if (value === 'kept') return null;
    const device = value === '' ? null : (this.devices || []).find(d => String(d.index) === value);
    return this.keep({ device: device ? { index: device.index, name: device.name, hostapi: device.hostapi } : null });
  }

  async testLevel() {
    if (this._listening()) {
      return this._say('workshop-level-said', 'The listener has the microphone: stop listening to test it.');
    }
    const value = this._part('workshop-device').value;
    if (value === 'kept') {
      const kept = this.settings?.device || {};
      return this._say('workshop-level-said', `${kept.name} (${kept.hostapi}) is not plugged in: plug it in, then ↻ lists joe's inputs again.`);
    }
    if (value === 'none') return this._say('workshop-level-said', "joe's inputs could not be listed.");
    let device = '';
    if (value !== '') {
      // Inputs are renumbered as one is plugged in or out: the one chosen is found
      // again by its name and host API, and its number as it is now is the one tested.
      const listed = (this.devices || []).find(d => String(d.index) === value);
      await this.loadDevices();
      const now = listed && (this.devices || []).find(d => sameDevice(d, listed));
      if (!now) {
        return this._say('workshop-level-said', `${listed?.name ?? 'That input'} is not among joe's inputs now: plug it in, then ↻ lists them again.`);
      }
      device = `&device=${encodeURIComponent(now.index)}`;
    }
    this._say('workshop-level-said', 'Listening for a second…');
    try {
      const res = await this._fetch(`/api/voice/level?duration=1${device}`, { method: 'POST' });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) return this._say('workshop-level-said', typeof body.detail === 'string' ? body.detail : `joe answered ${res.status}`);
      this._say('workshop-level-said', body.silent
        ? `${body.name} heard nothing: the wrong input, or muted.`
        : `${body.name}: peak ${decibels(body.peak)}, level ${decibels(body.rms)}.`);
    } catch {
      this._say('workshop-level-said', 'joe cannot be reached.');
    }
  }

  async keepToken() {
    const input = this._part('workshop-token');
    const token = input.value.trim();
    if (!token) return this._say('workshop-token-said', 'Paste the token the hub showed for joe first.');
    try {
      const res = await this._fetch('/api/workshop/token', {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token }),
      });
      const body = await res.json().catch(() => ({}));
      input.value = '';
      if (!res.ok) return this._say('workshop-token-said', `Not kept: ${typeof body.detail === 'string' ? body.detail : `joe answered ${res.status}`}.`);
      this.render(body);
      this._changed();
    } catch {
      this._say('workshop-token-said', 'Not kept: joe cannot be reached.');
    }
  }

  async forgetToken() {
    try {
      const res = await this._fetch('/api/workshop/token', { method: 'DELETE' });
      if (res.ok) {
        this.render(await res.json());
        this._changed();
      }
    } catch {
      this._say('workshop-token-said', 'joe cannot be reached.');
    }
  }

  /** Show settings as `GET /api/workshop/settings` answers them. */
  render(settings) {
    this.settings = settings;
    // A field a person is typing in keeps what they typed: an answer to an earlier
    // change must not put the old value back under them.
    const typing = part => part.matches(':focus');
    if (!typing(this._part('workshop-hub'))) this._part('workshop-hub').value = settings.hub || '';
    if (!typing(this._part('workshop-window'))) this._part('workshop-window').value = settings.window_seconds ?? '';
    this._part('workshop-start').checked = settings.start === true;
    const token = settings.token || {};
    this._say('workshop-token-said', token.set
      ? (token.from === 'environment' ? 'A token is set where joe was started.' : 'A token is kept.')
      : token.kept_for ? `The token kept is for ${token.kept_for}, and is sent to no other hub: keep the token this hub showed for joe.`
        : 'No token is kept: a hub that asks for one refuses what joe tells it.');
    this._part('workshop-token-forget').hidden = !token.kept_for;
    if (settings.problems?.length) this._say('workshop-settings-said', settings.problems.join(' '));
    this._drawMachines();
    this._drawDevices();
  }

  _option(value, text, selected = false) {
    const option = this._doc.createElement('option');
    option.value = value;
    option.textContent = text;
    option.selected = selected;
    return option;
  }

  _drawMachines() {
    const select = this._part('workshop-machine');
    const chosen = this.settings?.machine || null;
    const options = [this._option('', 'Every machine on the hub', !chosen)];
    let found = !chosen;
    this.machines.forEach((machine, n) => {
      const mine = sameMachine(machine, chosen);
      found = found || mine;
      options.push(this._option(String(n), `${label(machine)}${machine.kind ? ` (${machine.kind})` : ''}`, mine));
    });
    if (!found) options.push(this._option('kept', `${label(chosen)}, not among the hub's machines now`, true));
    select.replaceChildren(...options);
    select.title = this._machineError ? `The hub's machines: ${this._machineError}`
      : 'A machine is listed once it has run a job on the hub';
  }

  _drawDevices() {
    const select = this._part('workshop-device');
    const chosen = this.settings?.device || null;
    if (this._devicesOff) {
      select.replaceChildren(this._option('', 'The microphone is off'));
      select.disabled = true;
      const note = this._part('workshop-level-said');
      note.replaceChildren(offNote('microphone', this._doc));
      return;
    }
    select.disabled = false;
    const options = [this._option('', "This machine's default input", !chosen)];
    let found = !chosen;
    for (const device of this.devices || []) {
      const mine = sameDevice(device, chosen);
      found = found || mine;
      options.push(this._option(String(device.index), `${device.name} (${device.hostapi})`, mine));
    }
    if (!found) options.push(this._option('kept', `${chosen.name} (${chosen.hostapi}), not plugged in`, true));
    if (this.devices === null && !chosen) options.push(this._option('none', "joe's inputs could not be listed"));
    select.replaceChildren(...options);
  }

  _say(name, text) { this._part(name).textContent = text; }
}
