// SPEC-075: invite-only sign-up, admin invites/password help and account deletion.
const { runContext, test, assert, vm, extract, htmlSource, source, authOperationContext } = require('./helpers.cjs');

function nodes() {
  return new Proxy({}, { get: (target, id) => target[id] ||= { id, value: '', textContent: '', innerHTML: '', hidden: false, style: {}, dataset: {},
    classList: { names: new Set(), add(name) { this.names.add(name); }, remove(name) { this.names.delete(name); } } } });
}

function accountContext(elements, globals = {}) {
  const submit = { disabled: false };
  const context = runContext({
    document: { getElementById: id => elements[id], querySelector: () => submit },
    API_BASE: '/api', translateError: value => value, esc: text => String(text).replace(/[&<>"]/g, c => `&#${c.charCodeAt(0)};`),
    confirm: () => true, currentUser: 'Demo', ...globals,
  });
  vm.runInContext(`let registrationMode = null;\nlet adminRequestId = 0;\nlet logoutEverywhereRunning = false;\n${['loadRegistrationMode', 'refreshAdminEntry', 'openAdminModal', 'closeAdminModal', 'inviteStatus',
    'loadInvites', 'createInvite', 'revokeInvite', 'deleteInvite', 'deleteInactiveInvites', 'adminResetPassword', 'deleteAccount', 'logoutEverywhere'].map(extract).join('\n')}`, context);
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
  assert.equal(vm.runInContext('logoutEverywhereRunning', context), false);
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
