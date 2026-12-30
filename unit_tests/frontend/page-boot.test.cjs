// SPEC-193: the frozen namespaces only help if the page still starts. The real scripts load here in
// their real order with the real native modules, so a script that asks a later script, or a module that
// has not arrived yet, for something while it loads fails a test instead of the page.
const nodeVm = require('node:vm');
const { test, assert, readText, scriptPaths } = require('./helpers.cjs');

function element(id = '') {
  const classes = new Set();
  const handlers = {};
  return {
    id, value: '', textContent: '', innerHTML: '', hidden: false, disabled: false, checked: false, tabIndex: 0,
    dataset: {}, style: { setProperty() {}, removeProperty() {} }, files: [], options: [], children: [], handlers,
    content: 'test', // <meta name="app-asset-version">
    classList: { add: (...names) => names.forEach(name => classes.add(name)), remove: (...names) => names.forEach(name => classes.delete(name)),
      contains: name => classes.has(name), toggle: (name, on = !classes.has(name)) => (on ? classes.add(name) : classes.delete(name)) },
    addEventListener: (type, handler) => { handlers[type] = handler; }, removeEventListener() {},
    setAttribute(name, value) { this[name] = value; }, removeAttribute(name) { delete this[name]; }, getAttribute(name) { return this[name] ?? null; },
    append() {}, appendChild() {}, insertAdjacentHTML() {}, remove() {}, focus() {}, blur() {}, click() {}, scrollIntoView() {}, scrollTo() {},
    replaceChildren() { this.innerHTML = ''; this.textContent = ''; }, closest: () => null, contains: () => false,
    querySelector: () => null, querySelectorAll: () => [], getClientRects: () => [], getContext: () => null,
  };
}

// The page as a browser starts it: nothing of the app is replaced, only the browser around it.
function openPage({ fetch = async () => { throw new TypeError('offline'); }, stored = {} } = {}) {
  const nodes = {}, errors = [], timers = [], downloads = [];
  const byId = id => (nodes[id] ||= element(id));
  byId('app-styles').dataset.ready = 'true';
  const events = new EventTarget();
  const storage = values => ({ getItem: key => (Object.hasOwn(values, key) ? values[key] : null),
    setItem: (key, value) => { values[key] = String(value); }, removeItem: key => { delete values[key]; } });
  const later = (job, ms) => { const timer = setTimeout(job, ms); timer.unref(); timers.push(timer); return timer; };
  const window = {
    addEventListener: events.addEventListener.bind(events), removeEventListener: events.removeEventListener.bind(events),
    dispatchEvent: events.dispatchEvent.bind(events), setTimeout: later, clearTimeout, setInterval: () => 0, clearInterval() {},
    location: { origin: 'https://example.test', reload() {} }, matchMedia: () => ({ matches: false, addEventListener() {} }),
    innerWidth: 1280, scrollTo() {}, URL: { createObjectURL: blob => { downloads.push(blob); return 'blob:x'; }, revokeObjectURL() {} },
  };
  const page = element();
  const context = nodeVm.createContext({
    window, location: window.location, matchMedia: window.matchMedia, setTimeout: later, clearTimeout, setInterval: () => 0, clearInterval() {},
    requestAnimationFrame: job => later(job, 0), navigator: { onLine: true },
    // The VM cannot import by itself; a module arrives as in the page, after the script that asks for it.
    importModule: specifier => import('../../frontend/' + specifier.replace(/^\.\//, '').split('?')[0]),
    document: { ...page, documentElement: element(), body: element('body'), activeElement: null, visibilityState: 'visible', readyState: 'complete',
      getElementById: byId, createElement: element, querySelector: () => element(), querySelectorAll: () => [] },
    localStorage: storage(stored), sessionStorage: storage({}), alert() {}, confirm: () => true, fetch,
    console: { ...console, error: (...args) => errors.push(args.map(value => value?.stack || String(value)).join(' ')), warn() {} },
    Event, CustomEvent, EventTarget, Element: class {}, MutationObserver: class { observe() {} }, DOMException, AbortController, FormData, Blob,
    URL, URLSearchParams, TextDecoder, TextEncoder, atob, btoa, crypto, structuredClone, queueMicrotask, performance,
    getComputedStyle: () => ({ getPropertyValue: () => '' }),
  });
  for (const file of scriptPaths) {
    nodeVm.runInContext(readText(file).replace(/\bimport\(/g, 'importModule('), context, { filename: file });
  }
  const read = code => nodeVm.runInContext(code, context);
  return { context, nodes, errors, downloads, read, close: () => timers.forEach(clearTimeout) };
}

async function until(condition, message) {
  for (let turn = 0; turn < 2000; turn++) {
    if (condition()) return;
    await new Promise(resolve => setImmediate(resolve));
  }
  assert.fail(message);
}

async function startedPage(options) {
  const page = openPage(options);
  await until(() => page.nodes['app-boot']?.['aria-busy'] === 'false', 'the start-up screen never closes');
  return page;
}

test('SPEC-193 every script loads in page order and the sign-in page opens', async () => {
  const page = await startedPage();
  assert.deepEqual(page.errors, []);
  assert.equal(page.nodes['app-boot'].classList.contains('is-hidden'), true);
  assert.equal(page.nodes['auth-view'].hidden, false);
  // Every namespace a feature hands out holds real functions, not a name another script never defined.
  for (const name of ['appSession', 'appAuth', 'appWorkspace', 'appBoot', 'appResources', 'appRequests', 'appDates', 'appAccount']) {
    assert.equal(page.read(`Object.isFrozen(${name})`), true, name);
    assert.deepEqual([...page.read(`Object.keys(${name}).filter(key => ${name}[key] === undefined)`)], [], name);
  }
  page.close();
});

test('SPEC-193 the started page exports shoes and the account data', async () => {
  const token = `h.${Buffer.from(JSON.stringify({ sub: 'runner', aid: 'aid-1', exp: 4102444800 })).toString('base64url')}.s`;
  const requests = [];
  const page = await startedPage({ fetch: async url => {
    requests.push(url);
    return { ok: true, status: 200, headers: { get: () => null }, blob: async () => 'file', json: async () => ({}) };
  } });
  page.read(`startAuthSession('${token}', 'runner')`);
  page.nodes['export-format'] = Object.assign(element('export-format'), { value: 'csv' });
  page.nodes['export-mode'] = Object.assign(element('export-mode'), { value: 'active' });
  await page.read('doExport()');
  await page.read('exportAccountData(true)');
  assert.deepEqual(page.downloads, ['file', 'file']);
  assert.match(requests[0], /\/api\/export\?format=csv&mode=active$/);
  assert.equal(page.nodes['export-error'].textContent, '');
  assert.match(page.nodes['workspace-export-status'].textContent, /資料檔案已交給瀏覽器/);
  assert.deepEqual(page.errors, []);
  page.close();
});
