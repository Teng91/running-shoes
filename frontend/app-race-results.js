// Finished races (SPEC-155): the goal race's official time from race day on, and every race kept
// after the next goal, with its gaps and its plan. The backend owns every number
// (`/api/race-results`); this script only lays them out, and a kept race's plan uses the same
// layout as the goal's plan (runtime/race-plan-view.mjs).
let raceResultsRequestId = 0;
let raceHistoryPlanRequestId = 0;
let raceResultOp = 0;
let raceResultActiveOp = 0;
let raceResultsShown = null;   // the last { current, races } on screen
let raceResultTarget = null;   // the race the form edits: a kept race, or { current } for the goal race
let raceHistoryPlanId = null;

// SPEC-175: an open race result form postpones an automatic update (SPEC-059).
registerBusyCheck(() => !document.getElementById('race-result-form').hidden);

registerFeatureReset('race-results', () => {
  raceResultsRequestId++;
  raceHistoryPlanRequestId++;
  raceResultOp++;
  raceResultActiveOp = 0;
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

async function readRaceResults() {
  const result = await resourceStore.read('race-results', {
    key: 'all', refresh: false,
    loader: async () => {
      const value = await appApi.apiGet('/race-results');
      if (!Array.isArray(value?.races) || !('current' in value)) throw new Error('比賽紀錄格式錯誤');
      return value;
    },
  });
  if (!resourceStore.current(result)) return null;
  if (result.status === 'rejected') throw result.error;
  return result.value;
}

async function renderRaceResults() {
  const requestId = ++raceResultsRequestId;
  let value;
  try {
    value = await readRaceResults();
  } catch (error) {
    console.error('載入比賽紀錄失敗:', error);
    if (requestId === raceResultsRequestId) appShell.markPanelStale('monthly');
    return;
  }
  if (!value || requestId !== raceResultsRequestId) return;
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

function raceResultRequest(finish) {
  if (raceResultTarget.id) {
    return appApi.apiPut(`/race-results/${Number(raceResultTarget.id)}`,
      { finish_seconds: finish, expected_version: Number(raceResultTarget.version) });
  }
  return appApi.apiPost('/race-results',
    { finish_seconds: finish, expected_goal_version: Number(raceResultTarget.current.goal_version) });
}

// TENG-66: a 409 means the list or goal is out of date. Refresh behind the open form so closing
// and reopening starts from the newest version, while keeping what the user typed until then.
function showRaceResultFailure(failure, fallback, { refreshGoal = false } = {}) {
  document.getElementById('race-result-status').textContent = failure.message || fallback;
  if (failure.status !== 409) return;
  invalidateDataResources(refreshGoal ? ['race-results', 'race-readiness'] : ['race-results']);
  appShell.refreshPanels('race');
}

async function saveRaceResult() {
  if (raceResultActiveOp || !raceResultTarget) return;
  const status = document.getElementById('race-result-status');
  const { finish, error } = readRaceResultForm();
  if (error) { status.textContent = error; return; }
  const session = captureAuthSession();
  const op = ++raceResultOp;
  const refreshGoal = !raceResultTarget.id;
  raceResultActiveOp = op;
  document.getElementById('save-race-result-btn').disabled = true;
  try {
    await raceResultRequest(finish);
    if (!isCurrentAuthSession(session) || raceResultActiveOp !== op) return;
    closeRaceResultForm();
    status.textContent = '比賽成績已儲存。';
    invalidateDataResources(['race-results']);
    appShell.refreshPanels('race');
  } catch (failure) {
    if (failure.name === 'AbortError' || !isCurrentAuthSession(session) || raceResultActiveOp !== op) return;
    showRaceResultFailure(failure, '比賽成績儲存失敗。', { refreshGoal });
  } finally {
    if (raceResultActiveOp === op) {
      raceResultActiveOp = 0;
      document.getElementById('save-race-result-btn').disabled = false;
    }
  }
}

async function deleteRaceResult(element) {
  const race = keptRace(element);
  if (!race || raceResultActiveOp) return;
  if (!confirm(`刪除 ${race.race_date} ${raceTitle(race)} 的比賽紀錄？可以在「資料與同步」的異動歷史復原。`)) return;
  const status = document.getElementById('race-result-status');
  const session = captureAuthSession();
  const op = ++raceResultOp;
  raceResultActiveOp = op;
  try {
    await appApi.apiDelete(`/race-results/${Number(race.id)}?expected_version=${Number(race.version)}`);
    if (!isCurrentAuthSession(session) || raceResultActiveOp !== op) return;
    if (raceResultTarget?.id === race.id) closeRaceResultForm();
    status.textContent = '比賽紀錄已刪除，可以在異動歷史復原。';
    invalidateDataResources(['race-results']);
    appShell.refreshPanels('race');
  } catch (failure) {
    if (failure.name === 'AbortError' || !isCurrentAuthSession(session) || raceResultActiveOp !== op) return;
    showRaceResultFailure(failure, '比賽紀錄刪除失敗。');
  } finally {
    if (raceResultActiveOp === op) raceResultActiveOp = 0;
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
  const session = captureAuthSession();
  const requestId = ++raceHistoryPlanRequestId;
  raceHistoryPlanId = race.id;
  const status = document.getElementById('race-result-status');
  try {
    const plan = await appApi.apiGet(`/race-results/${Number(race.id)}/plan`);
    const view = await raceFormat.racePlanView({ ...plan, kept: true });
    if (!isCurrentAuthSession(session) || requestId !== raceHistoryPlanRequestId || raceHistoryPlanId !== race.id) return;
    document.getElementById('race-history-plan-title').textContent = `${race.race_date.replace(/-/g, '/')} ${raceTitle(race)}的課表`;
    document.getElementById('race-history-plan-table').innerHTML = view.rows;
    document.getElementById('race-history-plan-note').textContent = view.note;
    document.getElementById('race-history-plan').hidden = false;
  } catch (failure) {
    if (failure.name === 'AbortError' || !isCurrentAuthSession(session)
      || requestId !== raceHistoryPlanRequestId || raceHistoryPlanId !== race.id) return;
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
registerPanel('monthly', { render: () => { renderRaceResults(); } });

// SPEC-113: this feature's delegated UI actions; markup names them with data-click and the like.
registerUiActions({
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
