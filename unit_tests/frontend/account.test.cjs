// SPEC-075: invite-only sign-up, admin invites/password help and account deletion.
const nodeVm = require('node:vm');
const { installNamespaces, runContext, test, assert, vm, extract, htmlSource, readText, source, authOperationContext, sharedRequestHelpers } = require('./helpers.cjs');
const createPage = globals => installNamespaces(nodeVm.createContext(globals));

function nodes() {
  return new Proxy({}, { get: (target, id) => target[id] ||= { id, value: '', textContent: '', innerHTML: '', hidden: false, style: {}, dataset: {},
    classList: { names: new Set(), add(name) { this.names.add(name); }, remove(name) { this.names.delete(name); } } } });
}

function accountContext(elements, globals = {}) {
  const submit = { disabled: false };
  const context = runContext({
    document: { getElementById: id => elements[id], querySelector: () => submit },
    API_BASE: '/api', translateError: value => value, esc: text => String(text).replace(/[&<>"]/g, c => `&#${c.charCodeAt(0)};`),
    confirm: () => true, currentUser: 'Demo',
    authRequest: (url, options) => context.fetch(url, options),
    ...globals,
  });
  vm.runInContext(`let registrationMode = null;\nlet registrationModeRequests = appRequests.create();\n${extract('accountOperations')}\nlet mailEnabled = false;\nlet adminRequests = appRequests.create();\nlet invitesRequests = appRequests.create();\n${['loadRegistrationMode', 'refreshAdminEntry', 'openAdminModal', 'closeAdminModal', 'inviteStatus', 'formatInviteExpiry',
    'loadInvites', 'createInvite', 'changeInvites', 'revokeInvite', 'deleteInvite', 'deleteInactiveInvites', 'adminResetPassword', 'deleteAccount', 'logoutEverywhere'].map(extract).join('\n')}`, context);
  return { context, submit };
}

test('SPEC-075 the sign-up form asks for an invite only when the server requires one', async () => {
  for (const [mode, inviteHidden, closed] of [['invite', false, false], ['open', true, false], ['closed', true, true]]) {
    const elements = nodes();
    const { context, submit } = accountContext(elements, { fetch: async () => ({ ok: true, json: async () => ({ mode }) }) });
    await context.loadRegistrationMode();
    assert.equal(elements['reg-invite-group'].hidden, inviteHidden, mode);
    assert.equal(elements['reg-invite-group'].dataset.required, String(mode === 'invite'), `SPEC-134 ${mode}`);
    assert.equal(submit.disabled, closed, mode);
    assert.equal(elements['reg-mode-note'].hidden, !closed, mode);
  }
  const elements = nodes();
  const { context } = accountContext(elements, { fetch: async () => { throw new TypeError('offline'); } });
  await context.loadRegistrationMode();
  assert.equal(elements['reg-invite-group'].hidden, false, 'offline keeps the invite field');
  assert.equal(elements['reg-invite-group'].dataset.required, 'false', 'offline keeps the field optional');
  assert.match(htmlSource, /id="reg-invite"/);
  assert.doesNotMatch(htmlSource, /placeholder="例如 [A-Z0-9]{4}-/, 'SPEC-076 the sign-up form shows no code that looks real');
  assert.equal((htmlSource.match(/<details class="auth-privacy">/g) || []).length, 2, 'login and sign-up show the privacy notice');
});

test('SPEC-075 registration sends the invite code and requires it in invite mode', async () => {
  const { context, elements, state } = authOperationContext();
  // SPEC-134: sign-up reads only the group's data-required that app-account.js sets.
  elements['reg-invite-group'].dataset = { required: 'true' };
  elements['reg-username'].value = 'Friend';
  elements['reg-password'].value = elements['reg-password2'].value = 'password';
  const bodies = [];
  context.fetch = async (_, options) => { bodies.push(JSON.parse(options.body)); return { ok: false, status: 400, json: async () => ({ detail: 'Invalid invite code' }) }; };
  await context.handleRegister();
  assert.deepEqual(bodies, [], 'an empty code is caught before the request');
  assert.equal(state.writes.at(-1), '請輸入邀請碼');
  elements['reg-invite'].value = ' k7qm-3xpa ';
  await context.handleRegister();
  assert.equal(bodies[0].invite_code, 'k7qm-3xpa');
});

test('SPEC-075 only admins see the invite panel; codes are escaped and spent ones cannot be revoked', async () => {
  const member = nodes();
  const asMember = accountContext(member, { apiGet: async () => ({ is_admin: false }) }).context;
  member['admin-entry'].hidden = false;
  await asMember.refreshAdminEntry();
  assert.equal(member['admin-entry'].hidden, true, 'SPEC-077 members never see the admin entry');

  const admin = nodes();
  const invites = [
    { id: 2, note: '<b>給跑友</b>', max_uses: 1, used_count: 0, expires_at: '2026-12-02T00:00:00Z', revoked: false, active: true },
    { id: 1, note: '', max_uses: 1, used_count: 1, expires_at: '2026-12-01T00:00:00Z', revoked: false, active: false },
  ];
  const posts = [];
  const { context } = accountContext(admin, {
    apiGet: async url => (url === '/auth/me' ? { is_admin: true } : invites),
    apiPost: async (url, body) => { posts.push([url, body]); return url === '/admin/invites'
      ? { code: 'K7QM-3XPA', max_uses: 2, expires_at: '2026-12-02T00:00:00Z' }
      : { username: 'Friend', temporary_password: 'temp-pass-123' }; },
  });
  admin['admin-entry'].hidden = true;
  await context.refreshAdminEntry();
  assert.equal(admin['admin-entry'].hidden, false, 'SPEC-077 the sidebar shows the admin entry');
  context.openAdminModal();
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(admin['admin-modal'].classList.names.has('active'));
  const html = admin['invite-list'].innerHTML;
  assert.doesNotMatch(html, /<b>/, 'notes are escaped');
  assert.equal((html.match(/data-click="revoke-invite"/g) || []).length, 1, 'only active invites can be revoked');
  assert.match(html, /已用完/);

  admin['invite-uses'].value = '99'; admin['invite-days'].value = '';
  await context.createInvite();
  assert.equal(JSON.stringify(posts[0]), JSON.stringify(['/admin/invites', { code: '', note: '', max_uses: 20, days: 14 }]));
  admin['invite-code'].value = ' RUNNER24 ';
  await context.createInvite();
  assert.equal(JSON.parse(JSON.stringify(posts[1]))[1].code, 'RUNNER24', 'SPEC-076 custom codes are sent trimmed');
  assert.equal(admin['invite-code'].value, '', 'the custom code field is cleared after use');
  posts.splice(1, 1);
  assert.match(admin['invite-result'].textContent, /K7QM-3XPA.*只顯示這一次/);

  admin['reset-username'].value = ' Friend ';
  await context.adminResetPassword();
  assert.equal(JSON.stringify(posts[1]), JSON.stringify(['/admin/reset-password', { username: 'Friend' }]));
  assert.match(admin['reset-result'].textContent, /temp-pass-123/);
  context.closeAdminModal();
  assert.ok(!admin['admin-modal'].classList.names.has('active'));
  assert.equal(admin['reset-result'].textContent + admin['invite-result'].textContent, '', 'one-time secrets are cleared on close');
  assert.match(htmlSource, /id="admin-entry" data-click="open-admin" hidden>邀請碼管理</);
});

test('SPEC-075 deleting the account needs the password and signs out only after the server confirms', async () => {
  const elements = nodes();
  const calls = [];
  let fail = true;
  const { context } = accountContext(elements, {
    apiPost: async (url, body) => { calls.push([url, body]); if (fail) throw new Error('Incorrect password'); return { ok: true }; },
    // SPEC-156: the workspace drops its own copy of the account.
    forgetLocalWorkspace: async () => calls.push('clear'),
    closeDialog: id => calls.push(`close ${id}`), signOutWithNotice: text => calls.push('logout', 'login', text),
  });
  await context.deleteAccount();
  assert.deepEqual(calls, [], 'no password, no request');
  elements['delete-account-password'].value = 'wrong';
  await context.deleteAccount();
  assert.equal(elements['delete-account-status'].textContent, '刪除失敗：Incorrect password');
  assert.ok(!calls.includes('logout'), 'a wrong password keeps the session');
  fail = false;
  elements['delete-account-password'].value = 'pass1234';
  await context.deleteAccount();
  assert.deepEqual(calls.slice(-5), ['clear', 'close workspace-modal', 'logout', 'login', '帳號已刪除。']);
  assert.equal(elements['delete-account-password'].value, '');
});

test('SPEC-085 an admin who tries to delete the account is told why and stays signed in', async () => {
  const translations = runContext({});
  vm.runInContext(`${source.slice(source.indexOf('const ERROR_ZH = {'), source.indexOf('\n};', source.indexOf('const ERROR_ZH = {')) + 3)}\n${extract('translateError')}`, translations);
  const elements = nodes();
  const calls = [];
  const { context } = accountContext(elements, {
    translateError: translations.translateError,
    apiPost: async () => { throw new Error('Admin accounts cannot be deleted'); },
    signOutWithNotice: () => calls.push('logout'),
  });
  elements['delete-account-password'].value = 'pass1234';
  await context.deleteAccount();
  assert.equal(elements['delete-account-status'].textContent, '刪除失敗：管理員帳號不能刪除；要刪除請先把這個帳號從 ADMIN_USERNAMES 移除');
  assert.deepEqual(calls, [], 'the refusal keeps the session');
});

test('SPEC-088 logging out everywhere asks first and signs this device out only after the server confirms', async () => {
  const elements = nodes();
  const calls = [];
  let answer = false, fail = true;
  const { context } = accountContext(elements, {
    confirm: () => answer,
    apiPost: async (url, body) => { calls.push([url, body]); if (fail) throw new Error('synthetic offline'); return { ok: true }; },
    closeDialog: id => calls.push(`close ${id}`), signOutWithNotice: text => calls.push('logout', 'login', text),
  });
  await context.logoutEverywhere();
  assert.deepEqual(calls, [], 'cancelling sends nothing');
  answer = true;
  await context.logoutEverywhere();
  assert.equal(elements['logout-all-status'].textContent, '登出失敗：synthetic offline');
  assert.ok(!calls.includes('logout'), 'a failed request keeps the session');
  fail = false;
  await context.logoutEverywhere();
  assert.deepEqual(JSON.parse(JSON.stringify(calls.at(-5))), ['/auth/logout-all', {}]);
  assert.deepEqual(calls.slice(-4), ['close workspace-modal', 'logout', 'login', '已登出所有裝置，請重新登入。']);
  assert.match(htmlSource, /data-click="logout-everywhere"/);
});

test('SPEC-092 a second click while logging out everywhere sends nothing', async () => {
  const elements = nodes();
  let posts = 0, confirms = 0, release;
  const { context } = accountContext(elements, {
    confirm: () => { confirms++; return true; },
    apiPost: () => { posts++; return new Promise(resolve => { release = resolve; }); },
    closeDialog() {}, signOutWithNotice() {},
  });
  const first = context.logoutEverywhere();
  await context.logoutEverywhere();
  assert.equal(posts, 1); assert.equal(confirms, 1, 'the second click does not ask again');
  release({ ok: true }); await first;
  await Promise.resolve();
  void context.logoutEverywhere();
  assert.equal(posts, 2, 'the finished request no longer blocks the button');
});

test('SPEC-166 admins can delete individual invites or clear inactive ones with confirmation', async () => {
  const admin = nodes();
  let listed = [
    { id: 3, note: 'active', max_uses: 2, used_count: 0, expires_at: '2026-12-30T00:00:00Z', revoked: false, active: true },
    { id: 2, note: 'revoked', max_uses: 2, used_count: 0, expires_at: '2026-12-30T00:00:00Z', revoked: true, active: false },
    { id: 1, note: 'spent', max_uses: 1, used_count: 1, expires_at: '2026-12-30T00:00:00Z', revoked: false, active: false },
  ];
  const prompts = [];
  const posts = [];
  let allowConfirm = false;
  let failError = null;
  let reloads = 0;
  const { context } = accountContext(admin, {
    confirm: message => { prompts.push(message); return allowConfirm; },
    translateError: value => (value === 'Invite not found' ? '找不到這組邀請碼' : value),
    apiGet: async () => { reloads++; return listed; },
    apiPost: async (url, body) => {
      posts.push([url, body]);
      if (failError) throw new Error(failError);
      return { deleted: 1 };
    },
  });

  await context.loadInvites();
  const mixedHtml = admin['invite-list'].innerHTML;
  assert.equal((mixedHtml.match(/data-click="delete-invite"/g) || []).length, 3, 'every row shows delete');
  assert.equal((mixedHtml.match(/data-click="revoke-invite"/g) || []).length, 1, 'active row keeps revoke');
  assert.match(mixedHtml, /data-click="delete-invite" data-invite-id="3" data-invite-active="true"/);
  assert.match(mixedHtml, /data-click="delete-invite" data-invite-id="2" data-invite-active="false"/);
  assert.match(mixedHtml, /data-click="delete-inactive-invites">清除失效邀請碼（2）</);

  await context.deleteInvite(3, true);
  await context.deleteInvite(2, false);
  await context.deleteInactiveInvites();
  assert.deepEqual(posts, [], 'cancelling confirmation sends no request');
  assert.equal(prompts[0], '這組邀請碼目前還能使用，刪除後立刻失效且無法復原。已用它註冊的帳號不受影響。');
  assert.equal(prompts[1], '刪除後無法復原，已用它註冊的帳號不受影響。');
  assert.equal(prompts[2], '刪除後無法復原，已用它註冊的帳號不受影響。');

  allowConfirm = true;
  await context.deleteInvite(3, true);
  await context.deleteInactiveInvites();
  assert.deepEqual(JSON.parse(JSON.stringify(posts)), [
    ['/admin/invites/3/delete', {}],
    ['/admin/invites/delete-inactive', {}],
  ]);
  assert.equal(reloads, 3, 'successful deletes reload the list');

  failError = 'Invite not found';
  await context.deleteInvite(999, false);
  assert.equal(admin['invite-result'].textContent, '刪除失敗：找不到這組邀請碼');

  failError = 'Admin only';
  await context.deleteInactiveInvites();
  assert.equal(admin['invite-result'].textContent, '刪除失敗：Admin only');

  listed = [listed[0]];
  await context.loadInvites();
  assert.doesNotMatch(admin['invite-list'].innerHTML, /data-click="delete-inactive-invites"/, 'bulk button hides when no inactive invites exist');
  assert.match(source, /'delete-invite':/);
  assert.match(source, /'delete-inactive-invites':/);
});

test('SPEC-172 a device copy that could not be wiped is reported after the account is deleted', async () => {
  const elements = nodes(), notices = [];
  const { context } = accountContext(elements, {
    apiPost: async () => ({ ok: true }), closeDialog() {}, signOutWithNotice: text => notices.push(text),
    forgetLocalWorkspace: async () => { throw new Error('IndexedDB closed'); },
  });
  elements['delete-account-password'].value = 'pass1234';
  await context.deleteAccount();
  assert.match(notices[0], /^帳號已刪除，但這台裝置的草稿與待送跑步沒有清除成功/);
  assert.equal(notices.length, 1, 'the session still ends');
});

test('SPEC-147 invite expiry dates follow the account time zone across UTC day boundaries', async () => {
  const admin = nodes();
  // 2027-01-07T23:30:00Z is 2027-01-08 07:30 in Asia/Taipei and 2027-01-07 in UTC / Pacific/Honolulu.
  // 2027-01-08T02:00:00Z is 2027-01-08 10:00 in Asia/Taipei and 2027-01-07 16:00 in Pacific/Honolulu.
  const listed = [
    { id: 2, note: 'early-tw', max_uses: 1, used_count: 0, expires_at: '2027-01-07T23:30:00Z', revoked: false, active: true },
    { id: 1, note: 'late-hnl', max_uses: 1, used_count: 0, expires_at: '2027-01-08T02:00:00Z', revoked: false, active: true },
  ];
  const { context } = accountContext(admin, {
    apiGet: async () => listed,
    apiPost: async () => ({ code: 'TW08-1234', max_uses: 1, expires_at: '2027-01-07T23:30:00Z' }),
  });

  // Default account time zone is Asia/Taipei (UTC+8).
  await context.loadInvites();
  assert.match(admin['invite-list'].innerHTML, /<td>early-tw<\/td>[\s\S]*?<td>2027-01-08<\/td>/, 'Taipei shows 2027-01-08 for 23:30Z');
  assert.match(admin['invite-list'].innerHTML, /<td>late-hnl<\/td>[\s\S]*?<td>2027-01-08<\/td>/);
  await context.createInvite();
  assert.match(admin['invite-result'].textContent, /2027-01-08 到期/, 'created invite uses account time zone');

  // Switching to Pacific/Honolulu (UTC-10) shifts both UTC instants to 2027-01-07.
  context.useCalendarTimeZone('Pacific/Honolulu');
  await context.loadInvites();
  assert.match(admin['invite-list'].innerHTML, /<td>early-tw<\/td>[\s\S]*?<td>2027-01-07<\/td>/);
  assert.match(admin['invite-list'].innerHTML, /<td>late-hnl<\/td>[\s\S]*?<td>2027-01-07<\/td>/, 'Honolulu shows 2027-01-07 for 02:00Z');
  await context.createInvite();
  assert.match(admin['invite-result'].textContent, /2027-01-07 到期/);
});

function deferred() {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

function accountSessionHarness() {
  const elements = new Proxy({}, {
    get: (target, id) => target[id] ||= {
      id, value: '', textContent: '', innerHTML: '', hidden: false, style: {}, dataset: {},
      classList: { names: new Set(), add(name) { this.names.add(name); }, remove(name) { this.names.delete(name); } },
      replaceChildren() { this.innerHTML = ''; this.textContent = ''; },
      checkValidity: () => true,
    },
  });
  const stored = new Map();
  const resets = new Map();
  const calls = [];
  const pending = [];
  const nextGate = (method, url) => {
    const gate = deferred();
    pending.push({ method, url, gate });
    return gate.promise;
  };
  const makeToken = (sub, aid) => `h.${Buffer.from(JSON.stringify({ sub, aid, exp: 4102444800 })).toString('base64url')}.s`;
  const context = createPage({
    window: new EventTarget(), CustomEvent, DOMException, atob, TextDecoder, Uint8Array, console,
    document: { getElementById: id => elements[id], querySelector: () => ({ disabled: false }) },
    localStorage: {
      getItem: key => (stored.has(key) ? stored.get(key) : null),
      setItem: (key, value) => stored.set(key, String(value)),
      removeItem: key => stored.delete(key),
    },
    confirm: () => true,
    translateError: value => value,
    registerFeatureReset: (name, fn) => resets.set(name, fn),
    onWorkspaceModalOpen() {}, onAuthView() {}, registerDialog() {}, registerUiActions() {},
    closeDialog: id => calls.push(`close:${id}`),
    signOutWithNotice: text => calls.push(`signout:${text}`),
    forgetLocalWorkspace: async () => calls.push('forget'),
    fetch: (url, options) => nextGate(options?.method || 'GET', url),
    appApi: {
      API_BASE: '/api',
      apiGet: url => nextGate('GET', url),
      apiPost: url => nextGate('POST', url),
      apiPut: url => nextGate('PUT', url),
      apiDelete: url => nextGate('DELETE', url),
    },
  });
  context.appForms = sharedRequestHelpers(context);
  for (const file of ['app-state.js', 'app-session.js', 'app-account.js', 'app-admin.js', 'app-account-security.js']) {
    nodeVm.runInContext(readText('frontend/' + file), context, { filename: file });
  }
  const signIn = (name, aid) => context.startAuthSession(makeToken(name, aid), name);
  const signOutAndSwitch = (nextName, nextAid) => {
    context.endAuthSession(() => resets.forEach(fn => fn()));
    signIn(nextName, nextAid);
  };
  return { context, elements, calls, pending, signIn, signOutAndSwitch };
}

test('SPEC-161 late account and admin errors or responses after sign-out never write into the next account', async () => {
  const abort = () => new DOMException('登入工作階段已變更', 'AbortError');
  const h = accountSessionHarness();
  h.signIn('alice', 'aid-alice');

  // 1. Account settings actions: late AbortError after sign-out leaves every status blank.
  h.elements['email-address'].value = 'alice@example.com';
  const sendErr = h.context.sendEmailCode();
  h.elements['email-code'].value = '123456';
  const confirmErr = h.context.confirmEmailCode();
  const removeErr = h.context.removeEmail();
  h.elements['delete-account-password'].value = 'secret12';
  const deleteErr = h.context.deleteAccount();
  const logoutErr = h.context.logoutEverywhere();
  h.elements['account-old-password'].value = 'secret12';
  h.elements['account-new-password'].value = h.elements['account-new-password2'].value = 'newpass12';
  const passwordErr = h.context.changePassword();

  // Admin modal actions: late AbortError after sign-out leaves invite list/results blank and skips reloads.
  const loadErr = h.context.loadInvites();
  const createErr = h.context.createInvite();
  const revokeErr = h.context.revokeInvite(11);
  const deleteInviteErr = h.context.deleteInvite(12, true);
  const deleteInactiveErr = h.context.deleteInactiveInvites();
  h.elements['reset-username'].value = 'friend';
  const resetErr = h.context.adminResetPassword();

  const beforeSwitch = h.pending.splice(0);
  h.signOutAndSwitch('bob', 'aid-bob');
  for (const { gate } of beforeSwitch) gate.reject(abort());
  await Promise.all([sendErr, confirmErr, removeErr, deleteErr, logoutErr, passwordErr,
    loadErr, createErr, revokeErr, deleteInviteErr, deleteInactiveErr, resetErr]);

  for (const id of ['email-status', 'delete-account-status', 'logout-all-status', 'password-status', 'invite-result', 'reset-result']) {
    assert.equal(h.elements[id].textContent, '', `${id} stays blank after stale error`);
  }
  assert.equal(h.elements['invite-list'].textContent, '', 'invite-list stays blank after stale error');
  assert.equal(h.elements['invite-list'].innerHTML, '', 'invite-list HTML stays empty after stale error');
  assert.deepEqual(h.pending, [], 'stale admin failures do not trigger loadInvites() for the next account');

  // 2. Late successful responses after sign-out neither leak data nor reload invites / sign out the next account.
  h.elements['email-address'].value = 'bob@example.com';
  const sendOk = h.context.sendEmailCode();
  h.elements['email-code'].value = '654321';
  const confirmOk = h.context.confirmEmailCode();
  const removeOk = h.context.removeEmail();
  h.elements['delete-account-password'].value = 'secret12';
  const deleteOk = h.context.deleteAccount();
  const logoutOk = h.context.logoutEverywhere();
  h.elements['account-old-password'].value = 'secret12';
  h.elements['account-new-password'].value = h.elements['account-new-password2'].value = 'newpass12';
  const passwordOk = h.context.changePassword();
  const loadOk = h.context.loadInvites();
  const createOk = h.context.createInvite();
  const revokeOk = h.context.revokeInvite(21);
  const deleteInviteOk = h.context.deleteInvite(22, false);
  const deleteInactiveOk = h.context.deleteInactiveInvites();
  h.elements['reset-username'].value = 'other';
  const resetOk = h.context.adminResetPassword();

  const successGates = h.pending.splice(0);
  h.signOutAndSwitch('carol', 'aid-carol');
  const payloads = [
    { ok: true }, { email: 'bob@example.com' }, { ok: true }, { ok: true }, { ok: true },
    { ok: true, json: async () => ({ ok: true }) },
    [{ id: 9, note: 'bob-invite', max_uses: 1, used_count: 0, expires_at: '2027-01-07T23:30:00Z', revoked: false, active: true }],
    { code: 'SECRET-CODE', max_uses: 1, expires_at: '2027-01-07T23:30:00Z' },
    { ok: true }, { deleted: 1 }, { deleted: 1 },
    { username: 'other', temporary_password: 'temp-password' },
  ];
  successGates.forEach(({ gate }, index) => gate.resolve(payloads[index]));
  await Promise.all([sendOk, confirmOk, removeOk, deleteOk, logoutOk, passwordOk,
    loadOk, createOk, revokeOk, deleteInviteOk, deleteInactiveOk, resetOk]);

  for (const id of ['email-status', 'email-current', 'delete-account-status', 'logout-all-status', 'password-status', 'invite-result', 'reset-result']) {
    assert.equal(h.elements[id].textContent, '', `${id} stays blank after stale success`);
  }
  assert.equal(h.elements['invite-list'].innerHTML, '', 'stale loadInvites does not render into the next account');
  assert.deepEqual(h.calls, [], 'stale delete/logout/password success never signs out or wipes the next account');
  assert.deepEqual(h.pending, [], 'stale invite mutations do not call loadInvites() for the next account');

  // 3. Same-session error still reports to the active account.
  h.elements['email-address'].value = 'carol@example.com';
  const activeSend = h.context.sendEmailCode();
  h.pending.shift().gate.reject(new Error('network error'));
  await activeSend;
  assert.equal(h.elements['email-status'].textContent, '寄送失敗：network error');
});

test('SPEC-181 a request of the previous account neither blocks nor unlocks the next account', async () => {
  const h = accountSessionHarness();
  h.signIn('alice', 'aid-alice');
  h.elements['email-address'].value = 'alice@example.com';
  const old = h.context.sendEmailCode();
  h.signOutAndSwitch('bob', 'aid-bob');
  h.elements['email-address'].value = 'bob@example.com';
  const current = h.context.sendEmailCode();
  assert.equal(h.pending.length, 2, 'the action of the previous account does not block this one');
  h.pending[0].gate.resolve({ ok: true });
  await old;
  void h.context.sendEmailCode();
  assert.equal(h.pending.length, 2, 'its late answer does not allow a second request');
  h.pending[1].gate.resolve({ ok: true });
  await current;
  assert.match(h.elements['email-status'].textContent, /bob@example\.com/);
});

test('SPEC-192 a second click on an invite waits for the list instead of asking for a deleted one', async () => {
  const admin = nodes(), posts = [], gate = deferred();
  let prompts = 0;
  const { context } = accountContext(admin, {
    confirm: () => { prompts++; return true; },
    apiGet: () => gate.promise,
    apiPost: async url => { posts.push(url); return { deleted: 1 }; },
  });
  const first = context.deleteInvite(3, true);
  const settle = () => new Promise(resolve => setImmediate(resolve));
  await settle(); // deleted; the list still shows it
  void context.deleteInvite(3, true);
  void context.revokeInvite(3);
  await settle();
  assert.deepEqual([posts, prompts], [['/admin/invites/3/delete'], 1]);
  gate.resolve([]); await first;
  await context.deleteInvite(4);
  assert.equal(posts.length, 2, 'the next invite is not held back');
});
