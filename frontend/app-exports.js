// Authenticated shoe export and account backup downloads.
// ====== Export Modal Functions ======
function openExportModal() {
  document.getElementById('export-error').textContent = '';
  document.getElementById('export-mode').value = 'active';
  document.getElementById('export-format').value = 'xlsx';
  document.getElementById('export-modal').classList.add('active');
}

function closeExportModal() {
  document.getElementById('export-modal').classList.remove('active');
}

async function downloadAuthenticatedBlob(res, session, fallbackFilename) {
  const disposition = res.headers.get('Content-Disposition') || '';
  const match = disposition.match(/filename="([^"]+)"/);
  const blob = await appApi.readAuthenticatedBody(res, 'blob');
  if (!isCurrentAuthSession(session)) return false;
  const url = window.URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = match ? match[1] : fallbackFilename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  // SPEC-133: some WebKit builds cancel a download whose URL is revoked at once.
  setTimeout(() => window.URL.revokeObjectURL(url), 60000);
  return true;
}

let exportRequestId = 0;
let exportPendingSession = null;
let accountBackupRequestId = 0;
let accountBackupPendingSession = null;

async function doExport() {
  if (exportPendingSession && isCurrentAuthSession(exportPendingSession)) return;
  const format = document.getElementById('export-format').value;
  const mode = document.getElementById('export-mode').value;

  const btn = document.querySelector('#export-modal .btn-primary');
  const originalText = btn.textContent;
  // SPEC-132: like the account backup, a file that arrives after sign-out is never saved.
  const session = captureAuthSession();
  const requestId = ++exportRequestId;
  exportPendingSession = session;
  btn.disabled = true;
  btn.textContent = '匯出中';

  try {
    const params = new URLSearchParams({
      format: format,
      mode: mode
    });

    const res = await appApi.withRequestDeadline(signal =>
      appApi.authenticatedFetch(appApi.API_BASE + '/export?' + params.toString(), {
        headers: appApi.authHeaders(),
        signal,
      }));

    if (!res.ok) {
      const err = await appApi.readAuthenticatedError(res);
      throw new Error(err.detail || `匯出失敗: ${res.status}`);
    }

    const downloaded = await downloadAuthenticatedBlob(res, session, `running_shoes_${mode}_${appCalendar.localDateISO()}.${format}`);
    if (!downloaded) return;

    closeExportModal();

  } catch (e) {
    if (e.name === 'AbortError' || !isCurrentAuthSession(session) || requestId !== exportRequestId) return;
    console.error('匯出失敗:', e);
    document.getElementById('export-error').textContent = '匯出失敗：' + e.message;
  } finally {
    if (requestId === exportRequestId) {
      exportPendingSession = null;
      btn.disabled = false;
      btn.textContent = originalText;
    }
  }
}

async function exportAccountData(fromWorkspace = false) {
  const error = document.getElementById(fromWorkspace ? 'workspace-export-status' : 'export-error');
  const button = fromWorkspace ? document.getElementById('workspace-export') : null;
  if ((accountBackupPendingSession && isCurrentAuthSession(accountBackupPendingSession)) || button?.disabled) return;
  const session = captureAuthSession();
  const requestId = ++accountBackupRequestId;
  accountBackupPendingSession = session;
  if (button) { button.disabled = true; button.textContent = '正在下載…'; }
  error.textContent = fromWorkspace ? '正在從目前網站下載此帳號的資料…' : '';
  try {
    const includeHistory = document.getElementById(fromWorkspace ? 'workspace-export-history' : 'export-account-history')?.checked !== false;
    const res = await appApi.withRequestDeadline(signal =>
      appApi.authenticatedFetch(appApi.API_BASE + '/export/account?include_history=' + includeHistory, {
        headers: appApi.authHeaders(),
        signal,
      }));
    if (!res.ok) {
      const detail = await appApi.readAuthenticatedError(res);
      throw new Error(detail.detail || '帳號資料下載失敗：' + res.status);
    }
    const downloaded = await downloadAuthenticatedBlob(res, session, `running_shoes_account_${appCalendar.localDateISO()}.json`);
    if (!downloaded) return;
    if (fromWorkspace) error.textContent = '資料檔案已交給瀏覽器，請查看下載項目。' + (includeHistory ? '已包含異動歷史。' : '此檔案不含異動歷史。') + '可在本機版登入後選擇此 JSON 匯入。';
    else closeExportModal();
  } catch (e) {
    if (e.name === 'AbortError' || !isCurrentAuthSession(session) || requestId !== accountBackupRequestId) return;
    error.textContent = e.message || '完整備份失敗';
  } finally {
    if (requestId === accountBackupRequestId) {
      accountBackupPendingSession = null;
      if (button && isCurrentAuthSession(session)) { button.disabled = false; button.textContent = '下載目前帳號資料 JSON'; }
    }
  }
}

registerFeatureReset('account-export', () => {
  // SPEC-161: a sign-out from another tab or an expired session must not leave it over the sign-in form.
  exportRequestId += 1;
  exportPendingSession = null;
  accountBackupRequestId += 1;
  accountBackupPendingSession = null;
  closeExportModal();
  document.getElementById('export-error').textContent = '';
  document.getElementById('workspace-export-status').textContent = '';
  const exportBtn = document.querySelector?.('#export-modal .btn-primary');
  if (exportBtn) { exportBtn.disabled = false; exportBtn.textContent = '匯出'; }
  const button = document.getElementById('workspace-export');
  button.disabled = false; button.textContent = '下載目前帳號資料 JSON';
});

// SPEC-135: Escape closes this dialog through the shared registry (app-lifecycle.js).
registerDialog('export-modal', { close: closeExportModal, backdrop: true });

// SPEC-113: this feature's delegated UI actions; markup names them with data-click and the like.
registerUiActions({
  click: {
    'export-account': element => exportAccountData(element.dataset.fromWorkspace === 'true'),
    'open-export': () => openExportModal(),
    'close-export-modal': () => closeExportModal(),
    'export-shoes': () => doExport(),
  },
});
