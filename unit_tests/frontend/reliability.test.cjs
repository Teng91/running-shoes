const nodeVm = require('node:vm');
const { installNamespaces, requestTracker, runContext, test, assert, fs, vm, extract, transportContext, readText, scriptSource, installApiNamespace } = require('./helpers.cjs');
const createPage = globals => installNamespaces(nodeVm.createContext(globals));

test('SPEC-019 run retry clears only its own error and keeps aggregate failures visible', async () => {
  const nodes = { 'run-load-error': { hidden: true }, 'data-load-error': { hidden: false } };
  let fail = true;
  const context = runContext({ document: { getElementById: id => nodes[id] }, console: { error() {} },
    selectedRunMonth: () => '2026-10', renderedPanels: new Map(), renderActivePanel() {},
    fetchRunPage: async () => { if (fail) throw new Error('synthetic'); return { rows: [], hasMore: false }; },
    apiGet: async () => ({ total_km: 0 }),
  });
  vm.runInContext('let runListRequestId = 0, runLoadRetryOptions;\n' + extract('loadRunsForSelectedMonth'), context);
  await context.loadRunsForSelectedMonth(); assert.equal(nodes['run-load-error'].hidden, false);
  fail = false; await context.loadRunsForSelectedMonth();
  assert.equal(nodes['run-load-error'].hidden, true); assert.equal(nodes['data-load-error'].hidden, false);
});

test('SPEC-019 storage invalidation never deletes the replacement tab credentials', () => {
  const listeners = {}, storage = { getItem: key => key === 'token' ? 'A' : 'alice' };
  const cleared = [], notices = [];
  const context = vm.createContext({ window: { addEventListener: (name, listener) => listeners[name] = listener },
    localStorage: storage, authToken: 'A', currentUser: 'alice',
    clearAuth: options => cleared.push(options), showLoginView() {}, showAuthError: text => notices.push(text),
    startAuthSession: () => false,
  });
  vm.runInContext(['canReadStorage', 'readStoredValue', 'isLocalStorageEvent', 'signOutWithNotice', 'adoptRenewedToken', 'reconcileStoredAuth', 'initializeAuthSync']
    .map(extract).join('\n'), context);
  context.initializeAuthSync();
  listeners.storage({ storageArea: storage, key: 'theme' }); assert.equal(cleared.length, 0);
  for (const key of ['token', 'username', null]) listeners.storage({ storageArea: storage, key });
  assert.equal(cleared.length, 3); assert.ok(cleared.every(options => options.persist === false));
  assert.equal(notices.length, 3);
});

test('SPEC-192 a sign-in elsewhere leaves a signed-out tab and its half-typed form alone', () => {
  const listeners = {}, storage = { getItem: key => key === 'token' ? 'B' : 'bob' };
  let ended = 0;
  const context = vm.createContext({ window: { addEventListener: (name, listener) => listeners[name] = listener },
    localStorage: storage, authToken: null, currentUser: null, authPersisted: false,
    clearAuth() { ended++; }, showLoginView() { ended++; }, showAuthError() { ended++; }, startAuthSession: () => false,
  });
  vm.runInContext(['canReadStorage', 'readStoredValue', 'isLocalStorageEvent', 'signOutWithNotice', 'adoptRenewedToken', 'reconcileStoredAuth', 'initializeAuthSync']
    .map(extract).join('\n'), context);
  context.captureAuthSession = () => ({ token: null, name: null, persisted: false });
  context.initializeAuthSync();
  for (const key of ['token', 'username', null]) listeners.storage({ storageArea: storage, key, newValue: 'B' });
  assert.equal(ended, 0);
});

function syntheticJwt(claims) {
  const part = value => Buffer.from(JSON.stringify(value)).toString('base64url');
  return `${part({ alg: 'HS256' })}.${part(claims)}.signature`;
}

// The real app-session.js with app-auth.js's renewal functions and an in-memory localStorage.
function sessionContext(token, extra = {}) {
  const stored = new Map([['token', token], ['username', 'alice']]);
  const listeners = {}, notices = [];
  const storage = { getItem: key => stored.get(key) ?? null, setItem: (key, value) => stored.set(key, value),
    removeItem: key => stored.delete(key) };
  const context = createPage({
    localStorage: storage, atob, TextDecoder, Uint8Array, DOMException,
    window: { addEventListener: (name, listener) => { listeners[name] = listener; } },
    document: { visibilityState: 'visible' }, clearAuth() {}, showLoginView() {},
    showAuthError: text => notices.push(text), ...extra,
  });
  installApiNamespace(context);
  nodeVm.runInContext(['canReadStorage', 'readStoredValue', 'writeStoredValue', 'removeStoredValue', 'isLocalStorageEvent']
    .map(extract).join('\n'), context);
  nodeVm.runInContext(readText('frontend/app-session.js'), context, { filename: 'app-session.js' });
  nodeVm.runInContext(['signOutWithNotice', 'adoptRenewedToken', 'reconcileStoredAuth', 'initializeAuthSync', 'renewSessionIfDue']
    .map(extract).join('\n') + `
    const SESSION_RENEW_REMAINING_MS = 3.5 * 24 * 60 * 60 * 1000;
    const SESSION_RENEW_INTERVAL_MS = 60 * 60 * 1000;
    let lastSessionRenewal = -Infinity;`, context);
  return { context, stored, storage, listeners, notices };
}

test('SPEC-143 a renewed token of the same account continues the session in this and other tabs', async () => {
  const day = 24 * 60 * 60 * 1000, now = Date.UTC(2026, 10, 28);
  const first = syntheticJwt({ sub: 'alice', aid: 'acct-1', exp: (now + 2 * day) / 1000 });
  const renewed = syntheticJwt({ sub: 'alice', aid: 'acct-1', exp: (now + 7 * day) / 1000 });
  const requests = [];
  const { context, stored, storage, listeners, notices } = sessionContext(first, {
    apiPost: async (url, body) => { requests.push([url, body]); return { access_token: renewed }; },
  });
  const before = context.captureAuthSession();
  assert.equal(before.expiresAt, now + 2 * day);
  assert.equal(await context.renewSessionIfDue(now), true);
  assert.equal(JSON.stringify(requests), '[["/auth/refresh",{}]]');
  assert.equal(stored.get('token'), renewed);
  assert.equal(context.isCurrentAuthSession(before), true, 'work captured before the renewal still owns the screen');
  assert.equal(await context.renewSessionIfDue(now + 1000), false, 'a fresh token is not renewed again');
  assert.equal(requests.length, 1);

  // Another tab renewed the same account: adopt its token without signing out.
  context.initializeAuthSync();
  const later = syntheticJwt({ sub: 'alice', aid: 'acct-1', exp: (now + 8 * day) / 1000 });
  listeners.storage({ storageArea: storage, key: 'token', newValue: later });
  assert.equal(nodeVm.runInContext('authToken', context), later);
  assert.equal(notices.length, 0);
  // Another account under the same name (deleted and registered again) is never adopted.
  listeners.storage({ storageArea: storage, key: 'token',
    newValue: syntheticJwt({ sub: 'alice', aid: 'acct-2', exp: (now + 9 * day) / 1000 }) });
  assert.equal(notices.length, 1);
});

test('SPEC-143 renewal waits until half the token has passed and retries at most hourly', async () => {
  const day = 24 * 60 * 60 * 1000, now = Date.UTC(2026, 10, 28);
  let calls = 0;
  const fresh = syntheticJwt({ sub: 'alice', aid: 'acct-1', exp: (now + 6 * day) / 1000 });
  const { context } = sessionContext(fresh, { apiPost: async () => { calls++; throw new TypeError('offline'); } });
  assert.equal(await context.renewSessionIfDue(now), false);
  assert.equal(calls, 0, 'six days left: no request');
  assert.equal(await context.renewSessionIfDue(now + 3 * day), false);
  assert.equal(calls, 1, 'past half: one attempt, which failed offline');
  assert.equal(await context.renewSessionIfDue(now + 3 * day + 1000), false);
  assert.equal(calls, 1, 'no second attempt within the hour');
  assert.equal(await context.renewSessionIfDue(now + 3 * day + 60 * 60 * 1000), false);
  assert.equal(calls, 2);
  const other = sessionContext(syntheticJwt({ sub: 'bob', aid: 'acct-9', exp: (now + day) / 1000 }), {
    apiPost: async () => ({ access_token: syntheticJwt({ sub: 'bob', aid: 'acct-10', exp: (now + 7 * day) / 1000 }) }),
  });
  assert.equal(await other.context.renewSessionIfDue(now), false, 'a token of another account is refused');
  assert.equal(other.stored.get('token').length > 0, true);
});

test('SPEC-087 a browser that blocks site storage still starts and keeps the login in memory', () => {
  const context = createPage({ document: { getElementById: () => null, querySelectorAll: () => [] }, window: new EventTarget() });
  nodeVm.runInContext(`Object.defineProperty(globalThis, 'localStorage', {
    get() { throw new Error('SecurityError: site data is blocked'); } })`, context);
  for (const file of ['app-lifecycle.js', 'app-state.js', 'app-session.js', 'app-auth.js']) {
    nodeVm.runInContext(readText('frontend/' + file), context, { filename: file });
  }
  nodeVm.runInContext('featureLifecycle = { reset() {} }', context);
  const state = names => nodeVm.runInContext(`JSON.stringify([${names}])`, context);
  assert.equal(state("authToken, currentUser, appStorage.readStoredValue('theme')"), '[null,null,null]');
  context.setAuth('synthetic-token', 'synthetic-user');
  assert.equal(state('authToken, currentUser'), '["synthetic-token","synthetic-user"]', 'the login lives in memory');
  context.clearAuth();
  assert.equal(nodeVm.runInContext('authToken', context), null);
  for (const line of scriptSource.split('\n')) {
    if (line.includes('localStorage') && !line.trim().startsWith('//')) {
      assert.match(line, /try \{/, `every localStorage access is guarded: ${line.trim()}`);
    }
  }
});

test('SPEC-019 JSON deadline bounds both stalled headers and stalled response bodies', async () => {
  for (const phase of ['headers', 'body']) {
    const context = transportContext(); let calls = 0;
    context.fetch = async () => { calls++; return phase === 'headers' ? new Promise(() => {}) : {
      ok: true, status: 200, json: () => new Promise(() => {}),
    }; };
    await assert.rejects(context.apiGet('/test', { timeoutMs: 5 }), { name: 'TimeoutError' });
    assert.equal(calls, 2, 'GET makes at most one retry');
    assert.equal(vm.runInContext('activeHttpRequests.size', context), 0);
  }
});

test('SPEC-019 transient GETs retry once but writes and 401 never retry', async () => {
  const context = transportContext(); let calls = 0;
  context.fetch = async () => {
    calls++; return calls === 1 ? { ok: false, status: 503, json: async () => ({}) }
      : { ok: true, status: 200, json: async () => ({ recovered: true }) };
  };
  assert.equal((await context.apiGet('/test')).recovered, true); assert.equal(calls, 2);
  calls = 0;
  context.fetch = async () => { calls++; throw new TypeError('synthetic offline'); };
  await assert.rejects(context.apiPost('/runs', {}, { idempotencyKey: 'operation-0000001' }), /無法連線到伺服器/);
  assert.equal(calls, 1);
  calls = 0; context.fetch = async () => { calls++; return { status: 401 }; };
  await assert.rejects(context.apiGet('/test'), /登入已過期/); assert.equal(calls, 1);
});

test('SPEC-173 a connection that fails is explained in Chinese on sign-in and on every other request', async () => {
  const context = transportContext(); let calls = 0;
  const failures = [new TypeError('Failed to fetch'), new TypeError('Load failed')];
  const message = '無法連線到伺服器，請檢查網路後重試。';
  for (const failure of failures) {
    context.fetch = async () => { calls++; throw failure; };
    // It stays a TypeError with its cause: a GET is still retried once, and streams recognise it.
    for (const send of [() => context.authRequest('/api/auth/login', {}), () => context.apiGet('/test'), () => context.authenticatedFetch('/x')]) {
      await assert.rejects(send(), error => error.name === 'TypeError' && error.message === message && error.cause === failure);
    }
  }
  assert.equal(calls, 8, 'one sign-in, two GET attempts and one stream for each browser');
  // Any other failure, such as a cancelled request, passes through unchanged.
  context.fetch = async () => { throw new DOMException('stopped', 'AbortError'); };
  await assert.rejects(context.authRequest('/api/auth/login', {}), { name: 'AbortError', message: 'stopped' });
});

test('SPEC-019 request cancellation does not retry and SSE remains outside the JSON deadline', async () => {
  const context = transportContext(); const controller = new AbortController(); let calls = 0;
  context.fetch = async () => { calls++; return new Promise(() => {}); };
  const pending = context.apiGet('/test', { signal: controller.signal }); controller.abort();
  await assert.rejects(pending, { name: 'AbortError' }); assert.equal(calls, 1);
  context.fetch = async () => ({ ok: true, status: 200 });
  await context.authenticatedFetch('/agent/chat/stream');
  assert.equal(vm.runInContext('activeHttpRequests.size', context), 0);
});

// The real transport with the export, report and startup scripts. Timers are held, so a test fires a
// deadline itself; every response sends its headers and then leaves its body unread until cancelled.
function stalledBodyContext(status = 200) {
  const nodes = new Proxy({}, { get: (rows, id) => rows[id] ||= { value: '2026-11', checked: true, disabled: false, textContent: '', style: {}, dataset: {},
    replaceChildren() {}, classList: { add() {}, remove() {}, toggle() {}, contains: () => false } } });
  const state = { nodes, timers: new Map(), signals: [], reading: 0, downloads: 0, resets: {}, busy: null, dialogButton: { disabled: false, textContent: '匯出' } };
  let nextTimer = 0;
  const context = transportContext({ URLSearchParams, console: { error() {}, warn() {} },
    setTimeout: (callback, delay) => { state.timers.set(++nextTimer, { callback, delay }); return nextTimer; },
    clearTimeout: id => state.timers.delete(id),
    registerFeatureReset: (name, reset) => { state.resets[name] = reset; }, registerBusyCheck: check => { state.busy ||= check; },
    registerDialog() {}, registerUiActions() {}, registerPanel() {}, registerDataHooks() {},
    appCalendar: { localDateISO: () => '2026-12-27', appCalendarDate: () => ({ year: 2026, month: 12 }), isChosenMonth: () => true },
    document: { getElementById: id => nodes[id], querySelector: () => state.dialogButton, body: { appendChild() {} },
      createElement: () => ({ click() { state.downloads++; }, remove() {} }) },
    resetAppLayout() {}, refreshDateLimits() {}, hideAppBoot() {}, showLoginView() {},
    showAppView: options => { state.shown = options; }, appShell: { loadData: async () => { state.loaded = true; } },
  });
  context.fetch = async (_url, { signal }) => {
    state.signals.push(signal);
    const body = () => { state.reading++; return new Promise((_, reject) => signal.addEventListener('abort', () => reject(signal.reason))); };
    return { ok: status < 400, status, headers: { get: () => null }, json: body, blob: body };
  };
  for (const file of ['app-exports.js', 'app-reports.js']) nodeVm.runInContext(readText('frontend/' + file), context, { filename: file });
  nodeVm.runInContext(extract('init') + '\n' + extract('previousMonthValue'), context);
  state.untilReading = async () => {
    for (let turns = 0; !state.reading; turns++) {
      assert.ok(turns < 1000, 'the request never started reading its body');
      await new Promise(setImmediate);
    }
  };
  state.expire = () => { for (const { callback } of [...state.timers.values()]) callback(); };
  return { context, state };
}

test('TENG-80 a body that stalls after its headers ends at the deadline and frees the screen', async () => {
  const cases = [
    ['shoe export', 90_000, context => context.doExport(), ({ nodes, dialogButton }) => {
      assert.match(nodes['export-error'].textContent, /匯出失敗：連線逾時/);
      assert.deepEqual([dialogButton.disabled, dialogButton.textContent], [false, '匯出']);
    }],
    ['account backup', 90_000, context => context.exportAccountData(true), ({ nodes }) => {
      assert.match(nodes['workspace-export-status'].textContent, /連線逾時/);
      assert.deepEqual([nodes['workspace-export'].disabled, nodes['workspace-export'].textContent], [false, '下載目前帳號資料 JSON']);
    }],
    ['saved report', 20_000, context => context.loadSavedReport(), ({ nodes }) => {
      assert.equal(nodes['report-content'].textContent, '尚未選擇報告。');
      assert.match(nodes['report-status'].textContent, /連線失敗/);
    }],
    ['report history', 20_000, context => context.loadReportHistory(), () => {}],
    ['startup check', 20_000, context => context.init(), ({ shown, loaded }) => {
      assert.equal(shown.me, undefined, 'the session is kept without a verified account');
      assert.equal(loaded, true);
    }],
  ];
  for (const [name, deadline, run, check] of cases) {
    const { context, state } = stalledBodyContext();
    const pending = run(context);
    await state.untilReading();
    assert.deepEqual([...state.timers.values()].map(timer => timer.delay), [deadline], name);
    assert.equal(state.busy(), true, `${name}: an automatic update waits for the body`);
    state.expire(); await pending;
    assert.equal(state.signals[0].aborted, true, name);
    assert.equal(state.busy(), false, name);
    assert.equal(state.downloads, 0, name);
    check(state);
  }
});

test('TENG-80 an error response whose body stalls also ends at the deadline', async () => {
  for (const run of [context => context.doExport(), context => context.exportAccountData(false)]) {
    const { context, state } = stalledBodyContext(500);
    const pending = run(context);
    await state.untilReading(); assert.equal(state.busy(), true);
    state.expire(); await pending;
    assert.match(state.nodes['export-error'].textContent, /連線逾時/);
  }
});

test('TENG-80 signing out cancels a download that is still arriving', async () => {
  for (const run of [context => context.doExport(), context => context.exportAccountData(true)]) {
    const { context, state } = stalledBodyContext();
    const pending = run(context);
    await state.untilReading();
    context.clearAuth(); for (const reset of Object.values(state.resets)) reset();
    assert.equal(state.signals[0].aborted, true);
    await pending;
    assert.equal(state.busy(), false); assert.equal(state.downloads, 0);
    assert.equal(state.nodes['export-error'].textContent + state.nodes['workspace-export-status'].textContent, '');
    assert.equal(state.nodes['workspace-export'].disabled || state.dialogButton.disabled, false);
  }
});

test('SPEC-019 creation retries retain a key, but changed input or success starts a new operation', async () => {
  const nodes = { 'run-date': { value: '2026-01-05' }, 'run-km': { value: '5' }, 'run-duration': { value: '' }, 'run-shoe': { value: '1' },
    'run-activity': { value: 'road' }, 'run-error': {}, 'run-month': {}, 'add-run-btn': {} };
  const keys = []; let fail = true;
  const context = runContext({ document: { getElementById: id => nodes[id] },
    localDateISO: () => '2026-10-22', refreshDateLimits() {},
    captureAuthSession: () => ({}), isCurrentAuthSession: () => true, loadData: async () => {},
    apiPost: async (_, body, options) => { keys.push(options.idempotencyKey); if (fail) throw new Error('lost response'); },
  });
  vm.runInContext(extract('addRun'), context);
  await context.addRun(); await context.addRun(); assert.equal(keys[0], keys[1]);
  nodes['run-km'].value = '6'; await context.addRun(); assert.notEqual(keys[1], keys[2]);
  fail = false; await context.addRun(); assert.equal(keys[2], keys[3]);
  nodes['run-km'].value = '6'; await context.addRun(); assert.notEqual(keys[3], keys[4]);
});

test('SPEC-019 annual charts use one summary request rather than downloading individual runs', async () => {
  const nodes = { 'year-select': { value: '2026' }, 'chart-shoe-stacked': {} }; const calls = [];
  const context = runContext({ document: { getElementById: id => nodes[id], querySelector: () => ({ dataset: { panel: 'monthly' } }) },
    apiGet: async url => { calls.push(url); return { shoes: [{ shoe_id: 99, monthly_km: [5, ...Array(11).fill(0)] }] }; },
    chartInstances: {}, shoes: [], retiredShoes: [], yearlyRunsCache: new Map(), renderedPanels: new Map(),
    shoeStackedRequests: requestTracker(), getThemeColor: () => '#000', brandColor: () => '#000', shoeColor: () => '#000',
    Chart: function(_, config) { this.config = config; this.destroy = () => {}; },
  });
  vm.runInContext(extract('renderShoeStackedChart'), context);
  await context.renderShoeStackedChart(); await context.renderShoeStackedChart();
  assert.deepEqual(calls, ['/runs/year-summary?year=2026']);
  assert.match(context.chartInstances.shoeStacked.config.data.datasets[0].label, /^鞋款已刪除$/);
});
