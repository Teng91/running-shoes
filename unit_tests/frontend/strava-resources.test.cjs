const { test, assert, vm, extract, panelWiring, source, runContext } = require('./helpers.cjs');
const { observeWorkerUpdate } = require('../../scripts/worker_update.cjs');
function deferred() { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b; }); return { promise, resolve, reject }; }
const flush = () => new Promise(resolve => setImmediate(resolve));
function nodes() { return new Proxy({}, { get: (all, id) => all[id] ||= { value: '', style: {}, hidden: false, setAttribute() {},
  parentElement: { style: {} }, querySelector: () => ({}), classList: { add() {}, remove() {}, contains: () => true } } }); }

test('SPEC-025 deleted shoe selection remains explicit across redraws', () => {
  function select() { return { value: '', dataset: {}, set innerHTML(html) { this.html = html; this.value = html.match(/value="([^"]*)"/)?.[1] || ''; },
    insertAdjacentHTML(_, html) { this.html = html + this.html; this.value = ''; } }; }
  const elements = { 'run-shoe': select(), 'edit-run-shoe': select() };
  const context = vm.createContext({ document: { getElementById: id => elements[id] }, esc: String, updateRunDateWarning() {},
    allRunShoes: () => [{ id: 1, brand: 'Test', model: 'Runner' }] });
  vm.runInContext(extract('populateRunShoeSelects'), context);
  context.populateRunShoeSelects(999); context.populateRunShoeSelects();
  assert.equal(elements['edit-run-shoe'].value, ''); assert.match(elements['edit-run-shoe'].html, /請重新選擇/);
  assert.equal(elements['run-shoe'].value, '1');
  elements['edit-run-shoe'].value = '1'; context.populateRunShoeSelects();
  assert.equal(elements['edit-run-shoe'].value, '1', 'explicit replacement survives another redraw');
});

test('SPEC-025 Strava ownership protects replacement previews and sessions', async () => {
  const { createStravaController } = await import('../../frontend/runtime/strava-controller.mjs');
  let session = { valid: true }; const uploads = [];
  const controller = createStravaController({ session: { capture: () => session, current: value => value.valid },
    transport: { upload: (...args) => uploads.push(args) } });
  controller.open(); const first = controller.beginPreview();
  controller.preview(first, 'first.csv', {}); controller.acceptPreview(first, { run_count: 1 }, 'first');
  const importing = controller.beginImport('first'); assert.ok(importing);
  assert.equal(controller.beginImport('first'), null, 'cannot double-submit');
  controller.import(importing, 'first.csv', {});
  controller.close(); controller.open(); const second = controller.beginPreview();
  controller.acceptPreview(second, { run_count: 2 }, 'second');
  assert.equal(controller.ownsImport(importing), false); assert.equal(controller.sessionCurrent(importing), true);
  assert.equal(controller.acceptPreview(first, {}, 'first'), false); assert.equal(first.controller.signal.aborted, true);
  controller.finishImport(importing); assert.equal(controller.state.key, 'second');
  const next = controller.beginImport('second'); controller.beginPreview();
  assert.equal(controller.ownsImport(next), false); assert.equal(controller.windowCurrent(next), true);
  assert.equal(controller.beginImport('second'), null);
  controller.finishImport(next); controller.finishPreview(second);
  session.valid = false; session = { valid: true };
  assert.equal(controller.sessionCurrent(importing), false); controller.reset();
  assert.equal(controller.state.preview, null); assert.equal(uploads.length, 2);
});

test('SPEC-025 Strava history invalidation rejects older reads', async () => {
  const elements = nodes(), old = deferred(); let calls = 0;
  const context = vm.createContext({ document: { getElementById: id => elements[id] },
    apiGet: () => ++calls === 1 ? old.promise : Promise.resolve([{ end_date: '2026-10-20' }]),
    refreshPanels() {}, renderStravaImportHistory() {}, console: { warn: assert.fail } });
  vm.runInContext(extract('loadStravaHistory'), context);
  const stale = context.loadStravaHistory(); await flush();
  context.resourceStore.invalidate(['strava-history']);
  await Promise.all([context.loadStravaHistory(), context.loadStravaHistory()]);
  old.resolve([]); await stale;
  assert.equal(calls, 2); assert.equal(context.coreData.stravaImports[0].end_date, '2026-10-20');
});

test('SPEC-025 retirement preserves edits made before the command', async () => {
  const definition = source.slice(source.indexOf('class ShoeModal {'), source.indexOf('// 初始化一次'));
  const elements = nodes(), writes = [], categories = [{ value: 'Daily', checked: true }, { value: 'Race', checked: false }];
  const original = { id: 7, version: 3, brand: 'Test', model: 'Runner', date: '2026-01-01',
    size: '', price: 1000, orig_price: 2000, mileage: 50, expected_mileage: 800, monthly_km: 60,
    is_retired: false, categories: ['Daily'] };
  const context = vm.createContext({ document: { getElementById: id => elements[id], querySelectorAll: () => categories },
    getSelectedCategories: () => categories.filter(item => item.checked).map(item => item.value), shoeCategories: shoe => shoe.categories,
    shoes: [], confirm: () => true, alert: assert.fail, loadData: async () => {},
    apiPut: async (_, payload) => { writes.push(payload); return { ...original, ...writes[0], ...payload, version: 3 + writes.length }; } });
  vm.runInContext(definition + '\nglobalThis.Modal = ShoeModal;', context);
  const modal = new context.Modal(); modal.openForEdit(original, false);
  elements['f-size'].value = 'before move'; categories[1].checked = true;
  await modal.move(); assert.ok(modal.context); assert.equal(modal.mode, 'editRetired');
  assert.equal(elements['f-size'].value, 'before move'); assert.equal(categories[1].checked, true);
  await modal.submit(); assert.deepEqual(JSON.parse(JSON.stringify(writes[1])), {
    size: 'before move', categories: ['Daily', 'Race'], expected_version: 4 });
});

test('SPEC-025 resource completion is delivered before slow peers', async () => {
  const { createResourceStore } = await import('../../frontend/runtime/resource-store.mjs');
  const slow = deferred(), delivered = [];
  const store = createResourceStore({ session: { capture: () => ({}), current: () => true } });
  const loading = store.refresh(null, { shoes: () => [1], monthly: () => slow.promise, runs: () => [], goal: () => { throw Error('goal offline'); } }, {},
    result => delivered.push(...store.accept([result])));
  await flush(); assert.deepEqual(delivered.map(item => item.resource).sort(), ['goal', 'runs', 'shoes']);
  assert.equal(store.hasErrors(), true); slow.resolve([180]); await loading;
  assert.equal(delivered.at(-1).resource, 'monthly');
});

test('SPEC-025 dashboard renders fast resources while a peer remains pending', async () => {
  const elements = nodes(), slow = deferred(); let renders = 0, boots = 0;
  const context = runContext({ document: { getElementById: id => elements[id] }, selectedRunMonth: () => '2026-10',
    goalProgressCache: new Map(), refreshPanels: () => renders++, hideAppBoot: () => boots++, loadStravaHistory() {},
    apiGet: async url => url === '/running-goal' ? slow.promise : [], fetchRunPage: async () => ({ rows: [{ id: 42 }], hasMore: false }) });
  vm.runInContext(`let selectedYear;
    let spendingLoadRequests = appRequests.create(), spendingLoadPending=false, goalProgressRequests = appRequests.create();
    ${panelWiring()}
    ${extract('loadData')}`, context);
  const loading = context.loadData(); await flush();
  assert.equal(context.runController.state.rows[0].id, 42); assert.ok(renders > 0); assert.ok(boots > 0);
  slow.resolve({ monthly_km: 180 }); await loading;
  assert.equal(context.coreData.runningGoal.monthly_km, 180);
});

test('SPEC-025 worker observer handles an already installing candidate', async () => {
  const worker = new EventTarget(); worker.state = 'installing';
  const registration = new EventTarget(); registration.installing = worker;
  const observing = observeWorkerUpdate({ registration, trigger: false, timeoutMs: 100 });
  worker.state = 'activated'; worker.dispatchEvent(new Event('statechange'));
  assert.equal(await observing, 'activated');
});

test('SPEC-025 worker deadlines include registration and candidate diagnostics', async () => {
  const registration = new EventTarget(); registration.update = () => new Promise(() => {});
  await assert.rejects(observeWorkerUpdate({ registration, timeoutMs: 10 }), /Worker registration timeline:.*observe.*failure/);
  registration.update = async () => { throw Error('network update failed'); };
  await assert.rejects(observeWorkerUpdate({ registration, timeoutMs: 100 }), /network update failed.*\nWorker registration timeline/);
});

test('SPEC-025 worker refuses truncated identity bodies without comparing compressed lengths', async () => {
  const fs = require('node:fs');
  const worker = fs.readFileSync('frontend/service-worker.js', 'utf8');
  for (const [encoding, length, expected] of [[null, '1000', false], [null, '2', true], ['gzip', '1000', true], [null, null, true]]) {
    let skipped = false, deleted = false;
    const response = { ok: true, headers: { get: key => key === 'content-length' ? length : key === 'content-encoding' ? encoding : 'text/javascript' },
      clone: () => ({ arrayBuffer: async () => new Uint8Array(2).buffer }) };
    const context = vm.createContext({ Request: class {}, fetch: async () => response,
      caches: { has: async () => false, open: async () => ({ put: async () => {} }), delete: async () => { deleted = true; } },
      self: { addEventListener() {}, skipWaiting: async () => { skipped = true; } } });
    // Run the actual installer against one synthetic JS asset.
    vm.runInContext(worker.replace(/const APP_SHELL = \[[\s\S]*?\];/, "const APP_SHELL = ['/app.js'];"), context);
    if (expected) await context.installShell(); else await assert.rejects(context.installShell(), /truncated/);
    assert.equal(skipped, expected); assert.equal(deleted, !expected);
  }
});


test('SPEC-025 worker observer waits for the candidate created by a queued update', async () => {
  const old = new EventTarget(), latest = new EventTarget(); old.state = latest.state = 'installing';
  const registration = new EventTarget(); registration.installing = old;
  const update = deferred(); registration.update = () => update.promise;
  let completed = false;
  const observing = observeWorkerUpdate({ registration, timeoutMs: 100 }).then(state => { completed = true; return state; });
  old.state = 'redundant'; old.dispatchEvent(new Event('statechange'));
  registration.installing = latest; registration.dispatchEvent(new Event('updatefound'));
  update.resolve(); await flush(); assert.equal(completed, false);
  latest.state = 'activated'; registration.installing = null; latest.dispatchEvent(new Event('statechange'));
  assert.equal(await observing, 'activated');
});

test('SPEC-025 goal baseline exists before the first deferred panel render', () => {
  const elements = nodes(), frames = [];
  const context = vm.createContext({ document: { getElementById: id => elements[id], querySelectorAll: () => [],
    querySelector: selector => selector === '.mobile-menu-toggle' ? { setAttribute() {} } : { textContent: 'monthly' } },
    runningGoal: { start_year: 2026, monthly_km: 125 }, authToken: null, setMobileMenu() {},
    requestAnimationFrame: callback => frames.push(callback),
    window: { matchMedia: () => ({ matches: false }) } });
  elements['app-workspace'].classList.toggle = () => {};
  elements['sidebar-menu'].classList.contains = () => false;
  vm.runInContext(panelWiring() + extract('switchTab'), context);
  context.renderActivePanel = () => context.prepareGoalForm();
  context.switchTab('monthly');
  assert.equal(elements['goal-monthly-km'].value, '125');
  elements['goal-monthly-km'].value = '180';
  frames.forEach(callback => callback()); context.prepareGoalForm();
  assert.equal(elements['goal-monthly-km'].value, '180');
  context.runningGoal = { start_year: 2027, monthly_km: 200 }; context.prepareGoalForm();
  assert.equal(elements['goal-monthly-km'].value, '180', 'late server goal preserves typed draft');
});

test('Strava keeps hikes and walks out until the box is ticked', () => {
  // SPEC-097 AC-5: the opt-in changes the preview key and the request, and the note warns about double counting.
  const elements = { 'strava-include-walks': { checked: false }, 'strava-walk-hike': { hidden: true },
    'strava-walk-hike-note': { textContent: '' } };
  const context = vm.createContext({ document: { getElementById: id => elements[id] } });
  vm.runInContext(['stravaInputKey', 'stravaIncludesWalks', 'renderStravaWalkHike'].map(extract).join('\n'), context);
  const file = { name: 'activities.csv', size: 10, lastModified: 1 };
  assert.equal(context.stravaInputKey(file, '2026-01-01', ''), 'activities.csv|10|1|2026-01-01|', 'unchanged without the box');
  assert.equal(context.stravaInputKey(file, '2026-01-01', '', true), 'activities.csv|10|1|2026-01-01||walks');
  assert.equal(context.stravaIncludesWalks(), false);
  context.renderStravaWalkHike({ walk_hike_count: 0 });
  assert.equal(elements['strava-walk-hike'].hidden, true, 'nothing to offer, nothing shown');
  context.renderStravaWalkHike({ walk_hike_count: 3, walk_hike_km: 12.5, walk_hike_included: false });
  assert.equal(elements['strava-walk-hike'].hidden, false);
  assert.match(elements['strava-walk-hike-note'].textContent, /3 筆健行／步行（12\.50 km）未匯入[\s\S]*避免重複計算/);
  elements['strava-include-walks'].checked = true;
  assert.equal(context.stravaIncludesWalks(), true);
  context.renderStravaWalkHike({ walk_hike_count: 3, walk_hike_km: 12.5, walk_hike_included: true });
  assert.match(elements['strava-walk-hike-note'].textContent, /已包含 3 筆健行／步行/);
});

test('SPEC-170 the next Strava import starts at the last imported run, not after the last range', () => {
  const stored = { value: null };
  const context = runContext({ localDateISO: () => '2026-12-23', captureAuthSession: () => ({ account: 'synthetic' }),
    appCalendarDate: () => ({ year: 2026, month: 12, day: 23 }), readStoredValue: () => stored.value });
  vm.runInContext(['stravaRangeKey', 'stravaDefaultRange'].map(extract).join('\n'), context);
  const range = last => {
    context.seedCoreData({ stravaImports: last ? [last, { latest_run_date: '2020-01-01' }] : [] });
    return { ...context.stravaDefaultRange() };
  };
  // Exported on 12-18, imported on 12-20: the runs of 12-18 to 12-20 are only in the next export.
  assert.deepEqual(range({ start_date: '2026-11-01', end_date: '2026-12-20', latest_run_date: '2026-12-18' }),
    { start: '2026-12-18', end: '2026-12-23' });
  assert.deepEqual(range({ start_date: '', end_date: '', latest_run_date: '2026-12-18' }), { start: '2026-12-18', end: '2026-12-23' });
  assert.deepEqual(range({ start_date: '2026-11-01', end_date: '2026-12-20', latest_run_date: null }),
    { start: '2026-11-01', end: '2026-12-23' }, 'an import that stored nothing is tried again from its own start');
  assert.deepEqual(range({ start_date: '', end_date: '', latest_run_date: '2026-12-24' }), { start: '2026-12-23', end: '2026-12-23' });
  assert.deepEqual(range(null), { start: '2025-11-01', end: '2026-11-30' });
  stored.value = JSON.stringify({ start: '2026-02-01', end: '2026-03-01' });
  assert.deepEqual(range(null), { start: '2026-02-01', end: '2026-03-01' }, 'the remembered range serves until an import succeeds');
});

test('SPEC-170 the Strava preview tells how many new activities the dates leave out', () => {
  const context = vm.createContext({});
  vm.runInContext(extract('stravaOutsideText'), context);
  assert.equal(context.stravaOutsideText({ outside_new_count: 0, outside_new_first_date: null, outside_new_last_date: null }), '');
  assert.equal(context.stravaOutsideText(undefined), '');
  assert.equal(context.stravaOutsideText({ outside_new_count: 2, outside_new_first_date: '2026-08-04', outside_new_last_date: '2026-08-20' }),
    '檔案裡還有 2 筆尚未匯入的活動不在這段日期內（2026/08/04 ～ 2026/08/20），要匯入請調整上方日期。');
  assert.match(context.stravaOutsideText({ outside_new_count: 1, outside_new_first_date: '2026-08-04', outside_new_last_date: '2026-08-04' }), /（2026\/08\/04）/);
  assert.match(extract('previewStravaFile'), /stravaOutsideText\(stravaController\.state\.preview\)/);
});

test('SPEC-171 previewing a broken or empty Strava file clears the previous walk-hike note without unchecking the box', async () => {
  const { createStravaController } = await import('../../frontend/runtime/strava-controller.mjs');
  let reply = async () => ({ run_count: 1, importable_count: 1, importable_km: 5, duplicate_count: 0,
    walk_hike_count: 2, walk_hike_km: 9, walk_hike_included: false, gear_groups: [], manual_conflicts: [] });
  const controller = createStravaController({
    transport: { upload: (...args) => reply(...args) },
    session: { capture: () => ({}), current: () => true },
  });
  controller.open();
  const elements = new Proxy({}, { get: (target, id) => target[id] ||= {
    id, value: '', textContent: '', innerHTML: '', hidden: false, disabled: false, checked: false, style: {}, files: [],
  } });
  elements['strava-file'].files = [{ name: 'good.csv', size: 100, lastModified: 1 }];
  elements['strava-start-date'].value = '2026-12-01';
  elements['strava-end-date'].value = '2026-12-23';
  const context = vm.createContext({
    stravaController: controller, esc: value => value,
    document: { getElementById: id => elements[id], querySelectorAll: () => [] },
    captureAuthSession: () => ({ account: 'aid-1' }), writeStoredValue() {},
    allRunShoes: () => [],
  });
  vm.runInContext(['stravaRangeKey', 'stravaInputKey', 'stravaIncludesWalks', 'readStravaInputs', 'renderStravaWalkHike',
    'stravaDeletedText', 'stravaDateCorrectionText', 'stravaDurationBackfillText', 'stravaManualMatchText',
    'stravaOutsideText', 'stravaConflictsHtml', 'stravaConflictChoices', 'stravaConflictProblem',
    'stravaConflictSummary', 'stravaHasChanges', 'updateStravaImportButton', 'setStravaMappingDisabled',
    'previewStravaFile'].map(extract).join('\n'), context);

  await context.previewStravaFile();
  assert.equal(elements['strava-walk-hike'].hidden, false);
  assert.match(elements['strava-walk-hike-note'].textContent, /2 筆健行／步行/);

  // User opts in, then selects an invalid CSV: the old note hides and clears, but the opt-in stays checked.
  elements['strava-include-walks'].checked = true;
  elements['strava-file'].files = [{ name: 'bad.csv', size: 50, lastModified: 2 }];
  reply = async () => { throw new Error('CSV 缺少必要欄位'); };
  await context.previewStravaFile();
  assert.equal(elements['strava-walk-hike'].hidden, true);
  assert.equal(elements['strava-walk-hike-note'].textContent, '');
  assert.equal(elements['strava-include-walks'].checked, true, 'user checkbox choice is preserved');
  assert.equal(elements['strava-error'].textContent, 'CSV 缺少必要欄位');

  // Re-previewing a valid file with the box still checked sends include_walks_hikes=true.
  const sent = [];
  elements['strava-file'].files = [{ name: 'good2.csv', size: 100, lastModified: 3 }];
  reply = async (_url, _file, fields) => {
    sent.push(fields);
    return { run_count: 1, importable_count: 1, importable_km: 5, duplicate_count: 0,
      walk_hike_count: 1, walk_hike_km: 4, walk_hike_included: true, gear_groups: [], manual_conflicts: [] };
  };
  await context.previewStravaFile();
  assert.equal(sent[0].include_walks_hikes, 'true');
  assert.equal(elements['strava-walk-hike'].hidden, false);
  assert.match(elements['strava-walk-hike-note'].textContent, /已包含 1 筆健行／步行/);
});

test('SPEC-185 typed dates preview once after a pause; a preview, an import or closing drops the wait', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const { createStravaController, PREVIEW_DELAY_MS } = await import('../../frontend/runtime/strava-controller.mjs');
  const controller = createStravaController({ session: { capture: () => ({}), current: () => true }, transport: {} });
  const starts = [], schedule = name => controller.schedulePreview(() => starts.push(name));
  controller.open();
  for (const digit of '01012026') { schedule(digit); t.mock.timers.tick(PREVIEW_DELAY_MS - 1); }
  assert.deepEqual(starts, [], 'no upload while the user is still typing');
  t.mock.timers.tick(1);
  assert.deepEqual(starts, ['6'], 'only the last date is previewed');

  schedule('then a file'); const preview = controller.beginPreview();
  t.mock.timers.tick(PREVIEW_DELAY_MS);
  controller.acceptPreview(preview, { run_count: 1 }, 'key');
  schedule('then an import');
  assert.equal(controller.beginImport('other key'), null, 'an import of older inputs is refused');
  assert.ok(controller.beginImport('key'));
  t.mock.timers.tick(PREVIEW_DELAY_MS);
  schedule('then closing'); controller.close();
  t.mock.timers.tick(PREVIEW_DELAY_MS);
  assert.deepEqual(starts, ['6'], 'a dropped preview never replaces a running import or a closed window');
});

test('SPEC-185 a new date leaves the Strava window untouched until its preview starts', () => {
  const calls = [], waiting = [];
  const elements = { 'strava-file': { files: [{ name: 'a.csv', size: 1, lastModified: 1 }] },
    'strava-start-date': { value: '2026-12-01' }, 'strava-end-date': { value: '2026-12-28' }, 'strava-include-walks': { checked: false } };
  const context = vm.createContext({ document: { getElementById: id => elements[id] },
    stravaController: { state: { preview: null, key: '' }, schedulePreview: start => waiting.push(start) },
    previewStravaFile: () => calls.push('preview') });
  vm.runInContext(['stravaInputKey', 'stravaIncludesWalks', 'readStravaInputs', 'onStravaInputChange'].map(extract).join('\n'), context);

  context.onStravaInputChange({ type: 'file' }); context.onStravaInputChange({ type: 'checkbox' });
  assert.deepEqual(calls.splice(0), ['preview', 'preview'], 'a file or the walk box previews at once');
  context.onStravaInputChange({ type: 'date' });
  assert.deepEqual(calls, [], 'the pressed button stays where it is');
  waiting.pop()();
  assert.deepEqual(calls.splice(0), ['preview']);

  context.stravaController.state.preview = { gear_groups: [] };
  context.stravaController.state.key = context.readStravaInputs().key;
  context.onStravaInputChange({ type: 'date' }); waiting.pop()();
  assert.deepEqual(calls, [], 'a date changed back keeps the shown preview and its shoe choices');
  elements['strava-end-date'].value = '2026-12-27';
  context.onStravaInputChange({ type: 'date' }); waiting.pop()();
  assert.deepEqual(calls, ['preview']);
});
