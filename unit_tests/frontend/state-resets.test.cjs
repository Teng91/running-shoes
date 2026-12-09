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
    registerFeatureReset: (name, reset) => resets.set(name, reset), raceGoalSaving: true, raceGoal: { race_name: 'A' } });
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
    const localWorkspace = { ready, error: ready ? 'quota' : 'unavailable', readFailed: true, fresh: new Set(), editors: {},
      controller: { detach() {} } };
    runResets(['local-workspace'], { localWorkspace, persistWorkspaceDrafts() {}, setWorkspaceSyncState() {} });
    assert.equal(localWorkspace.error, kept);
  }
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
