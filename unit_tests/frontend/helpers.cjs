// Run with: node --test unit_tests/frontend_regressions.cjs
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
let createRunController, createFormOperations, matchesSnapshot, createFormDraft, createResourceStore, createCoreDataStore, createShoeSaveController;
require('node:test').before(async () => {
  ({ createRunController } = await import('../../frontend/runtime/run-controller.mjs'));
  ({ createFormOperations, matchesSnapshot, createFormDraft } = await import('../../frontend/runtime/form-operations.mjs'));
  ({ createResourceStore } = await import('../../frontend/runtime/resource-store.mjs'));
  ({ createCoreDataStore } = await import('../../frontend/runtime/core-data.mjs'));
  ({ createShoeSaveController } = await import('../../frontend/runtime/shoe-save-controller.mjs'));
});

const CORE_FIELDS = ['shoes', 'retiredShoes', 'monthlyMileages', 'runningGoal', 'stravaImports', 'spendingSummary', 'monthlySpending'];

// SPEC-095: core data fixtures (passed like globals, e.g. { shoes: [...] }) seed a real store;
// code reads them through context.coreData and writes through the real bridge.
function splitCoreFixtures(globals) {
  const core = {}, rest = {};
  for (const [name, value] of Object.entries(globals)) (CORE_FIELDS.includes(name) ? core : rest)[name] = value;
  return { core, rest };
}

// Replaces the given fields and keeps the rest, like a test fixture changing one resource.
function seedCoreData(context, fields) {
  const store = createCoreDataStore({ ...(context.coreData || {}), ...fields });
  context.coreDataStore = store;
  context.coreData = store.view;
  return store.view;
}

function featureContext(globals = {}) {
  const { core, rest } = splitCoreFixtures(globals);
  const context = vm.createContext({ structuredClone, formSnapshotMatches: matchesSnapshot,
    dashboardAnalyticsCache: new Map(), dashboardAnalyticsRequests: requestTracker(), inlineEditors: new Map(), inlineTableRows: new Map(),
    captureAuthSession: () => ({}), isCurrentAuthSession: () => true,
    // SPEC-101: a whole feature script registers its panel hooks on load; panelWiring() replaces these.
    registerPanel() {}, registerResourceReader() {}, registerDataHooks() {}, workspaceDataArrived() {},
    // SPEC-108: whole scripts register their sign-in and session-expiry hooks on load.
    onAuthView() {},
    // SPEC-145: history and account restore register their settings-modal hooks on load.
    onWorkspaceModalOpen() {},
    // SPEC-113: whole scripts register their UI actions on load.
    registerUiActions() {},
    // SPEC-135: whole scripts register their dialogs and update busy checks on load.
    registerDialog() {}, registerBusyCheck() {},
    // SPEC-193: whole scripts register their start-up task on load.
    registerBootTask() {},
    // SPEC-186: nobody presses a button while a test runs, unless it installs the real afterPress.
    afterPress: draw => draw(),
    // Workspace draft hooks and boot overlay load before feature scripts in assets.json.
    persistWorkspaceDrafts() {}, discardWorkspaceEditor() {}, hideAppBoot() {},
    // SPEC-156: the year selector owns the analysis year; a test sets selectedYear as before.
    analysisYear: () => contextBinding(context, 'selectedYear') ?? null,
    getSelectedCategories: () => [], ...rest });
  seedCoreData(context, core);
  // First, so the code extracted below finds the namespaces; a member resolves only when it is read.
  installApiNamespace(context);
  context.seedCoreData = fields => seedCoreData(context, fields);
  const drafts = new Map();
  context.getFormDraft = name => {
    if (!drafts.has(name)) drafts.set(name, createFormDraft());
    return drafts.get(name);
  };
  context.resourceStore = createResourceStore({ session: {
    capture: () => context.captureAuthSession(), current: value => context.isCurrentAuthSession(value),
  // SPEC-184: the real banner owner, when the test's document has that element.
  }, onErrors: failed => { if (context.document?.getElementById?.('data-load-error')) context.showDataLoadErrors(failed); } });
  const owners = new Map();
  context.getFormOperations = name => {
    if (!owners.has(name)) owners.set(name, createFormOperations({
      capture: () => context.captureAuthSession(), current: value => context.isCurrentAuthSession(value),
    }));
    return owners.get(name);
  };
  vm.runInContext(['applyCoreResource', 'beginInlineEdit', 'finishInlineEdit', 'preserveInlineTable', 'readForm', 'matchesForm', 'shoeLabel', 'showDataLoadErrors', 'showRunLoadError', 'invalidateDataResources', 'refreshCoreData', 'registerResourceCaches', 'goalFormValues', 'goalStartYearOptions', 'setGoalField', 'setGoalSettingsOpen', 'updateGoalYearlyHint', 'prepareGoalForm', 'formatRunDuration', 'formatPace', 'writeStoredValue'].map(extract).join('\n'), context);
  // SPEC-060 pace helpers are shared by run creation, editing and rendering.
  vm.runInContext(source.match(/const RUN_PACE_MIN_SECONDS = \d+;\s*const RUN_PACE_MAX_SECONDS = \d+;\s*(?:\/\/[^\n]*\n\s*)?const RUN_SHOE_ONLY_PACE_MAX_SECONDS = \d+;/)[0] + '\n'
    + ['parseRunDuration', 'groupDurationDigits', 'formatDurationInput', 'runPaceMaxSeconds', 'runPaceRangeText', 'plausibleRunPace', 'updateRunPacePreview', 'readRunDuration'].map(extract).join('\n'), context);
  // SPEC-096 activity types: constants and the form/label helpers shared by run features.
  vm.runInContext(source.match(/const RUN_ACTIVITY_TYPES = [^\n]+\n(?:const RUN_[A-Z_]+ = [^\n]+\n){3}/)[0]
    + ['allRunShoes', 'runShoe', 'prePurchaseWarning', 'updateRunDateWarning', 'lastActivityTypeForShoe', 'runActivityLabel', 'updateRunActivityHint', 'updateRunFormHints'].map(extract).join('\n'), context);
  // SPEC-187, SPEC-188: every shoe edit asks which version it continues from; a test starts without saves.
  context.shoeSaveController = createShoeSaveController({ save: (shoe, changes, expected_version) =>
    context.appApi.apiPut('/shoes/' + shoe.id, { ...changes, expected_version }) });
  vm.runInContext(['saveShoe', 'ownLaterSave', 'reloadedShoe', 'versionToContinue'].map(extract).join('\n'), context);
  // SPEC-093, SPEC-147: calendar days come from the account's zone, shared by every feature.
  installAccountCalendar(context);
  // SPEC-106: features register their cache hooks when they load; install them like initializeDataResources().
  vm.runInContext(`const resourceCacheHooks = [];\n${extract('registerResourceCache')}\n${featureRegistrations(/^appResources\.registerResourceCache\(/gm)}`, context);
  context.registerResourceCaches();
  installFormatNamespaces(context);
  // SPEC-112: what a test passes in wins over the shared helpers installed above (for example a
  // prepareGoalForm or updateRunActivityHint spy), so a test never has to re-assign it afterwards.
  for (const [name, value] of Object.entries(rest)) {
    if (context[name] !== value) context[name] = value;
  }
  return context;
}

function runContext(globals) {
  const context = featureContext(globals);
  let nextKey = 0;
  context.runController = createRunController({
    transport: { post: (...args) => context.apiPost(...args), put: (...args) => context.apiPut(...args), delete: (...args) => context.apiDelete(...args) },
    session: { capture: () => context.captureAuthSession?.() || {}, current: value => context.isCurrentAuthSession?.(value) ?? true },
    newKey: () => 'synthetic-operation-' + (++nextKey),
  });
  const names = { runs: 'rows', runSummary: 'summary', runPageOffset: 'offset', runPageHasMore: 'hasMore',
    runDayFilter: 'day', yearlyRunsCache: 'annualCache', runListRequestId: 'listRequest' };
  for (const [legacy, owned] of Object.entries(names)) {
    if (legacy in globals) context.runController.state[owned] = globals[legacy];
  }
  return context;
}
// Git may check sources out with CRLF on Windows; browsers normalize HTML line
// endings and CI uses LF, so assertions always see LF.
const readText = file => fs.readFileSync(file, 'utf8').replace(/\r\n/g, '\n');
const htmlSource = readText('frontend/index.html');
const scriptPaths = JSON.parse(fs.readFileSync('frontend/assets.json', 'utf8')).scripts.map(file => 'frontend/' + file);
const scriptSource = scriptPaths.map(readText).join('\n');
const styleSource = readText('frontend/styles.css');
const source = `${htmlSource}\n${styleSource}\n${scriptSource}`;

// SPEC-145: features read shared formatting through runFormat, shoeFormat, raceFormat and goalFormat (app-format.js).
// A test context gets both; each helper resolves to the context's own function of that name
// (a stub or an extracted copy) when it has one, else to the real app-format.js code.
// SPEC-172: the test VM cannot import, so raceFormat.racePlanView gets the real plan layout module
// through importRacePlanLayout, which a test may replace before installing the namespaces again.
const planImport = "import('./runtime/race-plan-view.mjs?v=' + encodeURIComponent(version))";
const formatSource = readText('frontend/app-format.js').replace(planImport, 'importRacePlanLayout()');
assert.ok(formatSource.includes('importRacePlanLayout()'), 'app-format.js imports the plan layout module');
function installFormatNamespaces(context) {
  context.importRacePlanLayout ||= () => import('../../frontend/runtime/race-plan-view.mjs');
  const real = vm.runInContext(`(() => {\n${formatSource}\nreturn { runFormat, shoeFormat, raceFormat, goalFormat };\n})()`, context);
  for (const [name, namespace] of Object.entries(real)) {
    context[name] = new Proxy({ ...namespace }, {
      get: (target, key) => (typeof context[key] === 'function' ? context[key] : target[key]),
    });
  }
  return context;
}

// SPEC-149/154/156: scripts reach app-api.js, app-state.js, the run log, the shell, the form and
// inline-edit helpers and the chart registry through frozen namespaces whose members keep their
// names. In a test context each member is the context's own binding of that name when the code
// reads it, so a test keeps passing doubles as apiGet, localDateISO, runShoe or refreshPanels,
// even when it replaces one after creating the context.
const NAMESPACES = ['appApi', 'appStorage', 'runRules', 'appCalendar', 'runLog', 'appShell', 'appForms',
  'appInlineEdits', 'appCharts', 'appFeatures', 'appSession', 'appAuth', 'appWorkspace', 'appBoot', 'appResources',
  'appDates', 'appAccount'];
// The members whose binding has another name in its own script.
const MEMBER_BINDINGS = { appResources: { store: 'resourceStore' },
  appAccount: { operations: 'accountOperations', timeZone: 'accountTimeZone' } };

// A name the test gave the context: a property, or a `const`/`let` it ran there (RUN_ACTIVITY_TYPES).
function contextBinding(context, key) {
  if (typeof key !== 'string' || !/^[A-Za-z_$][\w$]*$/.test(key)) return undefined;
  if (key in context) return context[key];
  return vm.runInContext(`typeof ${key} === 'undefined' ? undefined : ${key}`, context);
}

// SPEC-154: scripts read the token and the user name only as captureAuthSession().token and
// .name. A test that passes authToken or currentUser, with or without its own session double
// (installed before or after this), still sees them there; a double's own fields win, and the
// double's session object itself comes back, so identity checks (value === session) still hold.
const SESSION_FIELDS = [['token', 'authToken'], ['name', 'currentUser']];

function installSessionFields(context) {
  let own = Object.prototype.hasOwnProperty.call(context, 'captureAuthSession') ? context.captureAuthSession : undefined;
  const capture = () => {
    const value = own ? own() : {};
    if (!value || typeof value !== 'object' || !Object.isExtensible(value)) return value;
    for (const [field, binding] of SESSION_FIELDS) {
      if (!(field in value)) {
        Object.defineProperty(value, field, { configurable: true, enumerable: true,
          get: () => contextBinding(context, binding) ?? null });
      }
    }
    return value;
  };
  Object.defineProperty(context, 'captureAuthSession', { configurable: true, enumerable: true,
    get: () => capture, set: value => { own = value; } });
}

// SPEC-156: features draw through appCharts. Without the real registry in the context, a chart
// is drawn with the context's Chart and recorded in its chartInstances object, as tests read it.
// SPEC-181: the panel loader and the form operations are the real ones unless a test replaces them.
// A test that builds its own context spreads these into its appShell and appForms.
function sharedRequestHelpers(context) {
  const owners = new Map();
  let panelLoader = null;
  return {
    loadPanelData(...args) {
      panelLoader ||= vm.runInContext(`(() => {
        const markPanelStale = name => appShell.markPanelStale(name);
        const afterPress = draw => (appShell.afterPress || (now => now()))(draw);
        ${extract('loadPanelData')}
        return loadPanelData;
      })()`, context);
      return panelLoader(...args);
    },
    getFormOperations(name) {
      if (!owners.has(name)) {
        const owner = createFormOperations({
          capture: () => context.captureAuthSession(), current: value => context.isCurrentAuthSession(value),
        });
        owners.set(name, owner);
        context.registerFeatureReset?.('form-' + name, () => owner.reset());
      }
      return owners.get(name);
    },
  };
}

// What a whole script registers while it loads, for a test that does not look at it.
const REGISTRATIONS = Object.fromEntries(['registerFeatureReset', 'registerPanel', 'registerResourceReader', 'registerDataHooks',
  'registerDialog', 'registerBusyCheck', 'registerUiActions', 'registerResourceCache', 'registerBootTask', 'registerWorkspaceForm',
  'registerWorkspaceRuns', 'registerWorkspaceEditor', 'onWorkspaceModalOpen', 'onAuthView'].map(name => [name, () => {}]));

function chartDoubles(context) {
  const charts = () => (Object.prototype.hasOwnProperty.call(context, 'chartInstances') ? context.chartInstances : (context.chartInstances = {}));
  const dropCharts = (...keys) => keys.forEach(key => { charts()[key]?.destroy?.(); delete charts()[key]; });
  return {
    drawChart(key, canvasId, config) {
      dropCharts(key);
      const Chart = contextBinding(context, 'Chart');
      return (charts()[key] = new Chart(contextBinding(context, 'document').getElementById(canvasId), config));
    },
    dropCharts, dropAllCharts: () => dropCharts(...Object.keys(charts())), chartList: () => Object.values(charts()),
    chartFont: (size, weight = '') => `${weight} ${size}px sans-serif`.trim(),
    // The shell's cache of drawn panels and the analysis year, as a test gives them.
    markPanelStale: name => contextBinding(context, 'renderedPanels')?.delete(name),
    withRequestDeadline: (job, _ms, signal) => job(signal),
    afterPress: draw => draw(),
    ...REGISTRATIONS,
    ...sharedRequestHelpers(context),
  };
}

// runLog.runPage() is the run controller's page, read-only; a test gives the controller itself.
function namespaceMember(context, namespace, member, doubles) {
  const key = MEMBER_BINDINGS[namespace]?.[member] || member;
  const value = contextBinding(context, key);
  if (value === undefined && key === 'runPage') return () => contextBinding(context, 'runController')?.state;
  if (value === undefined && key in doubles) return doubles[key];
  return value;
}

// For a plain context that loads whole scripts: every namespace the test did not give itself, and every
// member missing from the ones it did, is the context's own binding of that name (SPEC-193).
function installNamespaces(context) {
  const doubles = chartDoubles(context);
  for (const name of NAMESPACES) {
    context[name] = new Proxy(context[name] || {}, {
      get: (given, key) => (key in given ? given[key] : namespaceMember(context, name, key, doubles)),
    });
  }
  context.appRequests ||= { create: requestTracker };
  return context;
}

function installApiNamespace(context) {
  const doubles = chartDoubles(context);
  for (const name of NAMESPACES) context[name] = new Proxy({}, { get: (_target, key) => namespaceMember(context, name, key, doubles) });
  context.appRequests ||= { create: requestTracker }; // SPEC-193: the real ticket contract
  installSessionFields(context);
  return context;
}

function authOperationContext() {
  const controls = [{ disabled: false }];
  const elements = new Proxy({}, { get: (target, id) => target[id] ||= { value: '', style: {}, textContent: '' } });
  const state = { account: null, hides: 0, writes: [] };
  const context = vm.createContext({ AbortController,
    document: { getElementById: id => elements[id], querySelectorAll: () => controls },
    API_BASE: '/api', translateError: value => value,
    hideAuthError() {}, hideRegError() {},
    showAuthError: text => state.writes.push(text), showRegError: text => state.writes.push(text),
    showLoginNotice: text => { state.hides++; state.writes.push(text); },
    showAppBoot() {}, hideAppBoot: () => state.hides++,
    resetAuthInputs() {}, resetAgentChat() {}, resetAppLayout() {}, showAppView() {}, showLoginView() {},
    loadAgentModels() {}, loadData: async () => {},
    authRequest: (...args) => context.fetch(...args),
  });
  vm.runInContext('let authGeneration = 0, authOperation = null;\n' + [
    'setAuthControlsDisabled', 'cancelAuthOperation', 'beginAuthOperation', 'isCurrentAuthOperation',
    'finishAuthOperation', 'authPost', 'refusedAuthText', 'openSignedInApp', 'handleLogin', 'handleRegister',
  ].map(extract).join('\n'), context);
  installApiNamespace(context);
  context.captureAuthSession = () => ({ generation: vm.runInContext('authGeneration', context) });
  context.isCurrentAuthSession = session => session.generation === vm.runInContext('authGeneration', context);
  context.clearAuth = () => { context.cancelAuthOperation(); vm.runInContext('authGeneration++', context); state.account = null; };
  context.setAuth = (_, username) => { context.clearAuth(); state.account = username; };
  return { context, elements, controls, state };
}

function streamContext() {
  const context = vm.createContext({ DOMException, TextDecoder,
    authenticatedResponses: new WeakMap(),
    requireAuthSession: session => { if (!session?.current) throw new DOMException('stale', 'AbortError'); },
    readAuthenticatedError: async response => response.json(),
  });
  context.responseSession = response => context.authenticatedResponses.get(response);
  installApiNamespace(context);
  vm.runInContext(extract('readJsonEventStream'), context);
  context.bind = response => { context.authenticatedResponses.set(response, { current: true }); return response; };
  return context;
}

function editContext() {
  const elements = new Proxy({}, { get: (target, id) => target[id] ||= {
    value: '', style: {}, dataset: {}, classList: { add() {}, remove() {} },
  } });
  const context = runContext({ document: { getElementById: id => elements[id] },
    captureAuthSession: () => ({ current: true }), isCurrentAuthSession: session => session.current,
    refreshDateLimits() {}, populateRunShoeSelects() {}, localDateISO: () => '2026-10-19', loadData: async () => {},
    translateError: value => value, confirm: () => true, alert() {},
  });
  vm.runInContext(['showEditedRunDate', 'openRunModal', 'closeRunModal', 'saveRun', 'deleteEditingRun'].map(extract).join('\n'), context);
  return { context, elements };
}

function tableHeaders(tbodyId) {
  const beforeBody = htmlSource.slice(0, htmlSource.indexOf(`<tbody id="${tbodyId}"`));
  const header = beforeBody.slice(beforeBody.lastIndexOf('<thead>'));
  return [...header.matchAll(/<th\b[^>]*>(.*?)<\/th>/g)].map(match => match[1]);
}

// SPEC-147: the account calendar of app-state.js (default zone, per-instant offsets, zone switch).
function installAccountCalendar(context) {
  const state = source.match(/const DEFAULT_ACCOUNT_TIMEZONE = '[^']+';\nlet calendarTimeZone = DEFAULT_ACCOUNT_TIMEZONE;\nconst calendarFormatters = new Map\(\);/)[0];
  vm.runInContext(state + '\n' + ['calendarFormatter', 'timeZoneOffsetMinutes', 'useCalendarTimeZone', 'appCalendarDate', 'localDateISO', 'isChosenMonth']
    .map(extract).join('\n'), context);
}

function extract(name) {
  const start = source.search(new RegExp(`(?:async )?function ${name}\\(`));
  return source.slice(start, source.indexOf('\n}', start) + 2);
}

// SPEC-193: the real request tickets of app-lifecycle.js, for a context that needs one of its own.
let trackerFactory = null;
function requestTracker() {
  trackerFactory ||= vm.runInNewContext(`(${extract('createRequestTracker')})`);
  return trackerFactory();
}

// SPEC-114: report generation is split into named steps; source checks read all of them.
function reportGenerationSource() {
  return ['generateReport', 'startReportGeneration', 'isCurrentReport', 'scheduleReportMarkdown', 'handleReportEvent',
    'finishReportStream', 'showReportFailure', 'endReportGeneration'].map(extract).join('\n');
}

// SPEC-101: the top-level register*() statements of every script, in assets.json order.
function featureRegistrations(pattern = /^appFeatures\.register(?:Panel|ResourceReader|DataHooks)\(/gm) {
  const statements = [];
  for (const file of scriptPaths) {
    const text = readText(file);
    for (const match of text.matchAll(pattern)) {
      let depth = 0, end = match.index;
      for (; end < text.length; end++) {
        if (text[end] === '(') depth++;
        else if (text[end] === ')' && --depth === 0) break;
      }
      statements.push(text.slice(match.index, end + 1) + ';');
    }
  }
  return statements.join('\n');
}

// The shell's panel registry plus the hooks the feature scripts register when they load, so a
// test drives renderActivePanel/switchTab/loadData through the real wiring.
function panelWiring() {
  return `const panelHooks = new Map(), resourceReaders = new Map(), dataHooks = [];
    let analysisYearPicked = false;
    if (typeof runController === 'undefined') globalThis.runController = null;
    ${['registerPanel', 'registerResourceReader', 'registerDataHooks', 'panelHooksFor', 'resourceReaderEntries',
      'resourceReaderFor', 'notifyDataHooks', 'runsResourceReader', 'chooseAnalysisYear'].map(extract).join('\n')}
    ${featureRegistrations()}`;
}

function transportContext(globals = {}) {
  const context = vm.createContext({
    // SPEC-108: a real event target, so a 401 reaches the sign-out listener like in the page.
    window: Object.assign(new EventTarget(), { location: { origin: 'http://test.local' } }), Event,
    DOMException, FormData, Blob, AbortController, setTimeout, clearTimeout, registerFeatureReset() {}, registerBusyCheck() {},
    clearCalls: 0, loginCalls: 0, ...globals,
  });
  installNamespaces(context);
  vm.runInContext(`let authToken = 'A', currentUser = null, authGeneration = 1, authPersisted = true;
    ${extract('authTokenClaims')}
    ${extract('captureAuthSession')}
    ${extract('isCurrentAuthSession')}
    ${extract('requireAuthSession')}
    function clearAuth() { authToken = null; authGeneration++; clearCalls++; }
    function showLoginView() { loginCalls++; }
    window.addEventListener('auth-session-expired', () => { clearAuth(); showLoginView(); });
    function switchSession(token) { authToken = token; authGeneration++; }
    function activeToken() { return authToken; }
    ${fs.readFileSync('frontend/app-api.js', 'utf8')}`, context);
  return context;
}

module.exports = { requestTracker, installNamespaces, installFormatNamespaces, installApiNamespace, sharedRequestHelpers, runContext, test, assert, fs, path, readText, vm: { ...vm, createContext: featureContext }, htmlSource, scriptPaths, scriptSource, styleSource, source, authOperationContext, streamContext, editContext, tableHeaders, extract, panelWiring, featureRegistrations, reportGenerationSource, transportContext };
