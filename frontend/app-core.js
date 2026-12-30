// Dashboard shell, theme, tab navigation, and aggregate data loading.
let panelRevision = 0;
const renderedPanels = new Map();

// SPEC-186: the browser drops a click when the pressed button is replaced or moves before the
// release, so nothing on the page is redrawn in between: a redraw asked for during a press runs
// right after its click. A touch reports its click a little after the finger is lifted. The limit
// covers a press whose release never arrives (a context menu, for example) and a long press.
const PRESS_LIMIT_MS = 1000;
const TOUCH_CLICK_DELAY_MS = 100;
let pressTimer = null;
let heldDraws = [];

function holdDraws(delay) {
  clearTimeout(pressTimer);
  pressTimer = setTimeout(() => {
    pressTimer = null;
    const draws = heldDraws;
    heldDraws = [];
    draws.forEach(draw => {
      try { draw(); }
      catch (error) { console.error('延後更新畫面失敗：', error); }
    });
  }, delay);
}

// Runs draw now, or right after the press in progress. What waits for data instead of drawing
// awaits new Promise(appShell.afterPress) before it touches the page.
function afterPress(draw) {
  if (pressTimer === null) draw();
  else heldDraws.push(draw);
}

for (const type of ['pointerdown', 'mousedown']) window.addEventListener(type, () => holdDraws(PRESS_LIMIT_MS), true);
for (const type of ['pointerup', 'pointercancel', 'mouseup']) {
  window.addEventListener(type, event => holdDraws(event.pointerType === 'touch' ? TOUCH_CLICK_DELAY_MS : 0), true);
}

function invalidatePanels(resource = null) {
  if (!resource) {
    panelRevision += 1;
    appFeatures.notifyDataHooks('invalidated');
    return;
  }
  // The shoes panel also draws run-derived charts (rotation timeline, distance mix). Accepting
  // runs or the goal drops their cached reads, so those arrivals must redraw it as well.
  const dependencies = { shoes: ['shoes', 'runs', 'monthly'],
    monthly: ['monthly'], runs: ['shoes', 'runs', 'monthly'], goal: ['shoes', 'runs', 'monthly'],
    race: ['monthly'] };
  for (const name of dependencies[resource] || []) renderedPanels.delete(name);
}

// SPEC-135: the one redraw after data changed (resource: what changed, null for everything).
// Features call it instead of the dashboard; data hooks hear it as refreshed(resource).
function refreshPanels(resource = null) {
  afterPress(() => {
    document.getElementById('today-label').textContent = '資料日期：' + appCalendar.localDateISO().replace(/-/g, '/');
    invalidatePanels(resource);
    renderActivePanel();
    appFeatures.notifyDataHooks('refreshed', resource);
  });
}

// SPEC-184: the one banner for data that could not be read, whichever feature asked for it. It moves
// everything below it, so it waits for a press like any redraw (SPEC-188).
function showDataLoadErrors(failed) {
  afterPress(() => { document.getElementById('data-load-error').hidden = !failed; });
}
appFeatures.registerDataHooks({ failures: showDataLoadErrors });

// SPEC-156: a feature whose data arrived after its panel was drawn asks for a redraw the next
// time the panel is shown, instead of editing the shell's cache of drawn panels.
function markPanelStale(name) {
  renderedPanels.delete(name);
}

// SPEC-181: how a panel reads its own analytics: once per key, kept only when valid(value) holds.
// Returns null when there is nothing to draw: the request is no longer the newest (isLatest) or
// belongs to an ended session, or it failed: the page's load-error banner offers a reload (SPEC-184),
// and the panel reads it again when it is shown.
async function loadPanelData(panel, resource, { path, key = '', label, valid, isLatest }) {
  const result = await appResources.store.read(resource, {
    key, refresh: false,
    loader: async () => {
      const value = await appApi.apiGet(path);
      if (!valid(value)) throw new Error(`${label}資料格式錯誤`);
      return value;
    },
  });
  await new Promise(afterPress);
  if (!appResources.store.current(result) || !isLatest()) return null;
  if (result.status === 'fulfilled') return result.value;
  console.error(`載入${label}失敗:`, result.error);
  markPanelStale(panel);
  return null;
}

function resetPanelRendering() {
  invalidatePanels();
  renderedPanels.clear();
  heldDraws = []; // they belong to the session that ended
  document.getElementById('data-load-error').hidden = true;
  appCharts.dropAllCharts();
}

function renderActivePanel() {
  afterPress(() => {
    const name = document.querySelector('.tab-panel.active')?.dataset.panel;
    const hooks = appFeatures.panelHooksFor(name);
    const key = [panelRevision, currentTheme, appCalendar.localDateISO(), ...hooks.map(hook => hook.key?.() ?? '')].join('|');
    if (!name || renderedPanels.get(name) === key) return;
    renderedPanels.set(name, key);
    hooks.forEach(hook => hook.render?.());
  });
}

function setMobileMenu(open) {
  document.getElementById('sidebar-menu').classList.toggle('menu-open', open);
  document.querySelector('.mobile-menu-toggle').setAttribute('aria-expanded', String(open));
}

function switchTab(name) {
  // Features prepare before the fields become interactive (the goal form takes its baseline);
  // the chart render runs in a later frame and must already recognize edits made in between.
  appFeatures.panelHooksFor(name).forEach(hook => hook.enter?.());
  // Chat and the monthly report share one AI destination.
  const destination = name === 'report' ? 'agent' : name;
  document.querySelectorAll('.tab').forEach(tab => {
    const active = tab.dataset.tab === destination;
    tab.classList.toggle('active', active);
    tab.setAttribute('aria-selected', String(active));
  });
  document.querySelectorAll('.tab-panel').forEach(panel => panel.classList.toggle('active', panel.dataset.panel === name));
  document.getElementById('app-workspace').classList.toggle('agent-mode', name === 'agent');
  document.getElementById('mobile-page-label').textContent = document.querySelector('.tab.active > span:last-child').textContent;
  const menuWasOpen = document.getElementById('sidebar-menu').classList.contains('menu-open');
  setMobileMenu(false);
  if (menuWasOpen && window.matchMedia('(max-width: 800px)').matches) {
    document.querySelector('.mobile-menu-toggle').focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
  requestAnimationFrame(() => renderActivePanel());
}

// SPEC-082: the saved preference is light, dark or system (the default); currentTheme is
// the theme actually shown, resolved from the device setting when following the system.
// Only this shell reads them (SPEC-154), so they live here rather than in app-state.js.
const THEME_PREFERENCES = ['light', 'dark', 'system'];
let themePreference = THEME_PREFERENCES.includes(appStorage.readStoredValue('theme')) ? appStorage.readStoredValue('theme') : 'system';
let currentTheme = 'dark';
const systemLightQuery = window.matchMedia ? window.matchMedia('(prefers-color-scheme: light)') : null;

function resolveTheme(preference, systemPrefersLight) {
  if (preference === 'light' || preference === 'dark') return preference;
  return systemPrefersLight ? 'light' : 'dark';
}

// Accepts a preference (light, dark or system); charts redraw when the shown theme changes.
function applyTheme(theme) {
  themePreference = THEME_PREFERENCES.includes(theme) ? theme : 'system';
  appStorage.writeStoredValue('theme', themePreference);
  currentTheme = resolveTheme(themePreference, Boolean(systemLightQuery?.matches));
  document.body.classList.toggle('light-theme', currentTheme === 'light');
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', currentTheme === 'light' ? '#eef1f4' : '#07090c');
  document.querySelectorAll('[data-theme-choice]').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.themeChoice === themePreference));
  });
}

// SPEC-185: signed out there are no charts to redraw. Drawing a panel anyway reads its data, gets
// a 401 and signs out again, which clears a half-filled sign-in, sign-up or reset form. Signing in
// draws every panel in the current theme.
function setThemePreference(preference) {
  const previous = currentTheme;
  applyTheme(preference);
  if (currentTheme === previous || !appSession.captureAuthSession().token) return;
  invalidatePanels();
  renderActivePanel();
}

// Following the system: redraw when the device switches between light and dark.
systemLightQuery?.addEventListener?.('change', () => {
  if (themePreference === 'system') setThemePreference('system');
});

applyTheme(themePreference);

appFeatures.registerFeatureReset('panel-rendering', resetPanelRendering);

async function loadData({ mutation = null } = {}) {
  const session = appSession.captureAuthSession();
  // Scopes are taken now: a value loaded for another scope (e.g. a run month the user has
  // since left) is not applied.
  const scopes = {};
  const readers = {
    shoes: () => Promise.all([appApi.apiGet('/shoes/active'), appApi.apiGet('/shoes/retired')]),
    monthly: () => appApi.apiGet('/monthly-mileage'),
  };
  for (const [name, reader] of appFeatures.resourceReaderEntries()) {
    const scope = reader.scope?.();
    if (scope !== undefined) scopes[name] = scope;
    readers[name] = () => reader.read(scope);
  }
  readers.goal = () => appApi.apiGet('/running-goal');
  const applyResource = result => {
    const [accepted] = appResources.store.accept([result], mutation);
    if (!accepted || !appSession.isCurrentAuthSession(session)) return;
    const { resource, value } = accepted;
    if (accepted.status === 'rejected') {
      if (accepted.error.name !== 'AbortError') console.error('載入資料失敗:', accepted.error);
      return;
    }
    if (resource === 'shoes' || resource === 'monthly' || resource === 'goal') appResources.applyCoreResource(resource, value);
    const reader = appFeatures.resourceReaderFor(resource);
    const current = !reader?.current || reader.current(scopes[resource]);
    if (reader && current) reader.apply(value);
    appFeatures.notifyDataHooks('arrived', resource, value, current);
    refreshPanels(resource);
    // A slow optional source must not hold an otherwise usable screen behind boot.
    appBoot.hideAppBoot();
  };
  const completion = appResources.store.refresh(mutation, readers, scopes, applyResource);
  if (appResources.store.policy(mutation).history) appFeatures.notifyDataHooks('history');
  await completion;
}

// loadData delivers resources progressively and records errors instead of rejecting.
// Mutations need an explicit core-data check before reporting refreshed UI.
async function refreshCoreData(options) {
  const session = appSession.captureAuthSession();
  await loadData(options);
  if (!appSession.isCurrentAuthSession(session)) throw Object.assign(Error('登入狀態已變更'), { name: 'AbortError' });
  if (appResources.store.policy(options?.mutation).resources.some(resource => appResources.store.getError(resource))) {
    throw new Error('資料讀取尚未完成');
  }
}

// SPEC-113: this feature's delegated UI actions; markup names them with data-click and the like.
appFeatures.registerUiActions({
  click: {
    // Navigation tabs already carry data-tab, which also drives their active state.
    'switch-tab': element => switchTab(element.dataset.tab),
    'open-ai-panel': element => switchTab(element.dataset.aiPanel),
    'toggle-mobile-menu': element => setMobileMenu(element.getAttribute('aria-expanded') !== 'true'),
    'set-theme': element => setThemePreference(element.dataset.themeChoice),
    'reload-data': () => loadData(),
  },
});

// SPEC-156: what features ask of the shell, as one frozen namespace (like appApi, SPEC-149). Each
// member calls the shell's function when it is used, exactly like the bare calls it replaced, so a
// page check that stubs one (loadData in frontend_safety.cjs) still reaches every caller.
const appShell = Object.freeze({
  loadData: options => loadData(options),
  refreshCoreData: options => refreshCoreData(options),
  refreshPanels: resource => refreshPanels(resource),
  renderActivePanel: () => renderActivePanel(),
  markPanelStale: name => markPanelStale(name),
  afterPress: draw => afterPress(draw),
  loadPanelData: (panel, resource, request) => loadPanelData(panel, resource, request),
  switchTab: name => switchTab(name),
  setMobileMenu: open => setMobileMenu(open),
});
