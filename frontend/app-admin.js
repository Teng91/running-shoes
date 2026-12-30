// SPEC-075: administrator invite and temporary-password controls.
const adminRequests = appRequests.create();

// SPEC-077: the sidebar shows「邀請碼管理」only to admins; hidden until the server says so.
// SPEC-147: the same answer carries the account's zone.
// A page load already asked /auth/me to check the stored token; that answer is reused.
async function refreshAdminEntry(known = null) {
  const entry = document.getElementById('admin-entry');
  if (!entry) return;
  const requestId = adminRequests.begin();
  const session = appSession.captureAuthSession();
  entry.hidden = true;
  let me = known;
  if (!me) {
    try { me = await appApi.apiGet('/auth/me'); } catch { me = null; }
  }
  if (!adminRequests.owns(requestId) || !appSession.isCurrentAuthSession(session)) return;
  entry.hidden = !me?.is_admin;
  if (me?.timezone) appAccount.applyAccountTimeZone(me.timezone);
}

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
appFeatures.registerFeatureReset('admin-panel', () => {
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

const invitesRequests = appRequests.create();

async function loadInvites() {
  const target = document.getElementById('invite-list');
  const session = appSession.captureAuthSession();
  const requestId = invitesRequests.begin();
  try {
    const invites = await appApi.apiGet('/admin/invites');
    if (!appSession.isCurrentAuthSession(session) || !invitesRequests.owns(requestId)) return;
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
    if (!appSession.isCurrentAuthSession(session) || !invitesRequests.owns(requestId)) return;
    target.textContent = '邀請碼載入失敗：' + appAuth.translateError(error.message);
  }
}

async function createInvite() {
  const operations = appAccount.operations();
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
    result.textContent = '產生失敗：' + appAuth.translateError(error.message);
  } finally {
    operations.finish('create-invite', operation);
  }
}

// SPEC-192: one request at a time per invite, held until the list shows its result, so a second
// click never asks for an invite that is already gone.
async function changeInvites(key, question, send, failure) {
  const operations = appAccount.operations();
  if (operations.busy(key) || !confirm(question)) return;
  const operation = operations.begin(key);
  try {
    await send();
  } catch (error) {
    if (!operations.owns(key, operation)) return;
    document.getElementById('invite-result').textContent = failure + appAuth.translateError(error.message);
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
  const operations = appAccount.operations();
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
    result.textContent = '重設失敗：' + appAuth.translateError(error.message);
  } finally {
    operations.finish('admin-reset-password', operation);
  }
}


appAuth.onAuthView({ appShown: ({ me } = {}) => { void refreshAdminEntry(me); } });
appFeatures.registerDialog('admin-modal', { close: closeAdminModal });
appFeatures.registerUiActions({
  click: {
    'open-admin': () => openAdminModal(),
    'close-admin': () => closeAdminModal(),
    'create-invite': () => createInvite(),
    'revoke-invite': element => revokeInvite(Number(element.dataset.inviteId)),
    'delete-invite': element => deleteInvite(Number(element.dataset.inviteId), element.dataset.inviteActive === 'true'),
    'delete-inactive-invites': () => deleteInactiveInvites(),
    'admin-reset-password': () => adminResetPassword(),
  },
});
