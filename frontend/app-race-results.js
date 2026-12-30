// Finished races (SPEC-155): the goal race's official time from race day on, and every race kept
// after the next goal, with its gaps and its plan. The backend owns every number
// (`/api/race-results`); this script only lays them out, and a kept race's plan uses the same
// layout as the goal's plan (runtime/race-plan-view.mjs).
const raceResultsRequests = appRequests.create();
const raceHistoryPlanRequests = appRequests.create();
let raceResultsShown = null;   // the last { current, races } on screen
let raceResultTarget = null;   // the race the form edits: a kept race, or { current } for the goal race
let raceHistoryPlanId = null;

// SPEC-175: an open race result form postpones an automatic update (SPEC-059).
appFeatures.registerBusyCheck(() => !document.getElementById('race-result-form').hidden);

appFeatures.registerFeatureReset('race-results', () => {
  raceResultsRequests.invalidate();
  raceHistoryPlanRequests.invalidate();
  raceResultsShown = null;
  raceResultTarget = null;
  raceHistoryPlanId = null;
  document.getElementById('save-race-result-btn').disabled = false;
  document.getElementById('race-history').hidden = true;
  document.getElementById('race-history-table').replaceChildren();
  closeRaceHistoryPlan();
  closeRaceResultForm();
  document.getElementById('race-result-time').value = '';
  document.getElementById('race-result-status').textContent = '';
});

// The list as already read, the read under way or, after a change, a new one.
function loadRaceResults(isLatest = () => true) {
  return appShell.loadPanelData('monthly', 'race-results', {
    path: '/race-results', label: '比賽紀錄', valid: answer => Array.isArray(answer?.races) && 'current' in answer, isLatest,
  });
}

async function renderRaceResults() {
  const requestId = raceResultsRequests.begin();
  const value = await loadRaceResults(() => raceResultsRequests.owns(requestId));
  if (!value) return;
  const refreshed = value !== raceResultsShown;
  raceResultsShown = value;
  renderRaceHistory(value, { refreshPlan: refreshed });
}

// "快 1:30" / "慢 0:20" / "相同": a gap is the finish minus the target or the prediction.
function raceGapText(gap) {
  if (gap == null) return '—';
  if (gap === 0) return '相同';
  return `${gap < 0 ? '快' : '慢'} ${raceFormat.raceClock(Math.abs(gap))}`;
}

function raceTitle(race) {
  const distance = raceFormat.raceDistanceName(race.distance_km);
  return race.race_name ? `${race.race_name} · ${distance}` : distance;
}

function racePlanSummaryText(plan) {
  if (!plan) return '—';
  const partial = plan.weeks_partial ? `、部分 ${plan.weeks_partial}` : '';
  return `達成 ${plan.weeks_done}${partial}／${plan.weeks_total} 週`;
}

// The goal race once race day has come, before its time is recorded: a row to record it.
function pendingRaceRow(current) {
  if (!current || current.recorded) return '';
  return `<tr class="race-history-pending">
      <td>${esc(current.race_date.replace(/-/g, '/'))}</td><td>目前的目標賽事</td>
      <td class="numeric">—</td><td class="numeric">尚未記錄</td><td class="numeric">—</td><td class="numeric">—</td><td>—</td>
      <td><button type="button" class="btn btn-sm btn-primary" data-click="race-result-form" data-open="true">記錄成績</button></td>
    </tr>`;
}

function raceHistoryRow(race) {
  const finish = race.finish_seconds == null ? '—'
    : `${esc(raceFormat.raceClock(race.finish_seconds))}<small> · ${esc(raceFormat.paceClock(race.finish_pace))}/km</small>`;
  const record = race.finish_seconds == null ? '記錄成績' : '修改成績';
  return `<tr>
      <td>${esc(race.race_date.replace(/-/g, '/'))}</td>
      <td>${esc(raceTitle(race))}</td>
      <td class="numeric">${esc(raceFormat.raceClock(race.target_seconds))}</td>
      <td class="numeric">${finish}</td>
      <td class="numeric">${esc(raceGapText(race.target_gap_seconds))}</td>
      <td class="numeric">${esc(raceGapText(race.predicted_gap_seconds))}</td>
      <td>${esc(racePlanSummaryText(race.plan))}</td>
      <td class="race-history-actions">
        <button type="button" class="btn btn-sm btn-edit" data-click="race-result-form" data-open="true" data-race-id="${Number(race.id)}">${record}</button>
        <button type="button" class="btn btn-sm btn-edit" data-click="race-history-plan" data-race-id="${Number(race.id)}">看課表</button>
        <button type="button" class="btn btn-sm btn-delete" data-click="delete-race-result" data-race-id="${Number(race.id)}">刪除</button>
      </td>
    </tr>`;
}

function renderRaceHistory({ current, races }, { refreshPlan = true } = {}) {
  const box = document.getElementById('race-history');
  const rows = pendingRaceRow(current) + races.map(raceHistoryRow).join('');
  box.hidden = !rows;
  document.getElementById('race-history-table').innerHTML = rows;
  const openPlanRace = races.find(race => race.id === raceHistoryPlanId);
  if (!openPlanRace) closeRaceHistoryPlan();
  else if (refreshPlan) void loadRaceHistoryPlan(openPlanRace);
  if (raceResultTarget && !document.getElementById('race-result-form').hidden) {
    const race = raceResultTarget.current ? current : races.find(item => item.id === raceResultTarget.id);
    if (!race) closeRaceResultForm();
  }
}

function keptRace(element) {
  const id = Number(element.dataset.raceId);
  return raceResultsShown?.races.find(race => race.id === id) || null;
}

// The form records the goal race (no race ID) or corrects a kept race.
function openRaceResultForm(element) {
  const current = raceResultsShown?.current;
  const race = element.dataset.raceId ? keptRace(element) : current?.recorded || null;
  if (!race && !current) return;
  raceResultTarget = race ? { id: race.id, version: race.version, race } : { current };
  const date = raceFormat.raceShortDate(race ? race.race_date : current.race_date);
  document.getElementById('race-result-label').textContent = `${date} ${race ? raceTitle(race) : '目前的目標賽事'}的完賽時間（正式成績）`;
  document.getElementById('race-result-time').value = race?.finish_seconds != null ? runFormat.formatRunDuration(race.finish_seconds) : '';
  const run = current && (!race || race.race_date === current.race_date) ? current.race_day_run : null;
  document.getElementById('race-result-hint').textContent = run
    ? `比賽當天有一筆 ${Number(run.km).toFixed(1)} km、${raceFormat.raceClock(run.seconds)} 的跑步（移動時間），可以直接用或改成正式成績。` : '';
  document.getElementById('use-race-day-run').hidden = !run;
  document.getElementById('race-result-status').textContent = '';
  document.getElementById('race-result-form').hidden = false;
  document.getElementById('race-result-time').focus();
}

function closeRaceResultForm() {
  raceResultTarget = null;
  document.getElementById('race-result-form').hidden = true;
}

function useRaceDayRun() {
  const run = raceResultsShown?.current?.race_day_run;
  if (run) document.getElementById('race-result-time').value = runFormat.formatRunDuration(run.seconds);
}

// A kept race may have its time cleared; the goal race needs one.
function readRaceResultForm() {
  const text = document.getElementById('race-result-time').value.trim();
  if (!text && raceResultTarget?.id) return { finish: null };
  const finish = runFormat.parseRunDuration(text);
  if (!(finish > 0)) return { error: '完賽時間格式是 1:58:30 或 58:30。' };
  return { finish };
}

// SPEC-191: a list that is out of date again before it arrives (a new run came in as well) counts for
// nothing, so it is read once more, as long as the answer is still wanted and no read failed.
async function newestRaceResults(wanted) {
  for (let tries = 0; tries < 5 && wanted(); tries++) {
    const list = await loadRaceResults();
    if (list || appResources.store.getError('race-results')) return list;
  }
  return null;
}

// SPEC-189: the race with the version the newest list has for it: saving the goal of its day gives the
// goal and the recorded race a new one, also while the form is open. Only the finish time is edited
// here, so a race whose time changed elsewhere keeps the version it was shown at and is refused.
async function withNewestVersion(target, wanted) {
  const newest = await newestRaceResults(wanted);
  const sameTime = (a, b) => (a?.finish_seconds ?? null) === (b?.finish_seconds ?? null);
  if (target.id) {
    const race = newest?.races.find(item => item.id === target.id);
    return race?.version > target.version && sameTime(race, target.race) ? { ...target, version: race.version } : target;
  }
  const { current } = target, now = newest?.current;
  return now?.goal_version > current.goal_version && now.race_date === current.race_date && sameTime(now.recorded, current.recorded)
    ? { current: now } : target;
}

function raceResultRequest(target, finish) {
  if (target.id) {
    return appApi.apiPut(`/race-results/${Number(target.id)}`, { finish_seconds: finish, expected_version: Number(target.version) });
  }
  return appApi.apiPost('/race-results', { finish_seconds: finish, expected_goal_version: Number(target.current.goal_version) });
}

// TENG-66: a 409 means the list or goal is out of date. Refresh behind the open form so closing
// and reopening starts from the newest version, while keeping what the user typed until then.
function showRaceResultFailure(failure, fallback, { refreshGoal = false } = {}) {
  document.getElementById('race-result-status').textContent = failure.message || fallback;
  if (failure.status !== 409) return;
  appResources.invalidateDataResources(refreshGoal ? ['race-results', 'race-readiness'] : ['race-results']);
  appShell.refreshPanels('race');
}

// SPEC-188: correcting a race again before the list is reloaded starts from what was saved.
function keepSavedRace(saved) {
  if (!raceResultsShown) return;
  const { current, races } = raceResultsShown;
  raceResultsShown = {
    current: current?.race_date === saved.race_date ? { ...current, recorded: saved } : current,
    races: races.map(race => race.id === saved.id ? saved : race),
  };
}

async function saveRaceResult() {
  const operations = appForms.getFormOperations('race-results');
  if (operations.busy('change') || !raceResultTarget) return;
  const status = document.getElementById('race-result-status');
  const { finish, error } = readRaceResultForm();
  if (error) { status.textContent = error; return; }
  const operation = operations.begin('change');
  const target = raceResultTarget;
  document.getElementById('save-race-result-btn').disabled = true;
  try {
    const wanted = () => operations.owns('change', operation) && raceResultTarget === target; // else closed while it waited
    const newest = await withNewestVersion(target, wanted);
    if (!wanted()) return;
    const saved = await raceResultRequest(newest, finish);
    if (!operations.owns('change', operation)) return;
    keepSavedRace(saved);
    if (raceResultTarget === target) closeRaceResultForm();
    status.textContent = '比賽成績已儲存。';
    appResources.invalidateDataResources(['race-results']);
    appShell.refreshPanels('race');
  } catch (failure) {
    if (failure.name === 'AbortError' || !operations.owns('change', operation)) return;
    showRaceResultFailure(failure, '比賽成績儲存失敗。', { refreshGoal: !target.id });
  } finally {
    if (operations.finish('change', operation)) document.getElementById('save-race-result-btn').disabled = false;
  }
}

// A deleted race leaves the table at once, also when the list cannot be read again, so it cannot be
// deleted twice (SPEC-193). A redraw waits for a press like every other (SPEC-186).
function dropDeletedRace(id) {
  if (!raceResultsShown) return;
  const { current, races } = raceResultsShown;
  raceResultsShown = {
    current: current?.recorded?.id === id ? { ...current, recorded: null } : current,
    races: races.filter(race => race.id !== id),
  };
  const shown = raceResultsShown;
  appShell.afterPress(() => { if (raceResultsShown === shown) renderRaceHistory(shown, { refreshPlan: false }); });
}

async function deleteRaceResult(element) {
  const operations = appForms.getFormOperations('race-results');
  const race = keptRace(element);
  if (!race || operations.busy('change')) return;
  if (!confirm(`刪除 ${race.race_date} ${raceTitle(race)} 的比賽紀錄？可以在「資料與同步」的異動歷史復原。`)) return;
  const status = document.getElementById('race-result-status');
  const operation = operations.begin('change');
  try {
    const wanted = () => operations.owns('change', operation);
    const { version } = await withNewestVersion({ id: race.id, version: race.version, race }, wanted);
    if (!wanted()) return;
    await appApi.apiDelete(`/race-results/${Number(race.id)}?expected_version=${Number(version)}`);
    if (!operations.owns('change', operation)) return;
    if (raceResultTarget?.id === race.id) closeRaceResultForm();
    dropDeletedRace(race.id);
    status.textContent = '比賽紀錄已刪除，可以在異動歷史復原。';
    appResources.invalidateDataResources(['race-results']);
    appShell.refreshPanels('race');
  } catch (failure) {
    if (failure.name === 'AbortError' || !operations.owns('change', operation)) return;
    showRaceResultFailure(failure, '比賽紀錄刪除失敗。');
  } finally {
    operations.finish('change', operation);
  }
}

function closeRaceHistoryPlan() {
  raceHistoryPlanId = null;
  document.getElementById('race-history-plan').hidden = true;
  document.getElementById('race-history-plan-table').replaceChildren();
  const title = document.getElementById('race-history-plan-title');
  const note = document.getElementById('race-history-plan-note');
  if (title) title.textContent = '';
  if (note) note.textContent = '';
}

// A kept race's plan, rebuilt by the backend; the layout is the goal plan's (SPEC-127).
async function loadRaceHistoryPlan(race) {
  const session = appSession.captureAuthSession();
  const requestId = raceHistoryPlanRequests.begin();
  raceHistoryPlanId = race.id;
  const status = document.getElementById('race-result-status');
  try {
    const plan = await appApi.apiGet(`/race-results/${Number(race.id)}/plan`);
    const view = await raceFormat.racePlanView({ ...plan, kept: true });
    if (!appSession.isCurrentAuthSession(session) || !raceHistoryPlanRequests.owns(requestId) || raceHistoryPlanId !== race.id) return;
    document.getElementById('race-history-plan-title').textContent = `${race.race_date.replace(/-/g, '/')} ${raceTitle(race)}的課表`;
    document.getElementById('race-history-plan-table').innerHTML = view.rows;
    document.getElementById('race-history-plan-note').textContent = view.note;
    document.getElementById('race-history-plan').hidden = false;
  } catch (failure) {
    if (failure.name === 'AbortError' || !appSession.isCurrentAuthSession(session)
      || !raceHistoryPlanRequests.owns(requestId) || raceHistoryPlanId !== race.id) return;
    closeRaceHistoryPlan();
    status.textContent = failure.message || '課表載入失敗。';
  }
}

function showRaceHistoryPlan(element) {
  const race = keptRace(element);
  if (!race) return;
  if (raceHistoryPlanId === race.id) { closeRaceHistoryPlan(); return; }
  return loadRaceHistoryPlan(race);
}

// SPEC-105: the finished races follow race preparation on the analysis tab.
appFeatures.registerPanel('monthly', { render: () => { renderRaceResults(); } });

// SPEC-113: this feature's delegated UI actions; markup names them with data-click and the like.
appFeatures.registerUiActions({
  click: {
    'race-result-form': element => (element.dataset.open === 'true' ? openRaceResultForm(element) : closeRaceResultForm()),
    'use-race-day-run': () => useRaceDayRun(),
    'race-history-plan': element => showRaceHistoryPlan(element),
    'close-race-history-plan': () => closeRaceHistoryPlan(),
    'delete-race-result': element => deleteRaceResult(element),
  },
  submit: {
    'save-race-result': () => saveRaceResult(),
  },
});
