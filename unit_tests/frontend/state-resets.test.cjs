// SPEC-161: signing out or switching accounts in one tab leaves nothing of the previous account on
// screen, and a click after midnight never swallows the redraw of date-based results.
const nodeVm = require('node:vm');
const { test, assert, extract, featureRegistrations, readText } = require('./helpers.cjs');

function nodes() {
  return new Proxy({}, { get: (target, id) => target[id] ||= {
    id, value: '', textContent: '', hidden: false, disabled: false, children: ['stale'],
    classList: { removed: [], remove(name) { this.removed.push(name); } },
    replaceChildren() { this.children = []; this.textContent = ''; },
    setAttribute(name, value) { this[name] = value; },
  } });
}

// Runs the named scripts' registerFeatureReset statements with the given helpers, then every reset.
function runResets(names, helpers = {}, prelude = '') {
  const elements = nodes(), resets = new Map();
  const context = nodeVm.createContext({
    document: { getElementById: id => elements[id] },
    registerFeatureReset: (name, reset) => resets.set(name, reset),
    racePrepRequestId: 0, personalBestsRequestId: 0, trendsRequestId: 0, weeklyWindowEnd: 'x', weeklyWindowYear: 1,
    weeklyWindow: {}, yearReviewRequestId: 0, shoeTimelineRequestId: 0, distanceMixRequestId: 0, emailRequestId: 0,
    invitesRequestId: 0, deleteAccountOp: 0, deleteAccountActiveOp: 0, logoutEverywhereOp: 0, logoutEverywhereActiveOp: 0,
    changePasswordOp: 0, changePasswordActiveOp: 0, cancelResetPassword() {},
    exportRequestId: 0, exportPendingSession: null, accountBackupRequestId: 0, accountBackupPendingSession: null,
    workspaceQueueRenderId: 0,
    ...helpers,
  });
  const pattern = new RegExp(`^registerFeatureReset\\('(?:${names.join('|')})'`, 'gm');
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
  for (const name of ['racePrepRequestId', 'personalBestsRequestId', 'trendsRequestId', 'yearReviewRequestId',
    'shoeTimelineRequestId', 'distanceMixRequestId']) assert.equal(context[name], 1, name);
});

test('SPEC-161 account settings drop the typed email, its code and every status line', () => {
  const { elements, context } = runResets(['account-settings']);
  for (const id of ['email-address', 'email-code']) assert.equal(elements[id].value, '', id);
  for (const id of ['email-status', 'email-current', 'password-status', 'logout-all-status', 'delete-account-status', 'timezone-status']) {
    assert.equal(elements[id].textContent, '', id);
  }
  assert.equal(elements['email-remove'].hidden, true);
  assert.equal(context.emailRequestId, 1, 'a pending email lookup of the previous account is ignored');
});

test('SPEC-161 a sign-out closes the export dialog and clears its error', () => {
  const { elements } = runResets(['account-export'], {}, extract('closeExportModal'));
  assert.deepEqual(elements['export-modal'].classList.removed, ['active']);
  assert.equal(elements['export-error'].textContent, '');
});

// SPEC-160: the next account can never see, or save, the previous account's race or admin codes.
test('SPEC-160 a sign-out closes the race goal form and empties its fields', () => {
  const elements = new Proxy({}, { get: (target, id) => target[id] ||= {
    id, value: 'previous', textContent: 'previous', hidden: false, setAttribute(name, value) { this[name] = value; } } });
  const resets = new Map();
  const context = nodeVm.createContext({ document: { getElementById: id => elements[id] },
    registerFeatureReset: (name, reset) => resets.set(name, reset), raceGoalOp: 0, raceGoalActiveOp: 1, raceFormVersion: 2, raceGoal: { race_name: 'A' } });
  nodeVm.runInContext(`${extract('raceFormValues')}\n${extract('setRaceSettingsOpen')}\n`
    + featureRegistrations(/^registerFeatureReset\('race-goal-form'/gm), context);
  resets.get('race-goal-form')();
  assert.equal(elements['race-settings'].hidden, true, 'the form is closed, so prepareRaceForm fills it again');
  assert.equal(elements['race-edit-toggle'].hidden, false);
  for (const id of ['race-name', 'race-date', 'race-target', 'race-ref-distance', 'race-ref-time', 'race-ref-temp', 'race-plan-weeks']) {
    assert.equal(elements[id].value, '', id);
  }
  assert.equal(elements['race-distance'].value, '21.0975', 'the default distance');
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
  const context = nodeVm.createContext({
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
    structuredClone,
    controller,
  });
  nodeVm.runInContext(readText('frontend/app-workspace.js'), context, { filename: 'app-workspace.js' });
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
  const context = nodeVm.createContext({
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
    const context = nodeVm.createContext({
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
    value: id === 'export-format' ? 'csv' : 'active', disabled: false, checked: true, textContent: '',
    classList: { add() {}, remove() {} },
  } });
  const btn = { disabled: false, textContent: '匯出' };
  let session = { generation: 1 }, calls = 0;
  const gate = deferred();
  const context = nodeVm.createContext({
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
  const context = nodeVm.createContext({
    document: { getElementById: id => elements[id], querySelector: () => ({ dataset: { panel: 'shoes' } }) },
    coreData: { spendingSummary: null, monthlySpending: [], shoes: [], retiredShoes: [] },
    appApi: { apiGet: async () => { throw new Error('offline'); } },
    appCharts: { dropCharts: (...keys) => dropped.push(...keys) },
    appShell: { markPanelStale: panel => stale.push(panel) },
    applyCoreResource() {},
    captureAuthSession: () => ({ generation: 1 }),
    isCurrentAuthSession: () => true,
    registerFeatureReset() {}, registerPanel() {}, registerResourceCache() {}, registerUiActions() {},
    esc: text => String(text),
  });
  nodeVm.runInContext(readText('frontend/app-spending.js'), context, { filename: 'app-spending.js' });
  context.renderSpendingCharts();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(dropped, ['spending', 'spendingYearly']);
  assert.deepEqual(elements['spending-table'].children, []);
  assert.deepEqual(stale, ['shoes']);
});

test('SPEC-175 beginInlineEdit cancels a preexisting editor on the same table', () => {
  const cancelled = [];
  const context = nodeVm.createContext({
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
  const context = nodeVm.createContext({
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
  nodeVm.runInContext(readText('frontend/app-pace-charts.js'), context, { filename: 'app-pace-charts.js' });
  await context.renderPaceAnalysis();
  assert.deepEqual(stale, ['monthly']);
});
