// History reads use resource tickets; each restore button retains its retry identity.
const workspaceHistory = { cursor: null, request: 0, failure: null };
async function loadWorkspaceHistory(more = false) {
  const session = appSession.captureAuthSession(), request = ++workspaceHistory.request;
  const cursor = more ? workspaceHistory.cursor : null;
  const target = document.getElementById('workspace-history');
  workspaceHistory.failure?.remove();
  workspaceHistory.failure = null;
  if (!more) target.textContent = '載入異動紀錄…';
  try {
    const result = await appResources.store.read('history', { key: String(cursor || ''), ownMessage: true,
      loader: () => appApi.apiGet('/history?limit=30' + (cursor ? '&before=' + cursor : '')) });
    if (!appResources.store.current(result) || !appSession.isCurrentAuthSession(session) || request !== workspaceHistory.request) return;
    if (result.status === 'rejected') throw result.error;
    if (!more) target.replaceChildren();
    workspaceHistory.cursor = result.value.next_cursor;
    document.getElementById('history-more').hidden = !workspaceHistory.cursor;
    for (const event of result.value.rows) {
      const row = document.createElement('div'); row.className = 'workspace-item';
      const text = document.createElement('p');
      const labels = { shoes: '鞋款', runs: '跑步', monthly_mileages: '月跑量', running_goals: '目標', race_goals: '目標賽事', race_results: '比賽紀錄' };
      const actions = { insert: '新增', update: '更新', delete: '刪除' };
      const changes = Object.keys(event.after || {}).filter(key => !['id', 'version'].includes(key)
        && JSON.stringify(event.before?.[key]) !== JSON.stringify(event.after[key]));
      text.textContent = `${appDates.formatLocalTimestamp(event.created_at)} · ${labels[event.entity]} #${event.entity_id} · ${actions[event.action]} · ${event.reason}` +
        (changes.length ? ' · ' + changes.map(key => `${key}: ${JSON.stringify(event.before?.[key] ?? '—')} → ${JSON.stringify(event.after[key])}`).join('；') : '') +
        (event.imported ? '（備份歷史，唯讀）' : event.restored ? '（已復原）' : '');
      row.append(text);
      if (event.can_restore) {
        const button = document.createElement('button'); button.className = 'btn btn-edit'; button.textContent = '復原誤刪';
        const operationId = appApi.newOperationKey();
        let committed = false;
        button.onclick = async () => {
          if (!appSession.isCurrentAuthSession(session)) return;
          button.disabled = true;
          try {
            if (!committed) {
              await appApi.apiPost('/operations', { operation_id: operationId, kind: 'history.restore', entity_id: event.id });
              committed = true;
            }
            if (!appSession.isCurrentAuthSession(session)) return;
            // SPEC-128/155: a recovered target race or finished race is read by race preparation, not the core data.
            if (event.entity === 'race_goals') appResources.invalidateDataResources(['race-readiness', 'pace-analysis', 'race-results']);
            if (event.entity === 'race_results') appResources.invalidateDataResources(['race-results']);
            await appShell.refreshCoreData();
            if (!appSession.isCurrentAuthSession(session)) return;
            await loadWorkspaceHistory();
          } catch (error) {
            if (!appSession.isCurrentAuthSession(session) || error.name === 'AbortError') return;
            text.textContent += committed ? ' · 已復原，但畫面更新失敗，請重新載入資料。' : ' · ' + error.message;
            button.textContent = committed ? '重新載入資料' : '復原誤刪';
            button.disabled = false;
          }
        };
        row.append(button);
      }
      target.append(row);
    }
    if (!target.children.length) target.textContent = '尚無異動紀錄。';
  } catch (error) {
    if (!appSession.isCurrentAuthSession(session) || request !== workspaceHistory.request || error.name === 'AbortError') return;
    const message = '載入異動失敗：' + error.message;
    if (!more) {
      workspaceHistory.cursor = null;
      document.getElementById('history-more').hidden = true;
      target.textContent = message;
      return;
    }
    // SPEC-192: the rows already shown stay, and the button below them tries the next page again.
    const failure = document.createElement('p'); failure.className = 'workspace-help';
    failure.setAttribute('role', 'alert');
    failure.textContent = message;
    target.append(failure);
    workspaceHistory.failure = failure;
  }
}
appFeatures.registerFeatureReset('workspace-history', () => {
  workspaceHistory.request++; workspaceHistory.cursor = null; workspaceHistory.failure = null;
  document.getElementById('workspace-history').replaceChildren();
  const more = document.getElementById('history-more');
  if (more) more.hidden = true;
});

// SPEC-113: this feature's delegated UI actions; markup names them with data-click and the like.
appFeatures.registerUiActions({
  click: {
    'load-history': element => loadWorkspaceHistory(element.dataset.more === 'true'),
  },
});

// SPEC-145: the history loads whenever the settings modal opens, and again after an account
// restore (app-account-restore.js) reports new history through appShell.refreshPanels.
appWorkspace.onWorkspaceModalOpen(() => { void loadWorkspaceHistory(); });
appFeatures.registerDataHooks({ refreshed: resource => { if (resource === 'account-history') void loadWorkspaceHistory(); } });
