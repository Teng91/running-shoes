// DOM bridge for the injected account workspace; persistent records never contain auth tokens.
const localWorkspace = { controller: null, session: null, account: null, activating: null,
  runDraftId: null, consumedRunDraftId: null, fresh: new Set(), edited: new Set(), editors: {}, restoring: false, error: '', readFailed: false, ready: false, syncing: null, syncRefreshRequested: false, syncFlushRequested: false, channel: null };
const workspaceForms = {};
// SPEC-107: features register how their drafts are captured and restored, so the workspace
// never reaches into another feature's form or modal.
const workspaceFormAdapters = {};
const workspaceEditors = new Map();
const workspaceModalViews = [];
const workspaceModalClosers = [];
let workspaceForegroundSyncTimer = null;

// adapter: { isDraft(values) whether the values are worth keeping, restore(id, value), reset() }.
function registerWorkspaceForm(name, ids, adapter) {
  workspaceForms[name] = ids;
  workspaceFormAdapters[name] = adapter;
}

// adapter: { capture() the open editor's draft or null, resume(draft) reopens it before its values
// return, restored(draft) optionally runs after they do }.
function registerWorkspaceEditor(kind, adapter) {
  workspaceEditors.set(kind, adapter);
}

// SPEC-145: opened() runs when the settings modal opens, closed() when it closes; history and
// account restore register here, so the workspace names neither of them.
function onWorkspaceModalOpen(opened, { closed = null } = {}) {
  if (opened) workspaceModalViews.push(opened);
  if (closed) workspaceModalClosers.push(closed);
}

// SPEC-108: the run feature registers how the workspace reads the shown month, restores that
// month's cached page, lists shoes for re-pairing a queued run and refreshes the activity hint.
// adapter: { month(), applyCachedPage(value), shoes(), formRestored() }.
let workspaceRuns = null;

function registerWorkspaceRuns(adapter) {
  workspaceRuns = adapter;
}

async function initializeLocalWorkspace() {
  try {
    const version = document.querySelector('meta[name="app-asset-version"]').content;
    const { createWorkspaceController } = await import('./runtime/workspace-controller.mjs?v=' + encodeURIComponent(version));
    const storage = await openLocalWorkspaceStore();
    localWorkspace.controller = createWorkspaceController({ storage,
      session: { capture: appSession.captureAuthSession, current: appSession.isCurrentAuthSession },
      clock: () => Date.now(), newKey: appApi.newOperationKey,
      send: operation => appApi.apiPost('/runs', operation.payload, { idempotencyKey: operation.operation_id }),
      changed: () => { void renderWorkspaceQueue(); },
      committed: notifyWorkspaceCommit,
    });
    if (typeof BroadcastChannel !== 'undefined') {
      try {
        localWorkspace.channel = new BroadcastChannel('running-shoes-workspace');
        localWorkspace.channel.onmessage = event => receiveWorkspaceCommit(event.data);
      } catch { localWorkspace.channel = null; }
    }
    localWorkspace.ready = true;
  } catch (error) {
    localWorkspace.error = '本機儲存不可用，離線記錄與草稿恢復暫停：' + error.message;
  }
  document.addEventListener('input', persistWorkspaceDrafts);
  document.addEventListener('change', persistWorkspaceDrafts);
  // SPEC-178: pass no event so pagehide always flushes drafts instead of filtering event.target (document).
  window.addEventListener('pagehide', () => persistWorkspaceDrafts());
  window.addEventListener('online', () => { void syncWorkspace(); });
  window.addEventListener('offline', () => { void renderWorkspaceQueue(); });
  // Leases left by a closed tab are recovered on foreground or the next bounded tick.
  window.addEventListener('focus', scheduleWorkspaceForegroundSync);
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') scheduleWorkspaceForegroundSync();
  });
  setInterval(() => { if (document.visibilityState === 'visible') void syncWorkspace(); }, 30000);
}

function scheduleWorkspaceForegroundSync() {
  if (workspaceForegroundSyncTimer !== null) return;
  workspaceForegroundSyncTimer = setTimeout(() => {
    workspaceForegroundSyncTimer = null;
    void syncWorkspace({ refresh: true });
  }, 100);
}

function notifyWorkspaceCommit(account) {
  try { localWorkspace.channel?.postMessage({ type: 'run-committed', account }); }
  catch { /* Manual/foreground sync also reloads cloud data. */ }
}

function receiveWorkspaceCommit(message) {
  if (message?.type !== 'run-committed' || !appSession.captureAuthSession().token || !navigator.onLine ||
      !localWorkspace.controller?.account || message.account !== localWorkspace.controller.account) return;
  void syncWorkspace({ refresh: true });
}

function activateLocalWorkspace() {
  const session = appSession.captureAuthSession();
  if (!localWorkspace.ready || !session.token || !session.name) return Promise.resolve();
  if (localWorkspace.session && appSession.isCurrentAuthSession(localWorkspace.session)) return localWorkspace.activating || Promise.resolve();
  localWorkspace.session = session;
  // SPEC-129: the partition is the account's permanent ID, so another spelling of the name or a
  // new account reusing a deleted name never shares it; older name partitions are moved in once.
  // Names match like the server's: only A–Z ignore case (SPEC-093).
  const origin = window.location.origin, nameKey = text => text.replace(/[A-Z]/g, letter => letter.toLowerCase());
  localWorkspace.account = session.account ? `${origin}|aid:${session.account}` : `${origin}|${session.name}`;
  const legacy = session.account ? partition => partition.startsWith(origin + '|') && !partition.startsWith(origin + '|aid:')
    && nameKey(partition.slice(origin.length + 1)) === nameKey(String(session.name)) : null;
  localWorkspace.fresh.clear(); localWorkspace.edited.clear(); localWorkspace.editors = {};
  localWorkspace.activating = (async () => {
    const records = await localWorkspace.controller.attach(localWorkspace.account, legacy);
    if (!appSession.isCurrentAuthSession(session)) return;
    localWorkspace.restoring = true;
    try {
      for (const row of records.filter(row => row.key[1] === 'resource')) {
        if (applyLocalResource(row.key[2], row.value)) appShell.refreshPanels(row.key[2]);
      }
      const draft = records.find(row => row.key[1] === 'drafts')?.value;
      if (draft) {
        if (![...localWorkspace.edited].some(id => workspaceForms.run.includes(id))) localWorkspace.runDraftId = draft.runDraftId || appApi.newOperationKey();
        for (const [name, values] of Object.entries(draft.forms || {})) {
          if (!workspaceForms[name]) continue;
          for (const id of workspaceForms[name]) {
            if (Object.hasOwn(values, id) && !localWorkspace.edited.has(id)) {
              if (workspaceFormAdapters[name]) workspaceFormAdapters[name].restore(id, String(values[id]));
              else document.getElementById(id).value = String(values[id]);
            }
          }
        }
        const select = document.getElementById('run-shoe');
        if (draft.forms?.run?.['run-shoe'] && !select.value) select.dataset.requiresSelection = 'true';
        if (draft.forms?.run) workspaceRuns?.formRestored();
        // Monthly record editing was removed in SPEC-039; drafts saved by older versions are dropped.
        const editors = Object.entries(draft.editors || {}).filter(([, editor]) => editor.kind !== 'monthly');
        localWorkspace.editors = { ...Object.fromEntries(editors), ...localWorkspace.editors };
      }
    } finally { localWorkspace.restoring = false; }
    await renderWorkspaceQueue();
    if (!appSession.isCurrentAuthSession(session)) return;
    void syncWorkspace();
  })().catch(error => {
    if (!appSession.isCurrentAuthSession(session)) return;
    localWorkspace.error = '恢復本機資料失敗：' + error.message;
    void renderWorkspaceQueue();
  });
  return localWorkspace.activating;
}

function applyLocalResource(resource, value) {
  if (localWorkspace.fresh.has(resource)) return false;
  if (resource === 'shoes' || resource === 'monthly' || resource === 'goal') appResources.applyCoreResource(resource, value);
  if (resource === 'runs' && workspaceRuns && value.month === workspaceRuns.month()) workspaceRuns.applyCachedPage(value);
  return true;
}

function workspaceDataArrived(resource, value) {
  localWorkspace.fresh.add(resource);
  const session = appSession.captureAuthSession();
  if (!localWorkspace.controller?.account || !session.token) return;
  if (resource === 'runs') value = { month: workspaceRuns?.month(), rows: value.page.rows,
    summary: value.summary, hasMore: value.page.hasMore };
  void localWorkspace.controller.save('resource', resource, value).catch(error => workspaceStorageError(error, session));
}

function workspaceStorageError(error, session = null) {
  if (session && !appSession.isCurrentAuthSession(session)) return;
  localWorkspace.error = '本機儲存失敗，請保留目前輸入內容：' + error.message;
  void renderWorkspaceQueue();
}

function workspaceActionError(error, session = null) {
  if (session && !appSession.isCurrentAuthSession(session)) return;
  if (error?.code === 'workspace_refusal') {
    const feedback = document.getElementById('workspace-sync-status');
    if (feedback) feedback.textContent = error.message;
    void renderWorkspaceQueue();
    return;
  }
  workspaceStorageError(error, session);
}

// SPEC-156: deleting the account drops this device's drafts and queue for it; the copy is the
// workspace's, so the account settings ask for it instead of reaching into its controller.
async function forgetLocalWorkspace() {
  localWorkspace.editors = {};
  // It detaches before it wipes, so the sign-out that follows cannot write drafts back (SPEC-171).
  await localWorkspace.controller?.forget();
}

function captureWorkspaceEditor() {
  for (const adapter of workspaceEditors.values()) {
    const draft = adapter.capture();
    if (draft) return draft;
  }
  return appInlineEdits.activeInlineDraft();
}

function isTrackedWorkspaceTarget(target) {
  if (!target) return false;
  if (target.id && Object.values(workspaceForms).some(ids => ids.includes(target.id))) return true;
  if (typeof target.closest === 'function' && target.closest('#modal.active, #run-modal.active')) return true;
  return Boolean(appInlineEdits.activeInlineDraft());
}

function persistWorkspaceDrafts(event = null) {
  if (event?.target && !isTrackedWorkspaceTarget(event.target)) return;
  if (event?.target?.id) {
    localWorkspace.edited.add(event.target.id);
    if (workspaceForms.run.includes(event.target.id)) localWorkspace.runDraftId = appApi.newOperationKey();
  }
  if (!localWorkspace.controller?.account || localWorkspace.restoring) return;
  const session = appSession.captureAuthSession();
  const forms = {};
  if (!localWorkspace.runDraftId) localWorkspace.runDraftId = appApi.newOperationKey();
  const runValues = workspaceForms.run ? appForms.readForm(workspaceForms.run) : null;
  if (runValues && workspaceFormAdapters.run?.isDraft?.(runValues)
      && localWorkspace.runDraftId !== localWorkspace.consumedRunDraftId) forms.run = runValues;
  for (const [name, adapter] of Object.entries(workspaceFormAdapters)) {
    const values = appForms.readForm(workspaceForms[name]);
    if (adapter.isDraft(values)) forms[name] = values;
  }
  const editor = captureWorkspaceEditor();
  if (editor) localWorkspace.editors[`${editor.kind}:${editor.base?.id || 'new'}`] = editor;
  const snapshot = { forms, runDraftId: localWorkspace.runDraftId, editors: structuredClone(localWorkspace.editors) };
  void localWorkspace.controller.save('drafts', 'forms', snapshot).catch(error => workspaceStorageError(error, session));
}

function discardWorkspaceEditor(kind, id) {
  delete localWorkspace.editors[`${kind}:${id || 'new'}`];
}

function resumeWorkspaceEditor(key) {
  const draft = localWorkspace.editors[key];
  if (!draft) return;
  closeWorkspaceModal();
  const editor = workspaceEditors.get(draft.kind);
  if (!editor) return;
  editor.resume(draft);
  for (const [id, value] of Object.entries(draft.values || {})) {
    const element = document.getElementById(id);
    if (!element) continue;
    if (element.tagName === 'SELECT' && ![...element.options].some(option => option.value === String(value))) continue;
    element.value = value;
  }
  editor.restored?.(draft);
  if (draft.inline) {
    const fields = { mileage: 'f-mileage', expected_mileage: 'f-expected' };
    const element = fields[draft.inline.field] ? document.getElementById(fields[draft.inline.field]) : null;
    if (element) element.value = draft.inline.value;
  }
}

async function submitWorkspaceRun(url, payload, options) {
  const session = appSession.captureAuthSession();
  if (!localWorkspace.ready) {
    if (!navigator.onLine) throw Error('本機儲存不可用，請保留草稿並連線後重試');
    return appApi.apiPost(url, payload, options);
  }
  await activateLocalWorkspace();
  appSession.requireAuthSession(session);
  const draftId = localWorkspace.runDraftId || appApi.newOperationKey();
  await localWorkspace.controller.enqueue(payload, options.idempotencyKey, draftId);
  localWorkspace.consumedRunDraftId = draftId;
  appSession.requireAuthSession(session);
  if (navigator.onLine) await localWorkspace.controller.flush();
  const remaining = await localWorkspace.controller.read('queue');
  const row = remaining.find(item => item.operation.operation_id === options.idempotencyKey);
  if (row?.status === 'blocked') await returnRefusedRun(row, session);
  void renderWorkspaceQueue();
  return { queued: Boolean(row) };
}

// SPEC-192: the server refused a run while its form is still open. It goes back to being that
// form's draft and the form shows why, instead of emptying as if the run were saved.
async function returnRefusedRun(row, session) {
  await localWorkspace.controller.remove(row.operation.operation_id);
  appSession.requireAuthSession(session);
  localWorkspace.runDraftId = appApi.newOperationKey();
  persistWorkspaceDrafts();
  throw Error(row.message);
}

function setWorkspaceSyncState(message, busy = false) {
  document.getElementById('workspace-sync-status').textContent = message;
  const button = document.getElementById('workspace-sync');
  button.disabled = busy;
  if (busy) button.textContent = '處理中…';
}

async function syncWorkspace({ manual = false, refresh = false } = {}) {
  const unavailable = !appSession.captureAuthSession().token ? '請先登入，再同步此帳號的跑步紀錄。'
    : !navigator.onLine ? '目前離線；待送跑步會保留在這台裝置，連線後自動送出。'
    : !localWorkspace.controller?.account ? localWorkspace.error || '本機工作區尚未就緒，請稍後重試；若持續發生，請重新整理頁面。' : '';
  if (unavailable) {
    if (manual) setWorkspaceSyncState(unavailable);
    return;
  }
  localWorkspace.syncRefreshRequested ||= manual || refresh;
  // A sync arriving mid-run may follow a newly queued or re-paired run: flush again (TENG-8).
  if (localWorkspace.syncing) { localWorkspace.syncFlushRequested = true; return localWorkspace.syncing; }
  const pending = performWorkspaceSync(appSession.captureAuthSession());
  localWorkspace.syncing = pending;
  try { await pending; }
  finally {
    if (localWorkspace.syncing === pending) {
      localWorkspace.syncing = null;
      void renderWorkspaceQueue();
    }
  }
}

async function performWorkspaceSync(session) {
  setWorkspaceSyncState('正在處理待送跑步並更新雲端資料…', true);
  try {
    // The refresh note outlives passes that do not refresh again, so a later pass keeps a failure visible.
    let total = 0, message, note = '';
    do {
      localWorkspace.syncFlushRequested = false;
      const { synced } = await localWorkspace.controller.flush();
      total += synced;
      if (!appSession.isCurrentAuthSession(session)) return;
      const queue = await localWorkspace.controller.read('queue');
      if (!appSession.isCurrentAuthSession(session)) return;
      const blocked = queue.filter(row => row.status === 'blocked').length;
      message = queue.length
        ? `本次已同步 ${total} 筆跑步紀錄；仍有 ${queue.length} 筆留在此裝置。` +
          (blocked ? `${blocked} 筆需要處理，請查看下方原因並重新配對或移除。` : '') +
          (queue.length > blocked ? '其餘紀錄等待重試，請確認網路與登入狀態；其他分頁正在同步時請稍候。' : '')
        : total ? `已同步 ${total} 筆跑步紀錄，沒有待送跑步。`
          : '沒有待送跑步；新增成功的紀錄會直接存到雲端。';
      if (synced || localWorkspace.syncRefreshRequested) {
        try {
          do {
            localWorkspace.syncRefreshRequested = false;
            await appShell.refreshCoreData({ mutation: 'run' });
          } while (appSession.isCurrentAuthSession(session) && localWorkspace.syncRefreshRequested);
          note = total ? '' : ' 已重新載入雲端資料。';
        } catch {
          note = total ? ' 紀錄已送出，但畫面更新失敗，請重新整理頁面。' : ' 雲端資料載入失敗，請按「更新雲端資料」重試。';
        }
      }
    } while (appSession.isCurrentAuthSession(session) && localWorkspace.syncFlushRequested);
    if (appSession.isCurrentAuthSession(session)) setWorkspaceSyncState(message + note);
  } catch (error) {
    if (appSession.isCurrentAuthSession(session)) setWorkspaceSyncState('同步未完成，請重試：' + error.message);
  }
}

let workspaceQueueRenderId = 0;

async function renderWorkspaceQueue() {
  const status = document.getElementById('workspace-status');
  if (!status) return;
  const session = appSession.captureAuthSession();
  const renderId = ++workspaceQueueRenderId;
  let queue;
  try { queue = await localWorkspace.controller?.read('queue') || []; }
  catch (error) {
    if (!appSession.captureAuthSession().token || !appSession.isCurrentAuthSession(session) || renderId !== workspaceQueueRenderId) return;
    localWorkspace.error = '本機儲存讀取失敗：' + error.message;
    localWorkspace.readFailed = true;
    status.textContent = localWorkspace.error;
    const button = document.getElementById('workspace-sync');
    if (button && !localWorkspace.syncing) { button.disabled = true; button.textContent = '本機儲存不可用'; }
    return;
  }
  if (!appSession.captureAuthSession().token || !appSession.isCurrentAuthSession(session) || renderId !== workspaceQueueRenderId) return;
  // A read that works again ends a passing read failure; other errors wait for a successful
  // clear or the next account.
  if (localWorkspace.readFailed) { localWorkspace.readFailed = false; localWorkspace.error = ''; }
  status.textContent = localWorkspace.error || (queue.length
    ? navigator.onLine ? `${queue.length} 筆跑步只存在這台裝置，尚未送到雲端` : `${queue.length} 筆跑步留在這台裝置，等待連線後送到雲端`
    : navigator.onLine ? '已連線；新增成功的跑步會直接存到雲端' : '離線：新增的跑步會暫存在這台裝置，連線後送出');
  const button = document.getElementById('workspace-sync');
  if (button && !localWorkspace.syncing) {
    button.disabled = !navigator.onLine;
    button.textContent = !navigator.onLine ? '等待網路連線'
      : queue.length ? `同步待送跑步（${queue.length}）` : '更新雲端資料';
  }
  const target = document.getElementById('workspace-queue');
  if (!target) return;
  target.replaceChildren();
  if (!queue.length) {
    const empty = document.createElement('p'); empty.className = 'workspace-help';
    empty.textContent = navigator.onLine ? '沒有待送出的跑步。新增成功的紀錄會直接存到雲端。'
      : '目前沒有待送出的跑步；離線新增的跑步會留在這台裝置，連線後送出。'; target.append(empty);
  }
  for (const row of queue) {
    const card = document.createElement('div'); card.className = 'workspace-item';
    const text = document.createElement('p');
    text.textContent = `${row.operation.payload.date} · ${row.operation.payload.km} km · ${row.status === 'blocked' ? '需要處理' : '等待同步'}${row.message ? '：' + row.message : ''}`;
    card.append(text);
    if (row.status === 'blocked') {
      const select = document.createElement('select'); select.setAttribute('aria-label', '重新配對鞋款');
      select.innerHTML = '<option value="">請明確選擇鞋款</option>' + (workspaceRuns?.shoes() || []).map(shoe => `<option value="${shoe.id}">${esc(shoeFormat.shoeLabel(shoe))}</option>`).join('');
      const retry = document.createElement('button'); retry.className = 'btn btn-edit'; retry.textContent = '重新配對並重試';
      retry.onclick = async () => {
        if (!select.value) return;
        const actionSession = appSession.captureAuthSession();
        try {
          await localWorkspace.controller.resolve(row.operation.operation_id, Number(select.value));
          if (appSession.isCurrentAuthSession(actionSession)) await syncWorkspace();
        } catch (error) { workspaceActionError(error, actionSession); }
      };
      card.append(select, retry);
    }
    const remove = document.createElement('button'); remove.className = 'btn btn-delete'; remove.textContent = '移除本機待送出紀錄';
    remove.onclick = async () => {
      if (!confirm('只移除此裝置的待送出紀錄，不會撤銷伺服器已成功儲存的紀錄。確定移除？')) return;
      const actionSession = appSession.captureAuthSession();
      try { await localWorkspace.controller.remove(row.operation.operation_id); } catch (error) { workspaceActionError(error, actionSession); }
    };
    card.append(remove); target.append(card);
  }
  const drafts = document.getElementById('workspace-drafts'); drafts.replaceChildren();
  for (const [key, draft] of Object.entries(localWorkspace.editors)) {
    const row = document.createElement('div'); row.className = 'workspace-item';
    const button = document.createElement('button'); button.className = 'btn btn-edit';
    button.textContent = `繼續編輯 ${ { shoe: '鞋款', run: '跑步' }[draft.kind] } ${draft.base?.id || '新增草稿'}`;
    button.onclick = () => resumeWorkspaceEditor(key);
    const discard = document.createElement('button'); discard.className = 'btn btn-cancel'; discard.textContent = '捨棄草稿';
    discard.onclick = () => { delete localWorkspace.editors[key]; persistWorkspaceDrafts(); void renderWorkspaceQueue(); };
    row.append(button, discard); drafts.append(row);
  }
}

function openWorkspaceModal() {
  document.getElementById('workspace-owner').textContent = '目前網站：' + window.location.origin + '；目前帳號：' + appSession.captureAuthSession().name + '。匯入只寫入這個網站的此帳號。';
  document.getElementById('workspace-modal').classList.add('active');
  void renderWorkspaceQueue();
  workspaceModalViews.forEach(view => view());
}
function closeWorkspaceModal() {
  document.getElementById('workspace-modal').classList.remove('active');
  workspaceModalClosers.forEach(closed => closed());
}

async function clearLocalWorkspace() {
  // Without this device's storage (a private window, for example) nothing was kept (SPEC-192).
  if (!localWorkspace.controller) {
    document.getElementById('workspace-sync-status').textContent = '這個瀏覽器無法使用本機儲存，沒有可清除的資料。';
    return;
  }
  if (!confirm('清除此帳號在這個裝置的草稿、快取與尚未同步紀錄？伺服器資料不會刪除。')) return;
  const owner = appForms.getFormOperations('workspace-clear');
  const forms = Object.fromEntries(Object.entries(workspaceForms).map(([name, ids]) => [name, appForms.readForm(ids)]));
  const operation = owner.begin('clear', { forms, editors: localWorkspace.editors });
  if (!operation) return;
  try {
    await localWorkspace.controller.clear();
    if (!owner.owns('clear', operation)) return;
    if (localWorkspace.ready) { localWorkspace.error = ''; localWorkspace.readFailed = false; }
    if (!localWorkspace.syncing) {
      const feedback = document.getElementById('workspace-sync-status');
      if (feedback) feedback.textContent = '';
    }
    let newerInput = false;
    for (const [name, ids] of Object.entries(workspaceForms)) {
      if (!appForms.formSnapshotMatches(operation.form.forms[name], appForms.readForm(ids))) { newerInput = true; continue; }
      if (workspaceFormAdapters[name]) workspaceFormAdapters[name].reset();
      else {
        document.getElementById('run-km').value = '';
        document.getElementById('run-duration').value = '';
        workspaceRuns?.formRestored(); // the pace preview follows the emptied fields (SPEC-172)
      }
    }
    for (const [key, draft] of Object.entries(operation.form.editors)) {
      if (JSON.stringify(localWorkspace.editors[key]) === JSON.stringify(draft)) delete localWorkspace.editors[key];
    }
    if (newerInput || Object.keys(localWorkspace.editors).length) persistWorkspaceDrafts();
    void renderWorkspaceQueue();
  }
  catch (error) { if (owner.owns('clear', operation)) workspaceActionError(error); }
  finally { owner.finish('clear', operation); }
}

appFeatures.registerFeatureReset('local-workspace', () => {
  clearTimeout(workspaceForegroundSyncTimer);
  workspaceForegroundSyncTimer = null;
  workspaceQueueRenderId += 1;
  localWorkspace.controller?.detach();
  localWorkspace.runDraftId = null; localWorkspace.consumedRunDraftId = null;
  localWorkspace.session = null; localWorkspace.account = null; localWorkspace.activating = null; localWorkspace.editors = {};
  localWorkspace.syncing = null; localWorkspace.syncRefreshRequested = false; localWorkspace.syncFlushRequested = false;
  // A storage error belongs to the account that met it; only unavailable storage (never ready) stays.
  if (localWorkspace.ready) { localWorkspace.error = ''; localWorkspace.readFailed = false; }
  setWorkspaceSyncState('');
  localWorkspace.fresh.clear(); localWorkspace.edited.clear();
  document.getElementById('workspace-modal').classList.remove('active');
  document.getElementById('workspace-status').textContent = '';
  document.getElementById('workspace-queue').replaceChildren();
  document.getElementById('workspace-drafts').replaceChildren();
});

// SPEC-106: drafts reconcile with loaded data that still matches the screen.
appFeatures.registerDataHooks({ arrived: (resource, value, current) => { if (current) workspaceDataArrived(resource, value); } });

// SPEC-108: drafts are saved before a session ends, and the workspace attaches when the app opens.
appAuth.onAuthView({ sessionEnding: () => persistWorkspaceDrafts(), appShown: () => { void activateLocalWorkspace(); } });

// SPEC-135: Escape closes this dialog through the shared registry (app-lifecycle.js).
appFeatures.registerDialog('workspace-modal', { close: closeWorkspaceModal, backdrop: true });

// SPEC-113: this feature's delegated UI actions; markup names them with data-click and the like.
appFeatures.registerUiActions({
  click: {
    'open-workspace': () => openWorkspaceModal(),
    'close-workspace': () => closeWorkspaceModal(),
    'sync-workspace': () => syncWorkspace({ manual: true }),
    'clear-local-workspace': () => clearLocalWorkspace(),
  },
});

appBoot.registerBootTask('local-workspace', initializeLocalWorkspace, 50);

const appWorkspace = Object.freeze({
  discardWorkspaceEditor, forgetLocalWorkspace, initializeLocalWorkspace, onWorkspaceModalOpen,
  persistWorkspaceDrafts, registerWorkspaceEditor, registerWorkspaceForm, registerWorkspaceRuns,
  submitWorkspaceRun,
});
