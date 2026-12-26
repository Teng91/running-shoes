// Authentication forms and account transitions; the session identity lives in app-session.js (SPEC-108).
let authOperation = null;

// SPEC-108: features register what happens around sign-in instead of auth calling them by name.
const authViewHooks = { sessionEnding: [], appShown: [], registerShown: [] };

// hooks: { sessionEnding() before a session ends, appShown(context) when the app view opens
// (context.me is the /auth/me answer when the opener already has it), registerShown() when
// the sign-up form opens }.
function onAuthView(hooks) {
  for (const [name, hook] of Object.entries(hooks)) authViewHooks[name].push(hook);
}

function runAuthViewHooks(name, context = {}) {
  authViewHooks[name].forEach(hook => hook(context));
}

// SPEC-135: text typed into a sign-in form postpones an automatic update (SPEC-059).
registerBusyCheck(() => {
  const auth = document.getElementById('auth-view');
  return Boolean(auth && !auth.hidden && [...auth.querySelectorAll('input')].some(input => input.value));
});

function setAuthControlsDisabled(disabled) {
  document.querySelectorAll('#auth-view button[type="submit"]').forEach(button => { button.disabled = disabled; });
}

function cancelAuthOperation() {
  const previous = authOperation;
  authOperation = null;
  previous?.controller.abort();
  setAuthControlsDisabled(false);
}

function beginAuthOperation() {
  if (authOperation) return null;
  const operation = { controller: new AbortController(), generation: captureAuthSession().generation };
  authOperation = operation;
  setAuthControlsDisabled(true);
  return operation;
}

function isCurrentAuthOperation(operation) {
  return authOperation === operation && operation.generation === captureAuthSession().generation && !operation.controller.signal.aborted;
}

function finishAuthOperation(operation) {
  if (authOperation !== operation) return;
  authOperation = null;
  setAuthControlsDisabled(false);
}

const AUTH_INPUT_IDS = [
  'login-username', 'login-password',
  'reg-username', 'reg-password', 'reg-password2', 'reg-invite',
  'reset-identifier', 'reset-code', 'reset-new-password', 'reset-new-password2',
  'account-old-password', 'account-new-password', 'account-new-password2',
  'delete-account-password',
];

function resetAuthInputs() {
  AUTH_INPUT_IDS.forEach(id => {
    const input = document.getElementById(id);
    if (input) input.value = '';
  });
}

function setAuth(token, username) {
  clearAuth();
  startAuthSession(token, username);
}

function clearAuth({ persist = true } = {}) {
  cancelAuthOperation();
  lastSessionRenewal = -Infinity;
  runAuthViewHooks('sessionEnding');
  endAuthSession(() => appFeatures.resetFeatureLifecycles(), { persist });
  resetAuthInputs();
}

// SPEC-143: another tab renewing the same account's token hands this tab the new one.
function adoptRenewedToken(token) {
  const session = captureAuthSession();
  return typeof token === 'string' && token !== session.token && startAuthSession(token, session.name, { renewal: true });
}

function reconcileStoredAuth() {
  const session = captureAuthSession();
  if (session.persisted === false || (appStorage.canReadStorage && !appStorage.canReadStorage())) return;
  const stored = appStorage.readStoredValue('token');
  if ((stored !== session.token && !adoptRenewedToken(stored))
      || appStorage.readStoredValue('username') !== session.name) {
    signOutWithNotice('其他分頁已變更登入狀態，請重新登入。', { persist: false });
  }
}

// SPEC-178: register synchronously (before app-dates.js and app.js) so bfcache restores
// invalidate a stale session before calendar/panel refreshes fire requests.
if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
  window.addEventListener('pageshow', event => {
    if (!event.persisted) return;
    reconcileStoredAuth();
    if (captureAuthSession().token) void renewSessionIfDue();
  });
}

function initializeAuthSync() {
  const invalidate = () => signOutWithNotice('其他分頁已變更登入狀態，請重新登入。', { persist: false });
  window.addEventListener('storage', event => {
    if (!appStorage.isLocalStorageEvent(event) || ![null, 'token', 'username'].includes(event.key)) return;
    if (event.key === 'token' && adoptRenewedToken(event.newValue)) return;
    if (event.key !== 'username' || event.newValue !== captureAuthSession().name) invalidate();
  });
  window.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') void renewSessionIfDue();
  });
  reconcileStoredAuth();
}

// SPEC-143: a token past half of its 7 days is renewed when the app is shown or comes back
// into view, at most once an hour; the server never extends a session past 30 days after
// the password was entered, so the token then simply expires.
const SESSION_RENEW_REMAINING_MS = 3.5 * 24 * 60 * 60 * 1000;
const SESSION_RENEW_INTERVAL_MS = 60 * 60 * 1000;
let lastSessionRenewal = -Infinity;

async function renewSessionIfDue(now = Date.now()) {
  const session = captureAuthSession();
  if (!session.token || session.expiresAt === null || session.expiresAt - now > SESSION_RENEW_REMAINING_MS) return false;
  if (now - lastSessionRenewal < SESSION_RENEW_INTERVAL_MS) return false;
  lastSessionRenewal = now;
  try {
    const body = await appApi.apiPost('/auth/refresh', {});
    return isCurrentAuthSession(session) && typeof body?.access_token === 'string'
      && startAuthSession(body.access_token, captureAuthSession().name, { renewal: true });
  } catch {
    // Offline or already expired: a 401 signs out through app-api.js; anything else retries later.
    return false;
  }
}

function showLoginView() {
  document.getElementById('auth-view').hidden = false;
  document.getElementById('app-view').hidden = true;
  showLoginForm();
  hideAppBoot();
}

function showAppView({ keepBoot = false, me = null } = {}) {
  document.getElementById('auth-view').hidden = true;
  document.getElementById('app-view').hidden = false;
  document.getElementById('user-label').textContent = captureAuthSession().name || '';
  runAuthViewHooks('appShown', { me });
  appShell.refreshPanels();
  void renewSessionIfDue();
  if (!keepBoot) hideAppBoot();
}

function resetAppLayout() {
  appShell.setMobileMenu(false);
  document.getElementById('mobile-page-label').textContent = '跑步日誌';
  document.getElementById('app-workspace').classList.remove('agent-mode');
  document.querySelectorAll('.tab').forEach(tab => {
    const active = tab.dataset.tab === 'runs';
    tab.classList.toggle('active', active);
    tab.setAttribute('aria-selected', String(active));
  });
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.toggle('active', p.dataset.panel === 'runs'));
}

function showLoginForm() {
  cancelAuthOperation();
  hideAppBoot();
  document.getElementById('login-form').hidden = false;
  document.getElementById('register-form').hidden = true;
  const resetForm = document.getElementById('reset-form');
  if (resetForm) resetForm.hidden = true;
  hideAuthError();
}
function showRegisterForm() {
  cancelAuthOperation();
  hideAppBoot();
  document.getElementById('login-form').hidden = true;
  document.getElementById('register-form').hidden = false;
  const resetForm = document.getElementById('reset-form');
  if (resetForm) resetForm.hidden = true;
  hideRegError();
  runAuthViewHooks('registerShown');
}

// SPEC-134: the entry points other features use to leave the app or return to sign-in with a
// notice, so none of them sequences clearAuth, showLoginView and showAuthError itself.
function signOutWithNotice(message, { persist = true } = {}) {
  clearAuth({ persist });
  showLoginView();
  showAuthError(message);
}

function showLoginNotice(message) {
  showLoginForm();
  showAuthError(message);
}

function showAuthError(msg) { const el = document.getElementById('auth-error'); el.textContent = msg; el.style.display = 'block'; }
function hideAuthError() { document.getElementById('auth-error').style.display = 'none'; }
function showRegError(msg) { const el = document.getElementById('reg-error'); el.textContent = msg; el.style.display = 'block'; }
function hideRegError() { document.getElementById('reg-error').style.display = 'none'; }

const ERROR_ZH = {
  'User not found': '帳號不存在', 'Incorrect password': '密碼不正確',
  'Username already registered': '帳號已被註冊',
  'Password must be at least 8 characters': '密碼至少 8 個字元',
  'Invalid invite code': '邀請碼無效、已過期或已用完', 'Registration is closed': '目前不開放註冊',
  'Admin only': '只有管理員可以使用', 'Invite not found': '找不到這組邀請碼',
  'Invite code must be 4-20 letters or digits': '自訂邀請碼需為 4～20 個英文字母或數字',
  'Invite code already exists': '這組邀請碼已經存在',
  'Incorrect or expired code': '驗證碼錯誤或已過期', 'Invalid email address': 'Email 格式不正確',
  'Email already in use': '這個 email 已經被其他帳號使用', 'Email is not configured': '目前沒有開啟 email 功能',
  'Shoe not found': '跑鞋不存在',
  // SPEC-085: admin rights follow the name, so an admin account stays until it leaves ADMIN_USERNAMES.
  'Admin accounts cannot be deleted': '管理員帳號不能刪除；要刪除請先把這個帳號從 ADMIN_USERNAMES 移除',
};
// SPEC-172: a 422 answers with a list of refused fields; name the limit each one broke.
const FIELD_LIMITS_ZH = {
  username: '帳號最多 50 個字元',
  password: '密碼最多 72 個位元組（約 24 個中文字）', old_password: '密碼最多 72 個位元組（約 24 個中文字）',
  new_password: '密碼最多 72 個位元組（約 24 個中文字）',
};
function refusedFieldsText(fields) {
  return [...new Set(fields.map(item => FIELD_LIMITS_ZH[item.loc?.at(-1)] || '輸入資料格式不正確'))].join('；');
}
function translateError(detail) { return Array.isArray(detail) ? refusedFieldsText(detail) : ERROR_ZH[detail] || detail; }

async function handleLogin() {
  if (authOperation) return;
  hideAuthError();
  const username = document.getElementById('login-username').value.trim();
  const password = document.getElementById('login-password').value;
  if (!username || !password) { showAuthError('請輸入帳號和密碼'); return; }
  const operation = beginAuthOperation();
  let authenticatedSession = null;
  showAppBoot('正在登入並載入資料…');
  try {
    const res = await appApi.authRequest(appApi.API_BASE + '/auth/login', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
      signal: operation.controller.signal,
    });
    if (!isCurrentAuthOperation(operation)) return;
    if (!res.ok) {
      let msg = '登入失敗';
      try { const err = await res.json(); msg = translateError(err.detail) || msg; } catch {}
      if (!isCurrentAuthOperation(operation)) return;
      if (res.status === 500) msg = '伺服器錯誤，請稍後再試';
      throw new Error(msg);
    }
    const data = await res.json();
    if (!isCurrentAuthOperation(operation)) return;
    setAuth(data.access_token, username);
    authenticatedSession = captureAuthSession();
    resetAuthInputs();
    resetAppLayout();
    showAppView({ keepBoot: true });
    await appShell.loadData();
    if (!isCurrentAuthSession(authenticatedSession)) return;
    hideAppBoot();
  } catch (e) {
    if (e.name === 'AbortError' || (authenticatedSession
      ? !isCurrentAuthSession(authenticatedSession) : !isCurrentAuthOperation(operation))) return;
    document.getElementById('login-password').value = '';
    hideAppBoot();
    showAuthError(e.message);
  } finally { finishAuthOperation(operation); }
}

async function handleRegister() {
  if (authOperation) return;
  hideRegError();
  const username = document.getElementById('reg-username').value.trim();
  const password = document.getElementById('reg-password').value;
  const password2 = document.getElementById('reg-password2').value;
  const inviteCode = document.getElementById('reg-invite')?.value.trim() || '';
  if (!username || !password) { showRegError('請輸入帳號和密碼'); return; }
  // SPEC-134: app-account.js marks the invite field required when the server is invite-only.
  const inviteRequired = document.getElementById('reg-invite-group')?.dataset?.required === 'true';
  if (inviteRequired && !inviteCode) { showRegError('請輸入邀請碼'); return; }
  if (password.length < 8) { showRegError('密碼至少 8 個字元'); return; }
  if (password !== password2) { showRegError('兩次密碼不一致'); return; }
  const operation = beginAuthOperation();
  let authenticatedSession = null, registered = false;
  showAppBoot('正在建立帳號並載入資料…');
  try {
    const regRes = await appApi.authRequest(appApi.API_BASE + '/auth/register', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password, invite_code: inviteCode }),
      signal: operation.controller.signal,
    });
    if (!isCurrentAuthOperation(operation)) return;
    if (!regRes.ok) {
      let msg = '註冊失敗';
      try { const err = await regRes.json(); msg = translateError(err.detail) || msg; } catch {}
      if (!isCurrentAuthOperation(operation)) return;
      if (regRes.status === 500) msg = '伺服器錯誤，請稍後再試';
      throw new Error(msg);
    }
    registered = true;
    const loginRes = await appApi.authRequest(appApi.API_BASE + '/auth/login', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
      signal: operation.controller.signal,
    });
    if (!isCurrentAuthOperation(operation)) return;
    if (!loginRes.ok) {
      showLoginNotice('註冊成功！請登入'); return;
    }
    const data = await loginRes.json();
    if (!isCurrentAuthOperation(operation)) return;
    setAuth(data.access_token, username);
    authenticatedSession = captureAuthSession();
    resetAuthInputs();
    resetAppLayout();
    showAppView({ keepBoot: true });
    await appShell.loadData();
    if (!isCurrentAuthSession(authenticatedSession)) return;
    hideAppBoot();
  } catch (e) {
    if (e.name === 'AbortError' || (authenticatedSession
      ? !isCurrentAuthSession(authenticatedSession) : !isCurrentAuthOperation(operation))) return;
    hideAppBoot();
    // The account exists by now, so sending the sign-up again would only be refused.
    if (registered && !authenticatedSession) showLoginNotice('註冊成功！請登入');
    else showRegError(e.message);
  } finally { finishAuthOperation(operation); }
}

function handleLogout() { clearAuth(); showLoginView(); }

// SPEC-108: a 401 from the server (dispatched by app-api.js) signs out here.
window.addEventListener('auth-session-expired', () => { clearAuth(); showLoginView(); });

// SPEC-113: this feature's delegated UI actions; markup names them with data-click and the like.
registerUiActions({
  click: {
    'show-login-form': () => showLoginForm(),
    'show-register-form': () => showRegisterForm(),
    logout: () => handleLogout(),
  },
  submit: {
    login: () => handleLogin(),
    register: () => handleRegister(),
  },
});
