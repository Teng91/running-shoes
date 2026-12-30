// SPEC-186: a redraw never takes the button away between its press and its click, and a month
// field asks for nothing while its year is being typed.
const { runContext, test, assert, readText, vm, extract } = require('./helpers.cjs');

const shell = readText('frontend/app-core.js');
const pressSource = shell.slice(shell.indexOf('const PRESS_LIMIT_MS'), shell.indexOf('function invalidatePanels('));

// The real press owner of app-core.js on a clock that only advances when a test says so.
function pressContext(globals = {}) {
  const listeners = {}, timers = new Map();
  let nextTimer = 0;
  const context = runContext({
    window: { addEventListener(type, listener, capture) { assert.equal(capture, true); listeners[type] = listener; } },
    setTimeout: (callback, delay) => { timers.set(++nextTimer, { callback, delay }); return nextTimer; },
    clearTimeout: id => timers.delete(id), ...globals,
  });
  delete context.afterPress;
  vm.runInContext(pressSource, context);
  return { context,
    fire: (type, event = {}) => listeners[type](event),
    waits: () => [...timers.values()].map(timer => timer.delay),
    elapse: () => { const due = [...timers.values()]; timers.clear(); due.forEach(timer => timer.callback()); } };
}

test('SPEC-186 a redraw asked for during a press runs right after its click', () => {
  const { context, fire, waits, elapse } = pressContext();
  const drawn = [];
  context.afterPress(() => drawn.push('idle'));
  assert.deepEqual(drawn, ['idle'], 'without a press a redraw runs at once');

  fire('pointerdown'); fire('mousedown');
  context.afterPress(() => drawn.push('first')); context.afterPress(() => drawn.push('second'));
  assert.deepEqual(drawn, ['idle']);
  fire('pointerup', { pointerType: 'mouse' }); fire('mouseup');
  assert.deepEqual([drawn.length, waits()], [1, [0]], 'the click is reported before a zero timer runs');
  elapse();
  assert.deepEqual(drawn, ['idle', 'first', 'second']);
  context.afterPress(() => drawn.push('later'));
  assert.equal(drawn.at(-1), 'later');
});

test('SPEC-186 a touch waits for its late click, and a press without a release ends by itself', () => {
  const { context, fire, waits, elapse } = pressContext();
  let draws = 0;
  fire('pointerdown', { pointerType: 'touch' }); fire('pointerup', { pointerType: 'touch' });
  context.afterPress(() => draws++);
  assert.deepEqual([draws, waits()], [0, [100]]);
  fire('mousedown'); fire('mouseup'); elapse();
  assert.equal(draws, 1);

  fire('pointerdown');
  context.afterPress(() => draws++);
  assert.deepEqual(waits(), [1000]);
  elapse();
  assert.equal(draws, 2);
});

test('SPEC-186 panels and their reads wait for the release; signing out drops what still waits', async () => {
  const calls = [];
  const { context, fire, elapse } = pressContext({
    document: { getElementById: () => ({}), querySelector: () => ({ dataset: { panel: 'runs' } }) },
    panelHooksFor: () => [{ render: () => calls.push('render') }], notifyDataHooks: name => calls.push(name),
    currentTheme: 'dark', localDateISO: () => '2026-12-28', dropAllCharts: () => calls.push('charts'),
    resourceStore: { read: async () => ({ status: 'fulfilled', value: 'data' }), current: () => true },
  });
  vm.runInContext(`let panelRevision = 0; const renderedPanels = new Map();
    ${['invalidatePanels', 'refreshPanels', 'markPanelStale', 'loadPanelData', 'resetPanelRendering', 'renderActivePanel'].map(extract).join('\n')}`, context);
  const settle = () => new Promise(setImmediate);

  fire('pointerdown');
  context.refreshPanels('runs'); context.renderActivePanel();
  let value = 'pending';
  void context.loadPanelData('runs', 'home-summary', { valid: () => true, isLatest: () => true }).then(result => { value = result; });
  await settle();
  assert.deepEqual([calls, value], [[], 'pending']);
  fire('pointerup'); elapse(); await settle();
  assert.deepEqual([calls, value], [['render', 'refreshed'], 'data'], 'one redraw, then the data');

  calls.length = 0;
  fire('pointerdown'); context.refreshPanels();
  context.resetPanelRendering();
  fire('pointerup'); elapse();
  assert.deepEqual(calls, ['invalidated', 'charts'], 'nothing of the ended session is drawn');
});

// A whole feature script with the actions it registers and a shell whose redraws wait.
function scriptActions(file, elements, globals = {}) {
  const actions = {}, held = [];
  const context = runContext({
    document: { getElementById: id => elements[id] ||= { value: '', textContent: '', hidden: true, dataset: {}, classList: { toggle() {} } } },
    window: { addEventListener() {} }, registerFeatureReset() {}, registerWorkspaceRuns() {}, registerWorkspaceEditor() {},
    afterPress: draw => held.push(draw), ...globals,
  });
  context.registerUiActions = registered => {
    for (const [type, named] of Object.entries(registered)) Object.assign(actions[type] ||= {}, named);
  };
  vm.runInContext(readText('frontend/' + file), context, { filename: file });
  return { context, actions, held };
}

test('SPEC-188 the load error lines wait for the release, and signing out takes the banner away', () => {
  const nodes = { 'data-load-error': { hidden: false }, 'run-load-error': { hidden: true } };
  const { context, fire, elapse } = pressContext({ document: { getElementById: id => nodes[id] }, dropAllCharts() {}, notifyDataHooks() {} });
  vm.runInContext(`let panelRevision = 0; const renderedPanels = new Map();
    ${['showDataLoadErrors', 'showRunLoadError', 'invalidatePanels', 'resetPanelRendering'].map(extract).join('\n')}`, context);
  const shown = () => Object.values(nodes).map(node => !node.hidden);
  fire('pointerdown');
  context.showDataLoadErrors(false); context.showRunLoadError(true);
  assert.deepEqual(shown(), [true, false], 'the pressed button stays where it is');
  fire('pointerup', { pointerType: 'mouse' }); elapse();
  assert.deepEqual(shown(), [false, true]);

  context.showDataLoadErrors(true);
  fire('pointerdown'); context.showDataLoadErrors(false); context.resetPanelRendering();
  assert.equal(nodes['data-load-error'].hidden, true, 'what still waited is dropped');
});

test('SPEC-188 a loading shoe analysis can be closed: its content waits for the press and is then dropped', async () => {
  const settle = () => new Promise(setImmediate);
  for (const answer of [async () => ({ shoe: {} }), async () => { throw new Error('offline'); }]) {
    const classes = new Set(), held = [], drawn = [];
    const content = { innerHTML: '', replaceChildren() { this.innerHTML = ''; } };
    const nodes = { 'shoe-analysis-content': content, 'shoe-analysis-title': {}, 'shoe-analysis-sub': {},
      'shoe-analysis-modal': { classList: { add: name => classes.add(name), remove: name => classes.delete(name), contains: name => classes.has(name) } } };
    const context = runContext({ document: { getElementById: id => nodes[id] }, apiGet: answer, esc: String, dropCharts() {},
      afterPress: draw => held.push(draw), renderShoeAnalytics: data => drawn.push(data) });
    vm.runInContext('let shoeAnalyticsRequests = appRequests.create();\n' + ['openShoeAnalytics', 'closeShoeAnalytics'].map(extract).join('\n'), context);
    const release = async () => { held.splice(0).forEach(draw => draw()); await settle(); };
    const result = () => drawn.length + Number(/分析載入失敗：offline/.test(content.innerHTML));

    void context.openShoeAnalytics(7); await settle();
    assert.match(content.innerHTML, /載入跑鞋分析/, 'the dialog keeps its size during the press');
    context.closeShoeAnalytics(); await release();
    assert.deepEqual([result(), classes.has('active')], [0, false]);

    void context.openShoeAnalytics(7); await settle(); await release();
    assert.deepEqual([result(), classes.has('active')], [1, true], 'without a close it is shown after the press');
  }
});

test('SPEC-188 spending waits for the release, also when it could not be read', async () => {
  for (const offline of [false, true]) {
    const cards = { innerHTML: '支出載入中', replaceChildren() {} }, held = [], calls = [];
    const context = runContext({ document: { getElementById: () => cards, querySelector: () => ({ dataset: { panel: 'shoes' } }) },
      apiGet: async () => { if (offline) throw new Error('offline'); return {}; }, esc: String, afterPress: draw => held.push(draw),
      applyCoreResource: () => calls.push('applied'), renderSpendingCharts: () => calls.push('drawn'), dropCharts() {} });
    vm.runInContext('let spendingLoadRequests = appRequests.create(), spendingLoadPending = false, spendingShown = false;\n' + ['clearSpending', 'loadSpendingData'].map(extract).join('\n'), context);
    const loading = context.loadSpendingData();
    await new Promise(setImmediate);
    assert.deepEqual([calls, cards.innerHTML], [[], '支出載入中']);
    held.splice(0).forEach(draw => draw()); await loading;
    assert.deepEqual(calls, offline ? [] : ['applied', 'drawn']);
    assert.equal(/支出載入失敗：offline/.test(cards.innerHTML), offline);
  }
});

// The insight cards and the goal progress, with answers that arrive when a test says so.
function reloadContext() {
  const target = { innerHTML: '' }, answers = [], view = { month: '2026-10', year: 2026 };
  const context = runContext({ document: { getElementById: () => target }, authToken: 'synthetic', localDateISO: () => '2026-10-23',
    runningGoal: { version: 1 }, selectedRunMonth: () => view.month, analysisYear: () => view.year, esc: String, markPanelStale() {}, afterPress: draw => draw(),
    apiGet: () => new Promise((resolve, reject) => answers.push({ resolve, reject })),
    renderDashboardInsights: value => { target.innerHTML = value.shown; }, renderGoalOverview: value => { target.innerHTML = value.shown; } });
  vm.runInContext('let goalProgressRequests = appRequests.create(), goalYearShown = null, dashboardAnalyticsRequests = appRequests.create(), insightsMonth = null;\n'
    + ['loadGoalProgress', 'loadDashboardAnalytics'].map(extract).join('\n'), context);
  const settle = () => new Promise(setImmediate);
  return { target, view, settle, reload: () => context.resourceStore.invalidate(['goal-progress', 'dashboard-analytics']),
    insights: () => context.loadDashboardAnalytics(view.month), goal: () => context.loadGoalProgress(view.year),
    answer: async shown => { answers.shift().resolve({ shown, year: view.year, months: [] }); await settle(); },
    fail: async () => { answers.shift().reject(new Error('offline')); await settle(); } };
}

test('SPEC-190 the insight cards and the goal progress stay while they are read again', async () => {
  for (const [name, loading, move] of [['insights', /分析載入中/, view => { view.month = '2026-09'; }], ['goal', /目標進度載入中/, view => { view.year = 2025; }]]) {
    const page = reloadContext(), draw = async () => { void page[name](); await page.settle(); };
    await draw(); assert.match(page.target.innerHTML, loading, 'nothing was shown yet');
    await page.answer('first');
    page.reload(); await draw(); assert.equal(page.target.innerHTML, 'first', name + ': no line takes their place');
    await page.answer('second'); assert.equal(page.target.innerHTML, 'second');
    move(page.view); await draw(); assert.match(page.target.innerHTML, loading, 'another period never shows the old numbers');
    await page.fail(); assert.match(page.target.innerHTML, /offline/);
    page.reload(); await draw(); assert.match(page.target.innerHTML, loading, 'a failure is not kept');
  }
});

test('SPEC-190 spending stays while it is read again, and a new account starts empty', async () => {
  const nodes = new Proxy({}, { get: (all, id) => all[id] ||= { innerHTML: '', replaceChildren() { this.innerHTML = ''; } } }), dropped = [], answers = [];
  let reset;
  const context = runContext({ document: { getElementById: id => nodes[id], querySelector: () => ({ dataset: { panel: 'shoes' } }) }, esc: String,
    registerFeatureReset: (name, run) => { reset = run; }, registerPanel() {}, registerUiActions() {}, registerResourceCache() {}, markPanelStale() {}, afterPress: draw => draw(),
    dropCharts: (...keys) => dropped.push(...keys), apiGet: () => new Promise((resolve, reject) => answers.push({ resolve, reject })), applyCoreResource() {} });
  vm.runInContext(readText('frontend/app-spending.js'), context);
  for (const name of ['renderSpendingCards', 'populateSpendingYearSelect', 'renderSpendingChart', 'renderSpendingYearlyChart', 'renderSpendingTable']) context[name] = () => {};
  const cards = nodes['spending-cards'];
  context.seedCoreData({ spendingSummary: { monthly: [] } });
  context.renderSpendingCharts(); cards.innerHTML = 'cards'; dropped.length = 0;
  context.seedCoreData({ spendingSummary: null });
  context.renderSpendingCharts();
  assert.deepEqual([cards.innerHTML, dropped], ['cards', []], 'the cards, table and charts stay');
  answers.shift().reject(new Error('offline')); await new Promise(setImmediate);
  assert.match(cards.innerHTML, /支出載入失敗：offline/);
  context.renderSpendingCharts(); assert.match(cards.innerHTML, /支出載入中/, 'a failure is not kept');
  context.seedCoreData({ spendingSummary: { monthly: [] } }); context.renderSpendingCharts(); cards.innerHTML = 'cards';
  reset(); assert.equal(cards.innerHTML, '');
  context.seedCoreData({ spendingSummary: null });
  context.renderSpendingCharts(); assert.match(cards.innerHTML, /支出載入中/);
});

test('SPEC-186 the hints of a date field appear after the press that reported the date', () => {
  const elements = { 'run-date': { value: '2020-01-01' }, 'run-shoe': { value: '1' } };
  const run = scriptActions('app-runs.js', elements, { shoes: [{ id: 1, date: '2026-01-01' }], retiredShoes: [] });
  run.actions.change['run-date-warning']({ dataset: { form: 'run' } });
  assert.equal(elements['run-date-warning']?.textContent || '', '', 'the button being pressed stays where it is');
  run.held.forEach(draw => draw());
  assert.match(elements['run-date-warning'].textContent, /早於這雙鞋的購買日/);
  assert.equal(elements['run-date-warning'].hidden, false);
  assert.match(readText('frontend/app-race-goal.js'), /'race-plan-hint': \(\) => appShell\.afterPress\(updateRacePlanHint\)/);
});

test('SPEC-186 an unfinished year asks for no runs, and leaving the field shows the listed month again', () => {
  const field = { value: '2026-12' }, loads = [];
  const { context, actions } = scriptActions('app-runs.js', { 'run-month': field }, { localDateISO: () => '2026-12-28' });
  vm.runInContext('runController = { state: { requestedMonth: "2026-11" } }', context);
  context.loadRunsForSelectedMonth = () => loads.push(context.selectedRunMonth());
  for (const value of ['0002-10', '0020-10', '0202-10', '2101-10', '2026-13']) {
    field.value = value; actions.change['load-runs'](field);
    assert.equal(context.selectedRunMonth(), '2026-11', value);
  }
  assert.deepEqual(loads, []);
  actions.focusout['restore-run-month'](field);
  assert.equal(field.value, '2026-11');
  for (const value of ['2025-10', '']) { field.value = value; actions.change['load-runs'](field); actions.focusout['restore-run-month'](field); }
  assert.deepEqual([loads, field.value], [['2025-10', '2026-12'], ''], 'an empty field still means the current month');
});

test('SPEC-186 an unfinished year asks for no report, and leaving the field loads the month again', async () => {
  const field = { value: '2026-10' }, paths = [];
  const { context, actions } = scriptActions('app-reports.js', { 'report-month': field }, {
    AbortController, API_BASE: '/api', authHeaders: () => ({}), withRequestDeadline: job => job(),
    authenticatedFetch: async path => { paths.push(path); return { ok: false, status: 404 }; },
  });
  await actions.change['load-saved-report']();
  await context.loadSavedReport();
  assert.deepEqual([...new Set(paths)], ['/api/reports/2026/10']);
  paths.length = 0;
  for (const value of ['0002-10', '0020-10', '0202-10']) { field.value = value; actions.change['load-saved-report'](); }
  assert.deepEqual(paths, []);
  actions.focusout['restore-report-month'](field);
  assert.equal(field.value, '2026-10');
  assert.deepEqual(paths, ['/api/reports/2026/10']);
});

test('SPEC-186 the edit button opens the newest data of the shoe its row was drawn for', () => {
  const opened = [];
  const context = runContext({ inlineTableRows: new Map([['shoe-table', [{ id: 2, version: 1 }, { id: 1, version: 1 }]]]),
    shoes: [{ id: 1, version: 5 }], retiredShoes: [{ id: 3, version: 2 }],
    shoeModal: { openForEdit: (shoe, retired) => opened.push([shoe.id, shoe.version, retired]) } });
  const shoes = readText('frontend/app-shoes.js');
  vm.runInContext(shoes.slice(shoes.indexOf('function shoeInRow('), shoes.indexOf('\n', shoes.indexOf('function openRetiredEditModal('))), context);
  context.openEditModal(1); context.openEditModal(0); context.openRetiredEditModal(0);
  assert.deepEqual(opened, [[1, 5, false], [2, 1, false], [3, 2, true]]);
});
