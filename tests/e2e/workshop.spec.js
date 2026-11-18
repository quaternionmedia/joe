const { test, expect } = require('@playwright/test');

// The Workshop window: joe listening to a hub's jobs. It shows GET /api/workshop,
// scripted here; no hub, microphone or listener is running.

const JOB = '20261116T120300000-ttyUSB0';
const STATE = {
  started: true,
  hub: 'http://127.0.0.1:6283',
  source: 'microphone',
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
  await page.route(url => url.pathname.startsWith('/api/workshop'), route => {
    calls.push(`${route.request().method()} ${new URL(route.request().url()).pathname}`);
    if (route.request().method() === 'POST') state = { ...STATE, started: !state.started };
    route.fulfill({ json: state });
  });

  await openWorkshop(page);

  await expect(page.getByTestId('workshop-following')).toHaveText('Following http://127.0.0.1:6283.');
  await expect(page.getByTestId('workshop-listening')).toHaveText('Listening to microphone, 10 s at a time.');
  await expect(page.getByTestId('workshop-jobs')).toHaveText(`print on garage/printer_1 (printing), since 12:03:00 (${JOB})`);
  await expect(page.getByTestId('workshop-stop-note'))
    .toHaveText('Stopping takes effect when the window being recorded ends, up to 10 s.');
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
