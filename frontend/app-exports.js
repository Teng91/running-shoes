// Authenticated shoe export and account backup downloads.
// ====== Export Modal Functions ======
// The error box stays hidden until its display is set (.auth-error), like every other form's (SPEC-192).
function showExportError(message) {
  const error = document.getElementById('export-error');
  error.textContent = message;
  error.style.display = message ? 'block' : 'none';
}

function openExportModal() {
  showExportError('');
  document.getElementById('export-mode').value = 'active';
  document.getElementById('export-format').value = 'xlsx';
  document.getElementById('export-modal').classList.add('active');
}

function closeExportModal() {
  document.getElementById('export-modal').classList.remove('active');
}

// The whole file arrives inside the deadline; saving it stays outside, so a file that timed out is never saved.
async function downloadAuthenticatedBlob(path, session, { fallbackFilename, failure }) {
  const { blob, disposition } = await appApi.withRequestDeadline(async signal => {
    const res = await appApi.authenticatedFetch(appApi.API_BASE + path, { headers: appApi.authHeaders(), signal });
    if (!res.ok) {
      const body = await appApi.readAuthenticatedError(res);
      throw new Error(body.detail || failure + res.status);
    }
    return { blob: await appApi.readAuthenticatedBody(res, 'blob'), disposition: res.headers.get('Content-Disposition') || '' };
  }, { timeoutMs: appApi.TRANSFER_TIMEOUT_MS });
  if (!isCurrentAuthSession(session)) return false;
  const match = disposition.match(/filename="([^"]+)"/);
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
  showExportError('');
  btn.disabled = true;
  btn.textContent = '匯出中';

  try {
    const params = new URLSearchParams({
      format: format,
      mode: mode
    });

    const downloaded = await downloadAuthenticatedBlob('/export?' + params.toString(), session, {
      fallbackFilename: `running_shoes_${mode}_${appCalendar.localDateISO()}.${format}`,
      failure: '匯出失敗: ',
    });
    if (!downloaded) return;

    closeExportModal();

  } catch (e) {
    if (e.name === 'AbortError' || !isCurrentAuthSession(session) || requestId !== exportRequestId) return;
    console.error('匯出失敗:', e);
    showExportError('匯出失敗：' + e.message);
  } finally {
    if (requestId === exportRequestId) {
      exportPendingSession = null;
      btn.disabled = false;
      btn.textContent = originalText;
    }
  }
}

async function exportAccountData(fromWorkspace = false) {
  const report = message => {
    if (fromWorkspace) document.getElementById('workspace-export-status').textContent = message;
    else showExportError(message);
  };
  const button = fromWorkspace ? document.getElementById('workspace-export') : null;
  if ((accountBackupPendingSession && isCurrentAuthSession(accountBackupPendingSession)) || button?.disabled) return;
  const session = captureAuthSession();
  const requestId = ++accountBackupRequestId;
  accountBackupPendingSession = session;
  if (button) { button.disabled = true; button.textContent = '正在下載…'; }
  report(fromWorkspace ? '正在從目前網站下載此帳號的資料…' : '');
  try {
    const includeHistory = document.getElementById(fromWorkspace ? 'workspace-export-history' : 'export-account-history')?.checked !== false;
    const downloaded = await downloadAuthenticatedBlob('/export/account?include_history=' + includeHistory, session, {
      fallbackFilename: `running_shoes_account_${appCalendar.localDateISO()}.json`,
      failure: '帳號資料下載失敗：',
    });
    if (!downloaded) return;
    if (fromWorkspace) report('資料檔案已交給瀏覽器，請查看下載項目。' + (includeHistory ? '已包含異動歷史。' : '此檔案不含異動歷史。') + '可在本機版登入後選擇此 JSON 匯入。');
    else closeExportModal();
  } catch (e) {
    if (e.name === 'AbortError' || !isCurrentAuthSession(session) || requestId !== accountBackupRequestId) return;
    report(e.message || '完整備份失敗');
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
  showExportError('');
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
