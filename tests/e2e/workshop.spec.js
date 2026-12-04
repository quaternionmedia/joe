const { test, expect } = require('@playwright/test');

// The Workshop window: joe listening to a hub's jobs. It shows GET /api/workshop,
// scripted here; no hub, microphone or listener is running.

const JOB = '20261116T120300000-ttyUSB0';
const STATE = {
  started: true,
  hub: 'http://127.0.0.1:6283',
  source: 'microphone',
  machine: { kind: 'printer', port: '/dev/ttyUSB0', path: 'garage/printer_1', identity: null },
  device: { index: 3, name: 'USB PnP Sound Device: Audio', hostapi: 'ALSA' },
  window_seconds: 10,
  following: { connected: true, error: null, reconnects: 0, last_id: '43', events: 3, missed: 0, ignored: 0 },
  listening: { on: true, why: null },
  posting: { on: true, why: null, counts: { windows: 4, posted: 4, accepted: 4, refused: 0, failed: 0 } },
  jobs: [{ id: JOB, kind: 'print', machine: { kind: 'printer', port: '/dev/ttyUSB0', path: 'garage/printer_1' },
           site: 'garage', started_at: '2026-11-16T12:03:00+00:00', stage: 'printing', progress: 0.4 }],
  heard: {
    job: JOB, window: 4, at: '2026-11-16T12:03:40+00:00',
    heard: { rms_db: -31.0, peak_db: -28.0, dominant_hz: 441.4, onsets: 1, band_db: { low: -120.0, mid: -31.0, high: -120.0 } },
    baseline: { windows: 3, rms_db: -40.0 },
    change_db: { rms_db: 9.0, band_db: { low: 0.0, mid: 9.0, high: 0.0 } },
    said: "level rose 9 dB over the job's baseline at 12:03:40; the mid band rose 9 dB",
  },
  last_observation: {
    at: '2026-11-16T12:03:40+00:00', accepted: true, status: 201, detail: null,
    body: { kind: 'window', job: JOB },
  },
};

async function openWorkshop(page) {
  await page.goto('/');
  await page.waitForSelector('canvas');
  await page.getByTestId('panels-button').click();
  await page.locator('#panels-menu [data-panel="workshop"]').click();
  await expect(page.getByTestId('workshop-panel')).toBeVisible();
}

test('the Workshop window says which job joe hears, what it measured, and whether the hub took the last observation', { tag: '@workshop' }, async ({ page }) => {
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));
  const calls = [];
  let state = STATE;
  await page.route(url => ['/api/workshop', '/api/workshop/start', '/api/workshop/stop'].includes(url.pathname), route => {
    calls.push(`${route.request().method()} ${new URL(route.request().url()).pathname}`);
    if (route.request().method() === 'POST') state = { ...STATE, started: !state.started };
    route.fulfill({ json: state });
  });

  await openWorkshop(page);

  await expect(page.getByTestId('workshop-following')).toHaveText('Following http://127.0.0.1:6283.');
  await expect(page.getByTestId('workshop-listening'))
    .toHaveText('Listening to the microphone USB PnP Sound Device: Audio at garage/printer_1, 10 s at a time.');
  await expect(page.getByTestId('workshop-jobs')).toHaveText(`print on garage/printer_1 (printing), since 12:03:00 (${JOB})`);
  await expect(page.getByTestId('workshop-heard-job')).toHaveText(`Job ${JOB}, window 4, 12:03:40`);
  const rows = page.locator('[data-testid="workshop-measures"] tbody tr');
  await expect(rows.nth(0)).toHaveText('level-31.0 dBFS+9.0 dB');
  await expect(rows.nth(2)).toHaveText('dominant frequency441.4 Hz');
  await expect(rows.nth(3)).toHaveText('onsets1 onset');
  await expect(rows.nth(5)).toHaveText('mid band-31.0 dBFS+9.0 dB');
  await expect(page.getByTestId('workshop-said'))
    .toHaveText("level rose 9 dB over the job's baseline at 12:03:40; the mid band rose 9 dB");
  await expect(page.getByTestId('workshop-observation'))
    .toHaveText(`Last observation, 12:03:40, window of ${JOB}: accepted by the hub (201)`);

  // The hub refusing is said as plainly, with its words.
  state = { ...STATE, posting: { on: false, why: 'the hub answered 403: joe is not a member -- its table of members does not list joe', counts: {} },
            last_observation: { ...STATE.last_observation, accepted: false, status: 403, detail: 'joe is not a member' } };
  await expect(page.getByTestId('workshop-observation')).toContainText('refused by the hub (403: joe is not a member)');
  await expect(page.getByTestId('workshop-observation')).toContainText('Not posting: the hub answered 403');

  // The microphone being another's is said in the listener's own words.
  state = { ...STATE, listening: { on: false, yielded: true,
            why: 'yielding the microphone: a voice conversation is using it (listening)' } };
  await expect(page.getByTestId('workshop-listening'))
    .toHaveText('Hearing nothing: yielding the microphone: a voice conversation is using it (listening)');

  // The one control starts or stops listening, and nothing else.
  await page.getByTestId('workshop-toggle').click();
  await expect.poll(() => calls.filter(c => c.startsWith('POST'))).toEqual(['POST /api/workshop/stop']);
  await expect(page.getByTestId('workshop-toggle')).toHaveText('Start listening');
  expect(errors).toEqual([]);
});

test('the Workshop window says the listener is off and links the security notes', { tag: '@workshop' }, async ({ page }) => {
  await page.route(url => url.pathname === '/api/workshop', route =>
    route.fulfill({ status: 403, json: { detail: 'the workshop listener is off on this joe: JOE_ALLOW_WORKSHOP=1 turns it on' } }));

  await openWorkshop(page);

  await expect(page.getByTestId('off-workshop')).toContainText('The workshop listener is off.');
  await expect(page.getByTestId('workshop-toggle')).toBeHidden();
});

// What the listener listens with, chosen on the page: GET /api/workshop/settings,
// the hub's machines, joe's inputs and the level, all scripted here.
const PRINTER = { kind: 'printer', port: '/dev/ttyUSB0', path: 'garage/printer_1', identity: null };
const ROUTER = { kind: 'router', port: '/dev/ttyUSB1', path: 'garage/router_1', identity: null };
const INPUTS = [
  { index: 0, name: 'HDA Intel PCH: CS4206 Analog', channels: 2, default: true, hostapi: 'ALSA' },
  { index: 3, name: 'USB PnP Sound Device: Audio', channels: 1, default: false, hostapi: 'ALSA' },
];
const SETTINGS = {
  hub: 'http://127.0.0.1:6283', machine: null, device: null, window_seconds: 10, start: false,
  source: 'microphone', token: { set: false, from: null, kept_for: null },
  from: { hub: 'default', machine: 'default', device: 'default', window: 'default', start: 'default', source: 'default' },
  hosts: [], problems: [], listener: { started: false },
};

test('the Workshop window keeps the machine, the microphone and the token as a person chooses them', { tag: '@workshop' }, async ({ page }) => {
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));
  let settings = SETTINGS;
  const kept = [];
  let token = null;
  await page.route(url => url.pathname === '/api/workshop', route =>
    route.fulfill({ json: { ...STATE, started: false, jobs: [], heard: null, last_observation: null, machine: settings.machine, device: settings.device } }));
  let answeredLate;
  const lateAnswer = new Promise(resolve => { answeredLate = resolve; });
  await page.route(url => url.pathname === '/api/workshop/settings', async route => {
    let late = false;
    if (route.request().method() === 'PUT') {
      const changes = route.request().postDataJSON();
      kept.push(changes);
      settings = { ...settings, ...changes, window_seconds: changes.window ?? settings.window_seconds };
      // The answer to the checkbox arrives while the window is being typed, as on a slow machine.
      late = 'start' in changes;
    }
    const answer = settings;
    if (late) await new Promise(resolve => setTimeout(resolve, 400));
    await route.fulfill({ json: answer });
    if (late) answeredLate();
  });
  await page.route(url => url.pathname === '/api/workshop/machines', route =>
    route.fulfill({ json: { hub: SETTINGS.hub, machines: [PRINTER, ROUTER], error: null } }));
  let inputs = INPUTS;
  const listed = [];
  await page.route(url => url.pathname === '/api/voice/devices', route => {
    const again = new URL(route.request().url()).searchParams.get('again') === 'true';
    listed.push(again);
    route.fulfill({ json: { devices: inputs, microphone_available: true, ...(again ? { again: { listed: true, why: null } } : {}) } });
  });
  const levels = [];
  await page.route(url => url.pathname === '/api/voice/level', route => {
    const device = new URL(route.request().url()).searchParams.get('device');
    levels.push(device);
    route.fulfill({ json: { device: Number(device), name: INPUTS[1].name, peak: 0.1, rms: 0.01, silent: false } });
  });
  await page.route(url => url.pathname === '/api/workshop/token', route => {
    token = route.request().postDataJSON().token;
    settings = { ...settings, token: { set: true, from: 'page', kept_for: SETTINGS.hub } };
    route.fulfill({ json: settings });
  });

  await openWorkshop(page);

  const machine = page.getByTestId('workshop-machine');
  await expect(machine.locator('option')).toHaveText(['Every machine on the hub', 'garage/printer_1 (printer)', 'garage/router_1 (router)']);
  await machine.selectOption({ label: 'garage/printer_1 (printer)' });
  await expect.poll(() => kept.at(-1)).toEqual({ machine: PRINTER });

  const device = page.getByTestId('workshop-device');
  await expect(device.locator('option')).toHaveText(["This machine's default input",
    'HDA Intel PCH: CS4206 Analog (ALSA)', 'USB PnP Sound Device: Audio (ALSA)']);
  await device.selectOption({ label: 'USB PnP Sound Device: Audio (ALSA)' });
  await expect.poll(() => kept.at(-1)).toEqual({ device: { index: 3, name: INPUTS[1].name, hostapi: 'ALSA' } });
  await expect(page.getByTestId('workshop-settings-said')).toHaveText('Kept.');

  await page.getByTestId('workshop-level').click();
  await expect(page.getByTestId('workshop-level-said')).toHaveText('USB PnP Sound Device: Audio: peak -20.0 dBFS, level -40.0 dBFS.');

  await page.getByTestId('workshop-start').check();
  await expect.poll(() => kept.at(-1)).toEqual({ start: true });

  // A window is kept as typed, and emptied it is taken back, never kept as 0.
  const windowField = page.getByTestId('workshop-window');
  await windowField.fill('20');
  // The checkbox's answer lands on a field with typing in it, and the typing stays.
  await lateAnswer;
  await expect(page.getByTestId('workshop-start')).toBeChecked();
  await page.waitForTimeout(150);
  await expect(windowField).toHaveValue('20');
  await windowField.press('Tab');
  await expect.poll(() => kept.at(-1)).toEqual({ window: 20 });
  await windowField.fill('');
  await windowField.press('Tab');
  await expect.poll(() => kept.at(-1)).toEqual({ window: null });

  await expect(page.getByTestId('workshop-token-said')).toHaveText('No token is kept: a hub that asks for one refuses what joe tells it.');
  await page.getByTestId('workshop-token').fill('s3cret-Token_1.x');
  await page.getByTestId('workshop-token-keep').click();
  await expect(page.getByTestId('workshop-token-said')).toHaveText('A token is kept.');
  expect(token).toBe('s3cret-Token_1.x');
  await expect(page.getByTestId('workshop-token')).toHaveValue('');

  // A microphone kept that is not plugged in now is said, not swapped for another; and
  // the token kept for one hub is said, and sent to no other, once the hub is another.
  settings = { ...settings, device: { index: 7, name: 'Gone Mic', hostapi: 'ALSA' },
               hub: 'http://127.0.0.1:6284', token: { set: false, from: null, kept_for: SETTINGS.hub } };
  await page.reload();
  await page.waitForSelector('canvas');
  await page.getByTestId('panels-button').click();
  await page.locator('#panels-menu [data-panel="workshop"]').click();
  await expect(page.getByTestId('workshop-device').locator('option:checked')).toHaveText('Gone Mic (ALSA), not plugged in');
  await expect(page.getByTestId('workshop-token-said')).toHaveText(
    'The token kept is for http://127.0.0.1:6283, and is sent to no other hub: keep the token this hub showed for joe.');
  await expect(page.getByTestId('workshop-token-forget')).toBeVisible();

  // Test says the kept microphone is not plugged in, and records from no other input.
  await page.getByTestId('workshop-level').click();
  await expect(page.getByTestId('workshop-level-said')).toHaveText(
    "Gone Mic (ALSA) is not plugged in: plug it in, then ↻ lists joe's inputs again.");
  expect(levels).toEqual(['3']);
  // Plugged in, ↻ has joe list its inputs again, and the kept microphone is among them.
  inputs = [...INPUTS, { index: 9, name: 'Gone Mic', channels: 1, default: false, hostapi: 'ALSA' }];
  await page.getByTestId('workshop-devices-again').click();
  await expect.poll(() => listed.at(-1)).toBe(true);
  await expect(page.getByTestId('workshop-device').locator('option:checked')).toHaveText('Gone Mic (ALSA)');
  expect(errors).toEqual([]);
});
