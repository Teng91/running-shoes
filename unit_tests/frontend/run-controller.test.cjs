const { test, assert, vm, extract, runContext, editContext } = require('./helpers.cjs');

function draftContext() {
  const nodes = {
    'run-error': {}, 'run-date': { value: '2026-01-05' }, 'run-km': { value: '5' }, 'run-duration': { value: '' },
    'run-shoe': { value: '1' }, 'run-month': { value: '2026-01' }, 'add-run-btn': {}, 'run-activity': { value: 'road' },
  };
  let finish;
  const context = runContext({ document: { getElementById: id => nodes[id] },
    localDateISO: () => '2026-10-22', refreshDateLimits() {}, loadData: async () => {},
    captureAuthSession: () => ({}), isCurrentAuthSession: () => true,
    apiPost: () => new Promise(resolve => finish = resolve),
  });
  vm.runInContext(extract('addRun'), context);
  return { context, nodes, finish: result => finish(result) };
}

test('SPEC-020 successful run creation preserves newly typed distance, date and shoe drafts', async () => {
  for (const [field, value] of [['km', '8'], ['date', '2026-01-06'], ['duration', '32:00'], ['shoe', '2']]) {
    const fixture = draftContext();
    const saving = fixture.context.addRun();
    fixture.nodes['run-' + field].value = value;
    fixture.finish(); await saving;
    assert.equal(fixture.nodes['run-' + field].value, value);
    assert.equal(fixture.nodes['run-km'].value, field === 'km' ? '8' : '5');
    assert.equal(fixture.nodes['add-run-btn'].disabled, false);
  }
});

test('SPEC-020 successful run creation clears unchanged input but preserves a newly selected month', async () => {
  const fixture = draftContext();
  const saving = fixture.context.addRun();
  fixture.nodes['run-month'].value = '2026-02';
  fixture.finish(); await saving;
  assert.equal(fixture.nodes['run-km'].value, '');
  assert.equal(fixture.nodes['run-month'].value, '2026-02');
});

test('SPEC-174 a run queued offline leaves the shown month; a saved one moves to its month', async () => {
  for (const [queued, month, loads] of [[true, '2026-02', 0], [false, '2026-01', 1]]) {
    let loaded = 0;
    const fixture = draftContext();
    fixture.nodes['run-month'].value = '2026-02';
    fixture.context.loadData = async () => { loaded += 1; };
    const saving = fixture.context.addRun();
    fixture.finish(queued ? { queued: true } : { id: 9, version: 0 }); await saving;
    assert.equal(fixture.nodes['run-month'].value, month);
    assert.equal(fixture.nodes['run-km'].value, '', 'the form is ready for the next run either way');
    assert.equal(loaded, loads);
  }
});

test('SPEC-020 native run controllers isolate state, editor snapshots and reset pending operations', async () => {
  const { createRunController } = await import('../../frontend/runtime/run-controller.mjs');
  let finish, epoch = 1;
  const writes = [];
  const controller = createRunController({
    session: { capture: () => epoch, current: value => value === epoch }, newKey: () => 'synthetic-key',
    transport: { post: () => new Promise(resolve => finish = resolve),
      put: async (...args) => writes.push(args), delete: async (...args) => writes.push(args) },
  });
  const operation = controller.beginCreate({ km: 5 }, {});
  assert.equal(controller.beginCreate({ km: 6 }, {}), null);
  const pending = controller.submitCreate(operation, { km: 5 });
  controller.state.rows.push({ id: 1 });
  controller.state.lastCreateResult = { queued: true };
  const editor = controller.openEditor({ id: 1, version: 2 });
  assert.equal(await controller.saveEditor(editor, { km: 8 }), true);
  assert.equal(await controller.deleteEditor(editor), true);
  assert.equal(writes[1][0], '/runs/1?expected_version=2');
  controller.reset(); epoch++;
  finish(); assert.equal(await pending, false);
  assert.equal(controller.isCurrentCreate(operation), false);
  assert.equal(controller.finishCreate(operation), false);
  assert.equal(await controller.saveEditor(editor, {}), false);
  assert.equal(await controller.deleteEditor(editor), false);
  assert.equal(controller.editor, null);
  assert.equal(controller.state.rows.length, 0);
  assert.equal(controller.state.lastCreateResult, null);
});

test('run form defaults activity type from the selected shoe', async () => {
  // SPEC-096 AC-8: the newest loaded run of the chosen shoe sets the type; a new shoe starts as road.
  const nodes = { 'run-shoe': { value: '', dataset: {} }, 'run-activity': { value: 'road' }, 'run-activity-hint': { textContent: '' },
    'run-date': { value: '2026-10-05' }, 'run-km': { value: '12' }, 'run-duration': { value: '' },
    'run-month': { value: '2026-10' }, 'run-error': {}, 'add-run-btn': {} };
  const posts = [];
  const context = runContext({ document: { getElementById: id => nodes[id] },
    localDateISO: () => '2026-10-22', refreshDateLimits() {}, loadData: async () => {}, updateRunDateWarning() {},
    captureAuthSession: () => ({}), isCurrentAuthSession: () => true,
    apiPost: async (path, payload) => { posts.push(payload); return { id: 9, version: 0 }; },
  });
  vm.runInContext(['addRun', 'onRunShoeChange'].map(extract).join('\n'), context);
  context.runController.state.rows = [
    { id: 1, shoe_id: 3, date: '2026-10-01', activity_type: 'road' },
    { id: 2, shoe_id: 3, date: '2026-10-03', activity_type: 'trail' },
    { id: 3, shoe_id: 4, date: '2026-10-04', activity_type: 'hike' },
    { id: 4, shoe_id: 3, date: '2026-10-02', activity_type: 'hike' },
  ];
  nodes['run-shoe'].value = '3'; context.onRunShoeChange('run');
  assert.equal(nodes['run-activity'].value, 'trail');
  assert.equal(nodes['run-activity-hint'].textContent, '計入鞋子里程與跑量，不計入配速分析');
  nodes['run-shoe'].value = '4'; context.onRunShoeChange('run');
  assert.equal(nodes['run-activity'].value, 'hike');
  assert.match(nodes['run-activity-hint'].textContent, /只計入鞋子里程/);
  nodes['run-shoe'].value = '5'; context.onRunShoeChange('run');
  assert.equal(nodes['run-activity'].value, 'road', 'a shoe without loaded runs starts as road');
  assert.equal(nodes['run-activity-hint'].textContent, '');
  nodes['run-activity'].value = 'hike'; nodes['run-shoe'].value = '4';
  context.onRunShoeChange('edit-run');
  assert.equal(nodes['run-activity'].value, 'hike', 'editing never rewrites the stored type');

  await context.addRun();
  assert.equal(posts.length, 1);
  assert.equal(posts[0].activity_type, 'hike');
});

test('SPEC-184 an edited run keeps its date after the account moves west, but takes no other future date', async () => {
  const { context, elements } = editContext(), puts = [];
  // The run was entered on 20 October in Taipei; the account's today is now the 19th.
  context.runController.state.rows = [{ id: 1, shoe_id: 3, km: 5, version: 6, date: '2026-10-20' },
    { id: 2, shoe_id: 3, km: 5, version: 1, date: '2026-10-01' }];
  vm.runInContext('let lastCalendarDay = null, lastResultsDay = null;\n' + extract('refreshDateLimits'), context);
  context.apiPut = async (url, payload) => { puts.push(payload); return { ...payload, version: 7 }; };
  context.openRunModal(1);
  // The browser refuses a value above max before saveRun runs; every click sets the limits again.
  assert.equal(elements['edit-run-date'].max, '2026-10-20');
  context.refreshDateLimits();
  assert.equal(elements['edit-run-date'].max, '2026-10-20');
  assert.equal(elements['run-date'].max, '2026-10-19', 'a new run still ends today');
  elements['edit-run-shoe'].value = '3'; elements['edit-run-km'].value = '8';
  await context.saveRun();
  assert.deepEqual(puts.map(row => [row.date, row.km]), [['2026-10-20', 8]]);

  context.openRunModal(2);
  assert.equal(elements['edit-run-date'].max, '2026-10-19', 'the next run does not inherit the limit');
  elements['edit-run-shoe'].value = '3'; elements['edit-run-date'].value = '2026-10-20';
  await context.saveRun();
  assert.equal(puts.length, 1); assert.match(elements['edit-run-error'].textContent, /不可晚於今天/);
});

test('SPEC-185 a press writes a date limit only when the day changed', () => {
  let today = '2026-12-28';
  const writes = [];
  const field = id => { let max = ''; return { dataset: {}, get max() { return max; }, set max(value) { max = value; writes.push(id); } }; };
  const elements = Object.fromEntries(['run-date', 'edit-run-date', 'strava-start-date', 'strava-end-date'].map(id => [id, field(id)]));
  const context = vm.createContext({ localDateISO: () => today, document: { getElementById: id => elements[id] } });
  vm.runInContext('let lastCalendarDay = null, lastResultsDay = null;\n' + extract('refreshDateLimits'), context);
  context.refreshDateLimits();
  assert.equal(writes.splice(0).length, 4);
  context.refreshDateLimits();
  assert.deepEqual(writes, [], 'writing the same limit makes Chromium scroll back to the focused date field');
  today = '2026-12-29';
  context.refreshDateLimits();
  assert.equal(writes.length, 4, 'a new day still moves every limit');
  assert.equal(elements['run-date'].max, '2026-12-29');
});

test('SPEC-188 a saved run replaces its row, so opening it again starts from what was saved', async () => {
  const { createRunController } = await import('../../frontend/runtime/run-controller.mjs');
  let epoch = 1;
  const writes = [];
  const controller = createRunController({
    session: { capture: () => epoch, current: value => value === epoch }, newKey: () => 'synthetic-key',
    transport: { delete: async path => writes.push(path), put: async (path, { expected_version: version, ...run }) => {
      writes.push(version);
      if (run.km === 99) epoch++; // signed out while this one was on its way
      return { id: 1, ...run, version: version + 1 };
    } },
  });
  controller.state.rows = [{ id: 1, version: 2, km: 5, shoe_id: 3 }, { id: 2, version: 0, km: 9, shoe_id: 3 }];
  const open = () => controller.openEditor(controller.state.rows.find(run => run.id === 1));
  const first = open();
  const saving = controller.saveEditor(first, { km: 8, expected_version: first.version });
  controller.closeEditor(); // closing the form does not lose what the server answered
  assert.equal(await saving, true);
  assert.deepEqual(controller.state.rows, [{ id: 1, version: 3, km: 8, shoe_id: 3 }, { id: 2, version: 0, km: 9, shoe_id: 3 }]);
  const again = open();
  await controller.saveEditor(again, { km: 6, expected_version: again.version });
  await controller.deleteEditor(open());
  assert.deepEqual(writes, [2, 3, '/runs/1?expected_version=4']);
  const rows = controller.state.rows;
  assert.deepEqual(rows.map(run => run.id), [2], 'SPEC-190: a deleted run cannot be opened again');
  assert.equal(await controller.saveEditor(open(), { km: 99, expected_version: 4 }), false);
  assert.equal(controller.state.rows, rows, 'a late answer never reaches the next account');
});

test('SPEC-190 a deleted run leaves the list before the list is read again', async () => {
  const { context } = editContext(), steps = [], alerts = [];
  context.runController.state.rows = [{ id: 1, shoe_id: 3, km: 5, version: 6, date: '2026-10-01' }, { id: 2, shoe_id: 3, km: 7, version: 0, date: '2026-10-02' }];
  Object.assign(context, { discardWorkspaceEditor() {}, persistWorkspaceDrafts() {}, alert: text => alerts.push(text), apiDelete: async url => { steps.push(url); },
    markPanelStale: name => steps.push('stale ' + name), renderActivePanel: () => steps.push('drawn ' + context.runController.state.rows.map(run => run.id)),
    loadData: async () => { steps.push('read again'); } });
  context.openRunModal(1);
  await context.deleteEditingRun();
  assert.deepEqual(steps, ['/runs/1?expected_version=6', 'stale runs', 'drawn 2', 'read again']);
  context.openRunModal(1);
  assert.equal(context.runController.editor, null, 'it cannot be opened and deleted a second time');
  context.openRunModal(2);
  context.apiDelete = async () => { throw new Error('找不到這筆跑步，可能已經刪除'); };
  await context.deleteEditingRun();
  assert.deepEqual([alerts, context.runController.state.rows.length], [['找不到這筆跑步，可能已經刪除'], 1]);
});
