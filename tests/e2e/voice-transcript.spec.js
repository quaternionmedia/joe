const { test, expect } = require('@playwright/test');

// The take as it is written, in the Voice window's transcript. The stream is
// scripted; strikes are recorded rather than served by joe.
function sse(events) {
  return events.map((e, i) =>
    `id: ${i + 1}\ndata: ${JSON.stringify({ seq: i + 1, text: '', at: 2000 + i, ...e })}\n\n`).join('');
}

async function script(page, events) {
  const strikes = [];
  await page.route('**/api/voice/conversation', route =>
    route.fulfill({ status: 200, headers: { 'content-type': 'text/event-stream' }, body: sse(events) }));
  await page.route(url => /^\/v1\/human\/requests/.test(url.pathname), route =>
    route.fulfill({ status: 200, contentType: 'application/json', body: '{"requests": [], "count": 0}' }));
  await page.route('**/api/voice/strike', route => {
    strikes.push(route.request().postDataJSON());
    route.fulfill({ status: 200, contentType: 'application/json', body: '{}' });
  });
  return strikes;
}

const WRITING = [
  { state: 'speaking', text: 'Ready. What should be done?' },
  { state: 'listening' },
  { state: 'hearing' },
  { state: 'transcript', take: 't1', text: 'deploy the vox build', segments: [
    { index: 0, words: ['deploy', 'the', 'vox', 'build'], struck: [2], pending: false },
    { index: 1, words: [], struck: [], pending: true },
  ] },
];

test('the take shows as it is written, a struck word crossed out and a pending segment marked', { tag: '@voice-loop' }, async ({ page }) => {
  await script(page, WRITING);
  await page.goto('/');

  const take = page.getByTestId('transcript-entries').locator('.tp-take');
  await expect(take).toBeVisible();
  await expect(take.locator('button.tp-word')).toHaveText(['deploy', 'the', 'vox', 'build']);
  await expect(take.locator('.tp-word.is-struck')).toHaveText(['vox']);
  await expect(take.locator('.tp-word.is-pending')).toHaveText('…');
  // The words are not a turn: the label stays on what the microphone is doing.
  await expect(page.getByTestId('voice-label')).toHaveText('Hearing you');
});

test('clicking a word strikes it, and Backspace strikes the last one standing', { tag: '@voice-loop' }, async ({ page }) => {
  const strikes = await script(page, WRITING);
  await page.goto('/');
  await expect(page.locator('button.tp-word')).toHaveCount(4);

  await page.locator('button.tp-word', { hasText: 'build' }).click();
  await page.keyboard.press('Backspace');
  await expect.poll(() => strikes).toEqual([
    { take: 't1', segment: 0, word: 3 },
    { take: 't1', last: true },
  ]);
});

test('Backspace typed into a field strikes nothing', { tag: '@voice-loop' }, async ({ page }) => {
  const strikes = await script(page, WRITING);
  await page.goto('/');
  await expect(page.locator('button.tp-word')).toHaveCount(4);

  await page.evaluate(() => {
    const field = document.createElement('input');
    field.id = 'typing';
    field.value = 'abc';
    document.body.append(field);
  });
  await page.locator('#typing').press('Backspace');
  await page.waitForTimeout(300);
  expect(strikes).toEqual([]);
});

test("Backspace on another window's control strikes nothing", { tag: '@voice-loop' }, async ({ page }) => {
  const strikes = await script(page, WRITING);
  await page.goto('/');
  await expect(page.locator('button.tp-word')).toHaveCount(4);

  await page.getByTestId('capture-toggle').focus();
  await page.keyboard.press('Backspace');
  await page.waitForTimeout(300);
  expect(strikes).toEqual([]);
});

test('a take that is over has no word to strike, and says what was heard at once', { tag: '@voice-loop' }, async ({ page }) => {
  // A joe that keeps no transcript: what streams in is all there is.
  await page.route(url => url.pathname === '/api/voice/history', route =>
    route.fulfill({ json: { kept: false, entries: [] } }));
  const strikes = await script(page, [...WRITING, { state: 'heard', text: 'deploy the build' }]);
  await page.goto('/');

  const take = page.getByTestId('transcript-entries').locator('.tp-take');
  await expect(page.getByTestId('voice-label')).toHaveText('Heard');
  await expect(take).toHaveCount(1);
  await expect(take).not.toHaveClass(/is-live/);
  await expect(take.locator('.tp-word')).toHaveText(['deploy', 'the', 'vox', 'build']);
  await expect(take.locator('button.tp-word')).toHaveCount(0);
  await page.keyboard.press('Backspace');
  await page.waitForTimeout(300);
  expect(strikes).toEqual([]);
});

test('a take heard is one line, whether the stream or the history has it first', { tag: '@voice-loop' }, async ({ page }) => {
  // joe says a take is heard a moment before it has written it down.
  let kept = [];
  await page.route(url => url.pathname === '/api/voice/history', route =>
    route.fulfill({ json: { kept: true, entries: kept } }));
  await script(page, [{ state: 'speaking', text: 'Agree or again?' },
                      { state: 'heard', text: 'agree', source: 'key' }]);
  await page.goto('/');
  const entries = page.getByTestId('transcript-entries').locator('.tp-entry');
  await expect(entries.locator('.tp-text')).toHaveText(['Agree or again?', 'agree']);

  kept = [{ kind: 'said', text: 'Agree or again?', at: 2000.1 },
          { kind: 'take', take: 'k1', text: 'agree', source: 'key', segments: [], confidence: 0.9, at: 2001.2 }];
  await page.unroute('**/api/voice/conversation');
  await page.route('**/api/voice/conversation', route =>
    route.fulfill({ status: 200, headers: { 'content-type': 'text/event-stream' },
                    body: sse([{ state: 'recorded', text: 'agree', at: 2004 }]) }));

  await expect(entries.nth(1).locator('.tp-conf')).toHaveText('sure 90%', { timeout: 10_000 });
  await expect(entries.locator('.tp-text')).toHaveText(['Agree or again?', 'agree']);
});

test('what the stream says over is shown once, and a question asked again is shown again', { tag: '@voice-loop' }, async ({ page }) => {
  await page.route(url => url.pathname === '/api/voice/history', route => route.fulfill({ json: { kept: true, entries: [
    { kind: 'said', text: 'Anything else?', at: 2000.01 }] } }));
  // joe's stream begins with what it last sent: here, once the history has been
  // read, and with no take over, after which it would be read again.
  const events = [{ state: 'speaking', text: 'Anything else?' },
                  { state: 'speaking', text: 'Anything else?', reason: 'repeat', at: 2004 }];
  await script(page, events);
  await page.route('**/api/voice/conversation', async route => {
    await new Promise(done => setTimeout(done, 700));
    await route.fulfill({ status: 200, headers: { 'content-type': 'text/event-stream' }, body: sse(events) });
  });
  await page.goto('/');

  const texts = page.getByTestId('transcript-entries').locator('.tp-entry .tp-text');
  await expect(page.getByTestId('voice-hint')).toHaveText('Saying it again, as asked');
  await expect(texts).toHaveText(['Anything else?', 'Anything else?']);
});
