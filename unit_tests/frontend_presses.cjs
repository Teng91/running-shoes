// SPEC-186: a press that starts while the page is about to change still reaches its button, and a
// month field asks for nothing while its year is typed. Synthetic HTTP, both engines.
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
};

async function openApp(context, baseUrl) {
  const seen = { writes: [], months: [] }, errors = [];
  await context.addInitScript(() => { localStorage.setItem('token', 'synthetic-press'); localStorage.setItem('username', 'synthetic-press'); });
  await context.route('**/api/**', async route => {
    const request = route.request(), { pathname, searchParams } = new URL(request.url());
    if (pathname === '/api/runs' && request.method() === 'POST') {
      seen.writes.push(request.postDataJSON());
      return route.fulfill({ json: { id: 9, version: 0, ...request.postDataJSON() } });
    }
    if (request.method() !== 'GET') throw new Error('Unexpected mutation: ' + pathname);
    if (pathname === '/api/runs') seen.months.push(`${searchParams.get('year')}-${searchParams.get('month')}`);
    if (pathname.startsWith('/api/reports/')) {
      seen.months.push(pathname.slice('/api/reports/'.length));
      return route.fulfill({ status: 404, json: { detail: 'none' } });
    }
    return route.fulfill({ json: bodies[pathname] ?? [] });
  });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  page.on('pageerror', error => errors.push(error.message));
  await page.clock.setFixedTime(new Date('2026-10-23T12:00:00Z'));
  await page.goto(baseUrl, { waitUntil: 'networkidle' });
  await page.locator('#app-boot').waitFor({ state: 'hidden' });
  return { page, seen, errors };
}

const idle = page => page.waitForFunction(() => activeHttpRequests.size === 0);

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
  await save.evaluate(node => window.addEventListener('pointerup', () => { window.warnedDuringPress = !document.getElementById('run-date-warning').hidden; }, { once: true, capture: true }));
  await press(page, save);
  await page.locator('#run-date-warning').waitFor({ state: 'visible', timeout: 2000 });
  assert.equal(await page.evaluate(() => window.warnedDuringPress), false);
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
    await checkReturn(page);
    await checkDateWarning(page, app.seen);
    await checkMonthTyping(page, app.seen);
    assert.deepEqual(app.errors, []);
    console.log('PASS', browser.browserType().name(), 'SPEC-186 presses survive redraws; typed years ask for nothing');
  } catch (error) { await saveFailure(context, page, 'presses-' + browser.browserType().name(), error); throw error; }
  finally { await closeBrowser(context); }
};
