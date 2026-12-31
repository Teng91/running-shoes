// Run CRUD, paging, and shoe selection.
let runController = null;

async function initializeRunFeature() {
  const version = document.querySelector('meta[name="app-asset-version"]').content;
  const { createRunController } = await import('./runtime/run-controller.mjs?v=' + encodeURIComponent(version));
  runController = createRunController({
    transport: { post: appWorkspace.submitWorkspaceRun, put: appApi.apiPut, delete: appApi.apiDelete },
    session: { capture: appSession.captureAuthSession, current: appSession.isCurrentAuthSession },
    newKey: appApi.newOperationKey,
  });
}
// TENG-103: a draft can come back before the menu lists its shoe: the redraw waits for a press or for
// the runs tab, or the shoes are not loaded yet. The shoe then stays on the menu as pendingShoe, and
// populateRunShoeSelects() selects it once it is listed.
appWorkspace.registerWorkspaceForm('run', ['run-date', 'run-km', 'run-activity', 'run-duration', 'run-shoe'], {
  isDraft: values => Boolean(values['run-km']),
  capture: values => ({ ...values, 'run-shoe': values['run-shoe'] || document.getElementById('run-shoe').dataset.pendingShoe || '' }),
  restore: (id, value) => {
    const field = document.getElementById(id);
    field.value = value;
    if (id !== 'run-shoe') return;
    if (field.value === value) delete field.dataset.pendingShoe;
    else field.dataset.pendingShoe = value;
  },
  reset: () => {
    delete document.getElementById('run-shoe').dataset.pendingShoe;
    document.getElementById('run-km').value = '';
    document.getElementById('run-duration').value = '';
    updateRunFormHints('run'); // the pace preview follows the emptied fields (SPEC-172)
  },
});
appBoot.registerBootTask('run-feature', initializeRunFeature, 10);

appFeatures.registerFeatureReset('run-editor', () => {
  closeRunModal();
  runController.reset();
  document.getElementById('add-run-btn').disabled = false;
  document.getElementById('run-km').value = '';
  document.getElementById('run-duration').value = '';
  document.getElementById('run-activity').value = 'road';
  document.getElementById('run-error').textContent = '';
  document.getElementById('run-load-error').hidden = true;
  document.getElementById('run-month').value = appCalendar.localDateISO().slice(0, 7);
  document.getElementById('run-date').value = appCalendar.localDateISO();
  const select = document.getElementById('run-shoe');
  select.value = '';
  delete select.dataset.requiresSelection;
  delete select.dataset.pendingShoe;
  updateRunFormHints('run');
});


// Phone number pads have no colon key: typed digits are grouped from the right,
// so 5200 reads 52:00 and 15959 reads 1:59:59. One or two digits stay whole minutes.
function groupDurationDigits(text) {
  const value = String(text ?? '');
  if (!/^[\d:]*$/.test(value)) return value;
  const digits = value.replace(/:/g, '');
  if (digits.length <= 2 || digits.length > 6) return digits.length > 6 ? value : digits;
  const seconds = digits.slice(-2);
  const rest = digits.slice(0, -2);
  if (rest.length <= 2) return `${rest}:${seconds}`;
  return `${rest.slice(0, -2)}:${rest.slice(-2)}:${seconds}`;
}

function formatDurationInput(element) {
  if (!element) return;
  const grouped = groupDurationDigits(element.value);
  if (grouped === element.value) return;
  element.value = grouped;
  element.setSelectionRange?.(grouped.length, grouped.length);
}



// Live hint under the duration field; the saved pace is always the backend's.
function updateRunPacePreview(prefix) {
  formatDurationInput(document.getElementById(`${prefix}-duration`));
  const target = document.getElementById(`${prefix}-pace-preview`);
  if (!target) return;
  const seconds = runFormat.parseRunDuration(document.getElementById(`${prefix}-duration`)?.value);
  const km = parseFloat(document.getElementById(`${prefix}-km`).value);
  const activityType = document.getElementById(`${prefix}-activity`)?.value;
  if (seconds === null) target.textContent = '填寫後會自動計算配速';
  else if (Number.isNaN(seconds)) target.textContent = '格式例如 32:15、1:05:30 或 45（分鐘）';
  else if (!Number.isFinite(km) || km <= 0) target.textContent = '填寫距離後會顯示配速';
  else if (!runRules.plausibleRunPace(seconds, km, activityType)) target.textContent = `配速不合理（${runRules.runPaceRangeText(activityType)}），請確認時間與距離`;
  else target.textContent = `配速 ${runFormat.formatPace(seconds / km)}`;
}

// Validates the duration field for a submit: { seconds } or { error }.
function readRunDuration(prefix, km) {
  const seconds = runFormat.parseRunDuration(document.getElementById(`${prefix}-duration`)?.value);
  if (seconds === null) return { seconds: null };
  if (Number.isNaN(seconds)) return { error: '跑步時間格式例如 32:15、1:05:30 或 45（分鐘）。' };
  const activityType = document.getElementById(`${prefix}-activity`)?.value;
  if (!runRules.plausibleRunPace(seconds, km, activityType)) return { error: `跑步時間換算的配速不合理（${runRules.runPaceRangeText(activityType)}），請確認時間與距離。` };
  return { seconds };
}

function allRunShoes() { return [...coreData.shoes, ...coreData.retiredShoes]; }
function runShoe(shoeId) { return allRunShoes().find(shoe => shoe.id === shoeId); }

// A run dated before the shoe's purchase date is usually the wrong shoe (SPEC-046).
// It stays a reminder: saving is still allowed (try-on runs, late-entered dates).
function prePurchaseWarning(runDate, shoe) {
  if (!shoe?.date || !/^\d{4}-\d{2}-\d{2}$/.test(runDate || '') || runDate >= shoe.date) return '';
  return `這天早於這雙鞋的購買日（${shoe.date.replace(/-/g, '/')}），確定是穿這雙嗎？仍可儲存。`;
}

function updateRunDateWarning(prefix) {
  const target = document.getElementById(`${prefix}-date-warning`);
  if (!target) return;
  const shoe = runShoe(parseInt(document.getElementById(`${prefix}-shoe`).value, 10));
  target.textContent = prePurchaseWarning(document.getElementById(`${prefix}-date`).value, shoe);
  target.hidden = !target.textContent;
}

// SPEC-096: a new run starts with the type the chosen shoe was last used for among the
// loaded runs (a trail pair is usually worn on trails), and road when it has none.
function lastActivityTypeForShoe(shoeId, rows) {
  const latest = (rows || []).filter(run => run.shoe_id === shoeId && runRules.RUN_ACTIVITY_TYPES.includes(run.activity_type))
    .reduce((best, run) => (!best || run.date > best.date || (run.date === best.date && run.id > best.id) ? run : best), null);
  return latest ? latest.activity_type : 'road';
}


function updateRunActivityHint(prefix) {
  const target = document.getElementById(`${prefix}-activity-hint`);
  if (!target) return;
  const type = document.getElementById(`${prefix}-activity`)?.value || 'road';
  if (!runRules.RUN_TRAINING_ACTIVITY_TYPES.includes(type)) target.textContent = '只計入鞋子里程，不計入跑量、目標與配速';
  else if (!runRules.RUN_PACE_ACTIVITY_TYPES.includes(type)) target.textContent = '計入鞋子里程與跑量，不計入配速分析';
  else target.textContent = '';
}

function updateRunFormHints(prefix) {
  updateRunDateWarning(prefix);
  updateRunActivityHint(prefix);
  updateRunPacePreview(prefix);
}

function onRunShoeChange(prefix) {
  if (prefix === 'run') {
    const select = document.getElementById('run-shoe');
    delete select.dataset.pendingShoe; // the user's own choice replaces the draft's
    const shoeId = parseInt(select.value, 10);
    if (shoeId) document.getElementById('run-activity').value = lastActivityTypeForShoe(shoeId, runController.state.rows);
  }
  updateRunFormHints(prefix);
}

function populateRunShoeSelects(selectedId = null) {
  const shoeList = allRunShoes();
  const options = shoeList.map(shoe =>
    `<option value="${shoe.id}">${esc(shoeFormat.shoeLabel(shoe))}</option>`
  ).join('');
  ['run-shoe', 'edit-run-shoe'].forEach(id => {
    const select = document.getElementById(id);
    if (!select) return;
    const previous = id === 'edit-run-shoe' && selectedId !== null
      ? selectedId : parseInt(select.value || select.dataset.pendingShoe, 10);
    // Without any shoe the draft's one is not known to be deleted: they may still be loading.
    const waiting = !shoeList.length && !select.value && Boolean(select.dataset.pendingShoe);
    const requiresSelection = select.dataset.requiresSelection === 'true';
    select.innerHTML = options || '<option value="">請先新增跑鞋</option>';
    if (waiting) return;
    if (previous && shoeList.some(shoe => shoe.id === previous)) {
      select.value = String(previous);
      delete select.dataset.requiresSelection;
      delete select.dataset.pendingShoe;
    } else if (id === 'edit-run-shoe' || previous || requiresSelection) {
      select.dataset.requiresSelection = 'true';
      select.insertAdjacentHTML(
        'afterbegin',
        '<option value="" selected disabled>原鞋款已刪除，請重新選擇</option>',
      );
    }
  });
  updateRunDateWarning('run');
  updateRunDateWarning('edit-run');
}

// An empty field means the current month. While a year is typed (SPEC-186) the month asked for last stays.
function selectedRunMonth() {
  const value = document.getElementById('run-month').value;
  if (appCalendar.isChosenMonth(value)) return value;
  return (value && runController?.state.requestedMonth) || appCalendar.localDateISO().slice(0, 7);
}

function onRunMonthChange(value) {
  if (!value || appCalendar.isChosenMonth(value)) return loadRunsForSelectedMonth();
}

// Leaving the field with an unfinished year shows the month of the list again.
function restoreRunMonth(input) {
  if (input.value && !appCalendar.isChosenMonth(input.value)) input.value = selectedRunMonth();
}

// SPEC-101: the shown month's runs are one of the dashboard resources that appShell.loadData() reads.
// A page loaded for a month the user has since left is not applied, nor one an older request loaded.
function runsResourceReader() {
  return {
    scope: () => selectedRunMonth(),
    read(month) {
      const [year, monthNumber] = month.split('-').map(Number);
      const requestId = ++runController.state.listRequest;
      runController.state.requestedMonth = month;
      return Promise.all([fetchRunPage({ year, month: monthNumber }),
        appApi.apiGet(`/runs/summary?year=${year}&month=${monthNumber}`)])
        .then(([page, summary]) => ({ page, summary, requestId }));
    },
    current: month => month === selectedRunMonth(),
    apply({ page, summary, requestId }) {
      if (requestId !== runController.state.listRequest) return;
      Object.assign(runController.state, { rows: page.rows, summary, offset: 0, hasMore: page.hasMore, day: null });
      showRunLoadError(false);
    },
  };
}

// The line above the panel moves everything below it, so it waits for a press like any redraw.
function showRunLoadError(failed) {
  appShell.afterPress(() => { document.getElementById('run-load-error').hidden = !failed; });
}

appFeatures.registerResourceReader('runs', runsResourceReader());
appFeatures.registerPanel('runs', { key: () => selectedRunMonth(), render: () => populateRunShoeSelects() });
// Reload runs when a full refresh (e.g. account-timezone crossing a month boundary after
// loadData or a timezone change in settings) moved #run-month away from the loaded month.
appFeatures.registerDataHooks({
  refreshed: resource => {
    if (!resource && runController?.state?.requestedMonth
        && runController.state.requestedMonth !== selectedRunMonth()) {
      void loadRunsForSelectedMonth();
    }
  },
});

const RUN_PAGE_SIZE = 200;

async function fetchRunPage({ year, month, offset = 0, day = null }) {
  const params = new URLSearchParams({ year, month, offset, limit: RUN_PAGE_SIZE + 1 });
  if (day !== null) params.set('day', String(day));
  const rows = await appApi.apiGet('/runs?' + params);
  return { rows: rows.slice(0, RUN_PAGE_SIZE), hasMore: rows.length > RUN_PAGE_SIZE };
}

async function loadRunsForSelectedMonth({ offset = 0, day = null } = {}) {
  const requestId = ++runController.state.listRequest;
  runController.state.retryOptions = { offset, day };
  const selected = selectedRunMonth();
  runController.state.requestedMonth = selected;
  const [year, month] = selected.split('-').map(Number);
  try {
    const [page, summary] = await Promise.all([
      fetchRunPage({ year, month, offset, day }),
      appApi.apiGet(`/runs/summary?year=${year}&month=${month}`),
    ]);
    if (requestId !== runController.state.listRequest) return;
    runController.state.rows = page.rows;
    runController.state.summary = summary;
    runController.state.offset = offset;
    runController.state.hasMore = page.hasMore;
    runController.state.day = day;
    showRunLoadError(false);
    appShell.markPanelStale('runs');
    appShell.renderActivePanel();
  } catch (error) {
    if (requestId !== runController.state.listRequest) return;
    console.error('載入跑步紀錄失敗:', error);
    showRunLoadError(true);
  }
}

function changeRunPage(direction) {
  return loadRunsForSelectedMonth({ offset: Math.max(0, runController.state.offset + direction * RUN_PAGE_SIZE), day: runController.state.day });
}

function filterRunDay(date) {
  return loadRunsForSelectedMonth({ day: Number(date.slice(8)) });
}

async function addRun() {
  appDates.refreshDateLimits();
  if (runController.saving) return;
  const error = document.getElementById('run-error');
  error.textContent = '';
  const date = document.getElementById('run-date').value;
  const km = parseFloat(document.getElementById('run-km').value);
  const shoeId = parseInt(document.getElementById('run-shoe').value, 10);
  if (!date || !Number.isFinite(km) || km <= 0 || !shoeId) {
    error.textContent = '請填寫日期、正確里程與鞋款。';
    return;
  }
  if (date > appCalendar.localDateISO()) {
    error.textContent = '跑步日期不可晚於今天。';
    return;
  }
  const duration = readRunDuration('run', km);
  if (duration.error) {
    error.textContent = duration.error;
    return;
  }
  const activityType = document.getElementById('run-activity').value || 'road';
  const payload = { date, km, shoe_id: shoeId, activity_type: activityType };
  if (duration.seconds !== null) payload.duration_seconds = duration.seconds;
  const form = {
    date: document.getElementById('run-date').value,
    km: document.getElementById('run-km').value,
    activity: document.getElementById('run-activity').value,
    duration: document.getElementById('run-duration').value,
    shoe: document.getElementById('run-shoe').value,
    month: document.getElementById('run-month').value,
  };
  const operation = runController.beginCreate(payload, form);
  if (!operation) return;
  try {
    document.getElementById('add-run-btn').disabled = true;
    if (!await runController.submitCreate(operation, payload)) return;
    const unchanged = appForms.matchesForm(Object.fromEntries(
      ['date', 'km', 'activity', 'duration', 'shoe'].map(key => ['run-' + key, form[key]])));
    if (unchanged) {
      document.getElementById('run-km').value = '';
      document.getElementById('run-duration').value = '';
      updateRunPacePreview('run');
    }
    // SPEC-174: a run waiting for the network is in no list yet, so the shown month stays.
    const queued = Boolean(runController.state.lastCreateResult?.queued);
    if (!queued && unchanged && document.getElementById('run-month').value === form.month) {
      document.getElementById('run-month').value = date.slice(0, 7);
    }
    appWorkspace.persistWorkspaceDrafts();
    if (!queued) await appShell.loadData({ mutation: 'run' });
  } catch (errorMessage) {
    if (errorMessage.name === 'AbortError' || !runController.isCurrentCreate(operation)) return;
    error.textContent = errorMessage.message || '新增失敗，請稍後再試。';
  } finally {
    if (runController.finishCreate(operation)) {
      document.getElementById('add-run-btn').disabled = false;
    }
  }
}

function showEditedRunDate(run) {
  const input = document.getElementById('edit-run-date');
  input.dataset.savedDate = run.date;
  input.value = run.date;
  appDates.refreshDateLimits();
}

function openRunModal(runId) {
  const run = runController.state.rows.find(item => item.id === runId);
  if (!run) return;
  runController.openEditor(run);
  showEditedRunDate(run);
  document.getElementById('edit-run-km').value = run.km;
  document.getElementById('edit-run-duration').value = runFormat.formatRunDuration(run.duration_seconds);
  document.getElementById('edit-run-activity').value = run.activity_type || 'road';
  populateRunShoeSelects(run.shoe_id);
  updateRunFormHints('edit-run');
  document.getElementById('edit-run-error').style.display = 'none';
  document.getElementById('run-modal').classList.add('active');
}

function closeRunModal() {
  runController.closeEditor();
  document.getElementById('run-modal').classList.remove('active');
}

async function saveRun() {
  if (!runController.editor || runController.editor.saving) return;
  const snapshot = runController.editor;
  const error = document.getElementById('edit-run-error');
  if (!appSession.isCurrentAuthSession(snapshot.session)) return;
  const draft = appForms.readForm(['edit-run-date', 'edit-run-km', 'edit-run-activity', 'edit-run-duration', 'edit-run-shoe']);
  const payload = {
    date: document.getElementById('edit-run-date').value,
    km: parseFloat(document.getElementById('edit-run-km').value),
    shoe_id: parseInt(document.getElementById('edit-run-shoe').value, 10),
    activity_type: document.getElementById('edit-run-activity').value || 'road',
    expected_version: snapshot.version || 0,
  };
  if (!payload.date || !Number.isFinite(payload.km) || payload.km <= 0 || !payload.shoe_id) {
    error.textContent = '請完整填寫紀錄。'; error.style.display = 'block'; return;
  }
  // SPEC-184: the date the run already has stays valid after the account moves to an earlier zone.
  if (payload.date !== snapshot.date && payload.date > appCalendar.localDateISO()) {
    error.textContent = '跑步日期不可晚於今天。'; error.style.display = 'block'; return;
  }
  const duration = readRunDuration('edit-run', payload.km);
  if (duration.error) {
    error.textContent = duration.error; error.style.display = 'block'; return;
  }
  // An empty field clears a stored time (SPEC-060); the backend accepts null only here.
  payload.duration_seconds = duration.seconds;
  try {
    snapshot.saving = true;
    if (!await runController.saveEditor(snapshot, payload)) return;
    if (runController.editor === snapshot && appForms.matchesForm(draft)) {
      appWorkspace.discardWorkspaceEditor('run', snapshot.id);
      closeRunModal();
      document.getElementById('run-month').value = payload.date.slice(0, 7);
    }
    appWorkspace.persistWorkspaceDrafts();
    await appShell.loadData({ mutation: 'run' });
  } catch (saveError) {
    if (runController.editor !== snapshot || !appSession.isCurrentAuthSession(snapshot.session) || saveError.name === 'AbortError') return;
    error.textContent = saveError.message || '儲存失敗。';
    error.style.display = 'block';
  } finally {
    snapshot.saving = false;
  }
}

async function deleteEditingRun() {
  const run = runController.editor;
  if (run?.saving || (run && !appSession.isCurrentAuthSession(run.session))) return;
  if (!run || !confirm(`確定刪除 ${run.date.replace(/-/g, '/')} 的 ${run.km} km 紀錄？`)) return;
  try {
    run.saving = true;
    if (!await runController.deleteEditor(run)) return;
    if (runController.editor === run) {
      appWorkspace.discardWorkspaceEditor('run', run.id);
      closeRunModal();
    }
    appShell.markPanelStale('runs');
    appShell.renderActivePanel();
    appWorkspace.persistWorkspaceDrafts();
    await appShell.loadData({ mutation: 'run' });
  } catch (error) {
    if (runController.editor === run && appSession.isCurrentAuthSession(run.session) && error.name !== 'AbortError') alert(error.message || '刪除失敗');
  } finally { run.saving = false; }
}

// SPEC-108: the workspace reaches run state only through what this feature registers.
appWorkspace.registerWorkspaceRuns({
  month: () => selectedRunMonth(),
  applyCachedPage: value => {
    Object.assign(runController.state, { rows: value.rows, summary: value.summary, hasMore: value.hasMore, offset: 0 });
  },
  shoes: () => allRunShoes(),
  formRestored: () => updateRunFormHints('run'),
});

// SPEC-108: an open run editor is a workspace draft and can be resumed later.
appWorkspace.registerWorkspaceEditor('run', {
  capture: () => {
    if (!document.getElementById('run-modal').classList.contains('active') || !runController.editor) return null;
    const { id, version, date, km, shoe_id, duration_seconds = null, activity_type = 'road' } = runController.editor;
    return { kind: 'run', base: { id, version, date, km, shoe_id, duration_seconds, activity_type },
      values: appForms.readForm(['edit-run-date', 'edit-run-km', 'edit-run-activity', 'edit-run-duration', 'edit-run-shoe']) };
  },
  resume: draft => {
    runController.openEditor(draft.base);
    showEditedRunDate(draft.base);
    document.getElementById('edit-run-km').value = draft.base.km;
    document.getElementById('edit-run-duration').value = runFormat.formatRunDuration(draft.base.duration_seconds);
    document.getElementById('edit-run-activity').value = draft.base.activity_type || 'road';
    populateRunShoeSelects(draft.base.shoe_id);
    document.getElementById('run-modal').classList.add('active');
  },
  restored: () => updateRunFormHints('edit-run'),
});

// SPEC-135: Escape closes this dialog through the shared registry (app-lifecycle.js).
appFeatures.registerDialog('run-modal', { close: closeRunModal, backdrop: true });

// SPEC-113: this feature's delegated UI actions; markup names them with data-click and the like.
appFeatures.registerUiActions({
  click: {
    'retry-runs': () => loadRunsForSelectedMonth(runController.state.retryOptions),
    'load-runs': () => loadRunsForSelectedMonth(),
    'run-page': element => changeRunPage(Number(element.dataset.step)),
    'open-run': element => openRunModal(Number(element.dataset.runId)),
    'close-run-modal': () => closeRunModal(),
    'delete-editing-run': () => deleteEditingRun(),
    'filter-run-day': element => filterRunDay(element.dataset.date),
  },
  change: {
    // SPEC-186: Safari reports a typed date when a button is pressed; the warning would move that button.
    'run-date-warning': element => appShell.afterPress(() => updateRunDateWarning(element.dataset.form)),
    'run-shoe': element => onRunShoeChange(element.dataset.form),
    'run-activity-hint': element => {
      updateRunActivityHint(element.dataset.form);
      updateRunPacePreview(element.dataset.form);
    },
    'load-runs': element => onRunMonthChange(element.value),
  },
  focusout: { 'restore-run-month': element => restoreRunMonth(element) },
  input: {
    'run-pace-preview': element => updateRunPacePreview(element.dataset.form),
    'duration-digits': element => formatDurationInput(element),
  },
  submit: {
    'add-run': () => addRun(),
    'save-run': () => saveRun(),
  },
});

// SPEC-154: what other features read from the run log, read-only: run insights draw the shown
// month's page and Strava maps runs to shoes, without reaching the run controller itself.
function runPage() {
  const { rows, summary, offset, hasMore, day } = runController.state;
  return Object.freeze({ rows, summary, offset, hasMore, day });
}
const runLog = Object.freeze({ RUN_PAGE_SIZE, selectedRunMonth, runPage, runShoe, allRunShoes, updateRunFormHints });
