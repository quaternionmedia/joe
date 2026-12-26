'use strict';
const { test, expect } = require('@playwright/test');
const { readFileSync } = require('fs');
const { join } = require('path');

const fixtureJson = JSON.parse(
  readFileSync(join(__dirname, 'fixtures/Process_Data_fixture.json'), 'utf-8')
);

// Minimal valid WAV (44-byte header, zero samples) so HTMLAudioElement accepts
// the src without an immediate error, letting onloadedmetadata fire.
const SILENT_WAV = Buffer.from([
  0x52,0x49,0x46,0x46, 0x24,0x00,0x00,0x00, // RIFF, chunk size 36
  0x57,0x41,0x56,0x45,                       // WAVE
  0x66,0x6D,0x74,0x20, 0x10,0x00,0x00,0x00, // fmt , subchunk size 16
  0x01,0x00,           // PCM
  0x01,0x00,           // 1 channel
  0x44,0xAC,0x00,0x00, // 44100 Hz sample rate
  0x88,0x58,0x01,0x00, // byte rate
  0x02,0x00,           // block align
  0x10,0x00,           // 16 bits per sample
  0x64,0x61,0x74,0x61, 0x00,0x00,0x00,0x00, // data, 0 bytes
]);

/**
 * Install route mocks for all API endpoints used by the app.
 * Must be called before page.goto() so the mocks are active when
 * CapturePanel.mount() calls _loadLibrary() on startup.
 *
 * Playwright tries routes in reverse registration order (the last one
 * registered wins), so the catch-all audio route goes first and the
 * more specific /api/audio/files route after it.
 */
async function mockApi(page, {
  filename       = 'test.wav',
  pipelineOk     = true,
  pipelineStderr = '',
} = {}) {
  // Audio file served to HTMLAudioElement (catch-all; registered first so
  // the /api/audio/files route below takes precedence)
  await page.route('**/api/audio/**', route => route.fulfill({
    status:      200,
    contentType: 'audio/wav',
    body:        SILENT_WAV,
  }));

  // Library file list (fetched on mount)
  await page.route('**/api/audio/files', route => route.fulfill({
    status:      200,
    contentType: 'application/json',
    body:        JSON.stringify([{ name: filename, size: 12345, mtime: 1700000000 }]),
  }));

  // Pipeline run (POST /api/run/{filename})
  await page.route('**/api/run/**', route => route.fulfill({
    status:      200,
    contentType: 'application/json',
    body:        JSON.stringify(
      pipelineOk
        ? { returncode: 0, stdout: 'ok', stderr: '' }
        : { returncode: 1, stdout: '', stderr: pipelineStderr || 'error' }
    ),
  }));

  // Latest result JSON (fetched by ResultsPanel.fetchLatest)
  await page.route('**/api/results/latest', route => route.fulfill({
    status:      200,
    contentType: 'application/json',
    body:        JSON.stringify(fixtureJson),
  }));
}

// ─── Process flow ─────────────────────────────────────────────────────────────

test('Library Process triggers pipeline and loads correct results', { tag: '@music-page' }, async ({ page }) => {
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));

  await mockApi(page, { filename: 'test.wav' });
  await page.goto('/');
  await page.waitForSelector('canvas');

  // Open Library and wait for list to populate
  await page.getByTestId('capture-toggle').click();
  await page.waitForSelector('[data-action="process"]', { timeout: 3000 });

  // Click Process on the library item
  await page.locator('[data-action="process"]').first().click();

  // Results meta should reflect fixture note count
  await expect(page.getByTestId('results-meta')).toContainText('Notes:');

  // Transport should display the processed filename
  await expect(page.getByTestId('transport-name')).toHaveText('test.wav', { timeout: 2000 });

  // Eject button should appear (file is now loaded)
  await expect(page.getByTestId('transport-eject')).toBeVisible();

  expect(errors).toHaveLength(0);
});

test('a pipeline that finishes while the Library is closed opens it on what it found', { tag: '@music-page' }, async ({ page }) => {
  await mockApi(page, { filename: 'test.wav' });
  // The pipeline, held until the Library has been closed.
  let release;
  const held = new Promise(done => { release = done; });
  await page.route('**/api/run/**', async route => {
    await held;
    await route.fulfill({ json: { returncode: 0, stdout: 'ok', stderr: '' } });
  });
  await page.goto('/');
  await page.waitForSelector('canvas');
  await page.getByTestId('capture-toggle').click();
  await page.locator('[data-action="process"]').first().click();
  await page.getByTestId('capture-toggle').click();
  await expect(page.locator('#paneltab-library')).toHaveCount(0);

  release();

  await expect(page.getByTestId('results-meta')).toBeVisible();
  await expect(page.getByTestId('results-meta')).toContainText('Notes:');
});

test('a pipeline failure shows no results and loads no recording', { tag: '@music-page' }, async ({ page }) => {
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));

  await mockApi(page, { filename: 'fail.wav', pipelineOk: false, pipelineStderr: 'Error: decode failed' });
  await page.goto('/');
  await page.waitForSelector('canvas');

  await page.getByTestId('capture-toggle').click();
  await page.waitForSelector('[data-action="process"]', { timeout: 3000 });
  await page.locator('[data-action="process"]').first().click();

  // Give enough time for any (incorrect) async effects to run
  await page.waitForTimeout(600);

  // Nothing is shown as found (no joe:resultsReady fired)
  await expect(page.getByTestId('results-meta')).toHaveText('');
  await expect(page.locator('#canvas-mode')).toHaveText('');

  // Transport name should be empty — stale audio must NOT be activated
  await expect(page.getByTestId('transport-name')).toHaveText('');

  // Eject button must stay hidden
  await expect(page.getByTestId('transport-eject')).toBeHidden();

  // Error element should be visible with the pipeline stderr message
  await expect(page.getByTestId('capture-error')).toBeVisible();

  expect(errors).toHaveLength(0);
});

// ─── Library Play ─────────────────────────────────────────────────────────────

test('Library Play loads audio and highlights the active row', { tag: '@music-page' }, async ({ page }) => {
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));

  await mockApi(page, { filename: 'test.wav' });
  await page.goto('/');
  await page.waitForSelector('canvas');

  await page.getByTestId('capture-toggle').click();
  await page.waitForSelector('[data-action="play"]', { timeout: 3000 });
  await page.locator('[data-action="play"]').first().click();

  await page.waitForTimeout(500);

  // Transport name updated
  await expect(page.getByTestId('transport-name')).toHaveText('test.wav', { timeout: 2000 });

  // Eject button visible
  await expect(page.getByTestId('transport-eject')).toBeVisible();

  // Library row carries .lib-active
  const row = page.locator('[data-testid="capture-file-list"] li[data-name="test.wav"]');
  await expect(row).toHaveClass(/lib-active/);

  // The list read again still marks it.
  await row.evaluate(el => { el.dataset.old = 'yes'; });
  await page.getByTestId('capture-refresh').click();
  await expect(page.locator('[data-testid="capture-file-list"] li[data-old]')).toHaveCount(0);
  await expect(row).toHaveClass(/lib-active/);

  expect(errors).toHaveLength(0);
});

// ─── joe's pieces, in the Library ─────────────────────────────────────────────

const PIECES = [
  { name: 'bach-flute', title: 'Bach, Flute Partita <b>Bourrée</b>', recording: 'bach-flute/recording.mp3', lasts: 125, state: '' },
  { name: 'new-one-1', title: 'New one', size: 'added', place: 16, state: '' },
  { name: 'heard-again-1', title: 'Heard again', recording: 'heard-again-1/recording.mp3', lasts: 60, size: 'added', place: 17, state: 'running' },
];

/** joe's pieces, as `listed()` says they are when asked; what is asked of them. */
async function mockPieces(page, listed) {
  const asked = [];
  await page.route('**/api/pieces', route => route.fulfill({ json: { pieces: listed() } }));
  await page.route('**/api/pieces/*/*', route => {
    asked.push(new URL(route.request().url()).pathname);
    route.fulfill({ status: 200, contentType: 'audio/wav', body: SILENT_WAV });
  });
  return asked;
}

test("the Library lists joe's pieces, and Play puts one on the transport", { tag: '@music-page' }, async ({ page }) => {
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));
  await mockApi(page);
  const asked = await mockPieces(page, () => PIECES);
  await page.goto('/');
  await page.waitForSelector('canvas');
  await page.getByTestId('capture-toggle').click();

  const pieces = page.getByTestId('pieces-list');
  // Those added on Leo's page first, the newest at the top; a title is shown
  // as text, whatever was typed there.
  await expect(pieces.locator('.lib-name')).toHaveText(['Heard again', 'New one', 'Bach, Flute Partita <b>Bourrée</b>']);
  await expect(pieces.locator('b')).toHaveCount(0);
  // Only a piece joe has listened to, and is not listening to now, plays.
  await expect(pieces.locator('.lib-size')).toHaveText(['joe is listening', 'not listened to yet', '2:05']);
  await expect(pieces.locator('[data-action="play-piece"]')).toHaveCount(1);

  await pieces.locator('[data-action="play-piece"]').click();
  await expect(page.getByTestId('transport-name')).toHaveText('Bach, Flute Partita <b>Bourrée</b>');
  await expect(pieces.locator('li[data-name="piece:bach-flute"]')).toHaveClass(/lib-active/);
  await expect.poll(() => asked).toContain('/api/pieces/bach-flute/recording.mp3');
  // One recording at a time: a recording played after it takes the mark.
  await page.locator('[data-testid="capture-file-list"] [data-action="play"]').click();
  await expect(page.getByTestId('transport-name')).toHaveText('test.wav');
  await expect(pieces.locator('li.lib-active')).toHaveCount(0);
  expect(errors).toHaveLength(0);
});

test("a piece joe has written out has its sheet music and its chords as PDFs", { tag: '@music-page' }, async ({ page }) => {
  await mockApi(page);
  const joe = { pdf: 'a-tune/joe.pdf', chords: 'a-tune/chords.pdf' };
  await mockPieces(page, () => [
    { name: 'a-tune', title: 'A tune', size: 'added', place: 1, state: '', lasts: 60, recording: 'a-tune/recording.mp3', joe },
    // Listened to before joe wrote PDFs.
    { name: 'older', title: 'Older', size: 'added', place: 0, state: '', lasts: 60, recording: 'older/recording.mp3', joe: {} },
  ]);
  await page.goto('/');
  await page.waitForSelector('canvas');
  await page.getByTestId('capture-toggle').click();

  const links = page.getByTestId('pieces-list').getByRole('link');
  await expect(links).toHaveText(['Sheet', 'Chords']);
  await expect(links.nth(0)).toHaveAttribute('href', '/api/pieces/a-tune/joe.pdf');
  await expect(links.nth(1)).toHaveAttribute('href', '/api/pieces/a-tune/chords.pdf');
});

test('a piece added while the Library was closed is listed when it opens', { tag: '@music-page' }, async ({ page }) => {
  await mockApi(page);
  let listed = [];
  await mockPieces(page, () => listed);
  await page.goto('/');
  await page.waitForSelector('canvas');
  await page.getByTestId('capture-toggle').click();
  await expect(page.getByTestId('pieces-list')).toHaveText(/No pieces yet: Leo’s Scores page makes them/);

  await page.getByTestId('capture-toggle').click();
  await expect(page.getByTestId('capture-panel')).toBeHidden();
  listed = PIECES.slice(0, 1);  // Leo's Scores page adds one meanwhile
  await page.getByTestId('capture-toggle').click();
  await expect(page.getByTestId('pieces-list').locator('.lib-name')).toHaveText(['Bach, Flute Partita <b>Bourrée</b>']);
});

test('a joe serving no library lists no pieces, and says why once', { tag: '@music-page' }, async ({ page }) => {
  await page.route('**/api/audio/files', route => route.fulfill({ status: 403, json: { detail: 'off' } }));
  await page.route('**/api/pieces', route => route.fulfill({ status: 403, json: { detail: 'off' } }));
  await page.goto('/');
  await page.waitForSelector('canvas');
  await page.getByTestId('capture-toggle').click();

  await expect(page.getByTestId('capture-file-list')).toContainText('The library is off.');
  await expect(page.getByTestId('pieces-section')).toBeHidden();
});

// ─── Eject ────────────────────────────────────────────────────────────────────

test('Eject clears transport name, hides button, and removes library highlight', { tag: '@music-page' }, async ({ page }) => {
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));

  await mockApi(page, { filename: 'test.wav' });
  await page.goto('/');
  await page.waitForSelector('canvas');

  // Load a file via Library Play
  await page.getByTestId('capture-toggle').click();
  await page.waitForSelector('[data-action="play"]', { timeout: 3000 });
  await page.locator('[data-action="play"]').first().click();
  await page.waitForTimeout(300);

  // Verify loaded state
  await expect(page.getByTestId('transport-name')).toHaveText('test.wav');
  await expect(page.getByTestId('transport-eject')).toBeVisible();

  // Click eject
  await page.getByTestId('transport-eject').click();
  await page.waitForTimeout(200);

  // Transport cleared
  await expect(page.getByTestId('transport-name')).toHaveText('');
  await expect(page.getByTestId('transport-eject')).toBeHidden();

  // Library highlight removed
  const row = page.locator('[data-testid="capture-file-list"] li[data-name="test.wav"]');
  await expect(row).not.toHaveClass(/lib-active/);

  expect(errors).toHaveLength(0);
});

// ─── Library panel open/close ─────────────────────────────────────────────────

test('the Library window closes on a second press of its button', { tag: '@music-page' }, async ({ page }) => {
  await mockApi(page, { filename: 'test.wav' });
  await page.goto('/');
  await page.waitForSelector('canvas');

  // Open
  await page.getByTestId('capture-toggle').click();
  await page.waitForSelector('[data-action="play"]', { timeout: 3000 });
  const panel = page.getByTestId('capture-panel');
  await expect(panel).toBeVisible();

  // Close
  await page.getByTestId('capture-toggle').click();
  await expect(panel).toBeHidden();
  await expect(page.locator('#paneltab-library')).toHaveCount(0);
});

// ─── What the Library list shows ──────────────────────────────────────────────

test('A file name is shown as text, never as markup', { tag: '@music-page' }, async ({ page }) => {
  // A name is whatever Data/Audio/ holds; this page can drive joe's API.
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));
  const name = '<img src=x onerror="window.__ran=1">"quoted".wav';

  await mockApi(page, { filename: name });
  await page.goto('/');
  await page.waitForSelector('canvas');
  await page.getByTestId('capture-toggle').click();
  await page.waitForSelector('[data-action="play"]', { timeout: 3000 });

  const list = page.getByTestId('capture-file-list');
  await expect(list.locator('.lib-name')).toHaveText(name);
  await expect(list.locator('img')).toHaveCount(0);
  expect(await page.evaluate(() => window.__ran)).toBeUndefined();
  // The buttons carry the name itself, as the API needs it back.
  expect(await list.locator('[data-action="play"]').getAttribute('data-name')).toBe(name);
  expect(errors).toHaveLength(0);
});

test('A library joe does not serve says so, and what turning it on exposes', { tag: '@music-page' }, async ({ page }) => {
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));
  const detail = 'the audio library is off on this joe: JOE_ALLOW_LIBRARY=1 turns it on, for '
    + 'whatever can reach this port -- joe has no authentication (docs/security.md)';

  await page.route('**/api/audio/files', route => route.fulfill({
    status:      403,
    contentType: 'application/json',
    body:        JSON.stringify({ detail }),
  }));
  await page.goto('/');
  await page.waitForSelector('canvas');
  await page.getByTestId('capture-toggle').click();

  await expect(page.getByTestId('capture-file-list')).toHaveText('The library is off. Turning it on lets '
    + 'anything that reaches this port read and add recordings. docs/security.md');
  await expect(page.locator('[data-action="play"]')).toHaveCount(0);
  expect(errors).toHaveLength(0);
});
