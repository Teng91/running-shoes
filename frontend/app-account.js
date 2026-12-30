// SPEC-075: invite-only sign-up, the admin's invite and password help, and account deletion.

// SPEC-079: whether the server can email codes (forgot password, email binding).
let mailEnabled = false;
// SPEC-075: 'invite', 'open' or 'closed'; null until the server answers. SPEC-134: owned here;
// sign-up reads only the invite group's data-required.
let registrationMode = null;
const registrationModeRequests = appRequests.create();
// SPEC-178, SPEC-181: one request at a time per account action; signing out drops them all.
function accountOperations() {
  return appForms.getFormOperations('account');
}

async function loadRegistrationMode() {
  const requestId = registrationModeRequests.begin();
  const group = document.getElementById('reg-invite-group');
  const note = document.getElementById('reg-mode-note');
  const submit = document.querySelector('#register-form button[type="submit"]');
  try {
    const response = await appApi.authRequest(appApi.API_BASE + '/auth/registration', { method: 'GET' });
    if (!registrationModeRequests.owns(requestId)) return;
    if (!response.ok) throw new Error('registration mode unavailable');
    const options = await response.json();
    if (!registrationModeRequests.owns(requestId)) return;
    registrationMode = options.mode;
    mailEnabled = options.mail_enabled === true;
  } catch {
    if (!registrationModeRequests.owns(requestId)) return;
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
  const account = appSession.captureAuthSession().account;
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
    status.textContent = '儲存失敗：' + appAuth.translateError(error.message);
  } finally {
    operations.finish('save-timezone', operation);
  }
}

// The last zone this device knew for the stored session, before any request (SPEC-147).
// Signing out only forgets it: announcing now would redraw panels while the session ends,
// and the next account's appShown hook announces its own zone first.
restoreAccountTimeZone();
appFeatures.registerFeatureReset('account-timezone', () => { accountTimeZone = null; timeZoneOptions = null; });


// Public feature API. Other scripts use appAccount instead of reaching into this module.
const appAccount = Object.freeze({
  operations: accountOperations,
  loadRegistrationMode,
  applyAccountTimeZone,
  restoreAccountTimeZone,
  renderTimeZoneSection,
  get mailEnabled() { return mailEnabled; },
  get registrationModeRequestId() { return registrationModeRequests.current(); },
  get timeZone() { return accountTimeZone; },
});

appWorkspace.onWorkspaceModalOpen(() => renderTimeZoneSection());
appAuth.onAuthView({
  appShown: () => restoreAccountTimeZone(),
  registerShown: () => { void loadRegistrationMode(); },
});

appFeatures.registerUiActions({
  click: {
    'use-device-timezone': element => chooseDeviceTimeZone(element),
    'save-timezone': () => saveTimeZone(),
  },
});
