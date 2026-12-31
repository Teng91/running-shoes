// SPEC-187, SPEC-188: what is edited right after a save of the same shoe, or while it is being
// reloaded, continues from that save and that reload.
const { runContext, test, assert, readText, source, vm, extract } = require('./helpers.cjs');

const flush = () => new Promise(setImmediate);

// The real inline editor and shoe form over a server that keeps one shoe and its version.
function shoeEdits() {
  const nodes = new Proxy({}, { get: (rows, id) => rows[id] ||= { value: '', textContent: '', classList: { add() {}, remove() {} }, querySelector: () => ({}) } });
  const server = { id: 7, version: 3, brand: 'Test', model: 'Runner', date: '2026-01-01', size: '', price: 1000, orig_price: 2000,
    mileage: 50, expected_mileage: 800, is_retired: false, categories: ['Daily'] };
  const state = { server, writes: [], alerts: [], waiting: [], generation: 1, nodes };
  const context = runContext({
    document: { getElementById: id => nodes[id], querySelectorAll: () => [], createElement: () => state.input = { handlers: {}, focus() {}, remove() {}, addEventListener(name, fn) { this.handlers[name] = fn; } } },
    shoeCategories: shoe => shoe.categories, getSelectedCategories: () => ['Daily'], confirm: () => true, alert: text => state.alerts.push(text),
    captureAuthSession: () => ({ generation: state.generation }), isCurrentAuthSession: session => session.generation === state.generation,
    requireAuthSession: session => { if (session.generation !== state.generation) throw Object.assign(new Error('session'), { name: 'AbortError' }); },
    loadData: async () => {}, refreshPanels() {},
  });
  const answer = apply => new Promise((resolve, reject) => state.waiting.push(() => {
    try { resolve(apply()); } catch (error) { reject(error); }
  }));
  const guard = version => { if (state.refuse) { state.refuse = false; throw new Error('總里程不可低於逐筆跑步日誌合計'); } if (version !== server.version) throw new Error('鞋款已被更新，請重新載入後再編輯'); };
  context.apiPut = (path, { expected_version, ...changes }) => {
    state.writes.push({ ...changes, expected_version });
    return answer(() => { guard(expected_version); return { ...Object.assign(server, changes, { version: server.version + 1 }) }; });
  };
  context.apiDelete = path => { state.writes.push(path); return answer(() => { guard(Number(path.split('=')[1])); return { ok: true }; }); };
  vm.runInContext(`${extract('inlineEditRow')}\n${source.slice(source.indexOf('class ShoeModal {'), source.indexOf('// 初始化一次'))}\nglobalThis.Modal = ShoeModal;`, context);
  // A reload of the shoes that is under way; the server answers it with what it holds by then.
  state.reload = () => void context.resourceStore.read('shoes', { loader: () => answer(() => [[{ ...server }], []]) });
  state.open = (row, typed = {}) => {
    const modal = new context.Modal(); modal.openForEdit(row, false);
    for (const [id, value] of Object.entries(typed)) nodes[id].value = value;
    return modal;
  };
  state.respond = async () => { state.waiting.shift()(); await flush(); };
  state.edit = async (field, value, row = { ...server }) => {
    await context.inlineEditRow(row, field, { querySelector: () => null, appendChild() {}, closest: () => ({ id: 'shoe-table' }) });
    state.input.value = String(value);
    const saving = state.input.handlers.blur();
    await flush();
    return saving && { saving };
  };
  return { context, state };
}

test('SPEC-187 two cells of one row edited in a row are both saved', async () => {
  const { state } = shoeEdits(), row = { ...state.server };
  void state.edit('mileage', 60, row); await flush();
  void state.edit('expected_mileage', 700, row); await flush();
  assert.equal(state.writes.length, 1, 'the second edit waits for the first');
  await state.respond();
  void state.edit('price', 900, row); await flush();
  await state.respond(); await state.respond();
  assert.deepEqual(state.writes.map(write => write.expected_version), [3, 4, 5]);
  assert.deepEqual([state.server.mileage, state.server.expected_mileage, state.server.price, state.alerts], [60, 700, 900, []]);
});

test('SPEC-187 a form opened during the save shows the saved shoe and keeps what was typed', async () => {
  const { context, state } = shoeEdits(), row = { ...state.server };
  void state.edit('mileage', 60, row); await flush();
  const modal = new context.Modal(); modal.openForEdit(row, false);
  assert.equal(state.nodes['f-mileage'].value, 50);
  state.nodes['f-size'].value = 'US 9';
  await state.respond();
  assert.deepEqual([state.nodes['f-mileage'].value, state.nodes['f-size'].value, modal.context.shoe.version], [60, 'US 9', 4]);
  const saving = modal.submit(); await flush(); await state.respond(); await saving;
  assert.deepEqual(state.writes[1], { size: 'US 9', expected_version: 4 });
  assert.deepEqual([modal.context, state.alerts], [null, []]);
});

test('SPEC-187 saving, moving or deleting before the inline save arrives continues from it', async () => {
  for (const [action, last] of [
    ['submit', { size: 'US 9', expected_version: 4 }], ['move', { is_retired: true, expected_version: 4 }],
    ['delete', '/shoes/7?expected_version=4'],
  ]) {
    const { context, state } = shoeEdits(), row = { ...state.server };
    void state.edit('mileage', 60, row); await flush();
    const modal = new context.Modal(); modal.openForEdit(row, false);
    if (action === 'submit') state.nodes['f-size'].value = 'US 9';
    const running = modal[action](); await flush();
    assert.equal(state.writes.length, 1, `${action} waits`);
    await state.respond(); await state.respond(); await running;
    assert.deepEqual([state.writes[1], state.alerts, state.server.mileage], [last, [], 60], action);
    assert.equal(modal.context, null, `${action} closes the form`);
  }
});

test('SPEC-193 pressing twice while the form waits for an earlier save asks and sends once', async () => {
  for (const action of ['submit', 'move', 'delete']) {
    const { context, state } = shoeEdits(), row = { ...state.server };
    let asked = 0;
    context.confirm = () => { asked++; return true; };
    void state.edit('mileage', 60, row); await flush();
    const modal = new context.Modal(); modal.openForEdit(row, false);
    state.nodes['f-size'].value = 'US 9';
    const first = modal[action](), second = modal[action](); await flush();
    await state.respond(); await state.respond(); await Promise.all([first, second]);
    assert.deepEqual([state.writes.length, asked, state.alerts], [2, action === 'submit' ? 0 : 1, []], action);
  }
});

test('SPEC-187 a refused inline save and a change from elsewhere still protect the data', async () => {
  const refused = shoeEdits(), row = { ...refused.state.server };
  refused.state.server.version = 9; // changed on another device
  void refused.state.edit('mileage', 60, row); await flush();
  const modal = new refused.context.Modal(); modal.openForEdit(row, false); refused.state.nodes['f-size'].value = 'US 9';
  const saving = modal.submit(); await flush();
  await refused.state.respond(); await refused.state.respond(); await saving;
  assert.deepEqual(refused.state.writes.map(write => write.expected_version), [3, 3]);
  assert.equal(refused.state.alerts.length, 2);
  assert.deepEqual([refused.state.server.mileage, refused.state.server.size], [50, '']);

  const { state } = shoeEdits(), drawn = { ...state.server };
  void state.edit('mileage', 60, drawn); await flush(); await state.respond();
  state.server.version = 5; // changed elsewhere after our own save, and the row still shows version 3
  void state.edit('price', 900, drawn); await flush(); await state.respond();
  assert.deepEqual([state.writes[1].expected_version, state.server.price, state.alerts.length], [4, 1000, 1]);
});

test('SPEC-187 a draft older than a change from elsewhere is not moved onto the newer save', async () => {
  const { context, state } = shoeEdits(), draft = { ...state.server, version: 2 }; // 2 -> 3 happened elsewhere
  void state.edit('mileage', 60); await flush(); await state.respond();
  const modal = new context.Modal(); modal.openForEdit(draft, false); state.nodes['f-size'].value = 'US 9';
  await flush();
  assert.equal(modal.context.shoe.version, 2);
  const saving = modal.submit(); await flush(); await state.respond(); await saving;
  assert.deepEqual([state.writes[1].expected_version, state.server.size, state.alerts.length], [2, '', 1]);
});

test('SPEC-187 an edit that waited is not sent after the account changed', async () => {
  const { context, state } = shoeEdits(), row = { ...state.server };
  void state.edit('mileage', 60, row); await flush();
  const modal = new context.Modal(); modal.openForEdit(row, false); state.nodes['f-size'].value = 'US 9';
  const saving = modal.submit(); await flush();
  state.generation = 2;
  await state.respond(); await saving;
  assert.deepEqual([state.writes.length, state.alerts], [1, []]);
  assert.match(readText('frontend/app-shoes.js'), /registerFeatureReset\('shoe-editor', \(\) => \{ shoeModal\.close\(\); shoeSaveController\?\.clear\(\); \}\);/);
});

test('SPEC-188 a form or a cell opened again before the reload continues from the saved form', async () => {
  const { state } = shoeEdits(), row = { ...state.server };
  const first = state.open(row, { 'f-size': 'US 9' }).submit(); await flush(); await state.respond(); await first;
  const again = state.open(row); await flush();
  assert.deepEqual([state.nodes['f-size'].value, again.context.shoe.version], ['US 9', 4], 'the list still holds version 3');
  state.nodes['f-price'].value = 900;
  const second = again.submit(); await flush(); await state.respond(); await second;
  void state.edit('expected_mileage', 700, row); await flush(); await state.respond();
  const moving = state.open(row).move(); await flush(); await state.respond(); await moving;
  assert.deepEqual(state.writes, [{ size: 'US 9', expected_version: 3 }, { price: 900, expected_version: 4 },
    { expected_mileage: 700, expected_version: 5 }, { is_retired: true, expected_version: 6 }]);
  assert.deepEqual(state.alerts, []);
});

test('SPEC-188 after a run changed the shoe, the form and a cell wait for the reload and continue from it', async () => {
  for (const kind of ['form', 'cell']) {
    const { state } = shoeEdits(), row = { ...state.server };
    Object.assign(state.server, { version: 4, mileage: 55 }); // the run that was just added
    state.reload(); await flush();
    let saving;
    if (kind === 'cell') void state.edit('expected_mileage', 700, row);
    else {
      const modal = state.open(row, { 'f-size': 'US 9' });
      saving = modal.submit(); void modal.submit(); // pressed twice
    }
    await flush();
    assert.deepEqual(state.writes, [], `${kind}: nothing is sent before the reload`);
    await state.respond(); await state.respond(); await saving;
    assert.deepEqual(state.writes, [{ ...(kind === 'cell' ? { expected_mileage: 700 } : { size: 'US 9' }), expected_version: 4 }]);
    assert.deepEqual([state.server.mileage, state.server.version, state.alerts], [55, 5, []]);
    if (kind === 'form') assert.equal(state.nodes['f-mileage'].value, 55, 'the form showed the reloaded mileage');
  }
});

test('SPEC-188 a field that also changed elsewhere is refused instead of overwritten', async () => {
  for (const kind of ['form', 'cell']) {
    const { state } = shoeEdits(), row = { ...state.server };
    Object.assign(state.server, { version: 4, expected_mileage: 650 }); // another device
    state.reload(); await flush();
    let saving;
    if (kind === 'cell') void state.edit('expected_mileage', 700, row);
    else saving = state.open(row, { 'f-expected': 700 }).submit();
    await flush(); await state.respond(); await state.respond(); await saving;
    assert.deepEqual(state.writes, [{ expected_mileage: 700, expected_version: 3 }]);
    assert.deepEqual([state.server.expected_mileage, state.alerts.length], [650, 1]);
  }
});

test('SPEC-188 a refused save in between does not hide the save before it', async () => {
  const { state } = shoeEdits(), row = { ...state.server };
  void state.edit('expected_mileage', 700, row); await flush();
  void state.edit('mileage', 1, row); await flush();
  void state.edit('price', 900, row); await flush();
  await state.respond(); state.refuse = true; await state.respond(); await state.respond();
  assert.deepEqual(state.writes.map(write => write.expected_version), [3, 4, 4]);
  assert.deepEqual([state.server.expected_mileage, state.server.mileage, state.server.price, state.alerts.length], [700, 50, 900, 1]);
});

test('TENG-102 after refused saves in between, a cell or a form opened from the old row continues from the last save', async () => {
  for (const kind of ['cell', 'form']) for (const refusals of [1, 2]) {
    const { state } = shoeEdits(), row = { ...state.server };
    const change = async (field, value) => { void state.edit(field, value, row); await flush(); await state.respond(); };
    await change('expected_mileage', 700);
    for (let i = 0; i < refusals; i++) { state.refuse = true; await change('mileage', 1); }
    await change('price', 900);
    if (kind === 'cell') await change('mileage', 60);
    else {
      const modal = state.open(row, { 'f-size': 'US 9' }); await flush();
      assert.deepEqual([state.nodes['f-price'].value, modal.context.shoe.version], [900, 5], 'the form shows the last save');
      const saving = modal.submit(); await flush(); await state.respond(); await saving;
    }
    assert.deepEqual(state.writes.map(write => write.expected_version), [3, ...Array(refusals).fill(4), 4, 5], `${kind}, ${refusals} refused`);
    assert.deepEqual([state.server.version, state.alerts.length], [6, refusals], `${kind}: only the refused saves are reported`);
  }
});

test('TENG-102 a change from elsewhere between the saves still stops an edit from the old row', async () => {
  const { state } = shoeEdits(), row = { ...state.server };
  void state.edit('expected_mileage', 700, row); await flush(); await state.respond();
  state.refuse = true;
  void state.edit('mileage', 1, row); await flush(); await state.respond();
  Object.assign(state.server, { version: 5, size: 'US 8' }); // another device
  void state.edit('price', 900); await flush(); await state.respond(); // from the reloaded row
  void state.edit('mileage', 60, row); await flush(); await state.respond();
  assert.deepEqual(state.writes.map(write => write.expected_version), [3, 4, 5, 3]);
  assert.deepEqual([state.server.mileage, state.server.version, state.alerts.length], [50, 6, 2]);
});

test('SPEC-188 closing the form while it waits sends nothing, and a failed reload keeps the shown version', async () => {
  const closed = shoeEdits(), row = { ...closed.state.server };
  closed.state.reload(); await flush();
  const modal = closed.state.open(row, { 'f-size': 'US 9' }), saving = modal.submit();
  modal.close(); await closed.state.respond(); await saving;
  assert.deepEqual([closed.state.writes, closed.state.waiting.length, closed.state.alerts], [[], 0, []]);

  const { context, state } = shoeEdits();
  void context.resourceStore.read('shoes', { loader: async () => { throw new Error('offline'); } });
  const kept = state.open({ ...state.server }, { 'f-size': 'US 9' }).submit(); await flush(); await state.respond(); await kept;
  assert.deepEqual([state.writes, state.alerts], [[{ size: 'US 9', expected_version: 3 }], []]);
});
