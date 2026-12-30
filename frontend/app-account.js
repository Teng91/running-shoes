// SPEC-075: invite-only sign-up, the admin's invite and password help, and account deletion.

// SPEC-079: whether the server can email codes (forgot password, email binding).
let mailEnabled = false;
// SPEC-075: 'invite', 'open' or 'closed'; null until the server answers. SPEC-134: owned here;
// sign-up reads only the invite group's data-required.
let registrationMode = null;
let registrationModeRequestId = 0;
// SPEC-178, SPEC-181: one request at a time per account action; signing out drops them all.
function accountOperations() {
  return appForms.getFormOperations('account');
}

async function loadRegistrationMode() {
  const requestId = ++registrationModeRequestId;
  const group = document.getElementById('reg-invite-group');
  const note = document.getElementById('reg-mode-note');
  const submit = document.querySelector('#register-form button[type="submit"]');
  try {
    const response = await appApi.authRequest(appApi.API_BASE + '/auth/registration', { method: 'GET' });
    if (requestId !== registrationModeRequestId) return;
    if (!response.ok) throw new Error('registration mode unavailable');
    const options = await response.json();
    if (requestId !== registrationModeRequestId) return;
    registrationMode = options.mode;
    mailEnabled = options.mail_enabled === true;
  } catch {
    if (requestId !== registrationModeRequestId) return;
    // Unknown (offline): keep the invite field so a code can still be entered.
    registrationMode = null;
    mailEnabled = false;
  }
  const closed = registrationMode === 'closed';
  group.hidden = registrationMode === 'open' || closed;
  group.dataset.required = String(registrationMode === 'invite');
  note.hidden = !closed;
  note.textContent = closed ? '目前不開放註冊。' : '';
  if (submit) submit.disabled = closed;
}

let adminRequestId = 0;

// SPEC-077: the sidebar shows「邀請碼管理」only to admins; hidden until the server says so.
// SPEC-147: the same answer carries the account's zone.
// A page load already asked /auth/me to check the stored token; that answer is reused.
async function refreshAdminEntry(known = null) {
  const entry = document.getElementById('admin-entry');
  if (!entry) return;
  const requestId = ++adminRequestId;
  const session = captureAuthSession();
  entry.hidden = true;
  let me = known;
  if (!me) {
    try { me = await appApi.apiGet('/auth/me'); } catch { me = null; }
  }
  if (requestId !== adminRequestId || !isCurrentAuthSession(session)) return;
  entry.hidden = !me?.is_admin;
  if (me?.timezone) applyAccountTimeZone(me.timezone);
}

// SPEC-147: the IANA zone of the account's calendar. The server owns it (GET /auth/me,
// PUT /auth/timezone); this device remembers the last one per account ID (SPEC-134), so an
// offline start counts "today" the same way. app-state.js and app-dates.js hear it through
// the window event 'account-timezone'; null means the default zone.
let accountTimeZone = null;
let timeZoneOptions = null;
// Shown first in the picker; the browser's own list (when it has one) follows.
const COMMON_TIME_ZONES = ['Asia/Taipei', 'Asia/Tokyo', 'Asia/Seoul', 'Asia/Hong_Kong', 'Asia/Shanghai',
  'Asia/Singapore', 'Asia/Bangkok', 'Australia/Sydney', 'Pacific/Auckland', 'Europe/London', 'Europe/Paris',
  'Europe/Berlin', 'America/New_York', 'America/Chicago', 'America/Denver', 'America/Los_Angeles',
  'Pacific/Honolulu', 'UTC'];

function timeZoneKey() {
  const account = captureAuthSession().account;
  return account ? `timezone:aid:${account}` : null;
}

function announceTimeZone(timeZone) {
  accountTimeZone = timeZone;
  window.dispatchEvent(new CustomEvent('account-timezone', { detail: { timeZone } }));
}

function applyAccountTimeZone(timeZone) {
  if (typeof timeZone !== 'string' || !timeZone) return;
  const key = timeZoneKey();
  if (key) appStorage.writeStoredValue(key, timeZone);
  if (timeZone !== accountTimeZone) announceTimeZone(timeZone);
}

function restoreAccountTimeZone() {
  const key = timeZoneKey();
  announceTimeZone((key && appStorage.readStoredValue(key)) || null);
}

function deviceTimeZone() {
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || null; } catch { return null; }
}

// "UTC+09:00" now in that zone, or '' where the browser cannot name offsets.
function timeZoneOffsetLabel(timeZone) {
  try {
    const part = new Intl.DateTimeFormat('en-US', { timeZone, timeZoneName: 'longOffset' })
      .formatToParts(new Date()).find(item => item.type === 'timeZoneName');
    return part ? part.value.replace(/^GMT/, 'UTC').replace(/^UTC$/, 'UTC+00:00') : '';
  } catch {
    return '';
  }
}

function timeZoneChoices(current) {
  let names = [];
  try { names = Intl.supportedValuesOf('timeZone'); } catch { names = []; }
  const rest = [...new Set(names)].filter(name => !COMMON_TIME_ZONES.includes(name)).sort();
  const choices = [...COMMON_TIME_ZONES, ...rest];
  return current && !choices.includes(current) ? [current, ...choices] : choices;
}

function renderTimeZoneSection() {
  const select = document.getElementById('timezone-select');
  if (!select) return;
  const current = accountTimeZone || COMMON_TIME_ZONES[0];
  if (!timeZoneOptions || !timeZoneOptions.includes(current)) {
    timeZoneOptions = timeZoneChoices(current);
    select.innerHTML = timeZoneOptions.map(name => {
      const offset = timeZoneOffsetLabel(name);
      return `<option value="${esc(name)}">${esc(offset ? `${name}（${offset}）` : name)}</option>`;
    }).join('');
  }
  select.value = current;
  document.getElementById('timezone-current').textContent =
    `目前：${current}，這個帳號的今天是 ${appCalendar.localDateISO()}。`;
  const device = deviceTimeZone();
  const button = document.getElementById('timezone-device');
  button.hidden = !device || device === current;
  button.dataset.timeZone = device || '';
  button.textContent = `改用這台裝置的時區（${device || ''}）`;
}

function chooseDeviceTimeZone(button) {
  const device = button.dataset.timeZone;
  if (!device) return;
  const select = document.getElementById('timezone-select');
  if (!timeZoneOptions.includes(device)) {
    timeZoneOptions = [device, ...timeZoneOptions];
    select.insertAdjacentHTML('afterbegin', `<option value="${esc(device)}">${esc(device)}</option>`);
  }
  select.value = device;
  document.getElementById('timezone-status').textContent = `已選擇 ${device}，按「儲存時區」後生效。`;
}

async function saveTimeZone() {
  const operations = accountOperations();
  if (operations.busy('save-timezone')) return;
  const status = document.getElementById('timezone-status');
  const timeZone = document.getElementById('timezone-select').value;
  if (!timeZone) return;
  const operation = operations.begin('save-timezone');
  status.textContent = '儲存中…';
  try {
    const result = await appApi.apiPut('/auth/timezone', { timezone: timeZone });
    if (!operations.owns('save-timezone', operation)) return;
    applyAccountTimeZone(result.timezone);
    renderTimeZoneSection();
    status.textContent = `已改用 ${result.timezone}，這個帳號的今天是 ${result.today}。已記錄的跑步日期不變。`;
  } catch (error) {
    if (!operations.owns('save-timezone', operation)) return;
    status.textContent = '儲存失敗：' + translateError(error.message);
  } finally {
    operations.finish('save-timezone', operation);
  }
}

// The last zone this device knew for the stored session, before any request (SPEC-147).
// Signing out only forgets it: announcing now would redraw panels while the session ends,
// and the next account's appShown hook announces its own zone first.
restoreAccountTimeZone();
registerFeatureReset('account-timezone', () => { accountTimeZone = null; timeZoneOptions = null; });

function openAdminModal() {
  document.getElementById('admin-modal').classList.add('active');
  void loadInvites();
}

function closeAdminModal() {
  document.getElementById('admin-modal').classList.remove('active');
  // One-time codes and temporary passwords must not linger on screen.
  for (const id of ['invite-result', 'reset-result']) document.getElementById(id).textContent = '';
}

// Signing out or switching accounts closes the panel and drops every code it showed.
registerFeatureReset('admin-panel', () => {
  closeAdminModal();
  document.getElementById('invite-list').replaceChildren();
  for (const id of ['invite-code', 'invite-note', 'reset-username']) document.getElementById(id).value = '';
});

function inviteStatus(invite) {
  if (invite.revoked) return '已停用';
  if (invite.used_count >= invite.max_uses) return '已用完';
  if (!invite.active) return '已過期';
  return '可使用';
}

function formatInviteExpiry(value) {
  if (!value) return '';
  const instant = new Date(value);
  return Number.isNaN(instant.getTime()) ? String(value).slice(0, 10) : appCalendar.localDateISO(instant);
}

let invitesRequestId = 0;

async function loadInvites() {
  const target = document.getElementById('invite-list');
  const session = captureAuthSession();
  const requestId = ++invitesRequestId;
  try {
    const invites = await appApi.apiGet('/admin/invites');
    if (!isCurrentAuthSession(session) || requestId !== invitesRequestId) return;
    const inactiveCount = invites.filter(invite => !invite.active).length;
    const cleanup = inactiveCount
      ? `<div class="invite-list-actions"><button class="btn btn-sm btn-delete" data-click="delete-inactive-invites">清除失效邀請碼（${inactiveCount}）</button></div>`
      : '';
    target.innerHTML = invites.length ? `${cleanup}<div class="table-wrap" tabindex="0" role="region" aria-label="邀請碼"><table>
      <thead><tr><th>備註</th><th class="numeric">已用</th><th>到期</th><th>狀態</th><th></th></tr></thead>
      <tbody>${invites.map(invite => `<tr>
        <td>${esc(invite.note || '—')}</td>
        <td class="numeric">${Number(invite.used_count)}／${Number(invite.max_uses)}</td>
        <td>${esc(formatInviteExpiry(invite.expires_at))}</td>
        <td>${inviteStatus(invite)}</td>
        <td class="invite-actions">${invite.active ? `<button class="btn btn-sm btn-edit" data-click="revoke-invite" data-invite-id="${Number(invite.id)}">停用</button>` : ''}<button class="btn btn-sm btn-delete" data-click="delete-invite" data-invite-id="${Number(invite.id)}" data-invite-active="${invite.active ? 'true' : 'false'}">刪除</button></td>
      </tr>`).join('')}</tbody></table></div>` : '<p class="workspace-help">還沒有邀請碼。</p>';
  } catch (error) {
    if (!isCurrentAuthSession(session) || requestId !== invitesRequestId) return;
    target.textContent = '邀請碼載入失敗：' + translateError(error.message);
  }
}

async function createInvite() {
  const operations = accountOperations();
  if (operations.busy('create-invite')) return;
  const result = document.getElementById('invite-result');
  const body = {
    code: document.getElementById('invite-code').value.trim(),
    note: document.getElementById('invite-note').value.trim(),
    max_uses: Math.min(20, Math.max(1, Number(document.getElementById('invite-uses').value) || 1)),
    days: Math.min(90, Math.max(1, Number(document.getElementById('invite-days').value) || 14)),
  };
  const operation = operations.begin('create-invite');
  result.textContent = '產生中…';
  try {
    const invite = await appApi.apiPost('/admin/invites', body);
    if (!operations.owns('create-invite', operation)) return;
    result.textContent = `邀請碼：${invite.code}（可使用 ${invite.max_uses} 次，${formatInviteExpiry(invite.expires_at)} 到期；只顯示這一次，請現在複製）`;
    document.getElementById('invite-note').value = '';
    document.getElementById('invite-code').value = '';
    await loadInvites();
  } catch (error) {
    if (!operations.owns('create-invite', operation)) return;
    result.textContent = '產生失敗：' + translateError(error.message);
  } finally {
    operations.finish('create-invite', operation);
  }
}

// SPEC-192: one request at a time per invite, held until the list shows its result, so a second
// click never asks for an invite that is already gone.
async function changeInvites(key, question, send, failure) {
  const operations = accountOperations();
  if (operations.busy(key) || !confirm(question)) return;
  const operation = operations.begin(key);
  try {
    await send();
  } catch (error) {
    if (!operations.owns(key, operation)) return;
    document.getElementById('invite-result').textContent = failure + translateError(error.message);
  }
  if (operations.owns(key, operation)) await loadInvites();
  operations.finish(key, operation);
}

async function revokeInvite(id) {
  if (!Number.isInteger(id)) return;
  await changeInvites('invite-' + id, '停用這組邀請碼？已經用它註冊的帳號不受影響。',
    () => appApi.apiDelete('/admin/invites/' + id), '停用失敗：');
}

async function deleteInvite(id, active = false) {
  if (!Number.isInteger(id)) return;
  await changeInvites('invite-' + id, active
    ? '這組邀請碼目前還能使用，刪除後立刻失效且無法復原。已用它註冊的帳號不受影響。'
    : '刪除後無法復原，已用它註冊的帳號不受影響。',
  () => appApi.apiPost('/admin/invites/' + id + '/delete', {}), '刪除失敗：');
}

async function deleteInactiveInvites() {
  await changeInvites('inactive-invites', '刪除後無法復原，已用它註冊的帳號不受影響。',
    () => appApi.apiPost('/admin/invites/delete-inactive', {}), '刪除失敗：');
}

async function adminResetPassword() {
  const operations = accountOperations();
  if (operations.busy('admin-reset-password')) return;
  const input = document.getElementById('reset-username');
  const result = document.getElementById('reset-result');
  const username = input.value.trim();
  if (!username) { result.textContent = '請輸入對方的帳號。'; return; }
  if (!confirm(`替「${username}」產生臨時密碼？他目前的登入都會被登出。`)) return;
  const operation = operations.begin('admin-reset-password');
  try {
    const reset = await appApi.apiPost('/admin/reset-password', { username });
    if (!operations.owns('admin-reset-password', operation)) return;
    result.textContent = `「${reset.username}」的臨時密碼：${reset.temporary_password}（只顯示這一次，請對方登入後馬上到「資料與同步」→「更改密碼」換掉）`;
    input.value = '';
  } catch (error) {
    if (!operations.owns('admin-reset-password', operation)) return;
    result.textContent = '重設失敗：' + translateError(error.message);
  } finally {
    operations.finish('admin-reset-password', operation);
  }
}

async function deleteAccount() {
  const operations = accountOperations();
  if (operations.busy('delete-account')) return;
  const input = document.getElementById('delete-account-password');
  const status = document.getElementById('delete-account-status');
  if (!input.value) { status.textContent = '請輸入密碼。'; return; }
  const session = captureAuthSession();
  if (!confirm(`確定要永久刪除帳號「${session.name}」和所有資料嗎？這個動作無法復原。`)) return;
  const operation = operations.begin('delete-account');
  status.textContent = '刪除中…';
  try {
    await appApi.apiPost('/auth/delete-account', { password: input.value });
  } catch (error) {
    if (error.name === 'AbortError' || !operations.owns('delete-account', operation)) return;
    status.textContent = '刪除失敗：' + translateError(error.message);
    return;
  } finally {
    operations.finish('delete-account', operation);
  }
  if (!isCurrentAuthSession(session)) return;
  input.value = '';
  status.textContent = '';
  // The server data is gone; drop this device's drafts and queue for the account too.
  let notice = '帳號已刪除。';
  try { await forgetLocalWorkspace(); }
  catch { notice = '帳號已刪除，但這台裝置的草稿與待送跑步沒有清除成功；請清除瀏覽器裡這個網站的資料。'; }
  if (!isCurrentAuthSession(session)) return;
  appFeatures.closeDialog('workspace-modal');
  signOutWithNotice(notice);
}

// SPEC-088: end every session of the account without changing the password.
async function logoutEverywhere() {
  // SPEC-092: a second click while the first request runs would fail with the revoked token.
  const operations = accountOperations();
  if (operations.busy('logout-everywhere')) return;
  const status = document.getElementById('logout-all-status');
  if (!confirm('確定要登出所有裝置嗎？這一台也會被登出。')) return;
  const session = captureAuthSession();
  const operation = operations.begin('logout-everywhere');
  status.textContent = '登出中…';
  try {
    await appApi.apiPost('/auth/logout-all', {});
  } catch (error) {
    if (error.name === 'AbortError' || !operations.owns('logout-everywhere', operation)) return;
    status.textContent = '登出失敗：' + translateError(error.message);
    return;
  } finally {
    operations.finish('logout-everywhere', operation);
  }
  if (!isCurrentAuthSession(session)) return;
  status.textContent = '';
  appFeatures.closeDialog('workspace-modal');
  signOutWithNotice('已登出所有裝置，請重新登入。');
}

// ===== SPEC-079: email binding and forgot password =====

async function publicPost(path, body, { signal } = {}) {
  const response = await appApi.authRequest(appApi.API_BASE + path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal,
  });
  let data = {};
  try { data = await response.json(); } catch {}
  if (!response.ok) {
    throw new Error(translateError(data.detail) || `請求失敗（HTTP ${response.status}）`);
  }
  return data;
}

let resetPasswordController = null;
let resetCodeController = null;
function cancelResetPassword() {
  const previous = [resetPasswordController, resetCodeController];
  resetPasswordController = null;
  resetCodeController = null;
  previous.forEach(controller => controller?.abort());
}

// The login page makes no request at startup (PWA/offline); the mail check runs when the form opens.
async function showResetForm() {
  cancelAuthOperation();
  cancelResetPassword();
  for (const id of ['login-form', 'register-form']) document.getElementById(id).hidden = true;
  document.getElementById('reset-form').hidden = false;
  document.getElementById('reset-error').style.display = 'none';
  const sent = document.getElementById('reset-sent');
  sent.textContent = '';
  const login = document.getElementById('login-username').value.trim();
  if (login && !document.getElementById('reset-identifier').value) document.getElementById('reset-identifier').value = login;
  const modeRequestId = registrationModeRequestId + 1;
  await loadRegistrationMode();
  if (modeRequestId !== registrationModeRequestId) return;
  if (!document.getElementById('reset-form').hidden && !mailEnabled) {
    sent.textContent = '目前沒有開啟 email 找回密碼，請找管理員產生臨時密碼。';
  }
}

function showResetError(message) {
  const element = document.getElementById('reset-error');
  element.textContent = message;
  element.style.display = 'block';
}

async function sendResetCode() {
  if (resetCodeController) return;
  const identifier = document.getElementById('reset-identifier').value.trim();
  const sent = document.getElementById('reset-sent');
  document.getElementById('reset-error').style.display = 'none';
  if (!identifier) { showResetError('請輸入帳號或 email'); return; }
  // SPEC-192: opening the form again ends this request, like the reset itself, so its answer
  // never shows for the account typed in next.
  const controller = new AbortController();
  resetCodeController = controller;
  sent.textContent = '寄送中…';
  try {
    await publicPost('/auth/password-reset/request', { identifier }, { signal: controller.signal });
    if (resetCodeController !== controller || document.getElementById('reset-form').hidden) return;
    // The server answers the same way for unknown accounts, so this text must too.
    sent.textContent = '如果這個帳號有綁定 email，驗證碼已經寄出，10 分鐘內有效。沒收到請檢查垃圾郵件匣。';
  } catch (error) {
    if (error.name === 'AbortError' || resetCodeController !== controller || document.getElementById('reset-form').hidden) return;
    sent.textContent = '';
    showResetError(error.message);
  } finally {
    if (resetCodeController === controller) resetCodeController = null;
  }
}

async function handleResetPassword() {
  if (resetPasswordController) return;
  const identifier = document.getElementById('reset-identifier').value.trim();
  const code = document.getElementById('reset-code').value.trim();
  const password = document.getElementById('reset-new-password').value;
  const password2 = document.getElementById('reset-new-password2').value;
  document.getElementById('reset-error').style.display = 'none';
  if (!identifier || !code) { showResetError('請輸入帳號或 email 與驗證碼'); return; }
  if (password.length < 8) { showResetError('密碼至少 8 個字元'); return; }
  if (password !== password2) { showResetError('兩次密碼不一致'); return; }
  const controller = new AbortController();
  resetPasswordController = controller;
  try {
    await publicPost('/auth/password-reset/confirm', { identifier, code, new_password: password }, { signal: controller.signal });
  } catch (error) {
    if (error.name === 'AbortError' || resetPasswordController !== controller || document.getElementById('reset-form').hidden) return;
    showResetError(error.message);
    return;
  } finally {
    if (resetPasswordController === controller) resetPasswordController = null;
  }
  if (document.getElementById('reset-form').hidden || captureAuthSession().token) return;
  for (const id of ['reset-code', 'reset-new-password', 'reset-new-password2']) document.getElementById(id).value = '';
  showLoginNotice('密碼已重設，請用新密碼登入');
}

let emailRequestId = 0;
// SPEC-161: a typed address, a code and the statuses (which can name the address) belong to this
// account; the next account's settings start empty and ask the server for its own email.
registerFeatureReset('account-settings', () => {
  emailRequestId++;
  invitesRequestId++;
  cancelResetPassword();
  for (const id of ['email-address', 'email-code']) document.getElementById(id).value = '';
  for (const id of ['email-status', 'email-current', 'password-status', 'logout-all-status', 'delete-account-status', 'timezone-status']) {
    document.getElementById(id).textContent = '';
  }
  document.getElementById('email-remove').hidden = true;
});

async function renderEmailSection() {
  const section = document.getElementById('email-section');
  if (!section) return;
  const requestId = ++emailRequestId;
  const session = captureAuthSession();
  let options = null, me = null;
  try {
    const response = await appApi.authRequest(appApi.API_BASE + '/auth/registration', { method: 'GET' });
    options = response.ok ? await response.json() : null;
    if (requestId !== emailRequestId || !isCurrentAuthSession(session)) return;
    me = await appApi.apiGet('/auth/me');
  } catch { options = null; }
  if (requestId !== emailRequestId || !isCurrentAuthSession(session)) return;
  section.hidden = !options?.mail_enabled;
  showBoundEmail(me?.email || null);
  // SPEC-147: another device may have changed the zone since this one last asked.
  if (me?.timezone && me.timezone !== accountTimeZone) {
    applyAccountTimeZone(me.timezone);
    renderTimeZoneSection();
  }
}

function showBoundEmail(email) {
  document.getElementById('email-current').textContent = email
    ? `目前綁定：${email}` : '還沒有綁定 email。';
  document.getElementById('email-remove').hidden = !email;
}

async function sendEmailCode() {
  const operations = accountOperations();
  if (operations.busy('send-email-code')) return;
  const status = document.getElementById('email-status');
  const input = document.getElementById('email-address');
  const email = input.value.trim();
  if (!email) { status.textContent = '請輸入 email。'; return; }
  // TENG-84: a mistyped address (`me@example.com,`) is refused here, before anything is sent.
  if (!input.checkValidity()) { status.textContent = 'Email 格式不正確，請檢查有沒有多餘的符號。'; return; }
  const operation = operations.begin('send-email-code');
  status.textContent = '寄送中…';
  try {
    await appApi.apiPost('/auth/email/request', { email });
    if (!operations.owns('send-email-code', operation)) return;
    status.textContent = `驗證碼已寄到 ${email}，10 分鐘內有效。沒收到請檢查垃圾郵件匣。`;
  } catch (error) {
    if (!operations.owns('send-email-code', operation)) return;
    status.textContent = '寄送失敗：' + translateError(error.message);
  } finally {
    operations.finish('send-email-code', operation);
  }
}

async function confirmEmailCode() {
  const operations = accountOperations();
  if (operations.busy('confirm-email-code')) return;
  const status = document.getElementById('email-status');
  const input = document.getElementById('email-code');
  const code = input.value.trim();
  if (!code) { status.textContent = '請輸入驗證碼。'; return; }
  const operation = operations.begin('confirm-email-code');
  try {
    const result = await appApi.apiPost('/auth/email/confirm', { code });
    if (!operations.owns('confirm-email-code', operation)) return;
    input.value = '';
    document.getElementById('email-address').value = '';
    showBoundEmail(result.email);
    status.textContent = '已綁定，忘記密碼時可以用這個 email 收驗證碼。';
  } catch (error) {
    if (!operations.owns('confirm-email-code', operation)) return;
    status.textContent = '綁定失敗：' + translateError(error.message);
  } finally {
    operations.finish('confirm-email-code', operation);
  }
}

async function removeEmail() {
  const operations = accountOperations();
  if (operations.busy('remove-email')) return;
  if (!confirm('移除綁定的 email？移除後忘記密碼就只能找管理員重設。')) return;
  const status = document.getElementById('email-status');
  const operation = operations.begin('remove-email');
  try {
    await appApi.apiPost('/auth/email/remove', {});
    if (!operations.owns('remove-email', operation)) return;
    showBoundEmail(null);
    status.textContent = '已移除 email。';
  } catch (error) {
    if (!operations.owns('remove-email', operation)) return;
    status.textContent = '移除失敗：' + translateError(error.message);
  } finally {
    operations.finish('remove-email', operation);
  }
}

// SPEC-080: changing a known password lives in the signed-in app, not on the login page.
async function changePassword() {
  const operations = accountOperations();
  if (operations.busy('change-password')) return;
  const status = document.getElementById('password-status');
  const ids = ['account-old-password', 'account-new-password', 'account-new-password2'];
  const [oldPassword, password, password2] = ids.map(id => document.getElementById(id).value);
  if (!oldPassword) { status.textContent = '請輸入目前密碼。'; return; }
  if (password.length < 8) { status.textContent = '新密碼至少 8 個字元。'; return; }
  if (password !== password2) { status.textContent = '兩次新密碼不一致。'; return; }
  // Public request: a mistyped current password (401) must not look like an expired session.
  const session = captureAuthSession();
  const operation = operations.begin('change-password');
  try {
    await publicPost('/auth/change-password', { username: session.name, old_password: oldPassword, new_password: password });
  } catch (error) {
    if (error.name === 'AbortError' || !operations.owns('change-password', operation)) return;
    status.textContent = '更改失敗：' + (error.message === 'Incorrect username or old password' ? '目前密碼不正確' : error.message);
    return;
  } finally {
    operations.finish('change-password', operation);
  }
  if (!isCurrentAuthSession(session)) return;
  for (const id of ids) document.getElementById(id).value = '';
  status.textContent = '';
  appFeatures.closeDialog('workspace-modal');
  signOutWithNotice('密碼已更改，請用新密碼重新登入');
}

// SPEC-107: the account settings show the email and time zone sections whenever they open.
onWorkspaceModalOpen(() => { renderTimeZoneSection(); void renderEmailSection(); });

// SPEC-108: the admin entry follows the signed-in account; the sign-up form asks for the mode.
// SPEC-147: a newly shown account starts from this device's last known zone for it.
onAuthView({
  appShown: ({ me } = {}) => { restoreAccountTimeZone(); void refreshAdminEntry(me); },
  registerShown: () => { void loadRegistrationMode(); },
});

// SPEC-135: Escape closes this dialog through the shared registry (app-lifecycle.js).
registerDialog('admin-modal', { close: closeAdminModal });

// SPEC-113: this feature's delegated UI actions; markup names them with data-click and the like.
registerUiActions({
  click: {
    'open-admin': () => openAdminModal(),
    'close-admin': () => closeAdminModal(),
    'create-invite': () => createInvite(),
    'revoke-invite': element => revokeInvite(Number(element.dataset.inviteId)),
    'delete-invite': element => deleteInvite(Number(element.dataset.inviteId), element.dataset.inviteActive === 'true'),
    'delete-inactive-invites': () => deleteInactiveInvites(),
    'admin-reset-password': () => adminResetPassword(),
    'delete-account': () => deleteAccount(),
    'logout-everywhere': () => logoutEverywhere(),
    'show-reset-form': () => showResetForm(),
    'send-reset-code': () => sendResetCode(),
    'send-email-code': () => sendEmailCode(),
    'confirm-email-code': () => confirmEmailCode(),
    'remove-email': () => removeEmail(),
    'change-password': () => changePassword(),
    'use-device-timezone': element => chooseDeviceTimeZone(element),
    'save-timezone': () => saveTimeZone(),
  },
  submit: {
    'reset-password': () => handleResetPassword(),
  },
});
