// Account restore preview owns its file revision and window/session operation.
let accountRestore = null;
async function initializeAccountRestoreFeature() {
  const version = document.querySelector('meta[name="app-asset-version"]').content;
  const { createAccountRestoreController } = await import('./runtime/account-restore-controller.mjs?v=' + encodeURIComponent(version));
  accountRestore = createAccountRestoreController({ session: { capture: appSession.captureAuthSession, current: appSession.isCurrentAuthSession },
    newKey: appApi.newOperationKey, transport: {
      // SPEC-192: a 10 MB backup needs the time every other file transfer has.
      preview: (raw, mode) => appApi.jsonRequest('/account-restore/preview?mode=' + encodeURIComponent(mode), { method: 'POST', headers: appApi.authHeaders(), body: raw }, { timeoutMs: appApi.TRANSFER_TIMEOUT_MS }),
      apply: (token, operationId) => appApi.apiPost('/account-restore/apply', { token }, { idempotencyKey: operationId, timeoutMs: appApi.TRANSFER_TIMEOUT_MS }),
      refresh: refreshAccountRestoreData,
      discard: token => appApi.apiDelete('/account-restore/preview/' + encodeURIComponent(token)),
    } });
}
appBoot.registerBootTask('account-restore', initializeAccountRestoreFeature, 40);
function resetAccountRestore() {
  accountRestore?.reset();
  document.getElementById('restore-file').value = '';
  document.getElementById('restore-file').disabled = false;
  document.getElementById('restore-mode').disabled = false;
  document.getElementById('restore-mode').value = 'merge';
  document.getElementById('restore-preview').textContent = '';
  document.getElementById('restore-apply').disabled = true;
  document.getElementById('restore-refresh').hidden = true;
  document.getElementById('restore-refresh').disabled = false;
}

async function previewAccountRestore() {
  const operation = accountRestore?.beginPreview();
  if (!operation) return;
  document.getElementById('restore-refresh').hidden = true;
  const file = document.getElementById('restore-file').files[0];
  const mode = document.getElementById('restore-mode').value || 'merge';
  const text = document.getElementById('restore-preview');
  document.getElementById('restore-apply').disabled = true;
  if (!file) { text.textContent = ''; return; }
  if (file.size > 10 * 1024 * 1024) { text.textContent = '備份不可超過 10 MB'; return; }
  text.textContent = '正在驗證備份…';
  try {
    const raw = await file.text();
    if (!accountRestore.current(operation)) return;
    const preview = await accountRestore.preview(operation, raw, mode);
    if (!preview) return;
    const summary = preview.summary;
    const source = `來源帳號：${summary.source_username}；匯出時間：${summary.exported_at}。接收網站：${window.location.origin}；接收帳號：${appSession.captureAuthSession().name}。`;
    const updates = mode === 'update' ? `將更新 ${summary.updated_shoes} 雙鞋、${summary.updated_runs} 筆跑步、${summary.updated_months} 個月份、${summary.updated_reports} 份月報${restoreRaceResultsText(summary.updated_race_results)}${restoreGoalText(summary.updated_goal, summary.updated_race_goal)}。` : '';
    const unchanged = mode === 'update' ? `內容相同：${summary.unchanged_shoes || 0} 雙鞋、${summary.unchanged_runs || 0} 筆跑步、${summary.unchanged_months || 0} 個月份、${summary.unchanged_reports || 0} 份月報${restoreRaceResultsText(summary.unchanged_race_results)}${restoreGoalText(summary.unchanged_goal, summary.unchanged_race_goal)}。` : '';
    const additions = `另新增 ${summary.new_months || 0} 個月份、${summary.new_reports || 0} 份月報${restoreRaceResultsText(summary.new_race_results)}${restoreGoalText(summary.new_goal, summary.new_race_goal)}。`;
    const deleted = summary.preserved_deleted_runs ? `保留已刪除的 ${summary.preserved_deleted_runs} 筆跑步，不重建。` : '';
    text.textContent = source + `預計新增 ${summary.new_shoes} 雙鞋、${summary.new_runs} 筆跑步。` + updates + additions + unchanged + deleted + `${summary.policy}。` +
      `另有 ${summary.monthly_records} 個月份、${summary.reports} 份月報、${summary.history_records} 筆唯讀歷史；匯入摘要新增 ${summary.new_import_summaries} 筆、略過 ${summary.skipped_import_summaries} 筆（保留既有摘要及容量限制）。` +
      (summary.legacy ? ' 此為舊版備份，只保證相同檔案重複匯入不重建。' : ' 相同來源紀錄再次匯入不重建。');
    document.getElementById('restore-apply').disabled = false;
  } catch (error) {
    if (accountRestore.current(operation) && error.name !== 'AbortError') text.textContent = error.message;
  }
}

// SPEC-155: finished races a preview mentions, only when there are any (such as '、2 場比賽紀錄').
function restoreRaceResultsText(count) {
  return count > 0 ? `、${Number(count)} 場比賽紀錄` : '';
}

// SPEC-126: the one-row goals a preview mentions, such as '及跑量目標與目標賽事'.
function restoreGoalText(runningGoal, targetRace) {
  const names = [runningGoal && '跑量目標', targetRace && '目標賽事'].filter(Boolean);
  return names.length ? `及${names.join('與')}` : '';
}

async function applyAccountRestore() {
  if (!accountRestore?.state.preview || accountRestore.state.pending) return;
  const preview = accountRestore.state.preview;
  const updating = preview.summary?.mode === 'update';
  if (updating && !confirm(`將把檔案資料匯入 ${window.location.origin} 的帳號「${appSession.captureAuthSession().name}」，並覆寫同來源紀錄、檔案內月份調整、目標、目標賽事、比賽紀錄及月報。額外資料保留。請確認已下載接收帳號的備份。確定繼續？`)) return;
  const operation = accountRestore.beginApply();
  if (!operation) return;
  const button = document.getElementById('restore-apply');
  button.disabled = true;
  document.getElementById('restore-file').disabled = true;
  document.getElementById('restore-mode').disabled = true;
  try {
    if (!await accountRestore.apply(operation) || !accountRestore.sessionCurrent(operation)) return;
    if (accountRestore.ownsApply(operation)) {
      document.getElementById('restore-preview').textContent = updating ? '資料匯入完成，同來源資料已更新，額外資料已保留。' : '合併還原完成，現有內容已保留。';
    }
    if (accountRestore.ownsApply(operation)) await refreshAccountRestoreView();
    else {
      try { await appShell.loadData(); } catch { /* The completed window no longer owns feedback. */ }
      if (accountRestore.sessionCurrent(operation)) appShell.refreshPanels('account-history');
    }
  } catch (error) {
    if (!accountRestore.ownsApply(operation) || error.name === 'AbortError') return;
    document.getElementById('restore-preview').textContent = error.message + '；連線中斷可重試同一操作，資料變動請重新預覽。';
    button.disabled = false;
  } finally {
    const owned = accountRestore.ownsApply(operation);
    accountRestore.finishApply(operation);
    if (owned) {
      document.getElementById('restore-file').disabled = false;
      document.getElementById('restore-mode').disabled = false;
    }
  }
}
async function refreshAccountRestoreData() {
  await appShell.refreshCoreData();
}

async function refreshAccountRestoreView() {
  const operation = accountRestore?.beginRefresh();
  if (!operation) return;
  const button = document.getElementById('restore-refresh');
  button.disabled = true;
  try {
    if (!await accountRestore.refresh(operation)) return;
    button.hidden = true;
    document.getElementById('restore-preview').textContent = operation.preview.summary?.mode === 'update'
      ? '資料匯入完成，同來源資料已更新，額外資料已保留。' : '合併還原完成，現有內容已保留。';
    appShell.refreshPanels('account-history');
  } catch (error) {
    if (!accountRestore.ownsRefresh(operation) || error.name === 'AbortError') return;
    document.getElementById('restore-preview').textContent = '匯入已完成，但畫面更新失敗。請按「重新載入資料」，不需要再次匯入。';
    button.hidden = false;
  } finally {
    const owned = accountRestore.ownsRefresh(operation);
    accountRestore.finishRefresh(operation);
    if (owned) button.disabled = false;
  }
}
appFeatures.registerFeatureReset('account-restore', resetAccountRestore);
// SPEC-145: closing the settings modal discards an unapplied preview.
appWorkspace.onWorkspaceModalOpen(null, { closed: () => resetAccountRestore() });

// SPEC-113: this feature's delegated UI actions; markup names them with data-click and the like.
appFeatures.registerUiActions({
  click: {
    'preview-restore': () => previewAccountRestore(),
    'refresh-restore': () => refreshAccountRestoreView(),
    'apply-restore': () => applyAccountRestore(),
  },
  change: {
    'preview-restore': () => previewAccountRestore(),
  },
});
