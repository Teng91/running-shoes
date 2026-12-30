// SPEC-155: finished races keep their result and plan; the frontend only lays out backend values.
const { test, assert, vm, readText, htmlSource, extract } = require('./helpers.cjs');

const esc = value => String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

const kept = {
  id: 5, version: 2, race_name: '示範半馬', race_date: '2026-03-29', distance_km: 21.0975, target_seconds: 7200,
  reference_distance_km: 10, reference_seconds: 3120, reference_temperature_c: null, plan_weeks: 4,
  finish_seconds: 7050, finish_pace: 334, target_gap_seconds: -150, predicted_seconds: 6870, predicted_gap_seconds: 180,
  plan: { weeks_total: 4, weeks_done: 2, weeks_partial: 1, weeks_missed: 1 },
};
const untimed = { ...kept, id: 3, version: 1, race_name: '', race_date: '2025-11-02', distance_km: 10, target_seconds: 3000,
  finish_seconds: null, finish_pace: null, target_gap_seconds: null, predicted_seconds: null, predicted_gap_seconds: null,
  plan: { weeks_total: 8, weeks_done: 8, weeks_partial: 0, weeks_missed: 0 } };
const current = { race_date: '2026-11-29', goal_version: 4, recorded: null, race_day_run: { km: 21.3, seconds: 7065 } };

function resultsContext(results) {
  const nodes = new Proxy({}, { get: (target, id) => target[id] ||= {
    id, value: '', textContent: '', innerHTML: '', hidden: true, disabled: false, focus() {}, replaceChildren() { this.innerHTML = ''; },
  } });
  const calls = { posts: [], puts: [], deletes: [], gets: [], invalidated: [], refreshed: [] };
  const context = vm.createContext({
    esc, console: { error() {} }, confirm: () => true, registerFeatureReset() {}, registerPanel() {}, registerUiActions() {},
    getThemeColor: (token, fallback) => fallback,
    document: { getElementById: id => nodes[id], querySelector: () => null },
    apiGet: async path => { calls.gets.push(path); return path === '/race-results' ? results : context.planResponse; },
    apiPost: async (path, payload) => { calls.posts.push({ path, payload }); return {}; },
    apiPut: async (path, payload) => { calls.puts.push({ path, payload }); return {}; },
    apiDelete: async path => { calls.deletes.push(path); return { deleted: true }; },
    invalidateDataResources: names => { calls.invalidated.push(...names); context.resourceStore.invalidate(names); },
    refreshPanels: resource => calls.refreshed.push(resource),
  });
  vm.runInContext(readText('frontend/app-race-results.js'), context);
  return { context, nodes, calls };
}

const rowsOf = html => html.split('</tr>').filter(row => row.includes('<tr'));
const button = (raceId, open = 'true') => ({ dataset: raceId ? { raceId: String(raceId), open } : { open } });

test('SPEC-155 finished races list their gaps and plan completion, with the goal race waiting to be recorded', async () => {
  const { context, nodes } = resultsContext({ current, races: [kept, untimed] });
  await context.renderRaceResults();
  assert.equal(nodes['race-history'].hidden, false);
  const rows = rowsOf(nodes['race-history-table'].innerHTML);
  assert.equal(rows.length, 3);
  assert.match(rows[0], /2026\/11\/29[\s\S]*目前的目標賽事[\s\S]*尚未記錄[\s\S]*data-click="race-result-form" data-open="true">記錄成績/);
  assert.doesNotMatch(rows[0], /data-race-id/, 'the goal race has no kept record yet');
  assert.match(rows[1], /2026\/03\/29[\s\S]*示範半馬 · 半馬[\s\S]*2:00:00[\s\S]*1:57:30<small> · 5:34\/km<\/small>/);
  assert.match(rows[1], /快 2:30[\s\S]*慢 3:00[\s\S]*達成 2、部分 1／4 週[\s\S]*修改成績[\s\S]*看課表[\s\S]*刪除/);
  assert.match(rows[2], /2025\/11\/02[\s\S]*<td>10K<\/td>[\s\S]*50:00[\s\S]*<td class="numeric">—<\/td>[\s\S]*達成 8／8 週[\s\S]*記錄成績/);

  const empty = resultsContext({ current: null, races: [] });
  await empty.context.renderRaceResults();
  assert.equal(empty.nodes['race-history'].hidden, true, 'nothing to show keeps the box hidden');
  assert.match(htmlSource, /id="race-history" hidden[\s\S]*id="race-history-table"[\s\S]*id="race-result-form" hidden[\s\S]*data-submit="save-race-result"[\s\S]*id="race-history-plan" hidden/);
});

test('finished races that failed to load are read again when the panel is shown again', async () => {
  const { context, nodes } = resultsContext({ current, races: [kept] });
  const respond = context.apiGet;
  context.renderedPanels = new Map([['monthly', 'drawn']]);
  context.apiGet = async () => { throw new Error('offline'); };
  context.resourceStore.read = async (_name, { loader }) => loader().then(
    value => ({ status: 'fulfilled', value }), error => ({ status: 'rejected', error }));
  await context.renderRaceResults();
  assert.equal(context.renderedPanels.has('monthly'), false);
  context.apiGet = respond;
  await context.renderRaceResults();
  assert.equal(rowsOf(nodes['race-history-table'].innerHTML).length, 2);
});

test('SPEC-155 recording sends the goal version, a correction the race version, and the race-day run fills the time', async () => {
  const { context, nodes, calls } = resultsContext({ current, races: [kept, untimed] });
  await context.renderRaceResults();
  context.openRaceResultForm(button());
  assert.equal(nodes['race-result-form'].hidden, false);
  assert.match(nodes['race-result-label'].textContent, /^11\/29 目前的目標賽事的完賽時間/);
  assert.match(nodes['race-result-hint'].textContent, /21\.3 km、1:57:45 的跑步（移動時間）/);
  assert.equal(nodes['use-race-day-run'].hidden, false);
  context.useRaceDayRun();
  assert.equal(nodes['race-result-time'].value, '1:57:45');
  await context.saveRaceResult();
  assert.deepEqual(JSON.parse(JSON.stringify(calls.posts)), [{ path: '/race-results', payload: { finish_seconds: 7065, expected_goal_version: 4 } }]);
  assert.equal(nodes['race-result-form'].hidden, true);
  assert.deepEqual([calls.invalidated, calls.refreshed], [['race-results'], ['race']]);

  context.openRaceResultForm(button(5));
  assert.equal(nodes['race-result-time'].value, '1:57:30');
  assert.equal(nodes['use-race-day-run'].hidden, true, 'another race day has no race-day run');
  nodes['race-result-time'].value = 'abc';
  await context.saveRaceResult();
  assert.match(nodes['race-result-status'].textContent, /格式/);
  nodes['race-result-time'].value = '1:56:40';
  await context.saveRaceResult();
  nodes['race-result-time'].value = '';
  context.openRaceResultForm(button(3));
  await context.saveRaceResult();
  assert.deepEqual(JSON.parse(JSON.stringify(calls.puts)), [
    { path: '/race-results/5', payload: { finish_seconds: 7000, expected_version: 2 } },
    { path: '/race-results/3', payload: { finish_seconds: null, expected_version: 1 } },
  ], 'a kept race may have its time cleared');
  assert.equal(calls.posts.length, 1);
});

test('SPEC-188 correcting a race again before the list is reloaded starts from what was saved', async () => {
  const { context, nodes, calls } = resultsContext({ current, races: [kept, untimed] });
  await context.renderRaceResults();
  const versions = { 5: 2, 9: 1 };
  context.apiPost = async () => ({ ...kept, id: 9, race_date: current.race_date, version: 1, finish_seconds: 7065 });
  context.apiPut = async (path, payload) => {
    const id = Number(path.split('/').pop());
    calls.puts.push([id, payload.expected_version]);
    return { ...kept, id, race_date: id === 9 ? current.race_date : kept.race_date, finish_seconds: payload.finish_seconds, version: ++versions[id] };
  };
  const save = async (raceId, shown, typed) => {
    context.openRaceResultForm(button(raceId));
    assert.equal(nodes['race-result-time'].value, shown);
    nodes['race-result-time'].value = typed;
    await context.saveRaceResult();
  };
  await save(5, '1:57:30', '1:56:40');
  await save(5, '1:56:40', '1:56:30');
  await save(null, '', '1:57:45');
  await save(null, '1:57:45', '1:57:40');
  assert.deepEqual(calls.puts, [[5, 2], [5, 3], [9, 1]]);
});

// The goal is saved on race day: it gets a new version, and so does the race already recorded for that day.
function goalJustSaved(shown, saved, elsewhere = {}) {
  const fixture = resultsContext(shown), { context, calls } = fixture, answers = [];
  const settle = () => new Promise(setImmediate);
  context.apiDelete = async path => { calls.deletes.push(path); return { deleted: true }; };
  return { ...fixture, settle,
    async start() {
      await context.renderRaceResults();
      context.apiGet = path => { calls.gets.push(path); return new Promise((resolve, reject) => answers.push({ resolve, reject })); };
      context.invalidateDataResources(['race-results']); // what saving the goal does
      void context.renderRaceResults(); await settle();
    },
    arrive: async () => { answers.splice(0).forEach(({ resolve }) => resolve({ ...saved, ...elsewhere })); await settle(); },
    fail: async () => { answers.splice(0).forEach(({ reject }) => reject(new Error('offline'))); await settle(); } };
}
const raceDay = { ...kept, id: 9, race_date: current.race_date, version: 1, finish_seconds: 7065 };

test('SPEC-189 a result saved right after the goal of its day waits for the list and continues from it', async () => {
  const recorded = version => ({ current: { ...current, goal_version: 4 + version, recorded: { ...raceDay, version } }, races: [{ ...raceDay, version }, kept] });
  const open = { current, races: [kept] }, renamed = { current: { ...current, goal_version: 5 }, races: [kept] };
  for (const typedFirst of [true, false]) {
    for (const [shown, saved, sent] of [[open, renamed, ['posts', { finish_seconds: 7060, expected_goal_version: 5 }]],
      [recorded(1), recorded(2), ['puts', { finish_seconds: 7060, expected_version: 2 }]]]) {
      const { context, nodes, calls, start, arrive, settle } = goalJustSaved(shown, saved);
      await start();
      context.openRaceResultForm(button());
      nodes['race-result-time'].value = '1:57:40';
      if (!typedFirst) await arrive(); // the list arrives behind the open form
      const saving = context.saveRaceResult(); void context.saveRaceResult(); // pressed twice
      await settle();
      if (typedFirst) { assert.deepEqual([calls.posts, calls.puts], [[], []], 'nothing is sent before the list'); await arrive(); }
      await saving;
      assert.deepEqual(JSON.parse(JSON.stringify(calls[sent[0]].map(call => call.payload))), [sent[1]]);
      assert.equal(calls.posts.length + calls.puts.length, 1);
    }
  }
  const removed = goalJustSaved(recorded(1), recorded(2));
  await removed.start();
  const deleting = removed.context.deleteRaceResult(button(9)); await removed.arrive(); await deleting;
  assert.deepEqual(removed.calls.deletes, ['/race-results/9?expected_version=2']);
});

test('SPEC-189 a time changed elsewhere, a race moved to another day or a failed list keeps the shown version', async () => {
  const list = race => ({ current: null, races: [race] });
  for (const [saved, elsewhere, sent] of [
    [list(kept), { races: [{ ...kept, version: 3, finish_seconds: 7020 }] }, 2], [list(kept), { races: [] }, null], [null, {}, 2],
    [{ current, races: [] }, { current: { ...current, goal_version: 5, race_date: '2026-12-20' } }, 4],
    [{ current, races: [] }, { current: { ...current, goal_version: 5, recorded: raceDay } }, 4]]) {
    const { context, nodes, calls, start, arrive, fail } = goalJustSaved(saved || list(kept), saved || {}, elsewhere);
    await start();
    context.openRaceResultForm(button(sent === 4 ? null : 5));
    nodes['race-result-time'].value = '1:57:40';
    const saving = context.saveRaceResult(); await (saved ? arrive() : fail()); await saving;
    const versions = [...calls.puts, ...calls.posts].map(({ payload }) => payload.expected_version ?? payload.expected_goal_version);
    assert.deepEqual(versions, sent ? [sent] : [], 'the server refuses it; a race that is gone closes the form');
  }
});

test('SPEC-191 a list that is out of date again before it arrives is read once more', async () => {
  const recorded = version => ({ current: { ...current, goal_version: 4 + version, recorded: { ...raceDay, version } }, races: [{ ...raceDay, version }, kept] });
  const open = async (shown, saved) => {
    const page = goalJustSaved(shown, saved);
    await page.start();
    page.context.openRaceResultForm(button());
    page.nodes['race-result-time'].value = '1:57:40';
    return page;
  };
  // What a new run does when its lists arrive: with or without the race panel drawing at once.
  for (const drawn of [true, false]) {
    for (const [shown, saved, sent] of [[recorded(1), recorded(2), { finish_seconds: 7060, expected_version: 2 }],
      [{ current, races: [] }, { current: { ...current, goal_version: 5 }, races: [] }, { finish_seconds: 7060, expected_goal_version: 5 }]]) {
      const { context, calls, arrive, settle } = await open(shown, saved);
      const saving = context.saveRaceResult(); await settle();
      for (let again = 0; again < 2; again++) {
        context.invalidateDataResources(['race-results']);
        if (drawn) void context.renderRaceResults();
        await arrive();
      }
      await arrive(); await saving;
      assert.deepEqual([...calls.puts, ...calls.posts].map(({ payload }) => ({ ...payload })), [sent]);
    }
  }
  const removed = goalJustSaved(recorded(1), recorded(2));
  await removed.start();
  const deleting = removed.context.deleteRaceResult(button(9)); await removed.settle();
  removed.context.invalidateDataResources(['race-results']); await removed.arrive(); await removed.arrive(); await deleting;
  assert.deepEqual(removed.calls.deletes, ['/race-results/9?expected_version=2']);
  // Closed while it waits: nothing is sent, and nothing more is read for it.
  const left = await open(recorded(1), recorded(2)), saving = left.context.saveRaceResult(); await left.settle();
  const reads = left.calls.gets.length;
  left.context.closeRaceResultForm(); left.context.invalidateDataResources(['race-results']); await left.arrive(); await saving;
  assert.deepEqual([left.calls.gets.length, left.calls.puts, left.nodes['save-race-result-btn'].disabled], [reads, [], false]);
});

test('SPEC-189 closing the form while it waits sends nothing', async () => {
  const { context, nodes, calls, start, arrive } = goalJustSaved({ current: null, races: [kept] }, { current: null, races: [{ ...kept, version: 3 }] });
  await start();
  context.openRaceResultForm(button(5));
  nodes['race-result-time'].value = '1:57:40';
  const saving = context.saveRaceResult(); context.closeRaceResultForm(); await arrive(); await saving;
  assert.deepEqual([calls.puts, calls.posts, nodes['save-race-result-btn'].disabled], [[], [], false]);
});

test('SPEC-155 a kept race shows its plan with the goal plan layout and can be deleted', async () => {
  const { context, nodes, calls } = resultsContext({ current: null, races: [kept] });
  const zones = [{ key: 'easy', label: '輕鬆', min_pace: 386, max_pace: null }, { key: 'steady', label: '穩定', min_pace: 356, max_pace: 386 },
    { key: 'race', label: '比賽配速', min_pace: 331, max_pace: 356 }, { key: 'fast', label: '更快', min_pace: null, max_pace: 331 }];
  const week = (number, phase, status) => ({ week: number, week_start: `2026-03-0${number + 1}`, phase, km: 30, long_km: 12, actual_km: 28,
    actual_longest_km: 12, status, quality_runs: {}, zone_runs: {}, runs: [] });
  context.planResponse = { goal: kept, zones, plan: { race_over: true, weeks_chosen: true, weeks_total: 4, weeks_done: 2, weeks_past: 4,
    start_date: '2026-03-02', baseline_start: '2026-02-02', baseline_end: '2026-03-01', baseline_km: 25, runs_per_week: 4,
    weeks: [week(1, 'build', 'done'), week(2, 'build', 'partial'), week(3, 'taper', 'done'), week(4, 'race', 'missed')] } };
  await context.renderRaceResults();
  await context.showRaceHistoryPlan(button(5));
  assert.deepEqual(calls.gets, ['/race-results', '/race-results/5/plan']);
  assert.equal(nodes['race-history-plan'].hidden, false);
  assert.equal(nodes['race-history-plan-title'].textContent, '2026/03/29 示範半馬 · 半馬的課表');
  assert.equal(rowsOf(nodes['race-history-plan-table'].innerHTML).length, 4);
  const note = nodes['race-history-plan-note'].textContent;
  assert.match(note, /^比賽已在 3\/29 結束：課表從 3\/2 開始共 4 週，達成 2 週、部分完成 1 週。起點是/);
  assert.doesNotMatch(note, /調整比賽|比賽紀錄/, 'a kept race has no next-goal advice');
  await context.showRaceHistoryPlan(button(5));
  assert.equal(nodes['race-history-plan'].hidden, true, 'the same button folds the plan');

  await context.deleteRaceResult(button(5));
  assert.deepEqual(calls.deletes, ['/race-results/5?expected_version=2']);
  assert.match(nodes['race-result-status'].textContent, /異動歷史復原/);
  assert.deepEqual([calls.invalidated, calls.refreshed], [['race-results'], ['race']]);
});

test('SPEC-193 a deleted race leaves the table at once, also when the list cannot be read again', async () => {
  const goalRace = { ...kept, id: 9, race_date: current.race_date };
  const { context, nodes, calls } = resultsContext({ current: { ...current, recorded: goalRace }, races: [goalRace, kept, untimed] });
  await context.renderRaceResults();
  assert.equal(rowsOf(nodes['race-history-table'].innerHTML).length, 3);
  context.apiGet = async () => { throw new Error('offline'); };
  await context.deleteRaceResult(button(5));
  const rows = rowsOf(nodes['race-history-table'].innerHTML);
  assert.equal(rows.length, 2);
  assert.doesNotMatch(rows.join(''), /2026\/03\/29/);
  await context.deleteRaceResult(button(5));
  assert.deepEqual(calls.deletes, ['/race-results/5?expected_version=2'], 'a race that is gone cannot be deleted again');

  // The goal race's own record goes back to 尚未記錄; the goal itself stays.
  await context.deleteRaceResult(button(9));
  assert.match(rowsOf(nodes['race-history-table'].innerHTML)[0], /目前的目標賽事[\s\S]*尚未記錄/);
});

test('SPEC-171 refreshing race history reloads an open race plan', async () => {
  let results = { current: null, races: [kept] };
  const { context, nodes, calls } = resultsContext(results);
  const zones = [{ key: 'easy', label: '輕鬆', min_pace: 386, max_pace: null }, { key: 'steady', label: '穩定', min_pace: 356, max_pace: 386 },
    { key: 'race', label: '比賽配速', min_pace: 331, max_pace: 356 }, { key: 'fast', label: '更快', min_pace: null, max_pace: 331 }];
  const planWith = (actualKm, status) => ({ goal: kept, zones, plan: { race_over: true, weeks_chosen: true, weeks_total: 4, weeks_done: status === 'done' ? 3 : 2, weeks_past: 4,
    start_date: '2026-03-02', baseline_start: '2026-02-02', baseline_end: '2026-03-01', baseline_km: 25, runs_per_week: 4,
    weeks: [{ week: 1, week_start: '2026-03-02', phase: 'build', km: 30, long_km: 12, actual_km: actualKm, actual_longest_km: actualKm, status, quality_runs: {}, zone_runs: {}, runs: [] }] } });
  context.apiGet = async path => { calls.gets.push(path); return path === '/race-results' ? results : context.planResponse; };
  context.planResponse = planWith(12, 'partial');

  await context.renderRaceResults();
  await context.showRaceHistoryPlan(button(5));
  assert.match(nodes['race-history-plan-table'].innerHTML, /12\.0/);
  assert.deepEqual(calls.gets, ['/race-results', '/race-results/5/plan']);

  // A re-render of what is cached reads neither the list nor the plan again.
  await context.renderRaceResults();
  assert.deepEqual(calls.gets, ['/race-results', '/race-results/5/plan']);

  // Invalidated refresh (new object after adding a run) reloads the open plan with new numbers.
  results = { current: null, races: [{ ...kept, plan: { weeks_total: 4, weeks_done: 3, weeks_partial: 0, weeks_missed: 1 } }] };
  context.planResponse = planWith(32, 'done');
  context.invalidateDataResources(['race-results']);
  await context.renderRaceResults();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(calls.gets, ['/race-results', '/race-results/5/plan', '/race-results', '/race-results/5/plan']);
  assert.match(nodes['race-history-plan-table'].innerHTML, /32\.0/);

  // Removing the race closes its open plan.
  results = { current: null, races: [] };
  context.invalidateDataResources(['race-results']);
  await context.renderRaceResults();
  assert.equal(nodes['race-history-plan'].hidden, true);
});

test('an older plan read that fails late never closes the newer plan of the same race', async () => {
  const { context, nodes } = resultsContext({ current: null, races: [kept] });
  const reads = [];
  context.apiGet = () => new Promise((resolve, reject) => reads.push({ resolve, reject }));
  context.raceFormat = { ...context.raceFormat, racePlanView: async () => ({ rows: '<tr><td>new</td></tr>', note: 'note' }) };
  const older = context.loadRaceHistoryPlan(kept), newer = context.loadRaceHistoryPlan(kept);
  reads[1].resolve({});
  await newer;
  reads[0].reject(new Error('older read failed'));
  await older;
  assert.equal(nodes['race-history-plan'].hidden, false);
  assert.equal(nodes['race-result-status'].textContent, '');

  // The newest read failing still closes the plan and says why.
  const latest = context.loadRaceHistoryPlan(kept);
  reads[2].reject(new Error('latest read failed'));
  await latest;
  assert.equal(nodes['race-history-plan'].hidden, true);
  assert.equal(nodes['race-result-status'].textContent, 'latest read failed');
});

test('TENG-66 a 409 on race result save or delete refreshes the list so reopening or retrying uses the new version', async () => {
  let served = { current: { ...current }, races: [{ ...kept }] };
  const { context, nodes, calls } = resultsContext(served);
  context.apiGet = async path => { calls.gets.push(path); return path === '/race-results' ? served : context.planResponse; };
  context.refreshPanels = resource => { calls.refreshed.push(resource); return context.renderRaceResults(); };
  await context.renderRaceResults();

  // Kept-race update receives 409: invalidates race-results, keeps typed value, and reopening sends the new version.
  context.openRaceResultForm(button(5));
  nodes['race-result-time'].value = '1:56:00';
  served = { ...served, races: [{ ...kept, version: 3, finish_seconds: 7020 }] };
  const originalPut = context.apiPut;
  context.apiPut = async (path, payload) => {
    calls.puts.push({ path, payload });
    throw Object.assign(new Error('比賽紀錄已被更新，請重新載入後再編輯'), { status: 409 });
  };
  await context.saveRaceResult();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(JSON.parse(JSON.stringify(calls.puts)), [{ path: '/race-results/5', payload: { finish_seconds: 6960, expected_version: 2 } }]);
  assert.match(nodes['race-result-status'].textContent, /已被更新/);
  assert.deepEqual(calls.invalidated, ['race-results']);
  assert.deepEqual(calls.refreshed, ['race']);
  assert.equal(nodes['race-result-form'].hidden, false);
  assert.equal(nodes['race-result-time'].value, '1:56:00', 'the refused form keeps what the user typed');

  context.closeRaceResultForm();
  context.openRaceResultForm(button(5));
  assert.equal(nodes['race-result-time'].value, '1:57:00', 'reopening starts from the refreshed record');
  context.apiPut = originalPut;
  nodes['race-result-time'].value = '1:56:00';
  await context.saveRaceResult();
  assert.deepEqual(JSON.parse(JSON.stringify(calls.puts[1])), { path: '/race-results/5', payload: { finish_seconds: 6960, expected_version: 3 } });

  // Goal-race record receives 409: invalidates both race-results and race-readiness, and reopening uses the new goal version.
  calls.invalidated.length = 0;
  calls.refreshed.length = 0;
  context.openRaceResultForm(button());
  nodes['race-result-time'].value = '1:55:00';
  served = { ...served, current: { ...current, goal_version: 5 } };
  const originalPost = context.apiPost;
  context.apiPost = async (path, payload) => {
    calls.posts.push({ path, payload });
    throw Object.assign(new Error('比賽目標已被更新，請重新載入後再記錄成績'), { status: 409 });
  };
  await context.saveRaceResult();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(JSON.parse(JSON.stringify(calls.posts)), [{ path: '/race-results', payload: { finish_seconds: 6900, expected_goal_version: 4 } }]);
  assert.match(nodes['race-result-status'].textContent, /已被更新/);
  assert.deepEqual(calls.invalidated, ['race-results', 'race-readiness']);
  assert.deepEqual(calls.refreshed, ['race']);
  assert.equal(nodes['race-result-time'].value, '1:55:00');

  context.closeRaceResultForm();
  context.openRaceResultForm(button());
  context.apiPost = originalPost;
  nodes['race-result-time'].value = '1:55:00';
  await context.saveRaceResult();
  assert.deepEqual(JSON.parse(JSON.stringify(calls.posts[1])), { path: '/race-results', payload: { finish_seconds: 6900, expected_goal_version: 5 } });

  // Kept-race delete receives 409: invalidates race-results and retrying sends the refreshed version.
  calls.invalidated.length = 0;
  calls.refreshed.length = 0;
  served = { ...served, races: [{ ...kept, version: 4 }] };
  const originalDelete = context.apiDelete;
  context.apiDelete = async path => {
    calls.deletes.push(path);
    throw Object.assign(new Error('比賽紀錄已被更新，請重新載入後再編輯'), { status: 409 });
  };
  await context.deleteRaceResult(button(5));
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(calls.deletes, ['/race-results/5?expected_version=3']);
  assert.match(nodes['race-result-status'].textContent, /已被更新/);
  assert.deepEqual(calls.invalidated, ['race-results']);
  assert.deepEqual(calls.refreshed, ['race']);

  context.apiDelete = originalDelete;
  await context.deleteRaceResult(button(5));
  assert.equal(calls.deletes[1], '/race-results/5?expected_version=4');

  // Non-409 failures show the message without invalidating or refreshing.
  calls.invalidated.length = 0;
  calls.refreshed.length = 0;
  context.openRaceResultForm(button(5));
  context.apiPut = async () => { throw new Error('offline'); };
  context.apiDelete = async () => { throw new Error('offline'); };
  await context.saveRaceResult();
  await context.deleteRaceResult(button(5));
  assert.deepEqual(calls.invalidated, []);
  assert.deepEqual(calls.refreshed, []);
});

test('TENG-66 deleting the last finished race keeps its status message outside the hidden history box', async () => {
  let served = { current: null, races: [{ ...kept }] };
  const { context, nodes } = resultsContext(served);
  nodes['race-result-status'].hidden = false;
  context.apiGet = async path => (path === '/race-results' ? served : context.planResponse);
  context.apiDelete = async () => { served = { current: null, races: [] }; return { deleted: true }; };
  context.refreshPanels = () => context.renderRaceResults();

  await context.renderRaceResults();
  assert.equal(nodes['race-history'].hidden, false);
  await context.deleteRaceResult(button(5));
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(nodes['race-history'].hidden, true, 'empty history box hides as before');
  assert.equal(nodes['race-result-status'].hidden, false, 'status element itself stays visible');
  assert.match(nodes['race-result-status'].textContent, /比賽紀錄已刪除，可以在異動歷史復原/);

  // Verify the built HTML places #race-result-status outside the #race-history container.
  const start = htmlSource.indexOf('<div class="chart-box race-history" id="race-history"');
  assert.ok(start >= 0);
  const tagPattern = /<\/?div\b/g;
  tagPattern.lastIndex = start;
  let depth = 0;
  let end = -1;
  for (let match; (match = tagPattern.exec(htmlSource));) {
    depth += match[0].startsWith('</') ? -1 : 1;
    if (depth === 0) { end = htmlSource.indexOf('>', match.index) + 1; break; }
  }
  assert.ok(end > start);
  const historyBox = htmlSource.slice(start, end);
  assert.equal(historyBox.includes('id="race-result-status"'), false, '#race-result-status must not be hidden inside #race-history');
  assert.ok(htmlSource.slice(end).includes('<p class="goal-settings-status" id="race-result-status" role="status"></p>'));
});

test('SPEC-155 a backup preview names the finished races it adds or updates', () => {
  const context = vm.createContext({});
  vm.runInContext(extract('restoreRaceResultsText'), context);
  assert.deepEqual([0, undefined, 2].map(count => context.restoreRaceResultsText(count)), ['', '', '、2 場比賽紀錄']);
  const source = readText('frontend/app-account-restore.js');
  for (const field of ['new_race_results', 'updated_race_results', 'unchanged_race_results']) {
    assert.ok(source.includes(`restoreRaceResultsText(summary.${field})`), field);
  }
});
