// SPEC-186: a press that starts while the page is about to change still reaches its button, and a
// month field asks for nothing while its year is typed. SPEC-187: editing a shoe again while its
// inline save is on its way continues from that save. SPEC-188: so does editing a run or a shoe again
// before the lists are reloaded. SPEC-190: what is on screen stays in place while it is read again.
// Synthetic HTTP, both engines.
const assert = require('node:assert/strict');
const { startArtifacts, saveFailure, closeBrowser } = require('../scripts/browser_artifacts.cjs');
const { press } = require('./browser_waits.cjs');

const shoe = { id: 1, version: 1, brand: 'Test', model: 'Pair A', date: '2026-01-01', size: '', price: 800, orig_price: 1000,
  mileage: 50, expected_mileage: 800, monthly_km: 60, is_retired: false, categories: ['Daily'], discount_percent: 80,
  cost_per_km: 16, expected_cost_per_km: 1, usage_percent: 6.25, remaining_mileage_km: 750 };
const runs = [1, 2, 3].map(id => ({ id, version: 0, date: `2026-10-0${id}`, km: 5, shoe_id: 1 }));
const bodies = {
  '/api/auth/me': { username: 'synthetic-press' },
  '/api/shoes/active': [shoe, { ...shoe, id: 2, model: 'Pair B' }],
  '/api/monthly-mileage': [{ id: 1, year: 2026, month: 10, km: 15, adjustment_km: 0, version: 1 }],
  '/api/running-goal': { version: 1, start_year: 2026, monthly_km: 125, yearly_km: 1500 },
  '/api/running-goal/year': { year: 2026, active: false, start_year: 2026, months: [] },
  '/api/runs': runs,
  '/api/runs/summary': { total_km: 15, run_count: 3, run_days: 3, calendar: [], shoe_usage: [] },
  '/api/analytics/dashboard': {},
  // Complete answers: a read that fails shows the load error banner, and with every reload the page
  // would move below it, also between a check's look at a button and its press.
  '/api/analytics/home': { suggestion: [] },
  '/api/analytics/shoe-timeline': { as_of: '2026-10-23', idle_days: 30, shoes: [] },
  '/api/analytics/shoe-distance-mix': { buckets: ['<5'], shoes: [] },
  '/api/runs/totals': { total_km: 15, run_count: 3 },
  '/api/spending/summary': { monthly: [{ year: 2026, month: 1, total_paid: 1600, total_original: 2000 }], total_paid: 1600, total_original: 2000,
    savings: 400, average_discount_percent: 80, start_month: '2026-01', month_span: 10, average_monthly_paid: 160, highest_month: null },
};

async function openApp(context, baseUrl) {
  const seen = { writes: [], months: [], edits: [], reload: 0, slow: 0, broken: null }, errors = [];
  const lists = Object.fromEntries(['/api/shoes/active', '/api/runs'].map(path => [path, bodies[path].map(row => ({ ...row }))]));
  await context.addInitScript(() => { localStorage.setItem('token', 'synthetic-press'); localStorage.setItem('username', 'synthetic-press'); });
  await context.route('**/api/**', async route => {
    const request = route.request(), { pathname, searchParams } = new URL(request.url());
    if (pathname === '/api/runs' && request.method() === 'POST') {
      seen.writes.push(request.postDataJSON());
      const worn = lists['/api/shoes/active'].find(row => row.id === request.postDataJSON().shoe_id);
      Object.assign(worn, { version: worn.version + 1, mileage: worn.mileage + request.postDataJSON().km });
      return route.fulfill({ json: { id: 9, version: 0, ...request.postDataJSON() } });
    }
    if (/^\/api\/(shoes|runs)\/\d+$/.test(pathname) && request.method() === 'PUT') {
      const rows = lists[pathname.startsWith('/api/runs') ? '/api/runs' : '/api/shoes/active'];
      const row = rows.find(item => item.id === Number(pathname.split('/').pop())), edit = request.postDataJSON();
      const { expected_version: version, ...changes } = edit;
      seen.edits.push(edit);
      await new Promise(resolve => setTimeout(resolve, 300));
      if (version !== row.version) return route.fulfill({ status: 409, json: { detail: '已被更新，請重新載入後再編輯' } });
      return route.fulfill({ json: Object.assign(row, changes, { version: version + 1 }) });
    }
    if (request.method() !== 'GET') throw new Error('Unexpected mutation: ' + pathname);
    if (pathname === '/api/runs') seen.months.push(`${searchParams.get('year')}-${searchParams.get('month')}`);
    if (pathname.startsWith('/api/reports/')) {
      seen.months.push(pathname.slice('/api/reports/'.length));
      return route.fulfill({ status: 404, json: { detail: 'none' } });
    }
    if (/^\/api\/(analytics\/dashboard|running-goal\/year|spending\/summary)$/.test(pathname)) await new Promise(resolve => setTimeout(resolve, seen.slow));
    if (pathname === seen.broken) return route.fulfill({ json: [] });
    if (lists[pathname]) await new Promise(resolve => setTimeout(resolve, seen.reload));
    return route.fulfill({ json: lists[pathname] ?? bodies[pathname] ?? [] });
  });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  page.on('pageerror', error => errors.push(error.message));
  page.on('dialog', dialog => { errors.push(dialog.message()); return dialog.dismiss(); });
  await page.clock.setFixedTime(new Date('2026-10-23T12:00:00Z'));
  await page.goto(baseUrl, { waitUntil: 'networkidle' });
  await page.locator('#app-boot').waitFor({ state: 'hidden' });
  return { page, seen, errors };
}

// Quiet for a moment: what was just drawn may ask for more, and that draws again.
async function idle(page) {
  await page.evaluate(() => { window.quietSince = performance.now(); });
  await page.waitForFunction(() => {
    if (activeHttpRequests.size) window.quietSince = performance.now();
    return performance.now() - window.quietSince >= 100;
  });
}

// The table is rebuilt when the inline field loses the focus, i.e. when the next button goes down.
async function checkInlineEdit(page) {
  await page.evaluate(() => appShell.switchTab('shoes'));
  await page.locator('#shoe-table td[data-field="expected_mileage"]').first().dblclick();
  await page.locator('.inline-input').waitFor();
  await press(page, page.locator('#shoe-table .btn-edit').nth(1));
  await page.locator('#modal').waitFor({ state: 'visible', timeout: 2000 });
  assert.equal(await page.locator('#f-model').inputValue(), 'Pair B');
  // The held redraw runs right after the click and takes the finished field away.
  await page.waitForFunction(() => !document.querySelector('.inline-input'), null, { timeout: 2000 });
  await page.keyboard.press('Escape');
}

// Two cells and the form of one row, each edited before the save of the previous one has arrived.
async function checkEditDuringSave(page, seen, errors) {
  const cell = field => page.locator(`#shoe-table td[data-field="${field}"]`).first();
  const edit = async (field, value) => { await cell(field).dblclick(); await cell(field).locator('.inline-input').fill(value); };
  await edit('mileage', '60');
  await edit('expected_mileage', '700');
  await press(page, page.locator('#shoe-table .btn-edit').first());
  await page.locator('#f-size').fill('US 9');
  await page.waitForFunction(() => document.getElementById('f-expected').value === '700', null, { timeout: 3000 });
  assert.deepEqual([await page.locator('#f-mileage').inputValue(), await page.locator('#f-size').inputValue()], ['60', 'US 9']);
  await page.locator('#f-size').press('Enter');
  await page.locator('#modal').waitFor({ state: 'hidden', timeout: 3000 });
  await idle(page);
  await edit('mileage', '70');
  await press(page, page.locator('#shoe-table .btn-edit').first());
  await page.locator('#f-size').fill('US 10');
  await page.locator('#f-size').press('Enter'); // before the inline save has arrived
  await page.locator('#modal').waitFor({ state: 'hidden', timeout: 3000 });
  await idle(page);
  assert.deepEqual(seen.edits, [{ mileage: 60, expected_version: 1 }, { expected_mileage: 700, expected_version: 2 },
    { size: 'US 9', expected_version: 3 }, { mileage: 70, expected_version: 4 }, { size: 'US 10', expected_version: 5 }]);
  assert.deepEqual(errors, [], 'nothing is refused');
}

// The lists take 800 ms to come back after a save, and the same row is opened again at once.
async function checkEditBeforeReload(page, seen, errors) {
  Object.assign(seen, { edits: [], reload: 800 });
  const saveAgain = async (modal, button, fields) => {
    for (const [id, value, shown] of fields) {
      await press(page, button);
      await page.locator(modal).waitFor({ state: 'visible', timeout: 2000 });
      if (shown) await page.waitForFunction(([field, text]) => document.querySelector(field).value === text, shown, { timeout: 2000 });
      await page.locator(id).fill(value);
      await page.locator(id).press('Enter');
      await page.locator(modal).waitFor({ state: 'hidden', timeout: 4000 });
    }
  };
  await page.evaluate(() => appShell.switchTab('runs'));
  await saveAgain('#run-modal', page.locator('#run-table .btn-edit').first(), [['#edit-run-km', '6'], ['#edit-run-km', '7', ['#edit-run-km', '6']]]);
  assert.deepEqual(seen.edits.map(edit => [edit.km, edit.expected_version]), [[6, 0], [7, 1]]);
  await idle(page);
  await page.evaluate(() => appShell.switchTab('shoes'));
  const shoeButton = page.locator('#shoe-table .btn-edit').first(), version = seen.edits.length;
  await saveAgain('#modal', shoeButton, [['#f-size', 'US 11'], ['#f-price', '900', ['#f-size', 'US 11']]]);
  await idle(page);
  await page.evaluate(() => appShell.switchTab('runs'));
  await page.locator('#run-km').fill('4');
  await page.locator('#run-shoe').selectOption('1');
  await press(page, page.locator('#add-run-btn'));
  await page.waitForFunction(() => document.getElementById('run-km').value === '', null, { timeout: 2000 });
  await page.evaluate(() => appShell.switchTab('shoes'));
  await saveAgain('#modal', shoeButton, [['#f-price', '950']]); // the run made a new version of the shoe
  await idle(page);
  const [size, price, afterRun] = seen.edits.slice(version);
  assert.deepEqual([size.size, price.price, afterRun.price], ['US 11', 900, 950]);
  assert.deepEqual([price.expected_version - size.expected_version, afterRun.expected_version - price.expected_version], [1, 2]);
  assert.deepEqual(errors, [], 'nothing is refused');
  Object.assign(seen, { writes: [], reload: 0 });
}

// SPEC-188: the load error banner goes away while its data is read again, here during the press, and
// everything below it moves. A browser does not always scroll along (WebKit), so here it never does.
async function checkErrorBanner(page, seen) {
  const edit = page.locator('#shoe-table .btn-edit').first(), banner = page.locator('#data-load-error');
  assert.equal(await banner.isVisible(), false, 'every answer was complete until now');
  seen.broken = '/api/analytics/shoe-timeline';
  await page.evaluate(() => { document.documentElement.style.overflowAnchor = 'none'; void appShell.loadData({ mutation: 'shoe' }); });
  await banner.waitFor({ state: 'visible' });
  await idle(page);
  seen.broken = null;
  await page.evaluate(() => {
    window.addEventListener('pointerdown', () => void appShell.loadData({ mutation: 'shoe' }), { once: true });
    new MutationObserver((_, seen) => { window.bannerMoved = true; seen.disconnect(); }).observe(document.getElementById('data-load-error'), { attributes: true });
  });
  await press(page, edit, { hold: 150 });
  await page.locator('#modal').waitFor({ state: 'visible', timeout: 2000 });
  await page.waitForFunction(() => window.bannerMoved, null, { timeout: 2000 });
  await page.keyboard.press('Escape');
  await idle(page);
  await banner.waitFor({ state: 'hidden', timeout: 2000 });
  await page.evaluate(() => { document.documentElement.style.overflowAnchor = ''; });
}

// Coming back to the window reads everything again, and here the answers arrive within the press.
async function checkReturn(page) {
  await page.evaluate(() => appShell.switchTab('runs'));
  await idle(page);
  const edit = page.locator('#run-table .btn-edit').first();
  await edit.evaluate(node => { node.dataset.drawn = 'before'; window.addEventListener('pointerdown', () => window.dispatchEvent(new Event('focus')), { once: true }); });
  await press(page, edit, { hold: 400 });
  await page.locator('#run-modal').waitFor({ state: 'visible', timeout: 2000 });
  await page.waitForFunction(() => !document.querySelector('#run-table [data-drawn]'));
  await page.keyboard.press('Escape');
  await idle(page);
}

// The cards above the run list, the charts and the spending year are read again after every change, here
// for 250 ms. A line saying so in their place moved everything below it, away from the next press.
async function checkReloadKeepsPlace(page, seen) {
  for (const [tab, below, mutation] of [['monthly', '#cumulative-title', 'run'], ['shoes', '#spending-year-select', 'shoe'], ['runs', '#run-table', 'run']]) {
    seen.slow = 0;
    await page.evaluate(name => appShell.switchTab(name), tab);
    await idle(page);
    seen.slow = 250;
    const places = await page.evaluate(async ([selector, change]) => {
      // Within the panel: the banner above it reports the answers this suite does not have.
      const top = node => node.getBoundingClientRect().y;
      const place = () => Math.round(top(document.querySelector(selector)) - top(document.querySelector('.tab-panel.active')));
      const seenAt = new Set([place()]), end = performance.now() + 700;
      void appShell.loadData({ mutation: change });
      while (performance.now() < end) { await new Promise(requestAnimationFrame); seenAt.add(place()); }
      return [...seenAt];
    }, [below, mutation]);
    assert.equal(places.length, 1, `${tab}: ${below} moved between ${places}`);
    await idle(page);
  }
  // The list is read again just as the pointer arrives at the button.
  await page.evaluate(() => window.addEventListener('mousemove', () => {
    invalidateDataResources(['dashboard-analytics']);
    appShell.refreshPanels('runs');
  }, { once: true }));
  await press(page, page.locator('#run-table .btn-edit').first());
  await page.locator('#run-modal').waitFor({ state: 'visible', timeout: 2000 });
  await page.keyboard.press('Escape');
  await idle(page);
  seen.slow = 0;
}

// Safari on a Mac reports a typed date when the field loses the focus: the warning must not push
// the button down before the release.
async function checkDateWarning(page, seen) {
  await page.locator('#run-km').fill('3.21');
  await page.locator('#run-date').evaluate(node => {
    node.focus();
    node.value = '2025-12-31';
    node.addEventListener('blur', () => node.dispatchEvent(new Event('change', { bubbles: true })), { once: true });
  });
  const save = page.locator('#add-run-btn');
  await page.evaluate(() => {
    window.warned = [];
    for (const type of ['pointerdown', 'pointerup']) window.addEventListener(type, () => window.warned.push(!document.getElementById('run-date-warning').hidden), { once: true, capture: true });
  });
  await press(page, save);
  await page.locator('#run-date-warning').waitFor({ state: 'visible', timeout: 2000 });
  assert.deepEqual(await page.evaluate(() => window.warned), [false, false], 'nothing appears before the release');
  await idle(page);
  assert.deepEqual(seen.writes.map(run => run.date), ['2025-12-31'], 'the first press saves the run');
}

// Chromium reports a typed year at every digit.
async function checkMonthTyping(page, seen) {
  for (const [tab, id, last] of [['runs', 'run-month', '2025-10'], ['report', 'report-month', '2025/10']]) {
    await page.evaluate(name => appShell.switchTab(name), tab);
    await idle(page);
    const field = page.locator('#' + id), shown = await field.inputValue();
    seen.months.length = 0;
    const type = async years => {
      await field.focus();
      for (const year of years) {
        await field.evaluate((node, value) => { node.value = value; node.dispatchEvent(new Event('change', { bubbles: true })); }, year + '-10');
        await page.waitForTimeout(30);
      }
    };
    await type(['0002', '0020', '0202']);
    assert.deepEqual(seen.months, [], `${id}: an unfinished year asks for nothing`);
    await field.evaluate(node => node.blur());
    assert.equal(await field.inputValue(), shown, `${id}: leaving the field shows the listed month again`);
    await idle(page);
    seen.months.length = 0;
    await type(['0002', '0020', '0202', '2025']);
    await idle(page);
    assert.deepEqual(seen.months, [last], `${id}: the finished year loads once`);
    assert.equal(await page.locator('#run-load-error').isHidden(), true);
  }
}

module.exports = async function checkPresses(browser, baseUrl) {
  const context = await browser.newContext({ serviceWorkers: 'block', timezoneId: 'Asia/Taipei' });
  await startArtifacts(context);
  let page = null;
  try {
    const app = await openApp(context, baseUrl);
    page = app.page;
    await checkInlineEdit(page);
    await checkEditDuringSave(page, app.seen, app.errors);
    await checkEditBeforeReload(page, app.seen, app.errors);
    await checkErrorBanner(page, app.seen);
    await checkReturn(page);
    await checkReloadKeepsPlace(page, app.seen);
    await checkDateWarning(page, app.seen);
    await checkMonthTyping(page, app.seen);
    assert.deepEqual(app.errors, []);
    console.log('PASS', browser.browserType().name(), 'SPEC-186 presses survive redraws; typed years ask for nothing; SPEC-187/188 edits continue from this page\'s own saves; SPEC-190 a reload moves nothing');
  } catch (error) { await saveFailure(context, page, 'presses-' + browser.browserType().name(), error); throw error; }
  finally { await closeBrowser(context); }
};
