// SPEC-187: what is edited right after an inline edit of the same shoe continues from that save.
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
  const guard = version => { if (version !== server.version) throw new Error('鞋款已被更新，請重新載入後再編輯'); };
  context.apiPut = (path, { expected_version, ...changes }) => {
    state.writes.push({ ...changes, expected_version });
    return answer(() => { guard(expected_version); return { ...Object.assign(server, changes, { version: server.version + 1 }) }; });
  };
  context.apiDelete = path => { state.writes.push(path); return answer(() => { guard(Number(path.split('=')[1])); return { ok: true }; }); };
  vm.runInContext(`${extract('inlineEditRow')}\n${source.slice(source.indexOf('class ShoeModal {'), source.indexOf('// 初始化一次'))}\nglobalThis.Modal = ShoeModal;`, context);
  state.respond = async () => { state.waiting.shift()(); await flush(); };
  state.edit = async (field, value, row = { ...server }) => {
    await context.inlineEditRow([row], 0, field, { querySelector: () => null, appendChild() {}, closest: () => ({ id: 'shoe-table' }) });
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
  assert.match(readText('frontend/app-shoes.js'), /registerFeatureReset\('shoe-editor', \(\) => \{ shoeModal\.close\(\); inlineSaves\.clear\(\); \}\);/);
});
