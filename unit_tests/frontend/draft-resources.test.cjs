const { test, assert, vm, extract, panelWiring, source, runContext, htmlSource } = require('./helpers.cjs');
function deferred() { let resolve; const promise = new Promise(r => { resolve = r; }); return { promise, resolve }; }
function nodes() {
  const primary = {};
  return new Proxy({}, { get: (all, id) => all[id] ||= { value: '', style: {}, hidden: false,
    setAttribute() {}, contains: () => false, focus() {},
    parentElement: { style: {} }, querySelector: () => primary,
    classList: { add() {}, remove() {} } } });
}

test('SPEC-024 shoe transitions preserve only new edits and retain the server state', async () => {
  const definition = source.slice(source.indexOf('class ShoeModal {'), source.indexOf('// 初始化一次'));
  for (const retired of [false, true]) for (const editMileage of [false, true]) {
    const elements = nodes(), pending = deferred(), writes = [];
    const categories = [{ value: 'Daily', checked: true }, { value: 'Race', checked: false }];
    const context = vm.createContext({ document: { getElementById: id => elements[id], querySelectorAll: () => categories },
      getSelectedCategories: () => categories.filter(item => item.checked).map(item => item.value),
      shoeCategories: shoe => shoe.categories, captureAuthSession: () => ({}), isCurrentAuthSession: () => true,
      shoes: [], confirm: () => true, alert: assert.fail, loadData: async () => {},
    });
    vm.runInContext(definition + '\nglobalThis.Modal = ShoeModal;', context);
    const original = { id: 7, version: 3, brand: 'Test', model: 'Runner', date: '2026-01-01',
      size: '', price: 1000, orig_price: 2000, mileage: 50, expected_mileage: 800,
      monthly_km: retired ? 0 : 60, is_retired: retired, categories: ['Daily'] };
    context.apiPut = (_, payload) => {
      writes.push(payload);
      return writes.length === 1 ? pending.promise : Promise.resolve({ ...original, ...writes[0], ...payload, version: 5 });
    };
    const modal = new context.Modal(); modal.openForEdit(original, retired);
    const moving = modal.move(); elements['f-size'].value = 'US 9';
    if (editMileage) {
      elements['f-mileage'].value = '80';
      categories[0].checked = false; categories[1].checked = true;
    }
    pending.resolve({ ...original, ...writes[0], version: 4 }); await moving;
    assert.equal(modal.mode, retired ? 'editActive' : 'editRetired');
    assert.equal(modal.context.shoe.version, 4); assert.equal(elements['f-size'].value, 'US 9');
    assert.equal('monthly_km' in writes[0], false, 'moving no longer sends a monthly km');
    await modal.submit();
    assert.deepEqual(JSON.parse(JSON.stringify(writes[1])), {
      size: 'US 9', ...(editMileage ? { mileage: 80, categories: ['Race'] } : {}), expected_version: 4,
    });
  }
});

test('SPEC-024 goal drafts survive redraw and save acknowledgements', async () => {
  const elements = nodes(), pending = deferred(), writes = [];
  const context = vm.createContext({ document: { getElementById: id => elements[id] },
    runningGoal: { version: 1, start_year: 2026, monthly_km: 125 }, selectedYear: 2026,
    monthlyMileages: [], goalProgressCache: new Map(), loadGoalProgress() {},
    apiPut: (_, payload) => { writes.push(payload); return writes.length === 1 ? pending.promise : Promise.resolve({ ...payload, version: 3 }); },
  });
  vm.runInContext('let goalProgressRequests = appRequests.create();\n' +
    [extract('renderGoalProgress'), extract('saveRunningGoal')].join('\n'), context);
  context.refreshPanels = () => context.renderGoalProgress();
  context.renderGoalProgress(); elements['goal-monthly-km'].value = '180';
  elements['goal-settings'].hidden = true; // collapsed as in the template
  context.renderGoalProgress(); assert.equal(elements['goal-monthly-km'].value, '180');
  assert.equal(elements['goal-settings'].hidden, false, 'SPEC-044 an unsaved goal draft reopens the editor');
  const saving = context.saveRunningGoal();
  elements['goal-monthly-km'].value = '200'; elements['goal-start-year'].value = '2027';
  pending.resolve({ version: 2, start_year: 2026, monthly_km: 180 }); await saving;
  assert.equal(elements['goal-monthly-km'].value, '200'); assert.equal(elements['goal-start-year'].value, '2027');
  assert.match(elements['goal-settings-status'].textContent, /尚未儲存/);
  assert.equal(elements['goal-settings'].hidden, false, 'newer input keeps the editor open');
  await context.saveRunningGoal();
  assert.equal(writes[1].expected_version, 2); assert.equal(writes[1].monthly_km, 200);
  assert.equal(elements['goal-settings'].hidden, true, 'SPEC-044 a clean save collapses the editor');
  context.seedCoreData({ runningGoal: { version: 4, start_year: 2027, monthly_km: 220 } }); context.renderGoalProgress();
  assert.equal(elements['goal-monthly-km'].value, '220', 'clean form follows new server values');
  context.getFormDraft('goal').reset(); context.seedCoreData({ runningGoal: { version: 0, start_year: 2026, monthly_km: 100 } });
  elements['goal-monthly-km'].value = '999'; context.renderGoalProgress();
  assert.equal(elements['goal-monthly-km'].value, '100', 'reset cannot retain another account draft');
});

test('SPEC-024 resources coalesce reads and reject superseded sessions and keys', async () => {
  const { createResourceStore } = await import('../../frontend/runtime/resource-store.mjs');
  let session = { valid: true }, calls = 0;
  const store = createResourceStore({ session: { capture: () => session, current: value => value.valid } });
  const first = deferred();
  const a = store.read('runs', { key: '2026-01', loader: () => { calls++; return first.promise; } });
  const b = store.read('runs', { key: '2026-01', loader: assert.fail });
  assert.equal(a, b); await Promise.resolve(); assert.equal(calls, 1);
  first.resolve(100); const result = await a;
  assert.equal(store.accept([result]).length, 1); assert.equal(store.accept([result]).length, 0);
  const cached = await store.read('runs', { key: '2026-01', loader: assert.fail, refresh: false });
  assert.equal(cached.value, 100);
  const stale = deferred(); const old = store.read('runs', { key: '2026-01', loader: () => stale.promise });
  const next = await store.read('runs', { key: '2026-02', loader: () => 180 });
  stale.resolve(99); assert.equal(store.accept([await old]).length, 0); assert.equal(store.accept([next]).length, 1);
  await store.read('goal', { loader: () => { throw Error('private old error'); } });
  session.valid = false;
  assert.equal(store.getError('goal'), undefined); assert.equal(store.hasErrors(), false);
  session = { valid: true };
  const late = deferred(); const oldSession = store.read('monthly', { loader: () => late.promise });
  session.valid = false; session = { valid: true }; store.reset(); late.resolve(999);
  assert.equal(store.accept([await oldSession]).length, 0);
  const latest = await store.refresh('shoe', { shoes: () => 200 });
  assert.equal(store.accept(latest, 'shoe')[0].value, 200);
});

test('SPEC-024 independent resource failures preserve successful data and relevant caches', async () => {
  const { createResourceStore } = await import('../../frontend/runtime/resource-store.mjs');
  const store = createResourceStore({ session: { capture: () => ({}), current: () => true } });
  const invalidated = [];
  for (const cache of ['goal', 'dashboard', 'annual', 'spending']) store.registerCache(cache, () => invalidated.push(cache));
  const results = await store.refresh(null, { shoes: () => [7], monthly: () => { throw Error('monthly offline'); }, runs: () => [], goal: () => ({ version: 1 }) });
  const accepted = store.accept(results);
  assert.equal(accepted.filter(result => result.status === 'fulfilled').length, 3);
  assert.equal(store.hasErrors(), true); assert.match(store.getError('monthly').message, /offline/);
  invalidated.length = 0;
  store.accept(await store.refresh('shoe', { shoes: () => [8] }), 'shoe');
  assert.equal(store.hasErrors(), true); assert.deepEqual(invalidated.sort(), ['dashboard', 'spending']);
  const readers = km => ({ shoes: () => [8], monthly: () => [km], runs: () => [] });
  store.accept(await store.refresh('run', readers(180)), 'run');
  assert.equal(store.hasErrors(), false);
  const delayed = deferred(); const old = store.read('monthly', { loader: () => delayed.promise });
  const changed = await store.refresh('run', readers(200));
  delayed.resolve([100]); assert.equal(store.accept([await old]).length, 0);
  assert.deepEqual(store.accept(changed, 'run').find(result => result.resource === 'monthly').value, [200]);
});

test('SPEC-024 coalesced dashboard loads apply run rows once despite partial failures', async () => {
  const elements = nodes(), calls = [];
  const context = runContext({ document: { getElementById: id => elements[id] },
    goalProgressCache: new Map(), selectedRunMonth: () => '2026-10', refreshPanels() {}, loadStravaHistory() {}, console: { error() {} },
    apiGet: async url => { calls.push(url); if (url === '/running-goal') throw Error('goal offline'); return url === '/monthly-mileage' ? [{ year: 2026 }] : []; },
    fetchRunPage: async () => { calls.push('page'); return { rows: [{ id: 42 }], hasMore: false }; },
  });
  vm.runInContext(`let selectedYear;
    let spendingLoadRequests = appRequests.create(), spendingLoadPending=false, goalProgressRequests = appRequests.create();
    ${panelWiring()}
    ${extract('loadData')}`, context);
  await Promise.all([context.loadData(), context.loadData()]);
  assert.equal(calls.length, 6); assert.equal(calls.filter(name => name === 'page').length, 1);
  assert.equal(context.runController.state.rows[0].id, 42);
  assert.equal(context.coreData.monthlyMileages[0].year, 2026);
  assert.equal(elements['data-load-error'].hidden, false);
  context.invalidateDataResources(['goal']);
  assert.equal(elements['data-load-error'].hidden, true, 'acknowledged goal write clears its recovered read error');
});

test('SPEC-184 the store tells its owner about every failed read except those with their own message', async () => {
  const { createResourceStore } = await import('../../frontend/runtime/resource-store.mjs');
  let session = { id: 1 }; const heard = [];
  const store = createResourceStore({ session: { capture: () => session, current: value => value === session },
    onErrors: failed => heard.push(failed) });
  const fail = () => { throw Error('offline'); };
  await store.read('race-readiness', { loader: fail });
  assert.deepEqual(heard.splice(0), [true], 'a chart read that fails is announced on its own');
  await store.read('goal-progress', { loader: fail, ownMessage: true });
  assert.match(store.getError('goal-progress').message, /offline/);
  store.invalidate(['race-readiness']);
  assert.equal(heard.at(-1), false, 'a view with its own error text never raises the banner');
  await store.read('race-readiness', { loader: fail });
  await store.read('race-readiness', { loader: () => 1 });
  assert.equal(heard.at(-1), false, 'a successful reload clears it');
  await store.read('race-readiness', { loader: fail });
  store.reset();
  assert.equal(heard.at(-1), false, 'signing out hides it');
  // A read that belongs to the previous account says nothing.
  heard.length = 0;
  const late = deferred(), pending = store.read('pace-analysis', { loader: () => late.promise.then(fail) });
  await new Promise(setImmediate); session = { id: 2 }; late.resolve(); await pending;
  assert.equal(store.hasErrors(), false); assert.equal(heard.includes(true), false);
});

test('SPEC-184 a failed chart read shows the banner at once, and an unrelated save neither shows nor hides it', async () => {
  const elements = nodes(); elements['data-load-error'].hidden = true;
  let offline = true;
  const context = runContext({ document: { getElementById: id => elements[id] }, refreshPanels() {}, console: { error() {} },
    apiGet: async () => { if (offline) throw Error('offline'); return { runs: [], rolling: [] }; } });
  const read = () => context.resourceStore.read('pace-analysis', { loader: () => context.apiGet('/analytics/pace') });
  await read();
  assert.equal(elements['data-load-error'].hidden, false, 'nothing else has to be saved first');
  context.invalidateDataResources(['goal']);
  assert.equal(elements['data-load-error'].hidden, false, 'the chart is still missing');
  offline = false; await read();
  assert.equal(elements['data-load-error'].hidden, true);
  context.invalidateDataResources(['goal']);
  assert.equal(elements['data-load-error'].hidden, true);
  assert.match(htmlSource, /id="data-load-error"[^>]*hidden>[\s\S]{0,80}部分資料載入失敗，畫面可能不是最新的。/);
});
