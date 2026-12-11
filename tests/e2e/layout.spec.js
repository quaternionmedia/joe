const { test, expect } = require('@playwright/test');

// joe's windows: the visualiser and every panel are windows of one GoldenLayout
// dock (src/layout/), the first-run hint and the transport below it. The
// arrangement is kept in this browser under joe.layout.v1.

const LAYOUT_KEY = 'joe.layout.v1';

const tab = (page, id) => page.locator(`#paneltab-${id}`);
const body = (page, id) => page.locator(`#panelbody-${id}`);
const roll = page => page.getByTestId('piano-roll-canvas');
const saved = page => page.evaluate(key => localStorage.getItem(key), LAYOUT_KEY);

// This browser's saved arrangement, before the page's first load only: a reload
// reads what the page saved itself.
async function seed(page, raw) {
  await page.addInitScript(([key, value]) => {
    if (sessionStorage.getItem('seeded')) return;
    sessionStorage.setItem('seeded', '1');
    localStorage.setItem(key, value);
  }, [LAYOUT_KEY, raw]);
}

async function open(page) {
  await page.goto('/');
  await expect(tab(page, 'visualiser')).toBeVisible();
}

// The stack a window's tab is in, as its place among the dock's stacks.
const stackOf = (page, id) => tab(page, id).evaluate(el =>
  [...document.querySelectorAll('.lm_stack')].indexOf(el.closest('.lm_stack')));

test('joe opens with the visualiser alone, the first-run hint and the transport below it', { tag: '@music-page' }, async ({ page }) => {
  await open(page);

  await expect(page.locator('.lm_tab')).toHaveCount(1);
  await expect(tab(page, 'visualiser')).toHaveText('Visualiser');
  const dock = await page.getByTestId('dock').boundingBox();
  const hint = await page.locator('#first-run-hint').boundingBox();
  const bar = await page.locator('#transport').boundingBox();
  expect(dock.y + dock.height).toBeLessThanOrEqual(hint.y + 0.5);
  expect(hint.y + hint.height).toBeLessThanOrEqual(bar.y + 0.5);
  // The piano roll fills the inside of the visualiser's window.
  const inside = await body(page, 'visualiser').evaluate(el => ({ width: el.clientWidth, height: el.clientHeight }));
  const drawn = await roll(page).boundingBox();
  expect(drawn.width).toBeCloseTo(inside.width, 0);
  expect(drawn.height).toBeCloseTo(inside.height, 0);
});

test('a panel opens as a window beside the visualiser, and the piano roll narrows to make room', { tag: '@music-page' }, async ({ page }) => {
  await open(page);
  const full = (await roll(page).boundingBox()).width;

  await page.getByTestId('capture-toggle').click();

  await expect(tab(page, 'library')).toHaveText('Library');
  await expect(page.getByTestId('capture-panel')).toBeVisible();
  const drawn = await roll(page).boundingBox();
  const library = await body(page, 'library').boundingBox();
  expect(drawn.width).toBeLessThan(full - 100);
  expect(drawn.x + drawn.width).toBeLessThanOrEqual(library.x + 0.5);
  // A column of about a third of the dock, not GoldenLayout's even share.
  const dock = await page.getByTestId('dock').boundingBox();
  expect(library.width / dock.width).toBeCloseTo(0.32, 1);
});

test('a second panel joins the first one as a tab of its stack, in front', { tag: '@music-page' }, async ({ page }) => {
  await open(page);
  await page.getByTestId('capture-toggle').click();
  await page.getByTestId('results-toggle').click();

  expect(await stackOf(page, 'results')).toBe(await stackOf(page, 'library'));
  await expect(tab(page, 'results')).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByTestId('results-panel')).toBeVisible();
  await expect(page.getByTestId('capture-panel')).toBeHidden();
});

test("a window's button or key closes it when it is in front, and the visualiser fills the dock again", { tag: '@music-page' }, async ({ page }) => {
  await open(page);
  const full = (await roll(page).boundingBox()).width;

  await page.getByTestId('voice-toggle').click();
  await expect(tab(page, 'voice')).toBeVisible();
  await page.getByTestId('voice-toggle').click();
  await expect(tab(page, 'voice')).toHaveCount(0);

  await page.keyboard.press('l');
  await expect(tab(page, 'library')).toBeVisible();
  await page.keyboard.press('l');
  await expect(tab(page, 'library')).toHaveCount(0);
  await expect.poll(async () => (await roll(page).boundingBox()).width).toBeCloseTo(full, 0);
});

test('a button brings its window to the front when another tab is over it, rather than closing it', { tag: '@music-page' }, async ({ page }) => {
  await open(page);
  await page.getByTestId('capture-toggle').click();
  await page.getByTestId('results-toggle').click();

  await page.getByTestId('capture-toggle').click();

  await expect(tab(page, 'library')).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByTestId('capture-panel')).toBeVisible();
});

test("a tab's ✕ closes its window, and what the window held is there when it opens again", { tag: '@music-page' }, async ({ page }) => {
  await open(page);
  await page.getByTestId('results-toggle').click();
  await page.getByTestId('results-panel').evaluate(el => { el.dataset.kept = 'yes'; });

  await tab(page, 'results').locator('.lm_close_tab').click();
  await expect(tab(page, 'results')).toHaveCount(0);
  await expect(page.getByTestId('results-panel')).toBeHidden();

  await page.getByTestId('results-toggle').click();
  await expect(page.getByTestId('results-panel')).toBeVisible();
  await expect(page.getByTestId('results-panel')).toHaveAttribute('data-kept', 'yes');
});

test("a closed window's panel waits in the page, hidden, so what reaches for it still finds it", { tag: '@music-page' }, async ({ page }) => {
  await open(page);
  await page.getByTestId('results-toggle').click();
  await tab(page, 'results').locator('.lm_close_tab').click();
  await expect(tab(page, 'results')).toHaveCount(0);

  expect(await page.evaluate(() => {
    const fetch = document.querySelector('[data-testid="fetch-latest"]');
    return Boolean(fetch) && document.getElementById('parked').contains(fetch);
  })).toBe(true);
  await expect(page.getByTestId('fetch-latest')).toBeHidden();
});

test('each window has a button, named for its window and its key', { tag: '@music-page' }, async ({ page }) => {
  await page.route('**/api/health', route => route.fulfill({ json: { status: 'ok', allowed:
    { media: true, library: true, microphone: true, transcripts: true } } }));
  await open(page);

  for (const [name, key, testid] of [['Library', 'L', 'capture-toggle'], ['Results', 'A', 'results-toggle'],
                                     ['Panels', '', 'panels-button'], ['Voice', 'V', 'voice-toggle']]) {
    const button = page.locator('#transport').getByRole('button', { name, exact: true });
    await expect(button).toHaveAttribute('data-testid', testid);
    await expect(button).toHaveAttribute('title', new RegExp(`^${name}: .+${key ? ` \\(${key}\\)` : ''}$`));
    // A glyph each, but for Voice, whose button is a word.
    expect([...(await button.textContent()).trim()]).toHaveLength(name === 'Voice' ? 5 : 1);
  }
});

test('the visualiser cannot be closed: its tab has no ✕, and Delete on it leaves it', { tag: '@music-page' }, async ({ page }) => {
  await open(page);

  await expect(tab(page, 'visualiser').locator('.lm_close_tab')).toBeHidden();
  await tab(page, 'visualiser').focus();
  await page.keyboard.press('Delete');
  await expect(tab(page, 'visualiser')).toBeVisible();
});

test('a window that can be closed closes by Delete on its tab', { tag: '@music-page' }, async ({ page }) => {
  await open(page);
  await page.getByTestId('voice-toggle').click();

  await tab(page, 'voice').focus();
  await page.keyboard.press('Delete');

  await expect(tab(page, 'voice')).toHaveCount(0);
});

test('every window carries its id, its tab names it, and none of them pops out', { tag: '@music-page' }, async ({ page }) => {
  await open(page);
  for (const button of ['capture-toggle', 'results-toggle', 'voice-toggle']) {
    await page.getByTestId(button).click();
  }

  for (const [id, title] of [['visualiser', 'Visualiser'], ['library', 'Library'],
                             ['results', 'Results'], ['voice', 'Voice']]) {
    await expect(tab(page, id)).toHaveAttribute('role', 'tab');
    await expect(tab(page, id)).toHaveAttribute('aria-label', title);
    await expect(tab(page, id)).toHaveAttribute('aria-controls', `panelbody-${id}`);
    await expect(body(page, id)).toHaveAttribute('role', 'tabpanel');
  }
  await expect(page.locator('.lm_popout:visible')).toHaveCount(0);
});

test('the arrangement is kept across a reload, and Reset layout puts back the visualiser alone', { tag: '@music-page' }, async ({ page }) => {
  await open(page);
  await page.getByTestId('voice-toggle').click();
  await page.getByTestId('capture-toggle').click();
  await expect.poll(() => saved(page)).toContain('"library"');

  await page.reload();
  await expect(tab(page, 'voice')).toBeVisible();
  await expect(tab(page, 'library')).toHaveAttribute('aria-selected', 'true');

  await page.getByTestId('panels-button').click();
  await page.getByRole('menuitem', { name: 'Reset layout' }).click();
  await expect(page.locator('.lm_tab')).toHaveCount(1);
  await page.reload();
  await expect(page.locator('.lm_tab')).toHaveCount(1);
});

const UNUSABLE = [
  ['is not JSON', '{', 'it is not JSON'],
  ['has no visualiser', JSON.stringify({ root: { type: 'stack', content: [
    { type: 'component', componentType: 'library', id: 'library' },
  ] } }), 'it has no Visualiser'],
  ['shows a window twice', JSON.stringify({ root: { type: 'row', content: [
    { type: 'stack', content: [{ type: 'component', componentType: 'visualiser', id: 'visualiser' }] },
    { type: 'stack', content: [{ type: 'component', componentType: 'library', id: 'library' },
                               { type: 'component', componentType: 'library', id: 'library' }] },
  ] } }), 'it shows library twice'],
  ['GoldenLayout refuses', JSON.stringify({ root: { type: 'row', content: [
    { type: 'stack', size: 'lots', content: [{ type: 'component', componentType: 'visualiser', id: 'visualiser' }] },
  ] } }), 'GoldenLayout refused it'],
];

for (const [what, raw, why] of UNUSABLE) {
  test(`a saved arrangement that ${what} is dropped for the default, and the page says why`, { tag: '@music-page' }, async ({ page }) => {
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));
    // What the page takes out of storage, as it does it: the default's own save
    // comes a moment later and would hide a layout never forgotten.
    await page.addInitScript(() => {
      window.__forgotten = [];
      const remove = Storage.prototype.removeItem;
      Storage.prototype.removeItem = function (key) { window.__forgotten.push(key); return remove.call(this, key); };
    });
    await seed(page, raw);

    await open(page);

    await expect(page.locator('.lm_tab')).toHaveCount(1);
    await expect(page.getByTestId('layout-note')).toContainText(why);
    expect(await page.evaluate(() => window.__forgotten)).toContain(LAYOUT_KEY);
    await expect.poll(() => saved(page)).toContain('"visualiser"');
    expect(errors).toEqual([]);
  });
}

test('a window this version lacks is left out of a saved arrangement, and the rest of it is kept', { tag: '@music-page' }, async ({ page }) => {
  const panel = id => ({ type: 'component', componentType: id, id, title: id });
  // As a joe with a Transcript window saved it.
  await seed(page, JSON.stringify({ root: { type: 'row', content: [
    { type: 'stack', size: '60%', content: [panel('visualiser')] },
    { type: 'column', size: '40%', content: [
      { type: 'stack', size: '40%', content: [panel('transcript')] },
      { type: 'stack', size: '60%', activeItemIndex: 1, content: [panel('transcript'), panel('library')] },
    ] },
  ] } }));

  await open(page);

  await expect(page.locator('.lm_tab')).toHaveText(['Visualiser', 'Library']);
  await expect(page.getByTestId('capture-panel')).toBeVisible();
  await expect(page.getByTestId('layout-note')).toBeHidden();
  const dock = await page.getByTestId('dock').boundingBox();
  const library = await body(page, 'library').boundingBox();
  expect(library.width / dock.width).toBeCloseTo(0.4, 1);
  expect(library.height / dock.height).toBeGreaterThan(0.9);
});

test('the Panels menu lists every window, says which are closed, and opens one', { tag: '@music-page' }, async ({ page }) => {
  await open(page);
  await page.getByTestId('capture-toggle').click();

  await page.getByTestId('panels-button').click();

  const items = page.locator('#panels-menu [data-panel]');
  await expect(items.locator('.pm-name')).toHaveText(['Visualiser', 'Library', 'Results', 'Voice']);
  await expect(page.locator('#panels-menu [data-panel].closed')).toHaveCount(2);
  await expect(page.locator('#panels-menu [data-panel="library"]')).not.toHaveClass(/closed/);
  await page.locator('#panels-menu [data-panel="voice"]').click();
  await expect(page.locator('#panels-menu')).toBeHidden();
  await expect(tab(page, 'voice')).toHaveAttribute('aria-selected', 'true');
});

test('the Panels menu by keyboard: arrows move, and Escape closes the menu and leaves the windows', { tag: '@music-page' }, async ({ page }) => {
  await open(page);
  await page.getByTestId('capture-toggle').click();
  const items = page.locator('#panels-menu [role="menuitem"]');

  await page.getByTestId('panels-button').focus();
  await page.keyboard.press('Enter');
  await expect(items.first()).toBeFocused();
  await page.keyboard.press('ArrowDown');
  await expect(items.nth(1)).toBeFocused();
  await page.keyboard.press('End');
  await expect(page.getByRole('menuitem', { name: 'Reset layout' })).toBeFocused();

  await page.keyboard.press('Escape');
  await expect(page.locator('#panels-menu')).toBeHidden();
  await expect(page.getByTestId('panels-button')).toBeFocused();
  await expect(tab(page, 'library')).toBeVisible();
});

test('a click outside the Panels menu closes it', { tag: '@music-page' }, async ({ page }) => {
  await open(page);

  await page.getByTestId('panels-button').click();
  await expect(page.locator('#panels-menu')).toBeVisible();
  await page.mouse.click(200, 200);
  await expect(page.locator('#panels-menu')).toBeHidden();
});

test('dismissing the first-run hint gives the dock its room', { tag: '@music-page' }, async ({ page }) => {
  await open(page);
  const before = await body(page, 'visualiser').evaluate(el => el.clientHeight);
  const hint = (await page.locator('#first-run-hint').boundingBox()).height;

  await page.locator('#hint-dismiss').click();

  await expect.poll(() => body(page, 'visualiser').evaluate(el => el.clientHeight))
    .toBeCloseTo(before + hint, 0);
});

test("the dock follows the window's size", { tag: '@music-page' }, async ({ page }) => {
  await open(page);

  await page.setViewportSize({ width: 900, height: 700 });

  const inside = () => body(page, 'visualiser').evaluate(el => el.clientWidth);
  await expect.poll(inside).toBeGreaterThan(890);
  await expect.poll(async () => (await roll(page).boundingBox()).width).toBeCloseTo(await inside(), 0);
});

test('readSavedLayout: nothing saved, a layout to load, or why it cannot be', { tag: '@music-page' }, async ({ page }) => {
  await page.goto('/');
  const read = await page.evaluate(async () => {
    const { readSavedLayout } = await import('/joe/layout/saved_layout.js');
    const { DEFAULT_LAYOUT } = await import('/joe/layout/default_layout.js');
    const panel = (id, more = {}) => ({ type: 'component', componentType: id, id, title: id, ...more });
    const stack = (...ids) => ({ type: 'stack', content: ids.map(id => panel(id)) });
    const layout = root => JSON.stringify({ root });
    const why = raw => readSavedLayout(raw).why;
    const usable = readSavedLayout(layout({ type: 'row', content: [
      { type: 'stack', content: [panel('visualiser', { title: 'Old', isClosable: true })] },
      stack('library', 'results'),
    ] }));
    return {
      none: [readSavedLayout(null).kind, readSavedLayout(undefined).kind, readSavedLayout('').kind],
      default: readSavedLayout(JSON.stringify(DEFAULT_LAYOUT)).kind,
      usable: usable.kind,
      // The registry's title and closability, whatever was saved; today's settings.
      visualiser: usable.config.root.content[0].content[0],
      popout: usable.config.header.popout,
      notJson: why('{'),
      notLayout: why('[]'),
      noRoot: why('{}'),
      popouts: why(JSON.stringify({ root: stack('visualiser'), openPopouts: [{}] })),
      // A window this version lacks is left out; with nothing left, there is no layout.
      unknown: readSavedLayout(layout({ type: 'row', content: [stack('visualiser'), stack('mixer')] }))
        .config.root.content.map(s => s.content.map(c => c.id)),
      onlyUnknown: why(layout(stack('mixer'))),
      notUnderId: why(layout({ type: 'stack', content: [panel('visualiser', { id: 'roll' })] })),
      twice: why(layout({ type: 'row', content: [stack('visualiser'), stack('voice', 'voice')] })),
      noVisualiser: why(layout(stack('library'))),
      emptyRow: why(layout({ type: 'row', content: [] })),
      unknownKind: why(layout({ type: 'grid', content: [stack('visualiser')] })),
      stackOfRows: why(layout({ type: 'stack', content: [{ type: 'row', content: [stack('visualiser')] }] })),
    };
  });

  expect(read).toEqual({
    none: ['none', 'none', 'none'],
    default: 'usable',
    usable: 'usable',
    visualiser: { type: 'component', componentType: 'visualiser', id: 'visualiser', title: 'Visualiser', isClosable: false },
    popout: false,
    notJson: 'it is not JSON',
    notLayout: 'it is not a layout',
    noRoot: 'it has no windows in it',
    popouts: 'it has windows popped out of the page',
    unknown: [['visualiser']],
    onlyUnknown: 'it has no Visualiser',
    notUnderId: 'its Visualiser window is not under its id',
    twice: 'it shows voice twice',
    noVisualiser: 'it has no Visualiser',
    emptyRow: 'it has an empty row',
    unknownKind: 'it has an item of a kind GoldenLayout does not know ("grid")',
    stackOfRows: 'it has a stack holding something other than windows',
  });
});

test('withoutWindows: the windows named go, and what held them gives up their room', { tag: '@music-page' }, async ({ page }) => {
  await page.goto('/');
  const left = await page.evaluate(async () => {
    const { withoutWindows } = await import('/joe/layout/saved_layout.js');
    const panel = id => ({ type: 'component', componentType: id, id });
    const stack = (size, ids, active = 0) => ({ type: 'stack', size, activeItemIndex: active, content: ids.map(panel) });
    const shape = item => item.type === 'component' ? item.id
      : { [item.type]: item.content.map(shape), ...(item.size ? { size: item.size } : {}),
          ...(item.type === 'stack' ? { front: item.activeItemIndex } : {}) };
    const without = (root, ...ids) => shape(withoutWindows({ root }, ids).root);
    const row = { type: 'row', content: [stack('68%', ['visualiser']), stack('32%', ['voice'])] };
    return {
      none: withoutWindows({ root: row }, []).root === row,
      lastInItsRow: without(row, 'voice'),
      firstInItsRow: without({ type: 'row', content: [stack('30%', ['voice']), stack('70%', ['visualiser'])] }, 'voice'),
      betweenTwo: without({ type: 'row', content: [stack('50%', ['visualiser']), stack('20%', ['voice']), stack('30%', ['library'])] }, 'voice'),
      aboveInAColumn: without({ type: 'row', content: [stack('60%', ['visualiser']), { type: 'column', size: '40%', content: [
        stack('40%', ['voice']), stack('60%', ['results', 'library'], 1)] }] }, 'voice'),
      tabBeforeTheFront: without({ type: 'row', content: [stack('70%', ['visualiser']), stack('30%', ['library', 'voice', 'results'], 2)] }, 'voice'),
      tabInFront: without({ type: 'row', content: [stack('70%', ['visualiser']), stack('30%', ['library', 'voice'], 1)] }, 'voice'),
      absent: without(row, 'library'),
    };
  });

  expect(left).toEqual({
    none: true,
    lastInItsRow: { row: [{ stack: ['visualiser'], size: '100%', front: 0 }] },
    firstInItsRow: { row: [{ stack: ['visualiser'], size: '100%', front: 0 }] },
    betweenTwo: { row: [{ stack: ['visualiser'], size: '70%', front: 0 }, { stack: ['library'], size: '30%', front: 0 }] },
    aboveInAColumn: { row: [{ stack: ['visualiser'], size: '60%', front: 0 },
                            { column: [{ stack: ['results', 'library'], size: '100%', front: 1 }], size: '40%' }] },
    tabBeforeTheFront: { row: [{ stack: ['visualiser'], size: '70%', front: 0 }, { stack: ['library', 'results'], size: '30%', front: 1 }] },
    tabInFront: { row: [{ stack: ['visualiser'], size: '70%', front: 0 }, { stack: ['library'], size: '30%', front: 0 }] },
    absent: { row: [{ stack: ['visualiser'], size: '68%', front: 0 }, { stack: ['voice'], size: '32%', front: 0 }] },
  });
});
