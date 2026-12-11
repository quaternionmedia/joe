const { test, expect } = require('@playwright/test');

// joe's Voice window alone, at /joe/voice/, as another program shows it in a
// frame. The stream and the history are scripted; what its keys send is
// recorded rather than served by joe.
function sse(events) {
  return events.map((e, i) =>
    `id: ${i + 1}\ndata: ${JSON.stringify({ seq: i + 1, text: '', at: 2000 + i, ...e })}\n\n`).join('');
}

const TAKE = { kind: 'take', take: 'a1b2c3', text: 'deploy to the pi', source: 'voice', at: 1002, audio: 'capture_1.wav',
               segments: [{ index: 0, words: ['deploy', 'to', 'the', 'pi'], struck: [], start: 0.2, end: 1.2 }] };

async function script(page, { events = [], entries = [TAKE], allowed = null } = {}) {
  const answers = [];
  await page.route('**/api/voice/conversation', route =>
    route.fulfill({ status: 200, headers: { 'content-type': 'text/event-stream' }, body: sse(events) }));
  await page.route(url => url.pathname === '/api/voice/history', route =>
    route.fulfill({ json: { kept: true, entries } }));
  await page.route(url => url.pathname === '/v1/human/requests', route =>
    route.fulfill({ json: { requests: [], count: 0 } }));
  await page.route(url => url.pathname === '/api/voice/answer', route => {
    answers.push(route.request().postDataJSON().text);
    route.fulfill({ json: {} });
  });
  if (allowed) {
    await page.route(url => url.pathname === '/api/health', route => route.fulfill({ json: { status: 'ok', allowed } }));
  }
  return answers;
}

const ASKED = [{ state: 'speaking', text: 'Agree or again?', options: ['agree', 'again'] }, { state: 'listening' }];

test('the Voice window opens on its own at /joe/voice/, the size of the page, with nothing else of joe', { tag: '@voice-loop' }, async ({ page }) => {
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));
  const fetched = [];
  page.on('request', req => fetched.push(req.url()));
  await script(page, { events: ASKED });
  await page.goto('/joe/voice/');

  const voice = page.getByTestId('voice-panel');
  await expect(voice).toHaveAttribute('data-state', 'listening');
  expect(await voice.boundingBox()).toEqual({ x: 0, y: 0, ...page.viewportSize() });
  await expect(voice.getByTestId('voice-instruct')).toBeVisible();
  await expect(page.locator('#dock, #transport, canvas')).toHaveCount(0);
  // What the visualiser draws with, which this page does not have.
  expect(fetched.filter(url => /p5/.test(url))).toEqual([]);
  expect(errors).toEqual([]);
});

test('on its own the Voice window reads back what was said, and its keys answer', { tag: '@voice-loop' }, async ({ page }) => {
  const answers = await script(page, { events: ASKED });
  await page.goto('/joe/voice/');

  const entries = page.getByTestId('transcript-entries').locator('.tp-entry');
  await expect(entries.locator('.tp-text')).toHaveText(['deploy to the pi', 'Agree or again?']);
  // There is no visualiser to show a take on.
  await expect(page.getByTestId('transcript-show')).toHaveCount(0);
  await page.keyboard.press('2');
  await page.getByTestId('voice-options').locator('button[data-option="agree"]').click();
  await expect.poll(() => answers).toEqual(['again', 'agree']);

  // No window to close: what closes it in the dock leaves it here.
  await page.keyboard.press('v');
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('voice-panel')).toBeVisible();
});

test('on its own the Voice window greys what this joe has off', { tag: '@voice-loop' }, async ({ page }) => {
  await script(page, { allowed: { media: true, microphone: false, transcripts: true, library: false } });
  await page.goto('/joe/voice/');

  await expect(page.getByTestId('voice-instruct')).toBeDisabled();
  await expect(page.getByTestId('voice-instruct'))
    .toHaveAttribute('title', 'Off on this joe: JOE_ALLOW_MICROPHONE=1 turns it on');
});

test('in a short frame the Voice window keeps its buttons within reach, and the transcript scrolls', { tag: '@voice-loop' }, async ({ page }) => {
  const entries = Array.from({ length: 40 }, (_, i) => ({ kind: 'said', text: `Question ${i + 1}?`, at: 1000 + i }));
  await page.setViewportSize({ width: 320, height: 420 });
  await script(page, { events: ASKED, entries });
  await page.goto('/joe/voice/');

  const list = page.getByTestId('transcript-entries');
  await expect(list.locator('.tp-entry')).toHaveCount(41);
  await expect(page.getByTestId('voice-instruct')).toBeInViewport({ ratio: 1 });
  expect((await list.boundingBox()).height).toBeGreaterThan(80);
  // The newest line is the one in view, and nothing is wider than the frame.
  await expect(list.locator('.tp-entry').last()).toBeInViewport({ ratio: 1 });
  expect(await page.getByTestId('voice-panel').evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0);
});
