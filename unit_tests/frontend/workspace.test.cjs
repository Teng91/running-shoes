const { test, assert, transportContext, vm, fs, path, featureRegistrations, extract } = require('./helpers.cjs');
const deferred = () => { let resolve; const promise = new Promise(r => { resolve = r; }); return { promise, resolve }; };
async function bindRestoreController(context) {
  const { createAccountRestoreController } = await import('../../frontend/runtime/account-restore-controller.mjs');
  context.resourceStore ||= { hasErrors: () => false };
  context.injectedRestore = createAccountRestoreController({
    session: { capture: context.captureAuthSession, current: context.isCurrentAuthSession },
    newKey: context.newOperationKey || (() => 'synthetic-restore-operation'),
    transport: { preview: (raw, mode) => context.jsonRequest('/account-restore/preview?mode=' + mode, { body: raw }),
      apply: (token, operationId) => context.apiPost('/account-restore/apply', { token }, { idempotencyKey: operationId }),
      refresh: () => context.refreshAccountRestoreData(),
      discard: token => context.apiDelete?.('/account-restore/preview/' + token) || Promise.resolve() },
  });
  vm.runInContext('accountRestore = injectedRestore;', context);
  return context.injectedRestore;
}
// SPEC-133: downloads revoke their blob URL later; tests record the delay instead of waiting.
const revoked = [], delayed = [];
function memoryStore() {
  const rows = new Map(); let tail = Promise.resolve(), fail = false;
  function write(fn) {
    const next = tail.then(() => { if (fail) throw Error('quota'); return fn(); });
    tail = next.catch(() => {}); return next;
  }
  const serial = key => JSON.stringify(key);
  return {
    rows, setFailure: value => { fail = value; },
    async list(account, kind) { await tail; return structuredClone([...rows.values()].filter(row => row.key[0] === account && (!kind || row.key[1] === kind))); },
    update(key, change) { return write(() => { const value = change(structuredClone(rows.get(serial(key)))); if (value) rows.set(serial(key), structuredClone(value)); else rows.delete(serial(key)); return structuredClone(value); }); },
    enqueue(key, change, draftId) { return write(() => {
      const value = change(structuredClone(rows.get(serial(key))));
      const draftKey = serial([key[0], 'drafts', 'forms']), draft = structuredClone(rows.get(draftKey));
      if (draftId) {
        const record = draft || { key: [key[0], 'drafts', 'forms'], value: { forms: {} } };
        record.value.consumedRunDraftId = draftId;
        if (record.value.runDraftId === draftId) delete record.value.forms.run;
        rows.set(draftKey, record);
      }
      rows.set(serial(key), structuredClone(value)); return structuredClone(value);
    }); },
    move(key, change) { return write(() => { const value = change(structuredClone(rows.get(serial(key)))); rows.set(serial(value.key), structuredClone(value)); rows.delete(serial(key)); return value; }); },
    adopt(account, isLegacy) { return write(() => {
      const own = new Set([...rows.values()].filter(row => row.key[0] === account).map(row => serial(row.key.slice(1))));
      for (const row of [...rows.values()]) {
        if (row.key[0] === account || !isLegacy(row.key[0])) continue;
        if (!own.has(serial(row.key.slice(1)))) { rows.set(serial([account, ...row.key.slice(1)]), { ...row, key: [account, ...row.key.slice(1)] }); own.add(serial(row.key.slice(1))); }
        rows.delete(serial(row.key));
      }
    }); },
    clear(account, validate) { return write(() => { const own = [...rows.values()].filter(row => row.key[0] === account); validate?.(own); own.forEach(row => rows.delete(serial(row.key))); }); },
  };
}
async function setup(storage = memoryStore(), send = async () => {}) {
  const { createWorkspaceController } = await import('../../frontend/runtime/workspace-controller.mjs');
  let session = { valid: true }, now = 1000, next = 0;
  return { storage, setTime: value => { now = value; }, session: () => session,
    switch: () => { session.valid = false; session = { valid: true }; },
    create: () => createWorkspaceController({ storage, send, session: { capture: () => session, current: value => value.valid },
      clock: () => now, newKey: () => 'operation-synthetic-' + (++next) }),
  };
}

test('SPEC-027 drafts and cached resources stay within their account', async () => {
  const fixture = await setup(), controller = fixture.create();
  await controller.attach('A');
  await controller.save('drafts', 'forms', { forms: { run: { km: '180' } }, editors: { 'run:1': { base: { id: 1, version: 3 } } } });
  await controller.save('resource', 'shoes', [{ id: 7 }]);
  controller.detach(); fixture.switch(); await controller.attach('B');
  assert.deepEqual(await controller.read('drafts'), []);
  await controller.save('drafts', 'forms', { km: '5' });
  controller.detach(); fixture.switch();
  const reopened = fixture.create(); const saved = await reopened.attach('A');
  assert.equal(saved.find(row => row.key[1] === 'drafts').value.editors['run:1'].base.version, 3);
  assert.equal(saved.find(row => row.key[1] === 'resource').value[0].id, 7);
  assert.doesNotMatch(JSON.stringify([...fixture.storage.rows.values()]), /token|session/);
});

test('SPEC-027 durable queue survives lost responses and competing consumers', async () => {
  const committed = new Set(); let calls = 0, lose = true;
  const fixture = await setup(undefined, async operation => {
    calls++; committed.add(operation.operation_id);
    if (lose) { lose = false; throw Error('lost response'); }
  });
  const first = fixture.create(); await first.attach('A');
  await first.enqueue({ date: '2026-01-01', km: 5, shoe_id: 1 }, 'durable-operation-0001');
  await first.flush(); assert.equal((await first.read('queue')).length, 1);
  first.detach();
  const reopened = fixture.create(), otherTab = fixture.create();
  await reopened.attach('A'); await otherTab.attach('A');
  await Promise.all([reopened.flush(), otherTab.flush()]);
  assert.equal(calls, 2); assert.equal(committed.size, 1); assert.deepEqual(await reopened.read('queue'), []);
});

test('SPEC-027 leases prevent parallel consumers and recover after a crash', async () => {
  const gate = deferred(); let sends = 0;
  const fixture = await setup(undefined, async () => { sends++; await gate.promise; });
  const first = fixture.create(), second = fixture.create(); await first.attach('A'); await second.attach('A');
  await first.enqueue({ km: 5, shoe_id: 1 }, 'durable-operation-0001');
  const syncing = first.flush(); await new Promise(resolve => setImmediate(resolve));
  await second.flush(); assert.equal(sends, 1);
  await assert.rejects(second.remove('durable-operation-0001'), /正在同步/);
  await assert.rejects(second.clear(), /正在同步/);
  gate.resolve(); await syncing;
  await first.enqueue({ km: 8, shoe_id: 1 }, 'durable-operation-0002');
  await fixture.storage.update(['A', 'queue', 'durable-operation-0002'], row => ({ ...row, lease: 'dead-tab', leaseUntil: 121000 }));
  await second.flush(); assert.equal(sends, 1);
  fixture.setTime(121001); await second.flush(); assert.equal(sends, 2);
});

test('a session that ends while the lease is written gives the lease back', async () => {
  const storage = memoryStore(); let sends = 0, switchOnClaim = null;
  const update = storage.update.bind(storage);
  storage.update = (key, change) => update(key, current => {
    const value = change(current);
    if (switchOnClaim && value?.lease && !current?.lease) { switchOnClaim(); switchOnClaim = null; }
    return value;
  });
  const fixture = await setup(storage, async () => { sends++; });
  const first = fixture.create(); await first.attach('A');
  await first.enqueue({ km: 5, shoe_id: 1 }, 'durable-operation-0001');
  switchOnClaim = () => fixture.switch();
  await first.flush();
  assert.equal(sends, 0);
  const [row] = [...storage.rows.values()].filter(item => item.key[1] === 'queue');
  assert.equal(row.leaseUntil, 0, 'no 120-second lease is left behind');
  const again = fixture.create(); await again.attach('A');
  await again.flush(); assert.equal(sends, 1, 'the next sign-in sends the run at once');
});

test('TENG-8 a flush requested mid-flush also sends runs queued after the first scan', async () => {
  const sent = [], gate = deferred();
  const fixture = await setup(memoryStore(), async operation => {
    sent.push(operation.operation_id);
    if (operation.operation_id === 'op-1') await gate.promise;
  });
  const controller = fixture.create(); await controller.attach('A');
  await controller.enqueue({ date: '2026-10-20', km: 1 }, 'op-1');
  const background = controller.flush(); await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(sent, ['op-1']);
  await controller.enqueue({ date: '2026-10-21', km: 2 }, 'op-2');
  const submit = controller.flush();
  gate.resolve();
  const [first, second] = await Promise.all([background, submit]);
  assert.deepEqual(sent, ['op-1', 'op-2']);
  assert.deepEqual(await controller.read('queue'), []);
  assert.equal(first.synced, 2); assert.equal(second.synced, 2);
});

test('TENG-8 a retryable failure ends the flush instead of rescanning', async () => {
  const sent = [], gate = deferred();
  const fixture = await setup(memoryStore(), async operation => {
    sent.push(operation.operation_id); await gate.promise; throw Object.assign(Error('offline'), { status: 503 });
  });
  const controller = fixture.create(); await controller.attach('A');
  await controller.enqueue({ date: '2026-10-20', km: 1 }, 'op-1');
  const background = controller.flush(); await new Promise(resolve => setImmediate(resolve));
  const again = controller.flush(); gate.resolve();
  await Promise.all([background, again]);
  assert.deepEqual(sent, ['op-1']);
  assert.equal((await controller.read('queue'))[0].status, 'pending');
});

test('SPEC-027 missing shoes block until explicit reassignment with a fresh identity', async () => {
  const sent = []; let missing = true;
  const fixture = await setup(undefined, async operation => { sent.push(operation); if (missing) throw Object.assign(Error('Shoe deleted'), { status: 404 }); });
  const controller = fixture.create(); await controller.attach('A');
  await controller.enqueue({ date: '2026-01-01', km: 5, shoe_id: 1 }, 'durable-operation-0001');
  await controller.flush(); await controller.flush(); assert.equal(sent.length, 1);
  assert.equal((await controller.read('queue'))[0].status, 'blocked');
  await controller.resolve('durable-operation-0001', 2); missing = false;
  await controller.flush(); assert.equal(sent[1].payload.shoe_id, 2); assert.equal(sent[1].payload.km, 5);
  assert.notEqual(sent[0].operation_id, sent[1].operation_id);
});

test('SPEC-027 expired auth pauses without dropping or crossing account queues', async () => {
  const sent = [];
  const fixture = await setup(undefined, async operation => { sent.push(operation); throw Object.assign(Error('expired'), { status: 401 }); });
  const controller = fixture.create(); await controller.attach('A'); await controller.enqueue({ km: 5 }, 'durable-operation-0001');
  await controller.flush(); assert.equal((await controller.read('queue'))[0].status, 'pending');
  fixture.switch(); controller.detach(); await controller.attach('B'); await controller.flush();
  assert.equal(sent.length, 1); assert.deepEqual(await controller.read('queue'), []);
  fixture.switch(); controller.detach(); await controller.attach('A'); assert.equal((await controller.read('queue')).length, 1);
});

test('SPEC-027 failed persistence cannot acknowledge an offline submission', async () => {
  const fixture = await setup(), controller = fixture.create(); await controller.attach('A');
  fixture.storage.setFailure(true);
  await assert.rejects(controller.enqueue({ km: 5 }), /quota/);
  await assert.rejects(controller.save('drafts', 'forms', { km: '180' }), /quota/);
  fixture.storage.setFailure(false); assert.deepEqual(await controller.read('queue'), []);
});

test('SPEC-027 a stale queued read cannot dispatch under the next account', async () => {
  let calls = 0; const fixture = await setup(undefined, async () => { calls++; });
  const controller = fixture.create(); await controller.attach('A'); await controller.enqueue({ km: 5 });
  const syncing = controller.flush(); fixture.switch(); controller.detach(); await controller.attach('B'); await syncing;
  assert.equal(calls, 0); assert.equal((await fixture.storage.list('A', 'queue')).length, 1);
});

test('SPEC-027 explicit operation keys keep identical intentional runs distinct', async () => {
  const sent = [];
  const fixture = await setup(undefined, async value => sent.push(value));
  const controller = fixture.create(); await controller.attach('A');
  await controller.enqueue({ km: 5 }, 'durable-operation-0001'); await controller.enqueue({ km: 5 }, 'durable-operation-0002');
  await controller.flush(); assert.equal(sent.length, 2); assert.notEqual(sent[0].operation_id, sent[1].operation_id);
});

module.exports = { memoryStore };

test('SPEC-027 transport preserves distinct supplied identities after an ambiguous response', async () => {
  const context = transportContext(), keys = []; let fail = true;
  context.fetch = async (_, options) => {
    keys.push(options.headers['Idempotency-Key']);
    if (fail) throw Error('lost response');
    return { ok: true, json: async () => ({ ok: true }) };
  };
  await assert.rejects(context.apiPost('/runs', { km: 5 }, { idempotencyKey: 'operation-distinct-1' }));
  fail = false;
  await context.apiPost('/runs', { km: 5 }, { idempotencyKey: 'operation-distinct-2' });
  await context.apiPost('/runs', { km: 5 }, { idempotencyKey: 'operation-distinct-1' });
  assert.deepEqual(keys, ['operation-distinct-1', 'operation-distinct-2', 'operation-distinct-1']);
});


test('SPEC-027 queue acceptance consumes only its draft atomically before a crash', async () => {
  const fixture = await setup(), controller = fixture.create(); await controller.attach('A');
  await controller.save('drafts', 'forms', { runDraftId: 'draft-1', forms: { run: { km: '5' }, monthly: { km: '180' } } });
  await controller.enqueue({ km: 5 }, 'durable-operation-0001', 'draft-1');
  await controller.save('drafts', 'forms', { runDraftId: 'draft-1', forms: { run: { km: '5' }, monthly: { km: '180' } } }); // late pagehide snapshot
  const reopened = fixture.create(), records = await reopened.attach('A');
  assert.equal(records.find(row => row.key[1] === 'drafts').value.forms.run, undefined);
  assert.equal(records.find(row => row.key[1] === 'drafts').value.forms.monthly.km, '180');
  await controller.save('drafts', 'forms', { runDraftId: 'draft-2', forms: { run: { km: '5' } } });
  await controller.enqueue({ km: 5 }, 'durable-operation-0001', 'draft-1');
  assert.equal((await controller.read('drafts'))[0].value.forms.run.km, '5', 'new identical input is a new draft');
});


test('SPEC-027 restore windows reject repreview during apply and stale completion', async () => {
  const gate = deferred(); let loads = 0;
  const elements = new Proxy({}, { get: (rows, id) => rows[id] ||= { disabled: false, value: '', textContent: '' } });
  const context = vm.createContext({ document: { getElementById: id => elements[id] },
    captureAuthSession: () => ({}), isCurrentAuthSession: () => true,
    registerFeatureReset() {}, apiPost: () => gate.promise,
    loadData: async () => { loads++; }, loadWorkspaceHistory() {}, refreshPanels() {},
  });
  vm.runInContext(fs.readFileSync('frontend/app-account-restore.js', 'utf8'), context);
  await bindRestoreController(context);
  vm.runInContext("accountRestore.state.preview = { token: 'first' }; accountRestore.state.operationId = 'restore-operation-first';", context);
  const pending = context.applyAccountRestore();
  await context.previewAccountRestore();
  assert.equal(vm.runInContext('accountRestore.state.revision', context), 0, 'pending apply owns its preview');
  context.resetAccountRestore();
  vm.runInContext("accountRestore.state.preview = { token: 'second' };", context);
  elements['restore-preview'].textContent = 'new preview';
  gate.resolve({ ok: true }); await pending;
  assert.equal(elements['restore-preview'].textContent, 'new preview');
  assert.equal(vm.runInContext('accountRestore.state.preview.token', context), 'second');
  assert.equal(vm.runInContext('accountRestore.state.pending', context), false);
  assert.equal(loads, 1, 'committed old operation still refreshes server data');
});

// The run form registers itself with the workspace (app-runs.js, SPEC-193).
const runFormRegistration = () => featureRegistrations(/^appWorkspace\.registerWorkspaceForm\('run'/gm);

test('SPEC-193 a restore that ends after the sign-out redraws nothing for the next account', async () => {
  for (const signedOut of [false, true]) {
    const gate = deferred(), refreshed = [];
    let session = {};
    const elements = new Proxy({}, { get: (rows, id) => rows[id] ||= { disabled: false, value: '', textContent: '' } });
    const context = vm.createContext({ document: { getElementById: id => elements[id] },
      captureAuthSession: () => session, isCurrentAuthSession: value => value === session,
      apiPost: () => gate.promise, loadData: async () => { if (signedOut) session = {}; }, refreshPanels: resource => refreshed.push(resource),
    });
    vm.runInContext(fs.readFileSync('frontend/app-account-restore.js', 'utf8'), context);
    await bindRestoreController(context);
    vm.runInContext("accountRestore.state.preview = { token: 'first' }; accountRestore.state.operationId = 'restore-operation-first';", context);
    const pending = context.applyAccountRestore();
    context.resetAccountRestore(); // the settings window closed
    gate.resolve({ ok: true }); await pending;
    assert.deepEqual(refreshed, signedOut ? [] : ['account-history']);
  }
});

function workspaceSyncContext() {
  let session = {}, reset, flushes = 0, loads = 0;
  const makeElement = () => ({ disabled: false, textContent: '', dataset: {}, children: [], classList: { remove() {} },
    append(child) { this.children.push(child); }, replaceChildren() { this.children = []; }, setAttribute() {} });
  const elements = new Proxy({}, { get: (rows, id) => rows[id] ||= makeElement() });
  const controller = { account: 'synthetic-A', flush: async () => { flushes++; return { synced: 0 }; }, read: async () => [] };
  const context = vm.createContext({ document: { getElementById: id => elements[id], createElement: makeElement }, navigator: { onLine: true },
    authToken: 'synthetic', captureAuthSession: () => session, isCurrentAuthSession: value => value === session,
    registerFeatureReset: (_, callback) => { reset = callback; }, loadData: async () => { loads++; },
    allRunShoes: () => [], esc: value => value, shoeLabel: value => value, setTimeout, clearTimeout,
  });
  vm.runInContext(fs.readFileSync('frontend/app-workspace.js', 'utf8'), context);
  vm.runInContext(runFormRegistration(), context);
  context.controller = controller;
  vm.runInContext('localWorkspace.controller = controller;', context);
  return { context, elements, controller, flushes: () => flushes, loads: () => loads,
    switchAccount() {
      controller.detach = () => {}; controller.account = null; context.authToken = null; session = {}; reset();
      context.authToken = 'synthetic'; controller.account = 'synthetic-B';
    },
  };
}

test('SPEC-028 manual sync explains empty offline and unavailable states', async () => {
  const fixture = workspaceSyncContext(), { context, elements, controller } = fixture;
  const feedback = elements['workspace-sync-status'];
  await context.syncWorkspace({ manual: true });
  assert.match(feedback.textContent, /沒有待送跑步/);
  assert.equal(fixture.flushes(), 1);
  context.navigator.onLine = false;
  await context.syncWorkspace({ manual: true });
  assert.match(feedback.textContent, /目前離線/);
  assert.equal(fixture.flushes(), 1);
  context.navigator.onLine = true; controller.account = null;
  await context.syncWorkspace({ manual: true });
  assert.match(feedback.textContent, /尚未就緒/);
  vm.runInContext("localWorkspace.error = '本機儲存不可用';", context);
  await context.syncWorkspace({ manual: true });
  assert.match(feedback.textContent, /本機儲存不可用/);
  context.authToken = null;
  await context.syncWorkspace({ manual: true });
  assert.match(feedback.textContent, /請先登入/);
  assert.equal(fixture.flushes(), 1);
});

test('SPEC-028 sync shares pending work and reports uploaded runs', async () => {
  const fixture = workspaceSyncContext(), { context, elements, controller } = fixture;
  const gate = deferred(); let calls = 0;
  controller.flush = () => { calls++; return calls === 1 ? gate.promise : Promise.resolve({ synced: 0 }); };
  const automatic = context.syncWorkspace();
  const manual = context.syncWorkspace({ manual: true });
  assert.equal(elements['workspace-sync'].disabled, true);
  assert.match(elements['workspace-sync-status'].textContent, /正在處理待送跑步並更新雲端資料/);
  assert.equal(calls, 1);
  gate.resolve({ synced: 2 });
  await Promise.all([automatic, manual]);
  assert.match(elements['workspace-sync-status'].textContent, /已同步 2 筆.*沒有待送跑步/);
  assert.equal(elements['workspace-sync'].disabled, false);
  assert.equal(fixture.loads(), 1);
});

test('TENG-8 sync requested during a cloud refresh flushes again for a re-paired run', async () => {
  const fixture = workspaceSyncContext(), { context, elements, controller } = fixture;
  const refresh = deferred(); let flushes = 0, loads = 0;
  controller.flush = async () => ({ synced: ++flushes === 1 ? 1 : 0 });
  context.loadData = async () => { loads++; if (loads === 1) await refresh.promise; };
  const background = context.syncWorkspace();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(flushes, 1); assert.equal(loads, 1, 'first sync is refreshing cloud data');
  const retry = context.syncWorkspace();
  refresh.resolve();
  await Promise.all([background, retry]);
  assert.equal(flushes, 2, 'the retry after resolve() flushes the queue again');
  assert.match(elements['workspace-sync-status'].textContent, /已同步 1 筆.*沒有待送跑步/);
});

test('TENG-8 a refresh failure stays visible after a sync requested mid-run flushes again', async () => {
  const { context, elements, controller } = workspaceSyncContext();
  const refresh = deferred(); let flushes = 0;
  controller.flush = async () => ({ synced: ++flushes === 1 ? 1 : 0 });
  context.loadData = async () => { await refresh.promise; throw Error('refresh failed'); };
  const background = context.syncWorkspace();
  await new Promise(resolve => setImmediate(resolve));
  const online = context.syncWorkspace();
  refresh.resolve();
  await Promise.all([background, online]);
  assert.equal(flushes, 2);
  assert.match(elements['workspace-sync-status'].textContent, /已同步 1 筆.*紀錄已送出，但畫面更新失敗/);
});

test('SPEC-028 sync reports blocked pending and storage failures', async () => {
  const { context, elements, controller } = workspaceSyncContext();
  controller.flush = async () => ({ synced: 1 });
  controller.read = async () => [
    { status: 'blocked', operation: { operation_id: 'blocked-id', payload: { date: '2026-10-20', km: 1 } } },
    { status: 'pending', operation: { operation_id: 'pending-id', payload: { date: '2026-10-21', km: 2 } } },
  ];
  await context.syncWorkspace({ manual: true });
  assert.match(elements['workspace-sync-status'].textContent, /已同步 1 筆.*仍有 2 筆.*1 筆需要處理.*等待重試/);
  context.loadData = async () => { throw Error('refresh failed'); };
  await context.syncWorkspace({ manual: true });
  assert.match(elements['workspace-sync-status'].textContent, /紀錄已送出，但畫面更新失敗/);
  controller.flush = async () => { throw Error('storage unavailable'); };
  await context.syncWorkspace({ manual: true });
  assert.match(elements['workspace-sync-status'].textContent, /同步未完成.*storage unavailable/);
  assert.equal(elements['workspace-sync'].disabled, false);
  controller.flush = async () => ({ synced: 0 });
  controller.read = async () => { throw Error('read failed'); };
  await context.syncWorkspace({ manual: true });
  assert.match(elements['workspace-sync-status'].textContent, /同步未完成.*read failed/);
});

test('SPEC-193 returning to the page syncs once, and not at all after the sign-out', async () => {
  const fixture = workspaceSyncContext(), { context } = fixture;
  const timers = new Map();
  let nextTimer = 0;
  context.setTimeout = job => { timers.set(++nextTimer, job); return nextTimer; };
  context.clearTimeout = id => timers.delete(id);
  // A browser reports the same return twice: the window's focus and the page's visibility.
  context.scheduleWorkspaceForegroundSync(); context.scheduleWorkspaceForegroundSync();
  assert.equal(timers.size, 1);
  for (const [id, job] of [...timers]) { timers.delete(id); job(); }
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(fixture.flushes(), 1);
  context.scheduleWorkspaceForegroundSync();
  fixture.switchAccount();
  assert.equal(timers.size, 0);
});

test('SPEC-028 stale sync cannot change the next account feedback', async () => {
  for (const reject of [false, true]) {
    const fixture = workspaceSyncContext(), { context, elements, controller } = fixture;
    const finishes = [];
    controller.flush = () => new Promise((resolve, fail) => {
      finishes.push({ resolve, reject: fail });
    });
    const pending = context.syncWorkspace({ manual: true });
    fixture.switchAccount();
    const newAccount = context.syncWorkspace({ manual: true });
    elements['workspace-sync-status'].textContent = 'new account syncing';
    if (reject) finishes[0].reject(Error('old failure'));
    else finishes[0].resolve({ synced: 1 });
    await pending;
    assert.equal(elements['workspace-sync-status'].textContent, 'new account syncing');
    assert.equal(elements['workspace-sync'].disabled, true);
    assert.equal(fixture.loads(), 0);
    finishes[1].resolve({ synced: 0 }); await newAccount;
    assert.match(elements['workspace-sync-status'].textContent, /沒有待送跑步/);
    assert.equal(elements['workspace-sync'].disabled, false);
  }
});

test('SPEC-028 workspace guidance distinguishes server backup and local data', () => {
  const modal = fs.readFileSync('frontend/templates/workspace-modal.html', 'utf8');
  assert.match(modal, /data-click="sync-workspace"/);
  assert.match(modal, /id="workspace-sync-status" role="status" aria-live="polite"/);
  assert.match(modal, /不會覆寫整個資料庫/);
  assert.match(modal, /不含密碼、本機草稿或待同步跑步/);
  assert.match(modal, /尚未同步的跑步會遺失/);
  assert.match(fs.readFileSync('README.md', 'utf8'), /\]\(docs\/user-guide.md\)/);
  const guide = fs.readFileSync('docs/user-guide.md', 'utf8');
  assert.match(guide, /確認每個有離線紀錄的裝置都已完成同步/);
  assert.match(guide, /已合併後又刪除的跑步/);
});

test('SPEC-035 sync controls name the action for the current connection and queue state', async () => {
  const fixture = workspaceSyncContext(), { context, elements, controller } = fixture;
  await context.renderWorkspaceQueue();
  assert.equal(elements['workspace-sync'].textContent, '更新雲端資料');
  assert.equal(elements['workspace-sync'].disabled, false);
  assert.match(elements['workspace-queue'].children[0].textContent, /新增成功的紀錄會直接存到雲端/);
  controller.read = async () => [{ operation: { payload: { date: '2026-10-25', km: 5 } }, status: 'pending' }];
  await context.renderWorkspaceQueue();
  assert.equal(elements['workspace-sync'].textContent, '同步待送跑步（1）');
  assert.match(elements['workspace-status'].textContent, /只存在這台裝置，尚未送到雲端/);
  context.navigator.onLine = false;
  await context.renderWorkspaceQueue();
  assert.equal(elements['workspace-sync'].textContent, '等待網路連線');
  assert.equal(elements['workspace-sync'].disabled, true);
  assert.match(elements['workspace-status'].textContent, /跑步留在這台裝置，等待連線後送到雲端/);
});

test('SPEC-035 workspace hides detailed offline caveats behind a disclosure', () => {
  const modal = fs.readFileSync('frontend/templates/workspace-modal.html', 'utf8');
  assert.match(modal, /<summary>離線時如何記錄<\/summary>/);
  assert.match(modal, /id="workspace-sync"[^>]*>更新雲端資料<\/button>/);
  assert.match(modal, /沒有待送出的跑步時|清單為空時可用它重新載入雲端資料/);
  assert.equal((modal.match(/<details class="workspace-section">/g) || []).length, 7, 'SPEC-075 account deletion, SPEC-080 password change and SPEC-088 logging out everywhere');
  assert.doesNotMatch(modal, /<details class="workspace-section" open/);
  for (const label of ['未完成的編輯草稿', '備份／匯入帳號資料', '異動紀錄與誤刪復原', '清除此裝置的本機資料', '登出所有裝置', '刪除帳號']) {
    assert.match(modal, new RegExp(label));
  }
});

test('SPEC-029 import modes own their previews and confirmation', async () => {
  const elements = new Proxy({}, { get: (rows, id) => rows[id] ||= { disabled: false, value: '', textContent: '', files: [] } });
  let accepted = false, posts = 0, requested, resolvePreview;
  const context = vm.createContext({ document: { getElementById: id => elements[id] },
    window: { location: { origin: 'http://localhost:8000' } }, currentUser: 'local-user',
    captureAuthSession: () => ({}), isCurrentAuthSession: () => true, registerFeatureReset() {},
    authHeaders: () => ({}), newOperationKey: () => 'synthetic-import-operation',
    jsonRequest: (url) => { requested = url; return new Promise(resolve => { resolvePreview = resolve; }); },
    apiPost: async () => { posts++; }, loadData: async () => {}, loadWorkspaceHistory() {}, refreshPanels() {},
    confirm: message => { assert.match(message, /localhost:8000.*local-user/); return accepted; },
  });
  vm.runInContext(fs.readFileSync('frontend/app-account-restore.js', 'utf8'), context);
  await bindRestoreController(context);
  elements['restore-mode'].value = 'update';
  elements['restore-file'].files = [{ size: 4, text: async () => '{}' }];
  const reading = context.previewAccountRestore();
  await new Promise(resolve => setImmediate(resolve));
  assert.match(requested, /\?mode=update$/);
  resolvePreview({ token: 'synthetic', summary: { mode: 'update', source_username: 'cloud-user', exported_at: '2026-10-24',
    new_shoes: 0, new_runs: 0, updated_shoes: 1, updated_runs: 2, updated_months: 1, updated_reports: 1, updated_goal: true,
    updated_race_goal: true, new_race_goal: false, unchanged_race_goal: false, policy: '更新', monthly_records: 1, reports: 1, history_records: 0, new_import_summaries: 0, skipped_import_summaries: 0 } });
  await reading;
  assert.match(elements['restore-preview'].textContent, /cloud-user.*localhost:8000.*local-user.*更新 1 雙鞋、2 筆跑步/);
  // SPEC-126: the preview names the target race beside the running goal.
  assert.match(elements['restore-preview'].textContent, /1 份月報及跑量目標與目標賽事。另新增 0 個月份、0 份月報。/);
  await context.applyAccountRestore(); assert.equal(posts, 0, 'cancel leaves data unchanged');
  accepted = true; await context.applyAccountRestore();
  assert.equal(posts, 1);
  assert.match(elements['restore-preview'].textContent, /同來源資料已更新/);
  assert.equal(elements['restore-mode'].disabled, false);
  const stale = context.previewAccountRestore(); await new Promise(resolve => setImmediate(resolve));
  context.resetAccountRestore(); resolvePreview({ token: 'old', summary: {} }); await stale;
  assert.equal(elements['restore-mode'].value, 'merge');
  assert.equal(elements['restore-apply'].disabled, true);
});

test('SPEC-029 workspace download reports results and ignores a replaced session', async () => {
  const elements = new Proxy({}, { get: (rows, id) => rows[id] ||= { disabled: false, textContent: '', style: {}, classList: { remove() {} } } });
  let session = {}, resets, downloads = 0;
  const context = vm.createContext({ document: { getElementById: id => elements[id], body: { appendChild() {} },
    createElement: () => ({ click() { downloads++; }, remove() {} }) },
    window: { URL: { createObjectURL: () => 'blob:synthetic', revokeObjectURL() { revoked.push('now'); } } },
    setTimeout: (callback, delay) => { delayed.push(delay); },
    API_BASE: '/api', authHeaders: () => ({}), localDateISO: () => '2026-10-24',
    withRequestDeadline: job => job(),
    captureAuthSession: () => session, isCurrentAuthSession: value => value === session,
    registerFeatureReset: (_, reset) => { resets = reset; },
    authenticatedFetch: async () => ({ ok: true, headers: { get: () => null } }), readAuthenticatedBody: async () => ({}),
  });
  vm.runInContext(fs.readFileSync('frontend/app-exports.js', 'utf8'), context);
  await context.exportAccountData(true);
  assert.equal(downloads, 1); assert.match(elements['workspace-export-status'].textContent, /查看下載項目/);
  assert.equal(revoked.length, 0, 'the blob URL outlives the click'); assert.ok(delayed.at(-1) >= 1000);
  context.authenticatedFetch = async () => { throw Error('offline'); };
  await context.exportAccountData(true);
  assert.match(elements['workspace-export-status'].textContent, /offline/);
  const gate = deferred(); context.authenticatedFetch = () => gate.promise;
  const stale = context.exportAccountData(true);
  assert.equal(elements['workspace-export'].disabled, true);
  session = {}; resets(); elements['workspace-export-status'].textContent = 'next account';
  gate.resolve({ ok: true, headers: { get: () => null } }); await stale;
  assert.equal(downloads, 1); assert.equal(elements['workspace-export-status'].textContent, 'next account');
  assert.equal(elements['workspace-export'].disabled, false);
});

test('SPEC-132 a shoe export that arrives after sign-out is never downloaded', async () => {
  const elements = new Proxy({}, { get: (rows, id) => rows[id] ||= { value: id === 'export-format' ? 'csv' : 'active', disabled: false, textContent: '', style: {}, classList: { add() {}, remove() {} } } });
  const button = { disabled: false, textContent: '匯出' };
  let session = {}, downloads = 0;
  const gate = deferred();
  const context = vm.createContext({ document: { getElementById: id => elements[id], querySelector: () => button,
      body: { appendChild() {} }, createElement: () => ({ click() { downloads++; }, remove() {} }) },
    window: { URL: { createObjectURL: () => 'blob:synthetic', revokeObjectURL() { revoked.push('now'); } } },
    setTimeout: (callback, delay) => { delayed.push(delay); },
    API_BASE: '/api', authHeaders: () => ({}), localDateISO: () => '2026-11-26', console, URLSearchParams,
    withRequestDeadline: job => job(),
    captureAuthSession: () => session, isCurrentAuthSession: value => value === session, registerFeatureReset() {},
    authenticatedFetch: () => gate.promise, readAuthenticatedBody: async () => ({}), closeExportModal() {} });
  vm.runInContext(fs.readFileSync('frontend/app-exports.js', 'utf8'), context);
  const exporting = context.doExport();
  session = {};
  gate.resolve({ ok: true, headers: { get: () => null } });
  await exporting;
  assert.equal(downloads, 0, "the previous account's file is not saved into the next session");
  context.authenticatedFetch = async () => ({ ok: true, headers: { get: () => null } });
  await context.doExport();
  assert.equal(downloads, 1);
});

test('SPEC-030 local clearing preserves replacement sessions and newer input', async () => {
  for (const switched of [false, true]) for (const failed of [false, true]) {
    let session = {}, complete, reject, persisted = 0, errors = 0, clears = 0;
    const elements = new Proxy({}, { get: (rows, id) => rows[id] ||= { value: '', textContent: '' } });
    const controller = { clear: () => { clears++; return new Promise((resolve, fail) => { complete = resolve; reject = fail; }); } };
    const context = vm.createContext({ document: { getElementById: id => elements[id] },
      captureAuthSession: () => session, isCurrentAuthSession: value => value === session,
      registerFeatureReset() {}, confirm: () => true, controller,
    });
    vm.runInContext(fs.readFileSync('frontend/app-workspace.js', 'utf8'), context);
    vm.runInContext("localWorkspace.controller = controller; localWorkspace.editors = { old: { value: 'A' } };", context);
    context.prepareGoalForm = () => {};
    context.persistWorkspaceDrafts = () => { persisted++; };
    context.renderWorkspaceQueue = async () => {};
    context.workspaceStorageError = () => { errors++; };
    elements['run-km'].value = '5';
    const pending = context.clearLocalWorkspace();
    await context.clearLocalWorkspace(); assert.equal(clears, 1, 'duplicate clear stays locked');
    if (switched) session = {};
    elements['run-km'].value = switched ? '42' : '6';
    vm.runInContext("localWorkspace.editors.new = { value: 'new input' };", context);
    if (failed) reject(Error('old storage failure')); else complete();
    await pending;
    assert.equal(elements['run-km'].value, switched ? '42' : '6');
    assert.equal(vm.runInContext('localWorkspace.editors.new.value', context), 'new input');
    assert.equal(errors, failed && !switched ? 1 : 0);
    assert.equal(persisted, !failed && !switched ? 1 : 0);
  }
});

test('SPEC-030 restore controller isolates windows and releases stale previews', async () => {
  const { createAccountRestoreController } = await import('../../frontend/runtime/account-restore-controller.mjs');
  let session = {}, key = 0;
  const previews = [], applies = [], discarded = [];
  const controller = createAccountRestoreController({ session: { capture: () => session, current: value => value === session },
    newKey: () => 'restore-key-' + (++key), transport: {
      preview: () => { const gate = deferred(); previews.push(gate); return gate.promise; },
      apply: (token, operationId) => { const gate = deferred(); applies.push({ ...gate, token, operationId }); return gate.promise; },
      discard: async token => { discarded.push(token); },
    } });
  const old = controller.beginPreview(), oldRead = controller.preview(old, '{}', 'merge');
  const fresh = controller.beginPreview(), freshRead = controller.preview(fresh, '{}', 'update');
  previews[1].resolve({ token: 'fresh' }); await freshRead;
  previews[0].resolve({ token: 'old' }); assert.equal(await oldRead, null);
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(discarded, ['old']); assert.equal(controller.state.preview.token, 'fresh');
  const applying = controller.beginApply(), applied = controller.apply(applying);
  assert.equal(controller.beginPreview(), null);
  controller.reset();
  const next = controller.beginPreview(), nextRead = controller.preview(next, '{}', 'merge');
  previews[2].resolve({ token: 'next' }); await nextRead;
  const nextApply = controller.beginApply(), nextApplied = controller.apply(nextApply);
  applies[0].resolve({ ok: true }); assert.equal(await applied, true);
  assert.equal(controller.finishApply(applying), false);
  assert.equal(controller.state.pending, true); assert.equal(controller.state.preview.token, 'next');
  assert.deepEqual(discarded, ['old'], 'closing does not delete a pending apply token');
  applies[1].resolve({ ok: true }); await nextApplied; controller.finishApply(nextApply);
  const stale = controller.beginPreview(), staleRead = controller.preview(stale, '{}', 'merge');
  session = {}; controller.reset(); previews[3].resolve({ token: 'account-A' }); await staleRead;
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(controller.state.preview, null); assert.deepEqual(discarded, ['old']);
});

test('a restore preview retries while an earlier preview still holds the server', async () => {
  const { createAccountRestoreController } = await import('../../frontend/runtime/account-restore-controller.mjs');
  const session = {}, waits = [];
  let busy = 2;
  const controller = createAccountRestoreController({ session: { capture: () => session, current: value => value === session },
    newKey: () => 'restore-key', wait: async ms => { waits.push(ms); }, busyRetryDelays: [1, 2, 3], transport: {
      preview: (raw, mode) => {
        if (mode === 'merge') return new Promise(() => {});
        if (busy-- > 0) return Promise.reject(Object.assign(new Error('busy'), { status: 429 }));
        return Promise.resolve({ token: 'update' });
      },
      apply: async () => ({}), discard: async () => {},
    } });
  const first = controller.beginPreview(); void controller.preview(first, '{}', 'merge');
  const second = controller.beginPreview(), read = controller.preview(second, '{}', 'update');
  assert.equal((await read).token, 'update');
  assert.deepEqual(waits, [1, 2], 'a 429 from the still-busy slot is retried, not shown');
  controller.reset();
  busy = 99;
  const stuck = controller.beginPreview();
  await assert.rejects(controller.preview(stuck, '{}', 'update'), error => error.status === 429);
});


test('SPEC-032 committed import refresh retries only reads and isolates replaced windows', async () => {
  const elements = new Proxy({}, { get: (rows, id) => rows[id] ||= { disabled: false, hidden: true, value: '', textContent: '' } });
  let posts = 0, reads = 0, failRead = true, failWrite = false;
  const keys = [];
  const session = {};
  const context = vm.createContext({ document: { getElementById: id => elements[id] }, registerFeatureReset() {},
    captureAuthSession: () => session, isCurrentAuthSession: value => value === session,
    jsonRequest: async () => ({ token: 'synthetic-preview', summary: { mode: 'merge' } }),
    apiPost: async (_, body, options) => { posts++; keys.push(options.idempotencyKey); if (failWrite) throw Error('lost response'); },
    loadData: async () => { reads++; }, loadWorkspaceHistory() {}, refreshPanels() {},
  });
  context.resourceStore = { ...context.resourceStore, getError: resource => failRead && resource === 'shoes' ? Error('read failed') : undefined };
  vm.runInContext(fs.readFileSync('frontend/app-account-restore.js', 'utf8'), context);
  const controller = await bindRestoreController(context);
  await controller.preview(controller.beginPreview(), '{}', 'merge');
  await context.applyAccountRestore();
  assert.equal(posts, 1); assert.equal(reads, 1);
  assert.match(elements['restore-preview'].textContent, /匯入已完成.*重新載入資料/);
  assert.equal(elements['restore-apply'].disabled, true);
  assert.equal(elements['restore-refresh'].hidden, false);
  assert.equal(controller.state.preview, null);
  await context.applyAccountRestore(); assert.equal(posts, 1, 'committed import cannot be resent');
  failRead = false; await context.refreshAccountRestoreView();
  assert.equal(posts, 1); assert.equal(reads, 2);
  assert.equal(elements['restore-refresh'].hidden, true);
  assert.match(elements['restore-preview'].textContent, /合併還原完成/);
  await context.refreshAccountRestoreView(); assert.equal(reads, 2);
  await controller.preview(controller.beginPreview(), '{}', 'merge');
  failWrite = true; await context.applyAccountRestore();
  assert.equal(elements['restore-apply'].disabled, false);
  assert.equal(reads, 2, 'failed submission does not refresh');
  failWrite = false; await context.applyAccountRestore();
  assert.equal(posts, 3); assert.equal(reads, 3);
  assert.equal(keys[1], keys[2], 'uncertain submission keeps the same retry identity');
});


test('SPEC-032 late refresh cannot change a replacement preview or account', async () => {
  for (const changeAccount of [false, true]) for (const fails of [false, true]) {
    let session = {}, settle;
    const elements = new Proxy({}, { get: (rows, id) => rows[id] ||= { disabled: false, hidden: true, value: '', textContent: '' } });
    const context = vm.createContext({ document: { getElementById: id => elements[id] }, registerFeatureReset() {},
      captureAuthSession: () => session, isCurrentAuthSession: value => value === session,
      jsonRequest: async () => ({ token: 'first', summary: { mode: 'merge' } }), apiPost: async () => {},
      loadData: () => new Promise((resolve, reject) => { settle = () => fails ? reject(Error('old read failed')) : resolve(); }),
      refreshPanels(resource) { if (resource === 'account-history') throw Error('stale refresh cannot reload history'); },
    });
    vm.runInContext(fs.readFileSync('frontend/app-account-restore.js', 'utf8'), context);
    const controller = await bindRestoreController(context);
    await controller.preview(controller.beginPreview(), '{}', 'merge');
    const pending = context.applyAccountRestore();
    await new Promise(resolve => setImmediate(resolve));
    if (changeAccount) session = {};
    context.resetAccountRestore();
    await controller.preview(controller.beginPreview(), '{}', 'merge');
    elements['restore-preview'].textContent = 'replacement preview';
    elements['restore-apply'].disabled = false;
    settle(); await pending;
    assert.equal(elements['restore-preview'].textContent, 'replacement preview');
    assert.equal(elements['restore-refresh'].hidden, true);
    assert.equal(elements['restore-apply'].disabled, false);
    assert.equal(controller.state.pending, false);
  }
});


test('SPEC-032 downloads explicitly omit history and show capacity errors', async () => {
  const elements = new Proxy({}, { get: (rows, id) => rows[id] ||= { disabled: false, checked: true, textContent: '' } });
  let url, downloads = 0, ok = true, created;
  const context = vm.createContext({ document: { getElementById: id => elements[id], body: { appendChild() {} },
    createElement: () => created = { click() { downloads++; }, remove() {} } },
    window: { URL: { createObjectURL: () => 'blob:synthetic', revokeObjectURL() { revoked.push('now'); } } },
    setTimeout: (callback, delay) => { delayed.push(delay); },
    API_BASE: '/api', authHeaders: () => ({}), localDateISO: () => '2026-10-24',
    withRequestDeadline: job => job(),
    captureAuthSession: () => ({}), isCurrentAuthSession: () => true, registerFeatureReset() {},
    authenticatedFetch: async path => { url = path; return { ok, status: 400, headers: { get: () => 'attachment; filename="synthetic_without_history.json"' } }; },
    readAuthenticatedBody: async () => ({}), readAuthenticatedError: async () => ({ detail: '異動歷史超過 50,000 筆，請取消包含異動歷史後再下載。' }),
  });
  vm.runInContext(fs.readFileSync('frontend/app-exports.js', 'utf8'), context);
  elements['workspace-export-history'].checked = false;
  await context.exportAccountData(true);
  assert.equal(url, '/api/export/account?include_history=false');
  assert.match(created.download, /without_history/);
  assert.match(elements['workspace-export-status'].textContent, /不含異動歷史/);
  assert.equal(downloads, 1);
  elements['workspace-export-history'].checked = true; ok = false;
  await context.exportAccountData(true);
  assert.equal(url, '/api/export/account?include_history=true');
  assert.match(elements['workspace-export-status'].textContent, /50,000.*取消包含異動歷史/);
  assert.equal(downloads, 1, 'rejected archives do not create downloads');
  assert.equal(elements['workspace-export'].disabled, false);
});

test('SPEC-033 expired send cannot release a replacement lease after reattach', async () => {
  const first = deferred(), second = deferred(); let sends = 0;
  const fixture = await setup(undefined, async () => {
    if (++sends === 1) { await first.promise; throw Object.assign(Error('old failure'), { status: 404 }); }
    await second.promise;
  });
  const controller = fixture.create(); await controller.attach('A');
  await controller.enqueue({ km: 5 }, 'lease-recovery-operation');
  const oldSend = controller.flush(); await new Promise(resolve => setImmediate(resolve));
  controller.detach(); fixture.switch(); await controller.attach('A'); fixture.setTime(121001);
  const newSend = controller.flush(); await new Promise(resolve => setImmediate(resolve));
  assert.equal(sends, 2);
  const lease = (await controller.read('queue'))[0].lease;
  first.resolve(); await oldSend;
  const current = (await controller.read('queue'))[0];
  assert.equal(current.status, 'pending'); assert.equal(current.lease, lease);
  await assert.rejects(controller.remove('lease-recovery-operation'), /正在同步/);
  second.resolve(); await newSend; assert.deepEqual(await controller.read('queue'), []);
});

test('SPEC-033 sync reports committed writes when core refresh fails', async () => {
  const fixture = workspaceSyncContext(), { context, controller, elements } = fixture;
  controller.flush = async () => ({ synced: 1 });
  context.resourceStore = { ...context.resourceStore, getError: resource => resource === 'shoes' ? Error('offline') : null };
  await context.syncWorkspace({ manual: true });
  assert.match(elements['workspace-sync-status'].textContent, /紀錄已送出，但畫面更新失敗/);
  context.resourceStore = { ...context.resourceStore, getError: resource => ['goal', 'dashboard-analytics'].includes(resource) ? Error('not requested') : null };
  await context.syncWorkspace({ manual: true });
  assert.doesNotMatch(elements['workspace-sync-status'].textContent, /畫面更新失敗/);
});

test('SPEC-033 deletion recovery retries reads after a committed write', async () => {
  const makeElement = () => ({ children: [], textContent: '', disabled: false,
    append(...items) { this.children.push(...items); }, replaceChildren() { this.children = []; this.textContent = ''; } });
  const elements = { 'workspace-history': makeElement(), 'history-more': makeElement() };
  let posts = 0, reads = 0, fail = true;
  const context = vm.createContext({
    document: { getElementById: id => elements[id], createElement: makeElement },
    captureAuthSession: () => ({}), isCurrentAuthSession: () => true, registerFeatureReset() {},
    formatLocalTimestamp: value => value, newOperationKey: () => 'recover-operation',
    apiPost: async () => { posts++; },
    apiGet: async () => ({ rows: posts ? [] : [{ id: 1, entity: 'runs', entity_id: 2, action: 'delete', can_restore: true }], next_cursor: null }),
    loadData: async () => { reads++; if (fail) throw Error('network'); },
  });
  vm.runInContext(fs.readFileSync('frontend/app-history.js', 'utf8'), context);
  await context.loadWorkspaceHistory();
  const button = elements['workspace-history'].children[0].children[1];
  await button.onclick();
  assert.equal(posts, 1); assert.equal(button.disabled, false); assert.equal(button.textContent, '重新載入資料');
  fail = false; await button.onclick();
  assert.equal(posts, 1); assert.equal(reads, 2);
});

test('SPEC-128 a recovered race goal is labelled and refreshes race preparation', async () => {
  const makeElement = () => ({ children: [], textContent: '', disabled: false,
    append(...items) { this.children.push(...items); }, replaceChildren() { this.children = []; this.textContent = ''; } });
  const elements = { 'workspace-history': makeElement(), 'history-more': makeElement() };
  const invalidated = [];
  const context = vm.createContext({
    document: { getElementById: id => elements[id], createElement: makeElement },
    captureAuthSession: () => ({}), isCurrentAuthSession: () => true, registerFeatureReset() {},
    formatLocalTimestamp: value => value, newOperationKey: () => 'recover-race-operation',
    apiPost: async () => {}, loadData: async () => {},
    invalidateDataResources: resources => invalidated.push(...resources),
    apiGet: async () => ({ rows: [{ id: 7, entity: 'race_goals', entity_id: 3, action: 'delete', reason: 'race_goal.delete',
      before: { race_name: '示範半馬' }, after: null, can_restore: true }], next_cursor: null }),
  });
  vm.runInContext(fs.readFileSync('frontend/app-history.js', 'utf8'), context);
  await context.loadWorkspaceHistory();
  const row = elements['workspace-history'].children[0];
  assert.match(row.children[0].textContent, /目標賽事 #3 · 刪除 · race_goal\.delete/);
  await row.children[1].onclick();
  assert.deepEqual(invalidated, ['race-readiness', 'pace-analysis', 'race-results']);
});

test('SPEC-034 manual empty sync refreshes cloud and rejects foreign notifications', async () => {
  const fixture = workspaceSyncContext(), { context, elements } = fixture;
  await context.syncWorkspace({ manual: true });
  assert.equal(fixture.loads(), 1); assert.match(elements['workspace-sync-status'].textContent, /已重新載入雲端/);
  context.receiveWorkspaceCommit({ type: 'run-committed', account: 'synthetic-B' });
  context.receiveWorkspaceCommit({ type: 'unknown', account: 'synthetic-A' });
  await new Promise(resolve => setImmediate(resolve)); assert.equal(fixture.loads(), 1);
  context.receiveWorkspaceCommit({ type: 'run-committed', account: 'synthetic-A' });
  await new Promise(resolve => setImmediate(resolve)); assert.equal(fixture.loads(), 2);
  context.loadData = async () => { throw Error('offline read'); };
  await context.syncWorkspace({ manual: true });
  assert.match(elements['workspace-sync-status'].textContent, /雲端資料載入失敗.*更新雲端資料」重試/);
});

test('SPEC-034 commit notification failure never requeues a confirmed write', async () => {
  const { createWorkspaceController } = await import('../../frontend/runtime/workspace-controller.mjs');
  const storage = memoryStore(), notifications = [], session = {};
  const controller = createWorkspaceController({ storage, clock: () => 1, newKey: () => 'notification-lease-key',
    session: { capture: () => session, current: value => value === session }, send: async () => {},
    committed: account => { notifications.push(account); throw Error('channel closed'); } });
  await controller.attach('A'); await controller.enqueue({ km: 5 }, 'notification-operation');
  assert.deepEqual(await controller.flush(), { synced: 1 });
  assert.deepEqual(await controller.read('queue'), []); assert.deepEqual(notifications, ['A']);
});

test('SPEC-034 manual refresh joins an automatic empty queue check', async () => {
  const fixture = workspaceSyncContext(), { context, controller } = fixture;
  const gate = deferred(); controller.flush = () => gate.promise;
  const automatic = context.syncWorkspace(); const manual = context.syncWorkspace({ manual: true });
  gate.resolve({ synced: 0 }); await Promise.all([automatic, manual]);
  assert.equal(fixture.loads(), 1);
});

test('SPEC-034 a commit during cloud refresh schedules a fresh trailing read', async () => {
  const fixture = workspaceSyncContext(), { context } = fixture;
  const gate = deferred(); let reads = 0;
  context.loadData = async () => { if (++reads === 1) await gate.promise; };
  const pending = context.syncWorkspace({ manual: true });
  await new Promise(resolve => setImmediate(resolve));
  context.receiveWorkspaceCommit({ type: 'run-committed', account: 'synthetic-A' });
  gate.resolve(); await pending;
  assert.equal(reads, 2, 'a read begun before another commit cannot acknowledge that commit');
});

function fakeIndexedDB() {
  // Minimal IndexedDB for app-local-store.js; a closed connection throws like WebKit's.
  const rows = new Map(), connections = []; let opens = 0;
  const fail = { open: false, transaction: false, request: null };
  const internalError = () => Object.assign(Error('An internal error was encountered in the Indexed Database server'), { name: 'UnknownError' });
  const nextRequestError = op => {
    if (!fail.request) return null;
    if (typeof fail.request === 'function') return fail.request(op);
    if (fail.request.op && fail.request.op !== op) return null;
    const error = typeof fail.request.error === 'function' ? fail.request.error() : fail.request.error;
    fail.request = null;
    return error;
  };
  function connect() {
    const connection = { closing: false, onclose: null, onversionchange: null,
      close() { this.closing = true; },
      createObjectStore: () => ({ createIndex() {} }),
      transaction() {
        if (this.closing) { const error = Error('The database connection is closing.'); error.name = 'InvalidStateError'; throw error; }
        if (fail.transaction) {
          // WebKit's broken backend: the transaction aborts directly before any request succeeds.
          fail.transaction = false;
          const broken = { error: null, abort() {}, objectStore: () => ({ index: () => ({ getAll: () => ({}) }), get: () => ({}), put: () => ({}), delete: () => ({}) }) };
          queueMicrotask(() => { broken.error = internalError(); broken.onabort?.(); });
          return broken;
        }
        const staged = new Map([...rows.entries()].map(([key, value]) => [key, structuredClone(value)]));
        let pending = 0;
        const tx = {
          aborted: false, error: null,
          abort() {
            if (this.aborted) return;
            this.aborted = true;
            queueMicrotask(() => {
              if (!tx.error) tx.error = Object.assign(Error('Transaction aborted'), { name: 'AbortError' });
              tx.onabort?.();
            });
          },
        };
        const request = (op, run) => {
          const handle = { error: null }; pending++;
          queueMicrotask(() => {
            if (tx.aborted) return;
            const error = nextRequestError(op);
            if (error) {
              // Real IndexedDB order: request.onerror -> bubble to tx.onerror (tx.error is still null)
              // -> set tx.error -> tx.onabort.
              tx.aborted = true;
              handle.error = error;
              const event = { target: handle };
              handle.onerror?.(event);
              tx.onerror?.(event);
              queueMicrotask(() => { tx.error = error; tx.onabort?.(); });
              return;
            }
            handle.result = run(); handle.onsuccess?.();
            if (--pending === 0 && !tx.aborted) {
              queueMicrotask(() => {
                if (tx.aborted) return;
                rows.clear();
                for (const [key, value] of staged) rows.set(key, value);
                tx.oncomplete?.();
              });
            }
          });
          return handle;
        };
        tx.objectStore = () => ({
          index: () => ({ getAll: account => request('getAll', () => [...staged.values()].filter(row => row.account === account).map(row => structuredClone(row))) }),
          get: key => request('get', () => structuredClone(staged.get(JSON.stringify(key)))),
          getAll: () => request('getAll', () => [...staged.values()].map(row => structuredClone(row))),
          put: value => request('put', () => { staged.set(JSON.stringify(value.key), structuredClone(value)); }),
          delete: key => request('delete', () => { staged.delete(JSON.stringify(key)); }),
        });
        return tx;
      } };
    connections.push(connection);
    return connection;
  }
  const indexedDB = { open() {
    const request = {};
    ++opens;
    if (fail.open) {
      fail.open = false;
      setTimeout(() => { request.error = internalError(); request.onerror?.(); });
      return request;
    }
    const first = connections.length === 0;
    setTimeout(() => { request.result = connect(); if (first) request.onupgradeneeded?.(); request.onsuccess?.(); });
    return request;
  } };
  return { indexedDB, connections, fail, opens: () => opens };
}

test('local workspace store reopens a connection the browser closed', async () => {
  const fake = fakeIndexedDB();
  const context = require('node:vm').createContext({ indexedDB: fake.indexedDB, setTimeout, clearTimeout, queueMicrotask, structuredClone });
  require('node:vm').runInContext(fs.readFileSync(path.join(__dirname, '../../frontend/app-local-store.js'), 'utf8'), context);
  const store = await context.openLocalWorkspaceStore();
  await store.update(['synthetic-A', 'queue', 'op-1'], () => ({ status: 'pending' }));
  // WebKit (iOS Safari) may close a live connection with no versionchange and a late close event.
  fake.connections[0].close();
  assert.equal((await store.list('synthetic-A', 'queue')).length, 1, 'queued run stays readable after a silent close');
  assert.equal(fake.opens(), 2);
  // With a close event the store reopens up front, and writes still commit.
  fake.connections[1].close(); fake.connections[1].onclose();
  await store.update(['synthetic-A', 'queue', 'op-1'], () => null);
  assert.equal((await store.list('synthetic-A', 'queue')).length, 0);
  assert.equal(fake.opens(), 3);
  // Application validation failures are never retried as connection loss.
  await assert.rejects(store.update(['synthetic-A', 'queue', 'op-2'], () => { throw Error('操作識別碼與內容不符'); }), /操作識別碼與內容不符/);
  assert.equal(fake.opens(), 3);
});

test('SPEC-120 the local workspace store retries WebKit internal IndexedDB errors once', async () => {
  const fake = fakeIndexedDB();
  const context = require('node:vm').createContext({ indexedDB: fake.indexedDB, setTimeout, clearTimeout, queueMicrotask, structuredClone });
  require('node:vm').runInContext(fs.readFileSync(path.join(__dirname, '../../frontend/app-local-store.js'), 'utf8'), context);
  fake.fail.open = true;
  const store = await context.openLocalWorkspaceStore();
  assert.equal(fake.opens(), 2, 'a failed first open is retried');
  await store.update(['synthetic-A', 'queue', 'op-1'], () => ({ status: 'pending' }));
  fake.fail.transaction = true;
  assert.equal((await store.list('synthetic-A', 'queue')).length, 1, 'the restore read succeeds on a fresh connection');
  assert.equal(fake.opens(), 3);
  assert.equal(fake.connections[0].closing, true, 'the broken connection is closed');
  fake.fail.transaction = true;
  await store.update(['synthetic-A', 'queue', 'op-1'], value => ({ ...value, status: 'sent' }));
  assert.equal((await store.list('synthetic-A', 'queue'))[0].status, 'sent', 'a retried write applies once');
  // Only one retry: a backend that keeps failing still reports the error.
  fake.fail.open = true; fake.fail.transaction = true;
  await assert.rejects(store.list('synthetic-A', 'queue'), /internal error/);
});

test('SPEC-120 request-level UnknownError retries once on a fresh connection and applies writes once', async () => {
  const fake = fakeIndexedDB();
  const context = require('node:vm').createContext({ indexedDB: fake.indexedDB, setTimeout, clearTimeout, queueMicrotask, structuredClone });
  require('node:vm').runInContext(fs.readFileSync(path.join(__dirname, '../../frontend/app-local-store.js'), 'utf8'), context);
  const store = await context.openLocalWorkspaceStore();
  const internalError = () => Object.assign(Error('An internal error was encountered in the Indexed Database server'), { name: 'UnknownError' });
  await store.update(['synthetic-A', 'queue', 'op-1'], () => ({ count: 1 }));

  fake.fail.request = { op: 'getAll', error: internalError };
  assert.equal((await store.list('synthetic-A', 'queue'))[0].count, 1, 'a request-level read UnknownError retries on a fresh connection');
  assert.equal(fake.opens(), 2);
  assert.equal(fake.connections[0].closing, true);

  let attempts = 0;
  fake.fail.request = { op: 'put', error: internalError };
  await store.update(['synthetic-A', 'queue', 'op-1'], value => { attempts++; return { count: (value?.count || 0) + 1 }; });
  assert.equal(attempts, 2, 'the write job ran again after the aborted request error');
  assert.equal((await store.list('synthetic-A', 'queue'))[0].count, 2, 'the aborted transaction rolled back so the write applied once');
  assert.equal(fake.opens(), 3);
  assert.equal(fake.connections[1].closing, true);

  let remaining = 2;
  fake.fail.request = () => (remaining-- > 0 ? internalError() : null);
  await assert.rejects(store.list('synthetic-A', 'queue'), error => error.name === 'UnknownError' && /internal error/.test(error.message));
  assert.equal(fake.opens(), 4, 'only one retry is attempted before surfacing the UnknownError');
});

test('local workspace store preserves request-level QuotaExceededError without retrying', async () => {
  const fake = fakeIndexedDB();
  const context = require('node:vm').createContext({ indexedDB: fake.indexedDB, setTimeout, clearTimeout, queueMicrotask, structuredClone });
  require('node:vm').runInContext(fs.readFileSync(path.join(__dirname, '../../frontend/app-local-store.js'), 'utf8'), context);
  const store = await context.openLocalWorkspaceStore();
  await store.update(['synthetic-A', 'queue', 'op-1'], () => ({ count: 1 }));

  let runs = 0;
  fake.fail.request = { op: 'put', error: () => Object.assign(Error('Quota exceeded'), { name: 'QuotaExceededError' }) };
  await assert.rejects(
    store.update(['synthetic-A', 'queue', 'op-1'], value => { runs++; return { count: (value?.count || 0) + 1 }; }),
    error => error.name === 'QuotaExceededError' && /Quota exceeded/.test(error.message),
  );
  assert.equal(runs, 1, 'QuotaExceededError is never retried');
  assert.equal(fake.opens(), 1, 'no fresh connection is opened for non-transient request errors');
  assert.equal(fake.connections[0].closing, false);
  assert.equal((await store.list('synthetic-A', 'queue'))[0].count, 1, 'the failed write did not commit');
});

function syntheticToken(claims) {
  const part = Buffer.from(JSON.stringify(claims)).toString('base64url');
  return `header.${part}.signature`;
}

test('SPEC-129 the session takes the server spelling of the name and the permanent account ID from the token', () => {
  const stored = new Map();
  const context = require('node:vm').createContext({ atob, TextDecoder, Uint8Array, window: new EventTarget(),
    localStorage: { getItem: key => stored.get(key) ?? null, setItem: (key, value) => stored.set(key, value), removeItem: key => stored.delete(key) } });
  for (const file of ['app-lifecycle.js', 'app-state.js', 'app-session.js']) require('node:vm').runInContext(fs.readFileSync(path.join(__dirname, '../../frontend', file), 'utf8'), context);
  context.startAuthSession(syntheticToken({ sub: 'Rünner', aid: 'backup-synthetic-1' }), 'rünner');
  assert.equal(require('node:vm').runInContext('currentUser', context), 'Rünner', 'the name is the server spelling, not what was typed');
  assert.equal(stored.get('username'), 'Rünner');
  assert.equal(context.captureAuthSession().account, 'backup-synthetic-1');
  context.startAuthSession('not-a-token', 'typed');
  assert.equal(require('node:vm').runInContext('currentUser', context), 'typed', 'an unreadable token keeps the typed name');
  assert.equal(context.captureAuthSession().account, null);
});

test('SPEC-129 the workspace partition is the account ID and adopts any spelling of the same name once', async () => {
  const attached = [];
  const context = vm.createContext({ document: { getElementById: () => ({ value: '', dataset: {} }), querySelectorAll: () => [] },
    window: { location: { origin: 'https://example.test' } }, currentUser: 'Runner', authToken: 'token',
    captureAuthSession: () => ({ account: 'backup-synthetic-1' }), isCurrentAuthSession: () => false,
    registerFeatureReset() {}, newOperationKey: () => 'key', structuredClone, inlineEditors: new Map(), attached });
  vm.runInContext(fs.readFileSync('frontend/app-workspace.js', 'utf8'), context);
  vm.runInContext('localWorkspace.ready = true; localWorkspace.controller = { attach: async (...args) => { attached.push(args); return []; } };', context);
  await context.activateLocalWorkspace();
  const [account, legacy] = attached[0];
  assert.equal(account, 'https://example.test|aid:backup-synthetic-1');
  assert.equal(legacy('https://example.test|runner'), true);
  assert.equal(legacy('https://example.test|RUNNER'), true);
  assert.equal(legacy('https://example.test|Rünner'), false, 'only A-Z ignore case, like the server');
  assert.equal(legacy('https://example.test|other'), false);
  assert.equal(legacy('https://example.test|aid:backup-synthetic-2'), false, 'another account ID is never adopted');
  assert.equal(legacy('https://other.test|runner'), false, 'another site is never adopted');

  // The controller moves those partitions in before reading; records already in the account win.
  const fixture = await setup();
  await fixture.storage.update(['legacy-Runner', 'queue', 'op-1'], () => ({ key: ['legacy-Runner', 'queue', 'op-1'], status: 'pending' }));
  await fixture.storage.update(['legacy-runner', 'drafts', 'forms'], () => ({ key: ['legacy-runner', 'drafts', 'forms'], value: { forms: { run: { 'run-km': '5' } } } }));
  await fixture.storage.update(['aid:1', 'drafts', 'forms'], () => ({ key: ['aid:1', 'drafts', 'forms'], value: { forms: {} } }));
  await fixture.storage.update(['legacy-other', 'queue', 'op-2'], () => ({ key: ['legacy-other', 'queue', 'op-2'], status: 'pending' }));
  const controller = fixture.create();
  const records = await controller.attach('aid:1', name => ['legacy-Runner', 'legacy-runner'].includes(name));
  assert.deepEqual(records.map(row => row.key.join('/')).sort(), ['aid:1/drafts/forms', 'aid:1/queue/op-1']);
  assert.deepEqual(records.find(row => row.key[1] === 'drafts').value.forms, {}, 'the account record wins over a legacy one');
  assert.deepEqual([...fixture.storage.rows.values()].map(row => row.key[0]).sort(), ['aid:1', 'aid:1', 'legacy-other']);
});

test('SPEC-129 the IndexedDB store adopts legacy partitions in one transaction', async () => {
  const fake = fakeIndexedDB();
  const context = require('node:vm').createContext({ indexedDB: fake.indexedDB, setTimeout, clearTimeout, queueMicrotask, structuredClone });
  require('node:vm').runInContext(fs.readFileSync(path.join(__dirname, '../../frontend/app-local-store.js'), 'utf8'), context);
  const store = await context.openLocalWorkspaceStore();
  await store.update(['site|Runner', 'queue', 'op-1'], () => ({ status: 'pending', lease: 'tab', leaseUntil: 5 }));
  await store.update(['site|other', 'queue', 'op-2'], () => ({ status: 'pending' }));
  assert.equal(await store.adopt('site|aid:1', name => name === 'site|Runner'), 1);
  const moved = await store.list('site|aid:1', 'queue');
  assert.deepEqual(moved.map(row => [row.key, row.account, row.lease]), [[['site|aid:1', 'queue', 'op-1'], 'site|aid:1', 'tab']]);
  assert.equal((await store.list('site|Runner')).length, 0);
  assert.equal((await store.list('site|other')).length, 1);
  assert.equal(await store.adopt('site|aid:1', name => name === 'site|Runner'), 0, 'adopting again moves nothing');
});

test('SPEC-107 the goal form, shoe editor and account view register their workspace drafts', async () => {
  const calls = [];
  const elements = new Proxy({}, { get: (rows, id) => rows[id] ||= { value: '', textContent: '', dataset: {},
    classList: { contains: () => id === 'modal', add() {}, remove() {} } } });
  const context = vm.createContext({ document: { getElementById: id => elements[id], querySelectorAll: () => [] },
    window: { location: { origin: 'https://example.test' } }, currentUser: 'demo',
    captureAuthSession: () => ({}), isCurrentAuthSession: () => true, registerFeatureReset() {}, newOperationKey: () => 'key',
    readForm: ids => Object.fromEntries(ids.map(id => [id, elements[id].value])),
    formSnapshotMatches: (a, b) => JSON.stringify(a) === JSON.stringify(b), coreData: { runningGoal: { start_year: 2026, monthly_km: 100 } },
    goalFormValues: goal => ({ 'goal-start-year': String(goal.start_year), 'goal-monthly-km': String(goal.monthly_km) }),
    prepareGoalForm: () => calls.push('prepare'), setGoalField: (id, value) => calls.push(`${id}=${value}`),
    getFormDraft: () => ({ reset: () => calls.push('reset') }),
    getSelectedCategories: () => ['Daily'],
    shoeModal: { context: { shoe: { id: 7 } }, mode: 'edit', formIds: { model: 'f-model' },
      openForEdit: shoe => calls.push(`edit ${shoe.id}`), openForCreate: () => calls.push('create') },
    renderEmailSection: async () => { calls.push('email'); }, renderTimeZoneSection: () => calls.push('timezone'),
    loadWorkspaceHistory: async () => {},
    inlineEditors: new Map(), structuredClone,
  });
  vm.runInContext(fs.readFileSync('frontend/app-workspace.js', 'utf8'), context);
  vm.runInContext(featureRegistrations(/^appWorkspace\.(?:registerWorkspaceForm|registerWorkspaceEditor|onWorkspaceModalOpen)\(/gm), context);
  assert.deepEqual([...vm.runInContext('Object.keys(workspaceForms)', context)], ['run', 'goal']);
  const saved = [];
  vm.runInContext("localWorkspace.controller = { account: 'a', save: async (...args) => { saves.push(args); } };", Object.assign(context, { saves: saved }));
  elements['goal-start-year'].value = '2026'; elements['goal-monthly-km'].value = '100'; elements['f-model'].value = 'Rider';
  context.persistWorkspaceDrafts();
  let snapshot = saved.at(-1)[2];
  assert.equal(snapshot.forms.goal, undefined, 'a goal form equal to the saved goal is not a draft');
  assert.deepEqual(snapshot.editors['shoe:7'], { kind: 'shoe', base: { id: 7 }, mode: 'edit', values: { 'f-model': 'Rider' }, categories: ['Daily'] });
  elements['goal-monthly-km'].value = '150';
  context.persistWorkspaceDrafts();
  snapshot = saved.at(-1)[2];
  assert.equal(snapshot.forms.goal['goal-monthly-km'], '150');
  vm.runInContext("workspaceFormAdapters.goal.restore('goal-monthly-km', '150'); workspaceFormAdapters.goal.reset();", context);
  context.closeWorkspaceModal = () => {}; context.renderWorkspaceQueue = async () => {};
  context.resumeWorkspaceEditor('shoe:7');
  context.openWorkspaceModal();
  assert.deepEqual(calls, ['prepare', 'goal-monthly-km=150', 'reset', 'prepare', 'edit 7', 'timezone', 'email']);
  assert.equal(elements['f-model'].value, 'Rider', 'the draft values return after the editor reopens');
  const source = fs.readFileSync('frontend/app-workspace.js', 'utf8');
  assert.doesNotMatch(source, /shoeModal|goalFormValues|prepareGoalForm|setGoalField|renderEmailSection|getSelectedCategories/);
});

test('SPEC-108 runs and sign-in hooks reach the workspace only through registrations', () => {
  const calls = [];
  const elements = new Proxy({}, { get: (rows, id) => rows[id] ||= { value: '', textContent: '', dataset: {},
    classList: { contains: () => id === 'run-modal', add: () => calls.push(`show ${id}`), remove() {} } } });
  const context = vm.createContext({ document: { getElementById: id => elements[id], querySelectorAll: () => [] },
    captureAuthSession: () => ({}), isCurrentAuthSession: () => true, registerFeatureReset() {}, newOperationKey: () => 'key',
    readForm: ids => Object.fromEntries(ids.map(id => [id, elements[id].value])),
    runController: { editor: { id: 3, version: 2, date: '2026-11-01', km: 10, shoe_id: 7, duration_seconds: 3000, activity_type: 'trail', extra: 'x' },
      openEditor: base => calls.push(`open ${base.id}`), state: {} },
    selectedRunMonth: () => '2026-11', allRunShoes: () => [{ id: 7 }], formatRunDuration: seconds => `${seconds}s`,
    showEditedRunDate: run => calls.push(`date ${run.date}`),
    populateRunShoeSelects: id => calls.push(`shoes ${id}`), updateRunFormHints: prefix => calls.push(`hints ${prefix}`),
    applyCoreResource() {}, inlineEditors: new Map(), activateLocalWorkspace: async () => calls.push('activate'),
    refreshAdminEntry: async () => calls.push('admin'), loadRegistrationMode: async () => calls.push('mode'),
    restoreAccountTimeZone: () => calls.push('zone'),
    restoreAgentChat: () => calls.push('chat'), loadAgentModels: async () => calls.push('models'),
  });
  vm.runInContext(fs.readFileSync('frontend/app-workspace.js', 'utf8'), context);
  context.persistWorkspaceDrafts = () => calls.push('persist');
  context.activateLocalWorkspace = async () => { calls.push('activate'); };
  vm.runInContext(featureRegistrations(/^appWorkspace\.(?:registerWorkspaceRuns|registerWorkspaceEditor)\(/gm), context);
  const draft = context.captureWorkspaceEditor();
  assert.deepEqual(JSON.parse(JSON.stringify(draft)), { kind: 'run', values: { 'edit-run-date': '', 'edit-run-km': '', 'edit-run-activity': '',
    'edit-run-duration': '', 'edit-run-shoe': '' },
    base: { id: 3, version: 2, date: '2026-11-01', km: 10, shoe_id: 7, duration_seconds: 3000, activity_type: 'trail' } });
  vm.runInContext("localWorkspace.editors['run:3'] = draft;", Object.assign(context, { draft: { ...draft, values: { 'edit-run-km': '12' } } }));
  context.closeWorkspaceModal = () => {};
  context.resumeWorkspaceEditor('run:3');
  assert.deepEqual(calls.splice(0), ['open 3', 'date 2026-11-01', 'shoes 7', 'show run-modal', 'hints edit-run']);
  assert.equal(elements['edit-run-duration'].value, '3000s'); assert.equal(elements['edit-run-km'].value, '12');
  assert.equal(context.applyLocalResource('runs', { month: '2026-11', rows: [1], summary: {}, hasMore: false }), true);
  assert.deepEqual(JSON.parse(JSON.stringify(context.runController.state)), { rows: [1], summary: {}, hasMore: false, offset: 0 });
  // Sign-in hooks: drafts are saved before a session ends; workspace, account, then the AI
  // conversation (SPEC-135) react to the app view.
  vm.runInContext(`const authViewHooks = { sessionEnding: [], appShown: [], registerShown: [] };
    ${['onAuthView', 'runAuthViewHooks'].map(extract).join('\n')}
    ${featureRegistrations(/^appAuth\.onAuthView\(/gm)}
    runAuthViewHooks('sessionEnding'); runAuthViewHooks('appShown'); runAuthViewHooks('registerShown');`, context);
  assert.deepEqual(calls, ['persist', 'activate', 'zone', 'admin', 'chat', 'models', 'mode']);
  for (const [file, names] of [['frontend/app-workspace.js', /runController|selectedRunMonth|allRunShoes|formatRunDuration|populateRunShoeSelects|updateRunActivityHint|updateRunFormHints/],
    ['frontend/app-auth.js', /persistWorkspaceDrafts|activateLocalWorkspace|refreshAdminEntry|loadRegistrationMode|function captureAuthSession/],
    ['frontend/app-api.js', /clearAuth|showLoginView/]]) {
    assert.doesNotMatch(fs.readFileSync(file, 'utf8').replace(/\/\/.*$/gm, ''), names, file);
  }
});

test('SPEC-171 deleting an account clears and detaches the local workspace so sign-out never re-saves drafts', async () => {
  const { createWorkspaceController } = await import('../../frontend/runtime/workspace-controller.mjs');
  const records = new Map();
  const storage = {
    list: async (account, kind) => [...records.values()].filter(row => row.key[0] === account && (!kind || row.key[1] === kind)),
    update: async (key, fn) => { const id = JSON.stringify(key); const next = fn(records.get(id)); if (next) records.set(id, next); },
    clear: async account => { for (const [id, row] of records) if (row.key[0] === account) records.delete(id); },
  };
  const session = { generation: 1, token: 'synthetic', name: 'runner', account: 'aid-1' };
  const controller = createWorkspaceController({
    storage, session: { capture: () => session, current: value => value === session },
    clock: () => 1000, newKey: () => 'op-1', send: async () => ({}),
  });
  await controller.attach('http://test.local|aid:aid-1');

  const elements = new Proxy({}, { get: (rows, id) => rows[id] ||= { id, value: '', textContent: '', dataset: {}, classList: { contains: () => false, add() {}, remove() {} }, replaceChildren() {} } });
  elements['run-km'].value = '12.34';
  const context = vm.createContext({
    document: { getElementById: id => elements[id], querySelectorAll: () => [], addEventListener() {} },
    window: { location: { origin: 'http://test.local' }, addEventListener() {} },
    captureAuthSession: () => session, isCurrentAuthSession: value => value === session,
    registerFeatureReset() {}, registerDataHooks() {}, onAuthView() {}, registerDialog() {}, registerUiActions() {},
    newOperationKey: () => 'draft-1',
    readForm: ids => Object.fromEntries(ids.map(id => [id, elements[id].value])),
    activeInlineDraft: () => null,
  });
  vm.runInContext(fs.readFileSync('frontend/app-workspace.js', 'utf8'), context);
  vm.runInContext(runFormRegistration(), context);
  context._controller = controller;
  vm.runInContext('localWorkspace.controller = _controller; localWorkspace.editors = { "run:1": { kind: "run" } };', context);

  context.persistWorkspaceDrafts();
  assert.equal(records.size, 1, 'drafts are written before account deletion');

  await context.forgetLocalWorkspace();
  assert.equal(records.size, 0, 'forgetLocalWorkspace clears IndexedDB records');
  assert.equal(controller.account, null, 'workspace detaches immediately after clearing');

  // Signing out triggers sessionEnding -> persistWorkspaceDrafts while run-km still holds 12.34.
  context.persistWorkspaceDrafts();
  assert.equal(records.size, 0, 'sign-out after account deletion never writes drafts back');
});

test('SPEC-172 deleting the account wipes a run being synced and nothing comes back', async () => {
  const gate = deferred(); let sends = 0;
  const fixture = await setup(undefined, async () => { sends++; await gate.promise; });
  const controller = fixture.create(), other = fixture.create();
  await controller.attach('A');
  await controller.save('drafts', 'forms', { forms: { run: { 'run-km': '5' } }, editors: {} });
  await controller.enqueue({ date: '2026-12-24', km: 5, shoe_id: 1 }, 'deleted-account-run-01');
  const syncing = controller.flush(); await new Promise(resolve => setImmediate(resolve));
  assert.equal(sends, 1);
  await assert.rejects(controller.clear(), error => error.code === 'workspace_refusal');
  const wiping = controller.forget();
  assert.equal(controller.account, null, 'it detaches before the wipe, so no late save follows it');
  await controller.save('drafts', 'forms', { forms: {}, editors: {} });
  await wiping;
  assert.equal(fixture.storage.rows.size, 0);
  gate.resolve(); await syncing;
  assert.equal(fixture.storage.rows.size, 0, 'the send in flight does not restore its record');
  await other.attach('B'); await other.save('resource', 'shoes', []);
  await controller.forget();
  assert.equal(fixture.storage.rows.size, 1, 'a detached workspace wipes nothing');
});

test('SPEC-172 clearing the local data refreshes the pace preview, a refused clear leaves the form alone', async () => {
  const { context, elements, controller } = workspaceSyncContext();
  let failure = Object.assign(Error('紀錄正在同步，請完成後再清除'), { code: 'workspace_refusal' }), hints = 0;
  controller.clear = async () => { if (failure) throw failure; };
  context.confirm = () => true;
  context.registerWorkspaceRuns({ shoes: () => [], formRestored() {} });
  context.updateRunFormHints = form => { assert.equal(form, 'run'); hints++; };
  elements['run-km'].value = '5'; elements['run-duration'].value = '25:00';
  await context.clearLocalWorkspace();
  assert.equal(elements['workspace-sync-status'].textContent, '紀錄正在同步，請完成後再清除');
  assert.equal(elements['run-km'].value, '5');
  assert.equal(hints, 0);
  failure = null;
  await context.clearLocalWorkspace();
  assert.equal(elements['run-km'].value + elements['run-duration'].value, '');
  assert.equal(hints, 1, 'the pace preview follows the emptied fields');
});

async function workspaceBridgeFixture(send) {
  const { createWorkspaceController } = await import('../../frontend/runtime/workspace-controller.mjs');
  const { createFormOperations, matchesSnapshot } = await import('../../frontend/runtime/form-operations.mjs');
  const storage = memoryStore();
  let session = { generation: 1, token: 'tok-A', name: 'alice', account: 'aid-A' };
  let now = 1000, keySeq = 0;
  const makeNode = (id = '') => ({
    id, value: '', textContent: '', innerHTML: '', disabled: false, dataset: {}, children: [],
    classList: { add() {}, remove() {} },
    append(...items) { this.children.push(...items); },
    replaceChildren() { this.children = []; this.textContent = ''; },
    setAttribute(name, value) { this[name] = value; },
  });
  const elements = new Proxy({}, { get: (rows, id) => rows[id] ||= makeNode(id) });
  const formOps = new Map();
  const context = vm.createContext({
    document: { getElementById: id => elements[id], createElement: tag => makeNode(tag) },
    window: { location: { origin: 'https://example.test' } },
    navigator: { onLine: true },
    captureAuthSession: () => session,
    isCurrentAuthSession: value => value.generation === session.generation && value.account === session.account,
    registerFeatureReset() {}, registerDataHooks() {}, onAuthView() {}, registerDialog() {}, registerUiActions() {},
    appApi: { newOperationKey: () => `op-${++keySeq}` },
    appForms: {
      readForm: ids => Object.fromEntries(ids.map(id => [id, elements[id].value])),
      formSnapshotMatches: matchesSnapshot,
      getFormOperations: name => {
        if (!formOps.has(name)) {
          formOps.set(name, createFormOperations({ capture: () => session, current: value => value.generation === session.generation && value.account === session.account }));
        }
        return formOps.get(name);
      },
    },
    appInlineEdits: { activeInlineDraft: () => null },
    appShell: { refreshPanels() {}, refreshCoreData: async () => {} },
    shoeFormat: { shoeLabel: shoe => shoe.name },
    esc: text => String(text),
    confirm: () => true,
    structuredClone,
  });
  vm.runInContext(fs.readFileSync('frontend/app-workspace.js', 'utf8'), context, { filename: 'app-workspace.js' });
  vm.runInContext(runFormRegistration(), context);
  const controller = createWorkspaceController({
    storage, send,
    session: { capture: () => session, current: value => value.generation === session.generation && value.account === session.account },
    clock: () => now, newKey: () => `key-${++keySeq}`,
    changed: () => { void context.renderWorkspaceQueue(); },
  });
  await controller.attach('https://example.test|aid:aid-A');
  context._controller = controller;
  vm.runInContext('localWorkspace.ready = true; localWorkspace.controller = _controller;', context);
  return {
    context, elements, storage, controller,
    errorText: () => vm.runInContext('localWorkspace.error', context),
    flush: () => new Promise(resolve => setImmediate(resolve)),
  };
}

test('TENG-59 workspace refusals show sync feedback without setting storage failure', async () => {
  const gate = deferred();
  const fixture = await workspaceBridgeFixture(async () => { await gate.promise; });
  const { context, elements, controller } = fixture;

  // Step 1: enqueue one run; status shows pending count.
  await controller.enqueue({ date: '2026-12-24', km: 5, shoe_id: 1 }, 'op-sync-1');
  await context.renderWorkspaceQueue();
  assert.equal(elements['workspace-status'].textContent, '1 筆跑步只存在這台裝置，尚未送到雲端');

  // Step 2: start syncing, then try remove and clear while the lease is active.
  const syncing = context.syncWorkspace({ manual: true });
  await fixture.flush();
  assert.equal(elements['workspace-sync'].disabled, true);
  assert.equal(elements['workspace-sync'].textContent, '處理中…');

  const removeButton = elements['workspace-queue'].children[0].children.find(btn => btn.textContent === '移除本機待送出紀錄');
  await removeButton.onclick();
  await fixture.flush();
  assert.equal(elements['workspace-sync-status'].textContent, '紀錄正在同步，請稍後再試');
  assert.equal(fixture.errorText(), '');
  assert.equal(elements['workspace-status'].textContent, '1 筆跑步只存在這台裝置，尚未送到雲端');
  assert.equal(elements['workspace-sync'].disabled, true, 'sync button stays disabled while sync is in flight');
  assert.equal(elements['workspace-sync'].textContent, '處理中…');

  await context.clearLocalWorkspace();
  await fixture.flush();
  assert.equal(elements['workspace-sync-status'].textContent, '紀錄正在同步，請完成後再清除');
  assert.equal(fixture.errorText(), '');
  assert.equal(elements['workspace-status'].textContent, '1 筆跑步只存在這台裝置，尚未送到雲端');
  assert.equal(elements['workspace-sync'].disabled, true);

  // Direct controller refusals carry code === 'workspace_refusal'.
  await assert.rejects(controller.remove('op-sync-1'), err => err.code === 'workspace_refusal' && /正在同步/.test(err.message));
  await assert.rejects(controller.clear(), err => err.code === 'workspace_refusal' && /正在同步/.test(err.message));
  await assert.rejects(controller.resolve('op-sync-1', 2), err => err.code === 'workspace_refusal' && /請先確認這筆紀錄的同步結果/.test(err.message));

  // Step 3: sync finishes and status returns to normal.
  gate.resolve();
  await syncing;
  await fixture.flush();
  assert.equal(fixture.errorText(), '');
  assert.equal(elements['workspace-sync-status'].textContent, '已同步 1 筆跑步紀錄，沒有待送跑步。');
  assert.equal(elements['workspace-status'].textContent, '已連線；新增成功的跑步會直接存到雲端');
  assert.equal(elements['workspace-sync'].disabled, false);
  assert.equal(elements['workspace-sync'].textContent, '更新雲端資料');

  // Step 4: resolve refusal on a stale blocked item also stays out of localWorkspace.error.
  const blockedFixture = await workspaceBridgeFixture(async () => { throw Object.assign(Error('Shoe deleted'), { status: 404 }); });
  blockedFixture.context.registerWorkspaceRuns({ month: () => '2026-12', applyCachedPage() {}, shoes: () => [{ id: 2, name: 'Shoe B' }], formRestored() {} });
  await blockedFixture.controller.enqueue({ date: '2026-12-24', km: 8, shoe_id: 1 }, 'op-blocked-1');
  await blockedFixture.controller.flush();
  await blockedFixture.context.renderWorkspaceQueue();
  const card = blockedFixture.elements['workspace-queue'].children[0];
  const [, select, retry] = card.children;
  select.value = '2';
  // Another tab already removed the blocked row before this button was clicked.
  await blockedFixture.controller.remove('op-blocked-1');
  await retry.onclick();
  await blockedFixture.flush();
  assert.equal(blockedFixture.elements['workspace-sync-status'].textContent, '請先確認這筆紀錄的同步結果');
  assert.equal(blockedFixture.errorText(), '');
  assert.equal(blockedFixture.elements['workspace-status'].textContent, '已連線；新增成功的跑步會直接存到雲端');
});

test('TENG-59 real storage errors still surface and clearLocalWorkspace clears them on success', async () => {
  const fixture = await workspaceBridgeFixture(async () => {});
  const { context, elements, storage, controller } = fixture;

  await controller.enqueue({ date: '2026-12-24', km: 6, shoe_id: 1 }, 'op-quota-1');
  await context.renderWorkspaceQueue();

  // Genuine storage failure on remove still sets localWorkspace.error.
  storage.setFailure(true);
  const removeButton = elements['workspace-queue'].children[0].children.find(btn => btn.textContent === '移除本機待送出紀錄');
  await removeButton.onclick();
  await fixture.flush();
  assert.equal(fixture.errorText(), '本機儲存失敗，請保留目前輸入內容：quota');
  assert.equal(elements['workspace-status'].textContent, '本機儲存失敗，請保留目前輸入內容：quota');

  // Once storage works again, a successful clearLocalWorkspace clears the stale storage error.
  storage.setFailure(false);
  elements['workspace-sync-status'].textContent = '紀錄正在同步，請完成後再清除';
  await context.clearLocalWorkspace();
  await fixture.flush();
  assert.equal(fixture.errorText(), '');
  assert.equal(elements['workspace-status'].textContent, '已連線；新增成功的跑步會直接存到雲端');
  assert.equal(elements['workspace-sync-status'].textContent, '');
});

test('SPEC-192 a run the server refuses goes back to its form, one it could not reach waits in the queue', async () => {
  const run = { date: '2026-12-24', km: 8, shoe_id: 1 };
  const refusal = Object.assign(Error('找不到這雙鞋'), { status: 404 });
  const refused = await workspaceBridgeFixture(async () => { throw refusal; });
  refused.context.requireAuthSession = () => {};
  refused.context.activateLocalWorkspace = async () => {};
  const { context, elements, controller, storage } = refused;
  elements['run-km'].value = '8';
  await assert.rejects(context.submitWorkspaceRun('/runs', run, { idempotencyKey: 'op-refused' }), { message: '找不到這雙鞋' });
  await refused.flush();
  assert.deepEqual(await controller.read('queue'), [], 'the form keeps the run, the queue does not');
  const [drafts] = await controller.read('drafts');
  assert.equal(drafts.value.forms.run['run-km'], '8', 'the draft can be saved again');
  assert.ok(storage);

  const offline = await workspaceBridgeFixture(async () => { throw Error('network'); });
  offline.context.requireAuthSession = () => {};
  offline.context.activateLocalWorkspace = async () => {};
  const answer = await offline.context.submitWorkspaceRun('/runs', run, { idempotencyKey: 'op-waiting' });
  assert.equal(answer.queued, true);
  assert.equal((await offline.controller.read('queue')).length, 1);
});

test('SPEC-193 a run already in the queue is not saved as a draft again; the next one is', async () => {
  const run = { date: '2026-12-24', km: 8, shoe_id: 1 };
  const { context, elements, controller } = await workspaceBridgeFixture(async () => { throw Error('network'); });
  context.requireAuthSession = () => {};
  context.activateLocalWorkspace = async () => {};
  const draft = async () => (await controller.read('drafts'))[0]?.value.forms.run;
  const sent = [];
  context._spy = Object.create(controller, { save: { value: (...args) => { sent.push(args[2]); return controller.save(...args); } } });
  vm.runInContext('localWorkspace.controller = _spy;', context);
  elements['run-km'].value = '8';
  context.persistWorkspaceDrafts({ target: { id: 'run-km' } });
  assert.equal((await draft())['run-km'], '8');
  assert.equal((await context.submitWorkspaceRun('/runs', run, { idempotencyKey: 'op-queued' })).queued, true);
  // The page is hidden before the form is emptied: the queued run must not come back as a draft.
  context.persistWorkspaceDrafts();
  assert.equal(sent.at(-1).forms.run, undefined, 'the page itself leaves it out; the store refuses it as well');
  assert.equal(await draft(), undefined);
  elements['run-km'].value = '9';
  context.persistWorkspaceDrafts({ target: { id: 'run-km' } });
  assert.equal((await draft())['run-km'], '9');
});

test('SPEC-193 a run and a goal draft both return through the form that registered them', async () => {
  const { createWorkspaceController } = await import('../../frontend/runtime/workspace-controller.mjs');
  const { context, elements, storage } = await workspaceBridgeFixture(async () => {});
  const goals = [];
  let restored = 0;
  context.registerWorkspaceForm('goal', ['goal-monthly-km'], { isDraft: () => false, restore: (id, value) => goals.push([id, value]), reset() {} });
  context.registerWorkspaceRuns({ month: () => '2026-12', applyCachedPage() {}, shoes: () => [], formRestored: () => { restored++; } });
  const account = 'https://example.test|aid:aid-A';
  await storage.update([account, 'drafts', 'forms'], () => ({ key: [account, 'drafts', 'forms'],
    value: { runDraftId: 'draft-9', forms: { run: { 'run-km': '12.5', 'run-shoe': '4' }, goal: { 'goal-monthly-km': '180' }, removed: { x: '1' } } } }));
  context._controller = createWorkspaceController({ storage, send: async () => {}, clock: () => 1000, newKey: () => 'key',
    session: { capture: () => context.captureAuthSession(), current: value => context.isCurrentAuthSession(value) } });
  vm.runInContext('localWorkspace.controller = _controller;', context);
  await context.activateLocalWorkspace();
  assert.equal(vm.runInContext('localWorkspace.error', context), '');
  assert.deepEqual([elements['run-km'].value, elements['run-shoe'].value], ['12.5', '4']);
  assert.deepEqual(goals, [['goal-monthly-km', '180']]);
  assert.equal(restored, 1);
});

test('SPEC-192 clearing without local storage explains itself instead of failing', async () => {
  const { context, elements } = await workspaceBridgeFixture(async () => {});
  let asked = 0;
  context.confirm = () => { asked++; return true; };
  vm.runInContext('localWorkspace.controller = null;', context);
  await context.clearLocalWorkspace();
  assert.equal(elements['workspace-sync-status'].textContent, '這個瀏覽器無法使用本機儲存，沒有可清除的資料。');
  assert.equal(asked, 0);
});

test('SPEC-192 older history that fails to load leaves the rows above it', async () => {
  const makeElement = () => ({ children: [], textContent: '', hidden: false,
    append(...items) { for (const item of items) { item.parent = this; this.children.push(item); } },
    remove() { this.parent.children = this.parent.children.filter(child => child !== this); },
    setAttribute() {}, replaceChildren() { this.children = []; this.textContent = ''; } });
  const elements = { 'workspace-history': makeElement(), 'history-more': makeElement() };
  const event = id => ({ id, entity: 'runs', entity_id: id, action: 'insert', reason: 'runs.create', after: {} });
  let fail = false;
  const context = vm.createContext({
    document: { getElementById: id => elements[id], createElement: makeElement },
    captureAuthSession: () => ({}), isCurrentAuthSession: () => true, registerFeatureReset() {},
    formatLocalTimestamp: value => value,
    apiGet: async url => {
      if (fail) throw Error('offline');
      return url.includes('before=') ? { rows: [event(1)], next_cursor: null } : { rows: [event(3), event(2)], next_cursor: 2 };
    },
  });
  vm.runInContext(fs.readFileSync('frontend/app-history.js', 'utf8'), context);
  const rows = elements['workspace-history'];
  await context.loadWorkspaceHistory();
  fail = true; await context.loadWorkspaceHistory(true); await context.loadWorkspaceHistory(true);
  assert.equal(rows.children.length, 3, 'two rows and one message');
  assert.equal(rows.children[2].textContent, '載入異動失敗：offline');
  assert.equal(elements['history-more'].hidden, false, 'the button tries again');
  fail = false; await context.loadWorkspaceHistory(true);
  assert.equal(rows.children.length, 3);
  assert.match(rows.children[2].children[0].textContent, /#1 · 新增/);
});

test('SPEC-193 a history that cannot be opened again offers no older rows', async () => {
  const elements = { 'workspace-history': { textContent: '', children: [], append() {}, replaceChildren() { this.textContent = ''; } }, 'history-more': { hidden: true } };
  let fail = false;
  const context = vm.createContext({
    document: { getElementById: id => elements[id], createElement: () => ({ append() {}, setAttribute() {} }) },
    formatLocalTimestamp: value => value,
    apiGet: async () => { if (fail) throw Error('offline'); return { rows: [], next_cursor: 9 }; },
  });
  vm.runInContext(fs.readFileSync('frontend/app-history.js', 'utf8'), context);
  await context.loadWorkspaceHistory();
  assert.equal(elements['history-more'].hidden, false);
  context.resourceStore.invalidate(['history']);
  fail = true; await context.loadWorkspaceHistory();
  assert.match(elements['workspace-history'].textContent, /offline/);
  assert.equal(elements['history-more'].hidden, true, 'the rows it would continue are gone');
  assert.equal(vm.runInContext('workspaceHistory.cursor', context), null);
});

test('SPEC-192 a restore gets the time a 10 MB file needs', () => {
  const source = fs.readFileSync('frontend/app-account-restore.js', 'utf8');
  assert.match(source, /preview: [^\n]*\{ timeoutMs: appApi\.TRANSFER_TIMEOUT_MS \}\),/);
  assert.match(source, /apply: [^\n]*timeoutMs: appApi\.TRANSFER_TIMEOUT_MS \}\),/);
});

// A <select> as a browser keeps it: only a listed option can be its value, and new options select
// the first one.
function browserSelect() {
  let options = [], value = '';
  const parse = html => [...html.matchAll(/<option value="([^"]*)"/g)].map(match => match[1]);
  return { dataset: {}, html: '',
    get value() { return value; }, set value(next) { value = options.includes(String(next)) ? String(next) : ''; },
    get innerHTML() { return this.html; }, set innerHTML(html) { this.html = html; options = parse(html); value = options[0] ?? ''; },
    insertAdjacentHTML(position, html) { assert.equal(position, 'afterbegin'); this.html = html + this.html; options = [...parse(html), ...options]; value = options[0]; },
  };
}

// TENG-103: an account opens with a run draft (shoe 42) while the real shell owns presses and panels.
async function draftShoePage({ cached = null, panel = 'runs', shoe = '42' } = {}) {
  const { createWorkspaceController } = await import('../../frontend/runtime/workspace-controller.mjs');
  const { context, elements, storage } = await workspaceBridgeFixture(async () => {});
  const account = 'https://example.test|aid:aid-A', listeners = {}, timers = new Map();
  const page = { panel }, select = elements['run-shoe'] = browserSelect();
  elements['edit-run-shoe'] = browserSelect();
  const put = (kind, name, value) => storage.update([account, kind, name], () => ({ key: [account, kind, name], value }));
  if (cached) await put('resource', 'shoes', cached);
  await put('drafts', 'forms', { runDraftId: 'draft-9', forms: { run: { 'run-km': '12.5', 'run-activity': 'trail', 'run-shoe': shoe } } });
  context.coreData = { shoes: [], retiredShoes: [] };
  context.window.addEventListener = (type, listener) => { listeners[type] = listener; };
  context.document.querySelector = () => ({ dataset: { panel: page.panel } });
  Object.assign(context, { currentTheme: 'dark', appCalendar: { localDateISO: () => '2026-12-31' }, updateRunFormHints() {}, updateRunDateWarning() {},
    lastActivityTypeForShoe: () => 'road', runController: { state: { rows: [] } },
    setTimeout: job => { timers.set(timers.size + 1, job); return timers.size; }, clearTimeout: id => timers.delete(id),
    appFeatures: { panelHooksFor: name => (name === 'runs' ? [{ render: () => context.populateRunShoeSelects() }] : []), notifyDataHooks() {} },
    appResources: { applyCoreResource: (name, value) => { if (name === 'shoes') context.coreData = { shoes: value, retiredShoes: [] }; } } });
  const shell = fs.readFileSync('frontend/app-core.js', 'utf8');
  vm.runInContext('let panelRevision = 0; const renderedPanels = new Map();\n'
    + shell.slice(shell.indexOf('const PRESS_LIMIT_MS'), shell.indexOf('function invalidatePanels('))
    + ['invalidatePanels', 'refreshPanels', 'renderActivePanel', 'allRunShoes', 'populateRunShoeSelects', 'onRunShoeChange'].map(extract).join('\n'), context);
  context.appShell = { refreshPanels: context.refreshPanels, refreshCoreData: async () => {} };
  context._controller = createWorkspaceController({ storage, send: async () => {}, clock: () => 1000, newKey: () => 'key',
    session: { capture: () => context.captureAuthSession(), current: value => context.isCurrentAuthSession(value) } });
  vm.runInContext('localWorkspace.controller = _controller;', context);
  return { context, elements, select, press: type => listeners[type]({ pointerType: 'touch' }),
    release() { const due = [...timers.values()]; timers.clear(); due.forEach(job => job()); },
    async open() { await context.activateLocalWorkspace(); assert.equal(vm.runInContext('localWorkspace.error', context), ''); },
    show(name) { page.panel = name; context.renderActivePanel(); },
    arrive(shoes) { context.coreData = { shoes, retiredShoes: [] }; context.refreshPanels('shoes'); },
    async savedShoe() { context.persistWorkspaceDrafts(); return (await context._controller.read('drafts'))[0].value.forms.run['run-shoe']; },
  };
}
const SHOES = [{ id: 7, name: 'Other' }, { id: 42, name: 'Draft' }];
const DELETED = /原鞋款已刪除，請重新選擇/;
function assertDraftShoe({ select, elements }) {
  assert.equal(select.value, '42');
  assert.doesNotMatch(select.innerHTML, DELETED);
  assert.deepEqual({ ...select.dataset }, {}, 'nothing stays pending or marked');
  assert.equal(elements['run-activity'].value, 'trail', 'the draft keeps its own type');
}

test('TENG-103 a draft restored while a press holds the redraw keeps its shoe', async () => {
  const page = await draftShoePage({ cached: SHOES });
  page.press('pointerdown'); page.press('pointerup');
  await page.open();
  assert.equal(page.select.value, '', 'the menu is not drawn yet');
  assert.equal(page.select.dataset.requiresSelection, undefined);
  page.release();
  assertDraftShoe(page);
});

test('TENG-103 a draft restored behind another tab keeps its shoe', async () => {
  const page = await draftShoePage({ cached: SHOES, panel: 'monthly' });
  await page.open();
  assert.equal(page.select.value, '');
  page.show('runs');
  assertDraftShoe(page);
});

test('TENG-103 a draft restored before any shoe is loaded keeps its shoe, also when saved again meanwhile', async () => {
  const page = await draftShoePage();
  page.show('runs'); // the menu says there is no shoe yet
  await page.open();
  page.context.refreshPanels('goal');
  assert.match(page.select.innerHTML, /請先新增跑鞋/);
  assert.doesNotMatch(page.select.innerHTML, DELETED);
  assert.equal(await page.savedShoe(), '42', 'a draft saved while waiting does not lose the shoe');
  page.arrive(SHOES);
  assertDraftShoe(page);
});

test('TENG-103 a draft shoe that is really gone still asks for a choice, until a newer list has it', async () => {
  const page = await draftShoePage({ cached: [SHOES[0]] });
  await page.open();
  page.arrive([SHOES[0]]);
  assert.equal(page.select.value, '');
  assert.match(page.select.innerHTML, DELETED);
  assert.equal(page.select.dataset.requiresSelection, 'true');
  page.arrive(SHOES); // the cached list was older than the shoe
  assertDraftShoe(page);
});

test('TENG-103 the shoe the user picks, or an emptied form, replaces the pending one', async () => {
  const picked = await draftShoePage({ cached: [SHOES[0]] });
  await picked.open();
  picked.select.value = '7';
  assert.equal(await picked.savedShoe(), '7');
  picked.context.onRunShoeChange('run');
  picked.arrive(SHOES);
  assert.equal(picked.select.value, '7');
  assert.equal(picked.select.dataset.pendingShoe, undefined);

  const removed = await draftShoePage({ cached: [SHOES[0]] });
  await removed.open();
  removed.select.value = '7';
  removed.context.onRunShoeChange('run');
  removed.arrive([SHOES[1]]); removed.arrive([SHOES[1]]);
  assert.equal(removed.select.value, '', 'the picked shoe is gone: the draft one does not come back unasked');
  assert.match(removed.select.innerHTML, DELETED);

  const cleared = await draftShoePage();
  await cleared.open();
  assert.equal(cleared.select.dataset.pendingShoe, '42');
  await cleared.context.clearLocalWorkspace();
  cleared.arrive(SHOES);
  assert.equal(cleared.select.value, '7', 'a new form starts with the first shoe');
});
