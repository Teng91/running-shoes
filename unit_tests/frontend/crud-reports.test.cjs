const { requestTracker, test, assert, fs, path, vm, htmlSource, scriptPaths, scriptSource, styleSource, source, authOperationContext, streamContext, editContext, tableHeaders, extract, reportGenerationSource, panelWiring, transportContext, installApiNamespace } = require('./helpers.cjs');

test('the external application script parses', () => {
  scriptPaths.forEach(path => {
    assert.doesNotThrow(() => new vm.Script(fs.readFileSync(path, 'utf8')));
  });
});

test('report completion timestamps are localized by the browser', () => {
  const context = vm.createContext({ Date });
  vm.runInContext(extract('formatLocalTimestamp'), context);
  const formatted = context.formatLocalTimestamp('2026-10-15T01:30:00+00:00');
  assert.ok(formatted.length > 0);
  assert.doesNotMatch(reportGenerationSource(), /replace\('T', ' '\)\.slice/);
  assert.match(reportGenerationSource(), /formatLocalTimestamp\(event\.updated_at\)/);
});

test('inline edits send only the changed field and guard duplicate commits', async () => {
  const handlers = {};
  const input = { addEventListener: (event, fn) => { handlers[event] = fn; }, focus() {} };
  const writes = [];
  const shoe = { id: 1, price: 20, mileage: 100, version: 3 };
  const context = vm.createContext({
    document: { createElement: () => input }, refreshPanels() {}, alert() {},
    loadData: async () => {},
    apiPut: async (url, payload) => { writes.push({ url, payload }); },
  });
  vm.runInContext(extract('inlineEditRow'), context);
  await context.inlineEditRow(shoe, 'price', { appendChild() {}, querySelector: () => null, closest: () => ({ id: 'shoe-table' }) });
  input.value = '30';
  handlers.keydown({ key: 'Enter' });
  await handlers.blur();
  assert.equal(writes.length, 1);
  assert.equal(JSON.stringify(writes[0].payload), JSON.stringify({ price: 30, expected_version: 3 }));
  assert.equal(shoe.price, 20);
});

test('the report tab wires its panel and only loads data after login', () => {
  // SPEC-042: chat and report share one AI destination with an in-panel switch.
  assert.doesNotMatch(source, /data-tab="report"/);
  assert.match(source, /data-panel="report"/);
  assert.match(source, /class="ai-switch-btn active" aria-pressed="true" data-click="open-ai-panel" data-ai-panel="report">月報/);
  assert.match(source, /class="ai-switch-btn active" aria-pressed="true" data-click="open-ai-panel" data-ai-panel="agent">對話/);
  assert.match(source, /<span>AI 教練<\/span><\/button>/);
  assert.match(extract('switchTab'), /const destination = name === 'report' \? 'agent' : name;/);
  assert.match(source, /data-change="load-saved-report"/);
  // SPEC-101: opening the report tab runs the hook app-reports.js registers; it loads only after login.
  const calls = [];
  const context = vm.createContext({ authToken: null, document: { querySelectorAll: () => [],
    querySelector: () => ({ setAttribute() {}, textContent: '' }),
    getElementById: () => ({ classList: { toggle() {}, contains: () => false }, textContent: '' }) },
    setMobileMenu() {}, requestAnimationFrame() {}, window: { matchMedia: () => ({ matches: false }) },
    loadReportHistory: () => calls.push('history'), loadSavedReport: () => calls.push('saved'),
    followReportMonth() {}, prepareGoalForm() {} });
  vm.runInContext(panelWiring() + extract('switchTab'), context);
  context.switchTab('report');
  assert.deepEqual(calls, []);
  context.authToken = 'synthetic';
  context.switchTab('report');
  assert.deepEqual(calls, ['history', 'saved']);
  context.switchTab('agent');
  assert.equal(calls.length, 2);
});

test('the report tab talks to the monthly report endpoints', () => {
  assert.match(reportGenerationSource(), /appApi\.authenticatedFetch\(appApi\.API_BASE \+ '\/reports\/generate'/);
  assert.match(extract('loadReportHistory'), /appApi\.withRequestDeadline\(async signal =>[\s\S]*appApi\.authenticatedFetch\(appApi\.API_BASE \+ '\/reports', \{ headers: appApi\.authHeaders\(\), signal \}\)/);
  assert.match(extract('loadSavedReport'), /appApi\.withRequestDeadline\(async signal =>[\s\S]*appApi\.authenticatedFetch\(appApi\.API_BASE \+ '\/reports\/' \+ parts\[0\] \+ '\/' \+ parts\[1\]/);
});

test('monthly reports have their own selector backed by the daily model list', () => {
  assert.match(source, /<select id="report-model"><\/select>/);
  const loadModels = extract('loadAgentModels');
  const generateReport = reportGenerationSource();
  assert.match(loadModels, /\['agent-model', 'report-model'\]/);
  assert.match(loadModels, /'#' \+ \(index \+ 1\) \+ ' ' \+ model\.display/);
  assert.match(generateReport, /getElementById\('report-model'\)\.value/);
  assert.doesNotMatch(generateReport, /getElementById\('agent-model'\)/);
});

test('monthly report requests abort stale loads and lock selectors while streaming', () => {
  const load = extract('loadSavedReport');
  const generate = reportGenerationSource();
  assert.match(source, /const reportLoadRequests = appRequests\.create\(\)/);
  assert.match(source, /let reportLoadController = null/);
  assert.match(load, /const requestId = reportLoadRequests\.begin\(\)/);
  assert.match(load, /reportLoadController\?\.abort\(\)/);
  assert.match(load, /selectedReportMonth\(\) !== requestedMonth/);
  assert.match(generate, /setReportControlsDisabled\(true\)/);
  assert.match(generate, /signal: controller\.signal/);
  assert.match(generate, /setReportControlsDisabled\(false\)/);
});

test('SPEC-132 opening the report tab during a generation leaves the streaming report alone', async () => {
  let fetches = 0;
  const content = { textContent: '串流中的報告' };
  const context = vm.createContext({ document: { getElementById: id => id === 'report-content' ? content : { value: '2026-10', textContent: '' } },
    authenticatedFetch: async () => { fetches++; return { status: 404 }; }, API_BASE: '/api', authHeaders: () => ({}),
    AbortController, reportLoadRequests: requestTracker(), reportLoadController: null, reportGenerationController: {},
    reportMonthParts: () => ['2026', '10'], selectedReportMonth: () => '2026-10', reportMonthLabel: value => value, setReportStatus() {} });
  vm.runInContext(extract('loadSavedReport'), context);
  await context.loadSavedReport();
  assert.equal(fetches, 0);
  assert.equal(content.textContent, '串流中的報告');
  context.reportGenerationController = null;
  await context.loadSavedReport();
  assert.equal(fetches, 1);
  assert.match(content.textContent, /此月份尚無報告/);
});

test('SPEC-133 an older report history response never replaces a newer one', async () => {
  const select = { children: [], replaceChildren() { this.children = []; }, appendChild(option) { this.children.push(option.value); } };
  const responses = [];
  const session = {};
  const context = vm.createContext({ document: { getElementById: () => select, createElement: () => ({}) },
    API_BASE: '/api', authHeaders: () => ({}), console, reportMonthLabel: value => value,
    captureAuthSession: () => session, isCurrentAuthSession: value => value === session,
    authenticatedFetch: () => new Promise(resolve => responses.push(resolve)),
    readAuthenticatedBody: async res => res.rows });
  vm.runInContext('let reportHistoryRequests = appRequests.create();\n' + extract('loadReportHistory'), context);
  const older = context.loadReportHistory();
  const newer = context.loadReportHistory();
  responses[1]({ ok: true, rows: [{ year: 2026, month: 10 }, { year: 2026, month: 9 }] });
  await newer;
  responses[0]({ ok: true, rows: [{ year: 2026, month: 9 }] });
  await older;
  assert.deepEqual(select.children, ['', '2026-10', '2026-09'], 'the newer list, with the month just generated, stays');
});

test('SPEC-174 model menus ignore answers of an ended session and only the newest load draws', async () => {
  const element = () => ({ value: '', dataset: {}, children: [], replaceChildren() { this.children = []; }, appendChild(option) { this.children.push(option.value); } });
  const nodes = { 'agent-model': element(), 'report-model': element(), 'agent-refresh-btn': {} };
  const alerts = [];
  let session = {}, answers = [];
  const wait = () => new Promise((resolve, reject) => answers.push({ resolve, reject }));
  const context = vm.createContext({ document: { getElementById: id => nodes[id], createElement: () => ({}) },
    console: { error() {} }, alert: message => alerts.push(message), registerFeatureReset() {}, registerUiActions() {},
    captureAuthSession: () => session, isCurrentAuthSession: value => value === session, apiGet: wait, apiPost: wait });
  installApiNamespace(context);
  vm.runInContext(fs.readFileSync('frontend/app-models.js', 'utf8'), context);
  const providers = id => [{ id: 'openrouter', models: [{ id, display: id }] }];
  const older = context.loadAgentModels(), newer = context.loadAgentModels();
  answers[1].resolve(providers('new')); await newer;
  answers[0].resolve(providers('old')); await older;
  assert.deepEqual(nodes['agent-model'].children, ['new']);
  assert.equal(nodes['report-model'].disabled, false);

  // SPEC-192: a report being written keeps its menu locked when the list is loaded again.
  answers = [];
  nodes['report-model'].dataset.locked = 'true'; nodes['report-model'].disabled = true;
  const during = context.loadAgentModels();
  answers[0].resolve(providers('new')); await during;
  assert.deepEqual([nodes['agent-model'].disabled, nodes['report-model'].disabled], [false, true]);

  answers = [];
  const refreshing = context.refreshAgentModels(), loading = context.loadAgentModels();
  session = {};
  answers[0].reject(new Error('請求已取消')); answers[1].resolve(providers('stale'));
  await Promise.all([refreshing, loading]);
  assert.deepEqual(alerts, [], 'signing out never opens a dialog');
  assert.deepEqual(nodes['agent-model'].children, ['new']);
  assert.equal(nodes['agent-refresh-btn'].disabled, false);

  answers = [];
  const failing = context.refreshAgentModels();
  answers[0].reject(new Error('請求過多')); await failing;
  assert.deepEqual(alerts, ['刷新模型列表失敗：請求過多']);
});

test('SPEC-174 the report month follows the account until one is picked, and signing out clears it', () => {
  const nodes = {};
  const node = id => (nodes[id] ||= { value: '', textContent: '', dataset: {}, active: false, classList: { contains: () => nodes[id].active, remove() {}, toggle() {} }, replaceChildren() {} });
  const listeners = {};
  let reset, panel, actions, refreshed, today = { year: 2026, month: 12, day: 31 };
  const context = vm.createContext({ document: { getElementById: node }, AbortController, console,
    window: { addEventListener: (name, listener) => { listeners[name] = listener; } },
    registerBusyCheck() {}, registerFeatureReset: (_, callback) => { reset = callback; },
    registerPanel: (_, hooks) => { panel = hooks; }, registerUiActions: value => { actions = value; },
    registerDataHooks: hooks => { refreshed = hooks.refreshed; },
    captureAuthSession: () => ({ token: 'token' }), appCalendar: { appCalendarDate: () => today } });
  vm.runInContext(extract('previousMonthValue') + '\n' + fs.readFileSync('frontend/app-reports.js', 'utf8'), context);
  const loads = [];
  context.loadSavedReport = () => loads.push(node('report-month').value);
  context.loadReportHistory = () => {};
  reset();
  assert.equal(node('report-month').value, '2026-11');
  today = { year: 2027, month: 1, day: 1 };
  listeners['account-timezone']();
  assert.equal(node('report-month').value, '2026-12');
  assert.deepEqual(loads, [], 'a closed report tab loads when it opens');
  node('panel-report').active = true;
  today = { year: 2027, month: 2, day: 1 };
  listeners['account-timezone']();
  assert.deepEqual(loads, ['2027-01']);
  // SPEC-192: an account restore may have replaced the report on screen.
  refreshed('shoes'); refreshed('account-history');
  assert.deepEqual(loads, ['2027-01', '2027-01']);
  node('panel-report').active = false; refreshed('account-history'); node('panel-report').active = true;
  assert.equal(loads.length, 2, 'a closed report tab loads when it opens');

  node('report-month').value = '2026-06';
  actions.change['load-saved-report']();
  listeners['account-timezone'](); panel.enter();
  assert.equal(node('report-month').value, '2026-06', 'a picked month stays');
  node('report-title').textContent = '報告內容 — 2026年6月';
  reset();
  assert.equal(node('report-month').value, '2027-01');
  assert.equal(node('report-title').textContent, '報告內容');
});

test('the report month defaults to the last complete month', () => {
  const context = vm.createContext({ Date });
  vm.runInContext(extract('previousMonthValue'), context);
  assert.equal(context.previousMonthValue(new Date(2027, 0, 15)), '2026-12');
  assert.equal(context.previousMonthValue(new Date(2026, 8, 19)), '2026-08');
  // SPEC-093: 2026-12-01 00:30 in Tokyo is still 2026-11-30 in Taiwan, the service's calendar.
  assert.equal(context.previousMonthValue(new Date(Date.UTC(2026, 10, 30, 15, 30))), '2026-10');
});

test('SPEC-093 today is the service calendar day, not the device time zone', () => {
  const context = vm.createContext({ Date });
  vm.runInContext(extract('localDateISO'), context);
  // 23:30 in Taiwan is already 00:30 the next day in Tokyo; the backend still calls it the 21st.
  assert.equal(context.localDateISO(new Date(Date.UTC(2026, 10, 21, 15, 30))), '2026-11-21');
  // 16:00 UTC is midnight in Taiwan: the new day starts there, wherever the device is.
  assert.equal(context.localDateISO(new Date(Date.UTC(2026, 10, 21, 16, 0))), '2026-11-22');
  assert.equal(context.localDateISO(new Date(Date.UTC(2026, 11, 31, 16, 0))), '2027-01-01');
});

test('shoe purposes use four full-width, non-shrinking options', () => {
  assert.match(source, /\.form-row \.category-field \{ grid-column: 1 \/ -1; \}/);
  assert.match(source, /grid-template-columns: repeat\(4, minmax\(0, 1fr\)\)/);
  assert.match(source, /flex: 0 0 14px/);
  assert.doesNotMatch(source, /value="Trail"/);
});
