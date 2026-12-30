// SPEC-161: signing out or switching accounts in one tab leaves nothing of the previous account on
// screen, and a click after midnight never swallows the redraw of date-based results.
const nodeVm = require('node:vm');
const { installNamespaces, requestTracker, test, assert, extract, featureRegistrations, htmlSource, readText, sharedRequestHelpers } = require('./helpers.cjs');
const createPage = globals => installNamespaces(nodeVm.createContext(globals));

function nodes() {
  return new Proxy({}, { get: (target, id) => target[id] ||= {
    id, value: '', textContent: '', hidden: false, disabled: false, children: ['stale'], style: {},
    classList: { removed: [], remove(name) { this.removed.push(name); } },
    replaceChildren() { this.children = []; this.textContent = ''; },
    setAttribute(name, value) { this[name] = value; },
  } });
}

// Runs the named scripts' registerFeatureReset statements with the given helpers, then every reset.
function runResets(names, helpers = {}, prelude = '') {
  const elements = nodes(), resets = new Map();
  const context = createPage({
    document: { getElementById: id => elements[id], querySelectorAll: () => [] },
    registerFeatureReset: (name, reset) => resets.set(name, reset),
    racePrepRequests: requestTracker(), personalBestsRequests: requestTracker(), trendsRequests: requestTracker(), weeklyWindowEnd: 'x', weeklyWindowYear: 1,
    weeklyWindow: {}, yearReviewRequests: requestTracker(), shoeTimelineRequests: requestTracker(), distanceMixRequests: requestTracker(), emailRequests: requestTracker(),
    invitesRequests: requestTracker(), cancelResetPassword() {}, runTotalsRequests: requestTracker(),
    workspaceQueueRenderId: 0, workspaceForegroundSyncTimer: null, clearTimeout,
    ...helpers,
  });
  const pattern = new RegExp(`^appFeatures\\.registerFeatureReset\\('(?:${names.join('|')})'`, 'gm');
  nodeVm.runInContext(`${prelude}\n${featureRegistrations(pattern)}`, context);
  assert.deepEqual([...resets.keys()].sort(), [...names].sort(), 'every named reset is registered');
  resets.forEach(reset => reset());
  return { elements, context };
}

test('SPEC-161 the analysis tab and shoe chart notes forget the previous account', () => {
  const { elements, context } = runResets(['race-prep', 'weekly-window', 'year-review', 'shoe-chart-notes']);
  for (const id of ['personal-bests', 'race-cards', 'race-plan-table', 'streak-stats', 'run-heatmap', 'year-review']) {
    assert.deepEqual(elements[id].children, [], `${id} is emptied`);
  }
  for (const id of ['race-plan-note', 'race-long-note', 'race-intensity-note', 'pace-trend-note', 'weekly-note',
    'cumulative-note', 'long-run-note', 'weekday-note', 'timeline-note', 'distance-mix-note']) {
    assert.equal(elements[id].textContent, '', `${id} is cleared`);
  }
  assert.equal(elements['race-plan'].hidden, true);
  assert.equal(elements['year-review-title'].textContent, '年度回顧');
  // Loads still in flight for the previous account can no longer draw.
  for (const name of ['racePrepRequests', 'personalBestsRequests', 'trendsRequests', 'yearReviewRequests',
    'shoeTimelineRequests', 'distanceMixRequests']) assert.equal(context[name].current(), 1, name);
});

test('SPEC-193 a sign-out puts the chart and run list titles back to those of the empty page', () => {
  const { elements } = runResets(['weekly-window', 'run-insights'], { insightsMonth: '2026-12', closeShoeAnalytics() {},
    dashboardAnalyticsRequests: requestTracker(), homeSummaryRequests: requestTracker(), resourceStore: { invalidate() {} } });
  for (const id of ['heatmap-title', 'weekday-title', 'cumulative-title', 'run-table-title']) {
    const [, empty] = new RegExp(`id="${id}"[^>]*>([^<]+)<`).exec(htmlSource);
    assert.equal(elements[id].textContent, empty, id);
  }
});

test('SPEC-161 account settings drop the typed email, its code and every status line', () => {
  const { elements, context } = runResets(['account-settings']);
  for (const id of ['email-address', 'email-code']) assert.equal(elements[id].value, '', id);
  for (const id of ['email-status', 'email-current', 'password-status', 'logout-all-status', 'delete-account-status', 'timezone-status']) {
    assert.equal(elements[id].textContent, '', id);
  }
  assert.equal(elements['email-remove'].hidden, true);
  assert.equal(context.emailRequests.current(), 1, 'a pending email lookup of the previous account is ignored');
});

test('SPEC-161 a sign-out closes the export dialog and clears its error', () => {
  const { elements } = runResets(['account-export'], {}, extract('closeExportModal') + extract('showExportError'));
  assert.deepEqual(elements['export-modal'].classList.removed, ['active']);
  assert.equal(elements['export-error'].textContent, '');
});

// SPEC-160: the next account can never see, or save, the previous account's race or admin codes.
test('SPEC-160 a sign-out closes the race goal form and empties its fields', () => {
  const elements = new Proxy({}, { get: (target, id) => target[id] ||= {
    id, value: 'previous', textContent: 'previous', hidden: false, options: [], setAttribute(name, value) { this[name] = value; } } });
  const removed = [];
  elements['race-distance'].options = ['21.0975', '10', '15', '42.195'].map(value => ({ value, remove() { removed.push(value); } }));
  const resets = new Map();
  const context = createPage({ document: { getElementById: id => elements[id] },
    registerFeatureReset: (name, reset) => resets.set(name, reset), raceFormVersion: 2, raceGoal: { race_name: 'A' } });
  nodeVm.runInContext(`${extract('raceFormValues')}\n${extract('setRaceSettingsOpen')}\n`
    + featureRegistrations(/^appFeatures\.registerFeatureReset\('race-goal-form'/gm), context);
  resets.get('race-goal-form')();
  assert.equal(elements['race-settings'].hidden, true, 'the form is closed, so prepareRaceForm fills it again');
  assert.equal(elements['race-edit-toggle'].hidden, false);
  for (const id of ['race-name', 'race-date', 'race-target', 'race-ref-distance', 'race-ref-time', 'race-ref-temp', 'race-plan-weeks']) {
    assert.equal(elements[id].value, '', id);
  }
  assert.equal(elements['race-distance'].value, '21.0975', 'the default distance');
  assert.deepEqual(removed, ['15'], 'the distance only the previous account used leaves the list');
  assert.equal(elements['delete-race-btn'].hidden, true);
  assert.equal(elements['race-goal-summary'].textContent, '');
});

test('SPEC-160 a sign-out closes the admin panel and drops every code it showed', () => {
  const { elements } = runResets(['admin-panel'], {}, extract('closeAdminModal'));
  assert.deepEqual(elements['admin-modal'].classList.removed, ['active']);
  for (const id of ['invite-result', 'reset-result']) assert.equal(elements[id].textContent, '', id);
  assert.deepEqual(elements['invite-list'].children, []);
  for (const id of ['invite-code', 'invite-note', 'reset-username']) assert.equal(elements[id].value, '', id);
});

test('SPEC-160 a storage error stays with the account that met it, unless storage never opened', () => {
  for (const [ready, kept] of [[true, ''], [false, 'unavailable']]) {
    const localWorkspace = { ready, error: ready ? 'quota' : 'unavailable', readFailed: true, fresh: new Set(), edited: new Set(), editors: {},
      controller: { detach() {} } };
    runResets(['local-workspace'], { localWorkspace, setWorkspaceSyncState() {} });
    assert.equal(localWorkspace.error, kept);
  }
});

function deferred() {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

function workspaceHarness(controllerFactory) {
  const elements = new Proxy({}, { get: (target, id) => target[id] ||= {
    id, value: '', textContent: '', hidden: false, disabled: false, dataset: {}, children: [],
    classList: { add() {}, remove() {} },
    append(...items) { this.children.push(...items); },
    replaceChildren() { this.children = []; this.textContent = ''; },
    setAttribute(name, value) { this[name] = value; },
  } });
  const resets = new Map();
  let session = { generation: 1, token: 'tok-A', name: 'alice', account: 'aid-A' };
  const controller = controllerFactory(() => session);
  const context = createPage({
    document: {
      getElementById: id => elements[id],
      createElement: tag => ({
        tag, value: '', textContent: '', innerHTML: '', children: [],
        append(...items) { this.children.push(...items); },
        setAttribute(name, value) { this[name] = value; },
      }),
    },
    window: { location: { origin: 'https://example.test' } },
    navigator: { onLine: true },
    captureAuthSession: () => session,
    isCurrentAuthSession: value => value.generation === session.generation && value.account === session.account,
    registerFeatureReset: (name, reset) => resets.set(name, reset),
    registerDataHooks() {}, onAuthView() {}, registerDialog() {}, registerUiActions() {},
    appApi: { newOperationKey: () => 'op-key' },
    appForms: { readForm: ids => Object.fromEntries(ids.map(id => [id, elements[id].value])) },
    appInlineEdits: { activeInlineDraft: () => null },
    appShell: { refreshPanels() {} },
    shoeFormat: { shoeLabel: shoe => shoe.name },
    esc: text => String(text),
    confirm: () => true,
    structuredClone, setTimeout, clearTimeout,
    controller,
  });
  nodeVm.runInContext(readText('frontend/app-workspace.js'), context, { filename: 'app-workspace.js' });
  // The run form registers itself with the workspace (app-runs.js).
  nodeVm.runInContext(featureRegistrations(/^appWorkspace\.registerWorkspaceForm\('run'/gm), context);
  nodeVm.runInContext('localWorkspace.ready = true; localWorkspace.controller = controller;', context);
  return {
    context, elements,
    switchAccount(next) { resets.get('local-workspace')(); session = next; },
    errorText: () => nodeVm.runInContext('localWorkspace.error', context),
    flush: () => new Promise(resolve => setImmediate(resolve)),
  };
}

test('SPEC-160 late workspace save and attach rejections never leak into the next account', async () => {
  const saves = [], attaches = [];
  const harness = workspaceHarness(getSession => ({
    get account() { return `https://example.test|aid:${getSession().account}`; },
    detach() {},
    read: async () => [],
    save: () => { const gate = deferred(); saves.push(gate); return gate.promise; },
    attach: () => { const gate = deferred(); attaches.push(gate); return gate.promise; },
  }));

  // 1. Late save() rejections from persistWorkspaceDrafts and workspaceDataArrived.
  harness.context.persistWorkspaceDrafts();
  harness.context.workspaceDataArrived('shoes', []);
  harness.switchAccount({ generation: 2, token: 'tok-B', name: 'bob', account: 'aid-B' });
  assert.equal(harness.errorText(), '');
  saves[0].reject(new Error('QuotaExceededError from A'));
  saves[1].reject(new Error('Resource save error from A'));
  await harness.flush();
  assert.equal(harness.errorText(), '', 'stale save errors must not overwrite the next account');
  await harness.context.renderWorkspaceQueue();
  assert.equal(harness.elements['workspace-status'].textContent, '已連線；新增成功的跑步會直接存到雲端');

  // Same-session save() rejection still reports to the active account.
  harness.context.persistWorkspaceDrafts();
  saves[2].reject(new Error('QuotaExceededError from B'));
  await harness.flush();
  assert.equal(harness.errorText(), '本機儲存失敗，請保留目前輸入內容：QuotaExceededError from B');
  assert.equal(harness.elements['workspace-status'].textContent, '本機儲存失敗，請保留目前輸入內容：QuotaExceededError from B');

  // 2. Late attach() rejection from activateLocalWorkspace.
  harness.switchAccount({ generation: 3, token: 'tok-C', name: 'carol', account: 'aid-C' });
  const pendingAttachC = harness.context.activateLocalWorkspace();
  harness.switchAccount({ generation: 4, token: 'tok-D', name: 'dave', account: 'aid-D' });
  attaches[0].reject(new Error('IndexedDB error from C'));
  await pendingAttachC;
  await harness.flush();
  assert.equal(harness.errorText(), '', 'stale attach error must not leak into account D');

  // Same-session attach() rejection still reports to account D.
  const pendingAttachD = harness.context.activateLocalWorkspace();
  attaches[1].reject(new Error('IndexedDB error from D'));
  await pendingAttachD;
  await harness.flush();
  assert.equal(harness.errorText(), '恢復本機資料失敗：IndexedDB error from D');
});

test('SPEC-160 late workspace queue action rejections never leak into the next account', async () => {
  const resolves = [], removes = [];
  let synced = 0;
  const queue = [{
    status: 'blocked', message: '找不到鞋款',
    operation: { operation_id: 'op-1', payload: { date: '2026-12-10', km: 10 } },
  }];
  const harness = workspaceHarness(getSession => ({
    get account() { return `https://example.test|aid:${getSession().account}`; },
    detach() {},
    read: async () => queue,
    resolve: () => { const gate = deferred(); resolves.push(gate); return gate.promise; },
    remove: () => { const gate = deferred(); removes.push(gate); return gate.promise; },
  }));
  harness.context.syncWorkspace = async () => { synced += 1; };

  await harness.context.renderWorkspaceQueue();
  const card = harness.elements['workspace-queue'].children[0];
  const [, select, retry, remove] = card.children;
  select.value = '7';

  // Late resolve() and remove() rejections after switching accounts are ignored.
  const pendingRetry = retry.onclick();
  const pendingRemove = remove.onclick();
  harness.switchAccount({ generation: 2, token: 'tok-B', name: 'bob', account: 'aid-B' });
  resolves[0].reject(Object.assign(new Error('請先確認這筆紀錄的同步結果'), { code: 'workspace_refusal' }));
  removes[0].reject(new Error('remove failed for A'));
  await Promise.all([pendingRetry, pendingRemove]);
  await harness.flush();
  assert.equal(harness.errorText(), '', 'stale queue action errors must not leak into account B');
  assert.equal(harness.elements['workspace-sync-status'].textContent, '', 'stale refusal notice must not leak into account B');

  // Late resolve() completion after switching accounts does not trigger sync for the new account.
  const staleSuccess = retry.onclick();
  harness.switchAccount({ generation: 3, token: 'tok-C', name: 'carol', account: 'aid-C' });
  resolves[1].resolve();
  await staleSuccess;
  assert.equal(synced, 0, 'stale resolve completion must not sync the next account');

  // Same-session queue action rejection still surfaces to the current account.
  const activeFailure = remove.onclick();
  removes[1].reject(new Error('remove failed for C'));
  await activeFailure;
  await harness.flush();
  assert.equal(harness.errorText(), '本機儲存失敗，請保留目前輸入內容：remove failed for C');
});

function calendarPage() {
  const listeners = {}, calls = [];
  let today = '2026-12-06';
  const context = createPage({
    appCalendar: { localDateISO: () => today }, captureAuthSession: () => ({ token: 'synthetic' }),
    resourceStore: { invalidate: keys => calls.push('invalidate:' + keys.length) },
    appShell: { refreshPanels: () => calls.push('refresh') },
    document: { getElementById: () => null, visibilityState: 'visible', addEventListener: (type, fn) => { listeners['document:' + type] = fn; } },
    window: { addEventListener: (type, fn) => { listeners['window:' + type] = fn; } },
  });
  nodeVm.runInContext(readText('frontend/app-dates.js'), context, { filename: 'app-dates.js' });
  return { context, listeners, calls, setToday: day => { today = day; } };
}

test('SPEC-161 a click after midnight leaves the redraw of date-based results to the next focus', () => {
  for (const firstAction of ['document:pointerdown', 'refreshDateLimits']) {
    const { context, listeners, calls, setToday } = calendarPage();
    context.refreshDateLimits();
    setToday('2026-12-07');
    if (firstAction === 'refreshDateLimits') context.refreshDateLimits(); // e.g. opening the run form
    else listeners[firstAction]();
    assert.deepEqual(calls, [], 'a click only moves the date limits');
    listeners['window:focus']();
    assert.deepEqual(calls, ['invalidate:9', 'refresh'], `${firstAction} did not swallow the new day`);
    listeners['window:focus']();
    assert.deepEqual(calls, ['invalidate:9', 'refresh'], 'the same day redraws once');
  }
});

test('SPEC-171 crossing midnight advances an untouched run date and month without touching picks or drafts', () => {
  const make = startDay => {
    const listeners = {}, nodes = new Proxy({}, { get: (target, id) => target[id] ||= { id, value: '', max: '' } });
    let today = startDay;
    const context = createPage({
      appCalendar: { localDateISO: () => today }, captureAuthSession: () => ({ token: 'synthetic' }),
      resourceStore: { invalidate() {} }, appShell: { refreshPanels() {} },
      document: { getElementById: id => nodes[id], visibilityState: 'visible', addEventListener: (type, fn) => { listeners['document:' + type] = fn; } },
      window: { addEventListener: (type, fn) => { listeners['window:' + type] = fn; } },
    });
    nodeVm.runInContext(readText('frontend/app-dates.js'), context, { filename: 'app-dates.js' });
    context.refreshDateLimits();
    nodes['run-date'].value = startDay;
    nodes['run-month'].value = startDay.slice(0, 7);
    return { listeners, nodes, setToday: day => { today = day; } };
  };

  // Untouched defaults advance across both day and month boundaries, even after a post-midnight click.
  const normal = make('2026-10-31');
  normal.setToday('2026-11-01');
  normal.listeners['document:pointerdown']();
  normal.listeners['window:focus']();
  assert.equal(normal.nodes['run-date'].value, '2026-11-01');
  assert.equal(normal.nodes['run-month'].value, '2026-11');
  assert.equal(normal.nodes['run-date'].max, '2026-11-01');

  // An in-progress run draft keeps yesterday's date and month.
  const drafted = make('2026-10-31');
  drafted.nodes['run-km'].value = '7.5';
  drafted.setToday('2026-11-01');
  drafted.listeners['window:focus']();
  assert.equal(drafted.nodes['run-date'].value, '2026-10-31');
  assert.equal(drafted.nodes['run-month'].value, '2026-10');

  // Manually picked date and month stay untouched.
  const picked = make('2026-10-31');
  picked.nodes['run-date'].value = '2026-10-20';
  picked.nodes['run-month'].value = '2026-08';
  picked.setToday('2026-11-01');
  picked.listeners['window:focus']();
  assert.equal(picked.nodes['run-date'].value, '2026-10-20');
  assert.equal(picked.nodes['run-month'].value, '2026-08');
});

test('SPEC-175 clearAuth resets lastSessionRenewal and pageshow reconciles calendar day', () => {
  const { context, listeners, calls, setToday } = calendarPage();
  context.refreshDateLimits();
  setToday('2026-12-07');
  listeners['window:pageshow']({ persisted: false });
  assert.deepEqual(calls, [], 'non-persisted pageshow does nothing');
  listeners['window:pageshow']({ persisted: true });
  assert.deepEqual(calls, ['invalidate:9', 'refresh'], 'persisted bfcache restore resumes calendar day');

  const authSource = readText('frontend/app-auth.js');
  assert.match(authSource, /function clearAuth[\s\S]*?lastSessionRenewal = -Infinity;/);
  assert.match(authSource, /window\.addEventListener\('pageshow'[\s\S]*?reconcileStoredAuth\(\)/);
});

test('SPEC-175 workspace filters unrelated inputs, guards missing draft IDs and ignores stale queue renders', async () => {
  const reads = [];
  let saves = 0;
  const harness = workspaceHarness(getSession => ({
    get account() { return `https://example.test|aid:${getSession().account}`; },
    detach() {},
    read: () => { const gate = deferred(); reads.push(gate); return gate.promise; },
    save: async () => { saves += 1; },
  }));

  harness.context.persistWorkspaceDrafts({ target: { id: 'agent-input' } });
  assert.equal(saves, 0, 'typing in AI chat does not write IndexedDB drafts');

  harness.context.persistWorkspaceDrafts({ target: { id: 'run-km' } });
  assert.equal(saves, 1, 'typing in a tracked run form field still persists drafts');

  // Stale renderWorkspaceQueue resolves after newer render and must not overwrite newer UI.
  const firstRender = harness.context.renderWorkspaceQueue();
  const secondRender = harness.context.renderWorkspaceQueue();
  reads[1].resolve([]);
  await secondRender;
  assert.equal(harness.elements['workspace-status'].textContent, '已連線；新增成功的跑步會直接存到雲端');
  reads[0].resolve([{ status: 'pending', operation: { operation_id: 'old', payload: { date: '2026-01-01', km: 5 } } }]);
  await firstRender;
  assert.equal(harness.elements['workspace-status'].textContent, '已連線；新增成功的跑步會直接存到雲端');
});

test('SPEC-175 export ignores 401 errors after session reset and blocks duplicate modal backups', async () => {
  const elements = new Proxy({}, { get: (rows, id) => rows[id] ||= {
    value: id === 'export-format' ? 'csv' : 'active', disabled: false, checked: true, textContent: '', style: {},
    classList: { add() {}, remove() {} },
  } });
  const btn = { disabled: false, textContent: '匯出' };
  let session = { generation: 1 }, calls = 0;
  const gate = deferred();
  const context = createPage({
    document: { getElementById: id => elements[id], querySelector: () => btn,
      body: { appendChild() {} }, createElement: () => ({ click() {}, remove() {} }) },
    window: { URL: { createObjectURL: () => 'blob:x', revokeObjectURL() {} } },
    setTimeout() {}, console, URLSearchParams,
    appApi: {
      API_BASE: '/api', authHeaders: () => ({}),
      withRequestDeadline: job => job(),
      authenticatedFetch: () => { calls++; return gate.promise; },
      readAuthenticatedBody: async () => ({}),
      readAuthenticatedError: async () => ({ detail: 'expired' }),
    },
    appCalendar: { localDateISO: () => '2026-12-26' },
    captureAuthSession: () => session,
    isCurrentAuthSession: value => value === session,
    registerFeatureReset() {}, registerDialog() {}, registerUiActions() {},
  });
  nodeVm.runInContext(readText('frontend/app-exports.js'), context, { filename: 'app-exports.js' });

  // Concurrent modal JSON backups (fromWorkspace = false) issue only one request.
  const first = context.exportAccountData(false);
  const second = context.exportAccountData(false);
  assert.equal(calls, 1);
  gate.resolve({ ok: true, headers: { get: () => null } });
  await Promise.all([first, second]);

  // 401 failure after sign-out does not write into #export-error.
  const failing = deferred();
  context.appApi.authenticatedFetch = () => failing.promise;
  const pendingExport = context.doExport();
  session = { generation: 2 };
  failing.reject(new Error('登入已過期'));
  await pendingExport;
  assert.equal(elements['export-error'].textContent, '');
});

test('SPEC-175 spending drops stale charts on reload and marks shoes panel stale on failure', async () => {
  const elements = nodes();
  const dropped = [], stale = [];
  const context = createPage({
    document: { getElementById: id => elements[id], querySelector: () => ({ dataset: { panel: 'shoes' } }) },
    coreData: { spendingSummary: null, monthlySpending: [], shoes: [], retiredShoes: [] },
    appApi: { apiGet: async () => { throw new Error('offline'); } },
    appCharts: { dropCharts: (...keys) => dropped.push(...keys) },
    appShell: { markPanelStale: panel => stale.push(panel), afterPress: draw => draw() },
    applyCoreResource() {},
    captureAuthSession: () => ({ generation: 1 }),
    isCurrentAuthSession: () => true,
    registerFeatureReset() {}, registerPanel() {}, registerResourceCache() {}, registerUiActions() {},
    esc: text => String(text),
  });
  nodeVm.runInContext(readText('frontend/app-spending.js'), context, { filename: 'app-spending.js' });
  context.renderSpendingCharts();
  assert.deepEqual(dropped.splice(0), ['spending', 'spendingYearly']);
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(dropped, ['spending', 'spendingYearly'], 'a failed read leaves no old chart either');
  assert.deepEqual(elements['spending-table'].children, []);
  assert.deepEqual(stale, ['shoes']);
});

test('SPEC-175 beginInlineEdit cancels a preexisting editor on the same table', () => {
  const cancelled = [];
  const context = createPage({
    registerBusyCheck() {}, registerFeatureReset() {},
  });
  nodeVm.runInContext(readText('frontend/app-inline-editors.js'), context, { filename: 'app-inline-editors.js' });
  const edits = nodeVm.runInContext('appInlineEdits', context);
  edits.beginInlineEdit('shoe-table', () => cancelled.push('first'));
  edits.beginInlineEdit('shoe-table', () => cancelled.push('second'));
  assert.deepEqual(cancelled, ['first']);
});

test('SPEC-175 race plan load failure marks monthly panel stale without ReferenceError', async () => {
  const elements = nodes();
  const stale = [];
  const context = createPage({
    document: { getElementById: id => elements[id], querySelector: () => ({ dataset: { panel: 'monthly' } }) },
    resourceStore: {
      read: async (name, { loader }) => ({ status: 'fulfilled', value: await loader(), ticket: 1 }),
      current: () => true,
    },
    appApi: {
      apiGet: async path => (path === '/analytics/race'
        ? { as_of: '2026-03-01', goal: null, plan: { weeks: [] } }
        : { as_of: '2026-03-01', timed_run_count: 0, runs: [], rolling: [] }),
    },
    appCharts: { dropCharts() {} },
    appShell: { markPanelStale: panel => stale.push(panel) },
    raceFormat: { racePlanView: async () => { throw new Error('offline module'); } },
    getThemeColor: (_name, fallback) => fallback,
    registerFeatureReset() {}, registerPanel() {}, registerUiActions() {},
    console: { error() {} },
  });
  context.appShell.loadPanelData = sharedRequestHelpers(context).loadPanelData;
  nodeVm.runInContext(readText('frontend/app-pace-charts.js'), context, { filename: 'app-pace-charts.js' });
  await context.renderPaceAnalysis();
  assert.deepEqual(stale, ['monthly']);
});

test('SPEC-178 pagehide persists drafts even when PageTransitionEvent target is document', () => {
  const workspaceSource = readText('frontend/app-workspace.js');
  assert.match(workspaceSource, /window\.addEventListener\('pagehide',\s*\(\)\s*=>\s*persistWorkspaceDrafts\(\)\)/,
    'pagehide invokes persistWorkspaceDrafts without forwarding PageTransitionEvent');
  let saves = 0;
  const harness = workspaceHarness(getSession => ({
    get account() { return `https://example.test|aid:${getSession().account}`; },
    save: async () => { saves++; },
    detach() {},
  }));
  // Invoking with no event (as the pagehide wrapper does) persists drafts even outside tracked inputs.
  harness.context.persistWorkspaceDrafts();
  assert.equal(saves, 1);
  // Invoking with a document-targeted event directly would have been filtered out before SPEC-178.
  harness.context.persistWorkspaceDrafts({ target: harness.context.document });
  assert.equal(saves, 1);
});

test('SPEC-178 pageshow does not sign out when localStorage is blocked or write-protected', () => {
  // 1. Read-blocked storage (SecurityError on getItem).
  const listeners = new Map();
  let signedOut = 0;
  const context = createPage({
    window: { addEventListener: (name, fn) => listeners.set(name, fn) },
    document: { getElementById: () => null, addEventListener() {} },
    localStorage: { getItem() { throw new Error('SecurityError'); } },
    captureAuthSession: () => ({ token: 'tok', name: 'alice', account: 'aid-1', persisted: true }),
    isCurrentAuthSession: () => true,
    clearAuth() { signedOut++; },
    showLoginView() {}, showAuthError() {}, adoptRenewedToken() {},
    registerFeatureReset() {}, registerBusyCheck() {}, registerUiActions() {},
  });
  nodeVm.runInContext(readText('frontend/app-state.js'), context, { filename: 'app-state.js' });
  nodeVm.runInContext(readText('frontend/app-auth.js'), context, { filename: 'app-auth.js' });
  assert.equal(nodeVm.runInContext('appStorage.canReadStorage()', context), false);
  assert.ok(listeners.has('pageshow'), 'pageshow auth listener is registered at script load');
  listeners.get('pageshow')({ persisted: true });
  assert.equal(signedOut, 0, 'blocked storage never triggers false sign-out on pageshow');

  // 2. Readable but write-blocked storage (QuotaExceededError on setItem).
  const quotaListeners = new Map();
  let quotaSignedOut = 0;
  const quotaCtx = createPage({
    window: { addEventListener: (name, fn) => quotaListeners.set(name, fn) },
    document: { getElementById: () => null, addEventListener() {} },
    localStorage: {
      getItem: () => null,
      setItem() { throw new Error('QuotaExceededError'); },
      removeItem() {},
    },
    atob, TextDecoder, Uint8Array, DOMException,
    showLoginView() {}, showAuthError() {},
    appFeatures: { resetFeatureLifecycles() {} },
    registerFeatureReset() {}, registerBusyCheck() {}, registerUiActions() {},
  });
  nodeVm.runInContext(readText('frontend/app-state.js'), quotaCtx, { filename: 'app-state.js' });
  nodeVm.runInContext(readText('frontend/app-session.js'), quotaCtx, { filename: 'app-session.js' });
  nodeVm.runInContext(readText('frontend/app-auth.js'), quotaCtx, { filename: 'app-auth.js' });
  quotaCtx.clearAuth = () => { quotaSignedOut++; };
  quotaCtx.startAuthSession('hdr.eyJzdWIiOiJhbGljZSIsImFpZCI6ImFpZC0xIn0.sig', 'alice');
  assert.equal(quotaCtx.captureAuthSession().persisted, false, 'failed setItem records memory-only session');
  quotaListeners.get('pageshow')({ persisted: true });
  assert.equal(quotaSignedOut, 0, 'memory-only session is not signed out on pageshow');
});

test('SPEC-178 saveRaceGoal ignores late response after sign-out and loadSpendingData marks shoes stale off-tab', async () => {
  // 1. saveRaceGoal late response after session change must not write raceGoal.
  const elements = nodes();
  elements['race-date'].value = '2026-10-01';
  elements['race-distance'].value = '21.0975';
  elements['race-target'].value = '1:55:00';
  let session = { generation: 1 };
  const saveGate = deferred();
  const raceCtx = createPage({
    document: { getElementById: id => elements[id] },
    appApi: { apiPut: () => saveGate.promise, apiDelete: async () => ({}) },
    appCalendar: { localDateISO: () => '2026-06-01' },
    appShell: { refreshPanels() {} },
    runFormat: { parseRunDuration: () => 6900, formatRunDuration: () => '1:55:00' },
    raceFormat: { formatRaceDistance: () => '21.1 km' },
    captureAuthSession: () => session,
    isCurrentAuthSession: value => value === session,
    translateError: text => text,
    invalidateDataResources() {},
    onRaceGoalShown() {},
    registerBusyCheck() {}, registerFeatureReset() {}, registerUiActions() {},
  });
  raceCtx.appForms = sharedRequestHelpers(raceCtx);
  nodeVm.runInContext(readText('frontend/app-race-goal.js'), raceCtx, { filename: 'app-race-goal.js' });
  const pendingSave = raceCtx.saveRaceGoal();
  session = { generation: 2 };
  saveGate.resolve({ race_name: 'Stale Marathon', version: 2 });
  await pendingSave;
  assert.equal(nodeVm.runInContext('raceGoal', raceCtx), null, 'stale saveRaceGoal never writes raceGoal');

  // 2. loadSpendingData arriving while on another tab marks shoes panel stale.
  const spendElements = nodes();
  const stale = [];
  const spendCtx = createPage({
    document: { getElementById: id => spendElements[id], querySelector: () => ({ dataset: { panel: 'runs' } }) },
    coreData: { spendingSummary: null, monthlySpending: [], shoes: [], retiredShoes: [] },
    appApi: { apiGet: async () => ({ total_paid: 100, total_original: 200, savings: 100, average_discount_percent: 50, average_monthly_paid: 100, month_span: 1, start_month: '2026-01', highest_month: null, monthly: [] }) },
    appCharts: { dropCharts() {} },
    appShell: { markPanelStale: panel => stale.push(panel), afterPress: draw => draw() },
    applyCoreResource() {},
    captureAuthSession: () => ({ generation: 1 }),
    isCurrentAuthSession: () => true,
    registerFeatureReset() {}, registerPanel() {}, registerResourceCache() {}, registerUiActions() {},
    esc: text => String(text),
  });
  nodeVm.runInContext(readText('frontend/app-spending.js'), spendCtx, { filename: 'app-spending.js' });
  await spendCtx.loadSpendingData();
  assert.deepEqual(stale, ['shoes'], 'off-tab spending arrival marks shoes panel stale');
});

test('SPEC-178 sign-out resets clear dashboard, history pager, goal overview and agent models', () => {
  const workspaceHistory = { request: 0, cursor: 'cursor-1' };
  const { elements, context } = runResets(['dashboard', 'goal-progress', 'workspace-history', 'agent-models'], {
    goalFormVersion: 1,
    goalProgressRequests: requestTracker(),
    setGoalSettingsOpen() {},
    setGoalSettingsStatus() {},
    workspaceHistory,
    agentModelsRequests: requestTracker(),
    resourceStore: { invalidate() {} },
  });
  for (const id of ['summary-cards', 'shoe-alerts', 'category-summary', 'shoe-table', 'retired-table', 'goal-overview', 'workspace-history']) {
    assert.deepEqual(elements[id].children, [], `${id} is emptied`);
  }
  assert.equal(elements['goal-target-summary'].textContent, '');
  assert.equal(elements['history-more'].hidden, true);
  assert.equal(workspaceHistory.request, 1);
  assert.equal(workspaceHistory.cursor, null);
  assert.equal(context.runTotalsRequests.current(), 1);
  assert.equal(context.agentModelsRequests.current(), 1);
  assert.equal(elements['agent-refresh-btn'].disabled, false);
});

test('SPEC-178 calendar rollover reloads shoe forecasts when shoes were loaded and monthly charts work without Chart', async () => {
  // 1. Calendar rollover triggers shoe reload when shoes are already in resourceStore.
  const dateElements = Object.fromEntries(['run-date', 'run-month', 'edit-run-date', 'strava-start-date', 'strava-end-date']
    .map(id => [id, { id, value: '', max: '' }]));
  const loads = [];
  const dateCtx = createPage({
    window: new EventTarget(), console,
    document: { getElementById: id => dateElements[id] || null, addEventListener() {} },
    registerFeatureReset() {}, captureAuthSession: () => ({ token: 'tok' }),
    resourceStore: { invalidate() {}, peek: name => (name === 'shoes' ? [[], []] : undefined) },
    appShell: { refreshPanels() {}, loadData: options => loads.push(options) },
  });
  nodeVm.runInContext('Date = class extends Date { constructor(...args) { super(...(args.length ? args : [Date.UTC(2026, 0, 31, 16, 30)])); } };', dateCtx);
  for (const file of ['app-state.js', 'app-dates.js']) nodeVm.runInContext(readText('frontend/' + file), dateCtx, { filename: file });
  dateCtx.refreshDateLimits();
  dateCtx.window.dispatchEvent(new CustomEvent('account-timezone', { detail: { timeZone: 'Pacific/Honolulu' } }));
  assert.deepEqual(JSON.parse(JSON.stringify(loads)), [{ mutation: 'shoe' }]);

  // 2. renderMonthlyCharts populates year select and invokes year review even when Chart is undefined.
  const monthlyElements = nodes();
  monthlyElements['year-select'].value = '2026';
  const readResources = [];
  const monthlyCtx = createPage({
    document: { getElementById: id => monthlyElements[id], querySelector: () => ({ dataset: { panel: 'monthly' } }) },
    coreData: { monthlyMileages: [{ year: 2026, month: 3, mileage: 100 }], runningGoal: { start_year: 2026 }, shoes: [], retiredShoes: [] },
    appCalendar: { appCalendarDate: () => ({ year: 2026, month: 3, day: 15 }), localDateISO: () => '2026-03-15' },
    // SPEC-192: Chart.js is missing here, so every chart is drawn into nothing.
    appCharts: { dropCharts() {}, drawChart: () => null }, getThemeColor: (_name, fallback) => fallback,
    appShell: { markPanelStale() {} },
    resourceStore: {
      read: async (name, opts) => { readResources.push([name, opts.key]); return { status: 'rejected', error: new Error('stop') }; },
      current: () => false,
    },
    console: { error() {} },
    registerFeatureReset() {}, registerPanel() {}, registerDataHooks() {}, registerUiActions() {},
  });
  monthlyCtx.appShell.loadPanelData = sharedRequestHelpers(monthlyCtx).loadPanelData;
  nodeVm.runInContext(readText('frontend/app-monthly-charts.js'), monthlyCtx, { filename: 'app-monthly-charts.js' });
  monthlyCtx.renderMonthlyCharts();
  await new Promise(resolve => setImmediate(resolve));
  assert.match(monthlyElements['year-select'].innerHTML, />2026</);
  assert.deepEqual(readResources, [['annual-summary', '2026'], ['year-review', '2026']], 'year review runs even when Chart.js failed to load');
});

test('SPEC-178 account action locks suppress concurrent duplicate saves and release on finish', async () => {
  const elements = nodes();
  elements['timezone-select'].value = 'Asia/Tokyo';
  let calls = 0;
  const gate = deferred();
  const context = createPage({
    document: { getElementById: id => elements[id], querySelectorAll: () => [] },
    window: new EventTarget(), CustomEvent,
    appApi: {
      API_BASE: '/api',
      apiPut: () => { calls++; return gate.promise; },
      apiGet: async () => ({}),
      apiPost: async () => ({}),
      authRequest: async () => ({ ok: true, json: async () => ({ mode: 'invite', mail_enabled: false }) }),
    },
    appStorage: { readStoredValue: () => null, writeStoredValue() {} },
    appCalendar: { localDateISO: () => '2026-12-26' },
    captureAuthSession: () => ({ account: 'aid-1', token: 'tok', name: 'alice' }),
    isCurrentAuthSession: () => true,
    translateError: value => value,
    esc: value => String(value),
    onWorkspaceModalOpen() {}, onAuthView() {}, registerFeatureReset() {}, registerDialog() {}, registerUiActions() {},
  });
  context.appForms = sharedRequestHelpers(context);
  nodeVm.runInContext(readText('frontend/app-account.js'), context, { filename: 'app-account.js' });
  const first = context.saveTimeZone();
  const second = context.saveTimeZone();
  assert.equal(calls, 1, 'second click while saving timezone is ignored');
  gate.resolve({ timezone: 'Asia/Tokyo', today: '2026-12-26' });
  await Promise.all([first, second]);
  const thirdGate = deferred();
  context.appApi.apiPut = () => { calls++; return thirdGate.promise; };
  const third = context.saveTimeZone();
  assert.equal(calls, 2, 'lock releases after first request completes');
  thirdGate.resolve({ timezone: 'Asia/Tokyo', today: '2026-12-26' });
  await third;
});

test('SPEC-178 Strava inputs unlock when reopening after successful import or mid-import close', async () => {
  const { createStravaController } = await import('../../frontend/runtime/strava-controller.mjs');
  const elements = new Proxy({}, { get: (target, id) => target[id] ||= {
    id, value: '', textContent: '', innerHTML: '', hidden: false, disabled: false, checked: false,
    style: {}, files: [],
    classList: {
      names: new Set(),
      add(name) { this.names.add(name); },
      remove(name) { this.names.delete(name); },
      contains(name) { return this.names.has(name); },
      toggle(name, on) { this[on ? 'add' : 'remove'](name); },
    },
    replaceChildren() { this.innerHTML = ''; },
    querySelectorAll: () => [],
  } });
  const uploadGates = [];
  const session = { generation: 1, token: 'tok', name: 'alice', account: 'aid-1' };
  const controller = createStravaController({
    transport: { upload: () => { const g = deferred(); uploadGates.push(g); return g.promise; } },
    session: { capture: () => session, current: value => value === session },
  });
  const context = createPage({
    document: { getElementById: id => elements[id], querySelectorAll: () => [] },
    FormData: class { append() {} },
    alert() {}, console,
    coreData: { stravaImports: [] },
    appApi: { apiGet: async () => [], apiUpload: () => {} },
    appCalendar: { localDateISO: () => '2026-12-26', appCalendarDate: () => ({ year: 2026, month: 12, day: 26 }) },
    appStorage: { readStoredValue: () => null, writeStoredValue() {} },
    appShell: { loadData: async () => {}, refreshPanels() {} },
    resourceStore: { invalidate() {} },
    refreshDateLimits() {},
    formatLocalTimestamp: value => String(value),
    esc: value => String(value),
    captureAuthSession: () => session,
    isCurrentAuthSession: value => value === session,
    registerFeatureReset() {}, registerDataHooks() {}, registerBusyCheck() {}, registerDialog() {}, registerUiActions() {},
  });
  nodeVm.runInContext(readText('frontend/app-strava.js'), context, { filename: 'app-strava.js' });
  nodeVm.runInContext('stravaController = _c;', Object.assign(context, { _c: controller }));

  const inputIds = ['strava-file', 'strava-start-date', 'strava-end-date', 'strava-include-walks'];
  const file = { name: 'activities.csv', size: 10, lastModified: 1 };

  // 1. Successful import closes modal; reopening must leave all 4 controls unlocked.
  context.openStravaModal();
  elements['strava-file'].files = [file];
  elements['strava-start-date'].value = '2026-12-01';
  elements['strava-end-date'].value = '2026-12-26';
  controller.state.preview = { gear_groups: [], manual_conflicts: [], duration_backfill_count: 1 };
  controller.state.key = context.stravaInputKey(file, '2026-12-01', '2026-12-26', false);
  const firstImport = context.importStrava();
  assert.ok(inputIds.every(id => elements[id].disabled === true), 'controls lock during import');
  uploadGates[0].resolve({ imported: 1, synced_mileage: 5 });
  await firstImport;
  context.openStravaModal();
  for (const id of inputIds) assert.equal(elements[id].disabled, false, `${id} unlocked after successful import`);

  // SPEC-193: a refused import says why in the open window and can be sent again.
  elements['strava-file'].files = [file];
  elements['strava-start-date'].value = '2026-12-01';
  elements['strava-end-date'].value = '2026-12-26';
  controller.state.preview = { gear_groups: [], manual_conflicts: [], duration_backfill_count: 1 };
  controller.state.key = context.stravaInputKey(file, '2026-12-01', '2026-12-26', false);
  const refused = context.importStrava();
  uploadGates[1].reject(new Error('匯入失敗：檔案已變更'));
  await refused;
  assert.deepEqual([elements['strava-error'].textContent, elements['strava-error'].style.display], ['匯入失敗：檔案已變更', 'block']);
  assert.equal(elements['strava-import-btn'].disabled, false);
  for (const id of inputIds) assert.equal(elements[id].disabled, false, `${id} unlocked after a refused import`);

  // 2. Closing modal mid-import and reopening must also leave all 4 controls unlocked.
  elements['strava-file'].files = [file];
  elements['strava-start-date'].value = '2026-12-01';
  elements['strava-end-date'].value = '2026-12-26';
  controller.state.preview = { gear_groups: [], manual_conflicts: [], duration_backfill_count: 1 };
  controller.state.key = context.stravaInputKey(file, '2026-12-01', '2026-12-26', false);
  const secondImport = context.importStrava();
  assert.ok(inputIds.every(id => elements[id].disabled === true));
  context.closeStravaModal();
  context.openStravaModal();
  for (const id of inputIds) assert.equal(elements[id].disabled, false, `${id} unlocked after mid-import close`);
  uploadGates[2].reject(Object.assign(new Error('aborted'), { name: 'AbortError' }));
  await secondImport;
});
