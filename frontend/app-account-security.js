async function deleteAccount() {
  const operations = appAccount.operations();
  if (operations.busy('delete-account')) return;
  const input = document.getElementById('delete-account-password');
  const status = document.getElementById('delete-account-status');
  if (!input.value) { status.textContent = '請輸入密碼。'; return; }
  const session = appSession.captureAuthSession();
  if (!confirm(`確定要永久刪除帳號「${session.name}」和所有資料嗎？這個動作無法復原。`)) return;
  const operation = operations.begin('delete-account');
  status.textContent = '刪除中…';
  try {
    await appApi.apiPost('/auth/delete-account', { password: input.value });
  } catch (error) {
    if (error.name === 'AbortError' || !operations.owns('delete-account', operation)) return;
    status.textContent = '刪除失敗：' + appAuth.translateError(error.message);
    return;
  } finally {
    operations.finish('delete-account', operation);
  }
  if (!appSession.isCurrentAuthSession(session)) return;
  input.value = '';
  status.textContent = '';
  // The server data is gone; drop this device's drafts and queue for the account too.
  let notice = '帳號已刪除。';
  try { await appWorkspace.forgetLocalWorkspace(); }
  catch { notice = '帳號已刪除，但這台裝置的草稿與待送跑步沒有清除成功；請清除瀏覽器裡這個網站的資料。'; }
  if (!appSession.isCurrentAuthSession(session)) return;
  appFeatures.closeDialog('workspace-modal');
  appAuth.signOutWithNotice(notice);
}

// SPEC-088: end every session of the account without changing the password.
async function logoutEverywhere() {
  // SPEC-092: a second click while the first request runs would fail with the revoked token.
  const operations = appAccount.operations();
  if (operations.busy('logout-everywhere')) return;
  const status = document.getElementById('logout-all-status');
  if (!confirm('確定要登出所有裝置嗎？這一台也會被登出。')) return;
  const session = appSession.captureAuthSession();
  const operation = operations.begin('logout-everywhere');
  status.textContent = '登出中…';
  try {
    await appApi.apiPost('/auth/logout-all', {});
  } catch (error) {
    if (error.name === 'AbortError' || !operations.owns('logout-everywhere', operation)) return;
    status.textContent = '登出失敗：' + appAuth.translateError(error.message);
    return;
  } finally {
    operations.finish('logout-everywhere', operation);
  }
  if (!appSession.isCurrentAuthSession(session)) return;
  status.textContent = '';
  appFeatures.closeDialog('workspace-modal');
  appAuth.signOutWithNotice('已登出所有裝置，請重新登入。');
}

// ===== SPEC-079: email binding and forgot password =====

async function publicPost(path, body, { signal } = {}) {
  const response = await appApi.authRequest(appApi.API_BASE + path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal,
  });
  let data = {};
  try { data = await response.json(); } catch {}
  if (!response.ok) {
    throw new Error(appAuth.translateError(data.detail) || `請求失敗（HTTP ${response.status}）`);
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
  appAuth.cancelAuthOperation();
  cancelResetPassword();
  for (const id of ['login-form', 'register-form']) document.getElementById(id).hidden = true;
  document.getElementById('reset-form').hidden = false;
  document.getElementById('reset-error').style.display = 'none';
  const sent = document.getElementById('reset-sent');
  sent.textContent = '';
  const login = document.getElementById('login-username').value.trim();
  if (login && !document.getElementById('reset-identifier').value) document.getElementById('reset-identifier').value = login;
  const modeRequestId = appAccount.registrationModeRequestId + 1;
  await appAccount.loadRegistrationMode();
  if (modeRequestId !== appAccount.registrationModeRequestId) return;
  if (!document.getElementById('reset-form').hidden && !appAccount.mailEnabled) {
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
  if (document.getElementById('reset-form').hidden || appSession.captureAuthSession().token) return;
  for (const id of ['reset-code', 'reset-new-password', 'reset-new-password2']) document.getElementById(id).value = '';
  appAuth.showLoginNotice('密碼已重設，請用新密碼登入');
}

const emailRequests = appRequests.create();
// SPEC-161: a typed address, a code and the statuses (which can name the address) belong to this
// account; the next account's settings start empty and ask the server for its own email.
appFeatures.registerFeatureReset('account-settings', () => {
  emailRequests.invalidate();
  cancelResetPassword();
  for (const id of ['email-address', 'email-code']) document.getElementById(id).value = '';
  for (const id of ['email-status', 'email-current', 'password-status', 'logout-all-status', 'delete-account-status']) {
    document.getElementById(id).textContent = '';
  }
  document.getElementById('email-remove').hidden = true;
});

async function renderEmailSection() {
  const section = document.getElementById('email-section');
  if (!section) return;
  const requestId = emailRequests.begin();
  const session = appSession.captureAuthSession();
  let options = null, me = null;
  try {
    const response = await appApi.authRequest(appApi.API_BASE + '/auth/registration', { method: 'GET' });
    options = response.ok ? await response.json() : null;
    if (!emailRequests.owns(requestId) || !appSession.isCurrentAuthSession(session)) return;
    me = await appApi.apiGet('/auth/me');
  } catch { options = null; }
  if (!emailRequests.owns(requestId) || !appSession.isCurrentAuthSession(session)) return;
  section.hidden = !options?.mail_enabled;
  showBoundEmail(me?.email || null);
  // SPEC-147: another device may have changed the zone since this one last asked.
  if (me?.timezone && me.timezone !== appAccount.timeZone) {
    appAccount.applyAccountTimeZone(me.timezone);
    appAccount.renderTimeZoneSection();
  }
}

function showBoundEmail(email) {
  document.getElementById('email-current').textContent = email
    ? `目前綁定：${email}` : '還沒有綁定 email。';
  document.getElementById('email-remove').hidden = !email;
}

async function sendEmailCode() {
  const operations = appAccount.operations();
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
    status.textContent = '寄送失敗：' + appAuth.translateError(error.message);
  } finally {
    operations.finish('send-email-code', operation);
  }
}

async function confirmEmailCode() {
  const operations = appAccount.operations();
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
    status.textContent = '綁定失敗：' + appAuth.translateError(error.message);
  } finally {
    operations.finish('confirm-email-code', operation);
  }
}

async function removeEmail() {
  const operations = appAccount.operations();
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
    status.textContent = '移除失敗：' + appAuth.translateError(error.message);
  } finally {
    operations.finish('remove-email', operation);
  }
}

// SPEC-080: changing a known password lives in the signed-in app, not on the login page.
async function changePassword() {
  const operations = appAccount.operations();
  if (operations.busy('change-password')) return;
  const status = document.getElementById('password-status');
  const ids = ['account-old-password', 'account-new-password', 'account-new-password2'];
  const [oldPassword, password, password2] = ids.map(id => document.getElementById(id).value);
  if (!oldPassword) { status.textContent = '請輸入目前密碼。'; return; }
  if (password.length < 8) { status.textContent = '新密碼至少 8 個字元。'; return; }
  if (password !== password2) { status.textContent = '兩次新密碼不一致。'; return; }
  // Public request: a mistyped current password (401) must not look like an expired session.
  const session = appSession.captureAuthSession();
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
  if (!appSession.isCurrentAuthSession(session)) return;
  for (const id of ids) document.getElementById(id).value = '';
  status.textContent = '';
  appFeatures.closeDialog('workspace-modal');
  appAuth.signOutWithNotice('密碼已更改，請用新密碼重新登入');
}


appWorkspace.onWorkspaceModalOpen(() => { void renderEmailSection(); });
appFeatures.registerUiActions({
  click: {
    'delete-account': () => deleteAccount(),
    'logout-everywhere': () => logoutEverywhere(),
    'show-reset-form': () => showResetForm(),
    'send-reset-code': () => sendResetCode(),
    'send-email-code': () => sendEmailCode(),
    'confirm-email-code': () => confirmEmailCode(),
    'remove-email': () => removeEmail(),
    'change-password': () => changePassword(),
  },
  submit: { 'reset-password': () => handleResetPassword() },
});
