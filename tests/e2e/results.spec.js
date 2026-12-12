const { test, expect } = require('@playwright/test');
const { readFileSync } = require('fs');
const { join } = require('path');

const fixtureJson = JSON.parse(
  readFileSync(join(__dirname, 'fixtures/Process_Data_fixture.json'), 'utf-8')
);
const fixtureBuffer = Buffer.from(JSON.stringify(fixtureJson));

// The results are in the Library window, under the recordings.
async function openResultsPanel(page) {
  await page.getByTestId('capture-toggle').click();
  await expect(page.getByTestId('results-panel')).toBeVisible();
}

const overlap = (a, b) => a.x < b.x + b.width && b.x < a.x + a.width
  && a.y < b.y + b.height && b.y < a.y + a.height;

// ─── Where they are ───────────────────────────────────────────────────────────

test("the Library holds the pipeline's results, under the recordings", { tag: '@music-page' }, async ({ page }) => {
  const errors = [];
  page.on('pageerror', (err) => errors.push(err.message));

  await page.goto('/');
  await page.waitForSelector('canvas');
  await expect(page.getByTestId('results-panel')).toBeHidden();
  await openResultsPanel(page);

  const library = page.locator('#panelbody-library');
  await expect(library.getByRole('heading')).toHaveText(['Recordings', 'Pieces', 'Results']);
  await expect(library.getByTestId('file-input')).toBeAttached();
  const recordings = await library.locator('.capture-library').first().boundingBox();
  const pieces = await library.getByTestId('pieces-section').boundingBox();
  const results = await library.getByTestId('results-panel').boundingBox();
  expect(pieces.y).toBeGreaterThanOrEqual(recordings.y + recordings.height);
  expect(results.y).toBeGreaterThanOrEqual(pieces.y + pieces.height);
  // No notes, nothing to say what their colours are.
  await expect(page.getByTestId('results-legend')).toBeHidden();
  expect(errors).toHaveLength(0);
});

test('the results stay in view however many recordings there are, and the list scrolls', { tag: '@music-page' }, async ({ page }) => {
  await page.route('**/api/audio/files', route => route.fulfill({
    json: Array.from({ length: 60 }, (_, i) => ({ name: `take-${i}.wav`, size: 1000, mtime: 1700000000 - i })),
  }));
  await page.route('**/api/results/latest', route => route.fulfill({ json: fixtureJson }));
  await page.setViewportSize({ width: 1024, height: 600 });
  await page.goto('/');
  await page.waitForSelector('canvas');
  await openResultsPanel(page);
  await expect(page.locator('[data-testid="capture-file-list"] li')).toHaveCount(60);
  await page.getByTestId('fetch-latest').click();

  const window = await page.locator('#panelbody-library').boundingBox();
  const legend = await page.getByTestId('results-legend').boundingBox();
  expect(legend.y + legend.height).toBeLessThanOrEqual(window.y + window.height);
  expect(await page.getByTestId('capture-file-list').evaluate(el => el.scrollHeight > el.clientHeight)).toBe(true);
  await page.locator('li[data-name="take-59.wav"]').scrollIntoViewIfNeeded();
  await expect(page.locator('li[data-name="take-59.wav"] [data-action="play"]')).toBeInViewport();
  await expect(page.getByTestId('results-legend')).toBeInViewport();
});

// ─── JSON loading + piano roll ────────────────────────────────────────────────

test('results meta shows note count after load', { tag: '@music-page' }, async ({ page }) => {
  await page.goto('/');
  await page.waitForSelector('canvas');
  await openResultsPanel(page);

  await page.getByTestId('file-input').setInputFiles({
    name:     'Process_Data_fixture.json',
    mimeType: 'application/json',
    buffer:   fixtureBuffer,
  });

  const meta = page.getByTestId('results-meta');
  await expect(meta).toContainText('Notes:');
  await expect(meta).toContainText('Iteration:');
  await expect(page.getByTestId('results-legend')).toBeVisible();
});

// ─── Error handling ───────────────────────────────────────────────────────────

test('malformed JSON shows load-error element and does not crash', { tag: '@music-page' }, async ({ page }) => {
  const errors = [];
  page.on('pageerror', (err) => errors.push(err.message));

  await page.goto('/');
  await page.waitForSelector('canvas');
  await openResultsPanel(page);

  await page.getByTestId('file-input').setInputFiles({
    name:     'bad.json',
    mimeType: 'application/json',
    buffer:   Buffer.from('{invalid json'),
  });

  await expect(page.getByTestId('load-error')).toBeVisible({ timeout: 2000 });
  await expect(page.getByTestId('results-legend')).toBeHidden();
  expect(errors).toHaveLength(0);
});

// ─── Era panel ────────────────────────────────────────────────────────────────

test('era panel shows correct genre after first ArrowRight', { tag: '@music-page' }, async ({ page }) => {
  const errors = [];
  page.on('pageerror', (err) => errors.push(err.message));

  await page.goto('/');
  await page.waitForSelector('canvas');

  await page.keyboard.press('ArrowRight');
  await page.waitForTimeout(450);

  await expect(page.getByTestId('era-genre')).toHaveText('Baroque');
  expect(errors).toHaveLength(0);
});

test('era panel genre updates on second ArrowRight', { tag: '@music-page' }, async ({ page }) => {
  await page.goto('/');
  await page.waitForSelector('canvas');

  await page.keyboard.press('ArrowRight');
  await page.waitForTimeout(450);
  await page.keyboard.press('ArrowRight');
  await page.waitForTimeout(450);

  await expect(page.getByTestId('era-genre')).toHaveText('Classical');
});

test('era panel clamps at index 0 on repeated ArrowLeft', { tag: '@music-page' }, async ({ page }) => {
  await page.goto('/');
  await page.waitForSelector('canvas');

  for (let i = 0; i < 10; i++) {
    await page.keyboard.press('ArrowLeft');
  }
  await page.waitForTimeout(450);

  // At index 0 (placeholder), genre is empty string
  await expect(page.getByTestId('era-genre')).toHaveText('');
});

// ─── Fetch Latest ─────────────────────────────────────────────────────────────

test('Fetch Latest button loads results and shows note count', { tag: '@music-page' }, async ({ page }) => {
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));

  // Mock the API before page load
  await page.route('**/api/results/latest', route => route.fulfill({
    status:      200,
    contentType: 'application/json',
    body:        JSON.stringify(fixtureJson),
  }));

  await page.goto('/');
  await page.waitForSelector('canvas');
  await openResultsPanel(page);

  await page.getByTestId('fetch-latest').click();

  // Results meta should show note count
  await expect(page.getByTestId('results-meta')).toContainText('Notes:');

  // Piano roll canvas should be visible
  await expect(page.getByTestId('piano-roll-canvas')).toBeVisible();

  expect(errors).toHaveLength(0);
});

// ─── Canvas mode badge ────────────────────────────────────────────────────────

test('Canvas mode badge shows RESULTS after loading notes from file input', { tag: '@music-page' }, async ({ page }) => {
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));

  await page.goto('/');
  await page.waitForSelector('canvas');
  await openResultsPanel(page);

  await page.getByTestId('file-input').setInputFiles({
    name:     'Process_Data_fixture.json',
    mimeType: 'application/json',
    buffer:   fixtureBuffer,
  });

  await page.waitForTimeout(300);

  // canvas-mode badge should read RESULTS
  const badge = page.locator('#canvas-mode');
  await expect(badge).toHaveText('RESULTS', { timeout: 2000 });

  expect(errors).toHaveLength(0);
});

// ─── What the meta shows ──────────────────────────────────────────────────────

test('A track named with markup is shown as text', { tag: '@music-page' }, async ({ page }) => {
  // A track is named after its file, which is whatever Data/Audio/ held.
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));
  const track = '<img src=x onerror="window.__ran=1">.wav';
  const [first] = Object.values(fixtureJson.audio);
  const named = { ...fixtureJson, audio: { [track]: first } };

  await page.route('**/api/results/latest', route => route.fulfill({
    status:      200,
    contentType: 'application/json',
    body:        JSON.stringify(named),
  }));
  await page.goto('/');
  await page.waitForSelector('canvas');
  await openResultsPanel(page);
  await page.getByTestId('fetch-latest').click();

  const meta = page.getByTestId('results-meta');
  await expect(meta).toContainText(`Track: ${track}`);
  await expect(meta.locator('img')).toHaveCount(0);
  expect(await page.evaluate(() => window.__ran)).toBeUndefined();
  expect(errors).toHaveLength(0);
});

for (const width of [1024, 800]) {
  test(`the Library's headings read on one line, clear of their buttons, at ${width} px`, { tag: '@music-page' }, async ({ page }) => {
    await page.setViewportSize({ width, height: 768 });
    await page.goto('/');
    await page.keyboard.press('l');
    await expect(page.getByTestId('capture-panel')).toBeVisible();

    for (const header of await page.locator('.library-header').all()) {
      const heading = header.locator('h2');
      const box = await heading.boundingBox();
      const line = await heading.evaluate(el => parseFloat(getComputedStyle(el).lineHeight)
        || parseFloat(getComputedStyle(el).fontSize) * 1.4);
      expect(box.height).toBeLessThan(line * 1.5);
      const inside = await header.boundingBox();
      const buttons = await header.locator('button, .file-label').all();
      expect(buttons.length).toBeGreaterThan(0);
      for (const button of buttons) {
        const b = await button.boundingBox();
        expect(overlap(box, b)).toBe(false);
        expect(b.x + b.width).toBeLessThanOrEqual(inside.x + inside.width + 0.5);
      }
    }
  });
}
