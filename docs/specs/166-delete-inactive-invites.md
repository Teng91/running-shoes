# SPEC-166：邀請碼管理支援逐列永久刪除與一鍵清除失效邀請碼

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-075](075-invites-and-account-controls.md)（邀請制註冊與管理員面板）、[SPEC-076](076-custom-invite-code.md)（自訂邀請碼）、GitHub #160（TENG-6）

## Problem

- 管理員邀請碼清單目前只能停用邀請碼，無法刪除已停用、已用完或已過期的紀錄。
- `GET /api/admin/invites` 只顯示最近 100 筆，長期累積的失效邀請碼會把仍可使用的邀請碼擠出清單，且若某組可用邀請碼外洩，管理員也無法直接將其永久移除。

## Goals

- 管理員可隨時永久刪除任意一筆邀請碼（包含仍可使用的，方便外洩時立即作廢移除）。
- 管理員可在清單上方一鍵永久清除所有失效邀請碼（已停用、已用完、已過期），保留仍可使用的邀請碼。
- 一鍵清除的失效判定與清單回傳的 `active` 欄位及註冊扣用條件一致，並在同一個寫入交易中執行，避免與同時進行的註冊競態。
- 刪除邀請碼不影響已使用該邀請碼註冊的帳號，並釋放自訂邀請碼名稱供重新建立。

## Non-goals

- 不變更既有「停用」行為，也不改變 `DELETE /api/admin/invites/{invite_id}` 的語意（仍為停用）。
- 不新增或變更資料庫 schema，不做背景定期自動清除。
- 不異動任何已註冊帳號的資料或登入狀態。

## Proposed design

- **Service（`backend/services/invites.py`）**：
  - 抽出共用有效條件 `_active_expression(now)`（SQL 條件：`revoked IS FALSE AND used_count < max_uses AND expires_at > now`）與對應記憶體判斷 `_is_active(invite, now)`，供 `_out()`、`redeem_invite()` 與 `delete_inactive_invites()` 共用。
  - `delete_invite(db, invite_id)`：在 `write_transaction(db)` 中永久刪除指定邀請碼（不限狀態）；不存在時拋出 `NotFound("Invite not found")`；成功回傳 `{"id": invite_id, "deleted": True}`。
  - `delete_inactive_invites(db)`：在 `write_transaction(db)` 中以單一條件式 `DELETE` 刪除符合 `not_(_active_expression(_now()))` 的所有失效邀請碼，回傳 `{"deleted": N}`。
- **API（`backend/routers/admin.py`）**：
  - `POST /api/admin/invites/{invite_id}/delete`：需管理員權限（非管理員 403）；成功 200，不存在 404。
  - `POST /api/admin/invites/delete-inactive`：需管理員權限（非管理員 403）；成功 200 回傳 `{"deleted": N}`（無可刪資料時為 `0`）。
- **前端（`frontend/app-account.js`、`frontend/css/03-dashboard.css`）**：
  - 每一列 `.invite-actions` 顯示「刪除」（`data-click="delete-invite"`，帶 `data-invite-id` 與 `data-invite-active`）；可使用列同時保留原本的「停用」（`data-click="revoke-invite"`）。
  - 清單上方於有失效碼時顯示「清除失效邀請碼（N）」（`data-click="delete-inactive-invites"`），沒有失效碼時不顯示。
  - 刪除前均跳 `confirm`：失效碼與一鍵清除提示「刪除後無法復原，已用它註冊的帳號不受影響。」；可使用碼提示「這組邀請碼目前還能使用，刪除後立刻失效且無法復原。已用它註冊的帳號不受影響。」；取消不送出請求，完成後重新呼叫 `loadInvites()`，失敗時於 `#invite-result` 顯示「刪除失敗：…」。

## Security and data isolation

- `invites` 屬全站管理資料表（無外鍵連至使用者表）；兩個新端點皆透過 `require_admin` 驗證管理員身分，未登入回 401、非管理員回 403。
- 伺服器與前端皆不記錄或回傳明文邀請碼與雜湊值；刪除操作不可復原，前端強制先確認再送出。

## Migration, rollout, and rollback

- Schema／資料 migration：無；schema 16 與備份 v7 不變。
- 上線與 smoke test：依標準 CI 流程通過 `verify`、`frontend-browser` 與部署後 `release-check`。
- 回滾方式與資料相容性：直接部署前一版映像即可；不影響既有資料表結構與已註冊帳號。

## Acceptance criteria

- [x] AC-1：Given 一筆已停用、已用完或已過期的邀請碼，When 管理員刪除它，Then 回 200，清單不再出現該筆。
- [x] AC-2：Given 一筆仍可使用的邀請碼，When 管理員刪除它，Then 回 200、清單不再出現該筆，之後用這組碼註冊回 400（`Invalid invite code`）。
- [x] AC-3：Given 同時有可用與失效的邀請碼，When 呼叫 `delete-inactive`，Then 只刪除失效的，`deleted` 等於實際刪除筆數；沒有失效碼時回 `deleted: 0`。
- [x] AC-4：Given 不存在的 id，When 刪除，Then 回 404；Given 非管理員，When 呼叫兩個新 API，Then 都回 403。
- [x] AC-5：Given 某帳號用某組邀請碼註冊，When 刪除該邀請碼，Then 帳號仍可正常登入；同一組自訂碼可重新建立。
- [x] AC-6：Given 管理員打開清單，Then 每一列都有「刪除」、可用列另外保留「停用」；可用列的確認文案提醒「目前還能使用」；有失效碼時才出現「清除失效邀請碼（N）」；確認視窗按取消不送出請求；失敗時顯示錯誤訊息。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_invites_and_accounts.py::test_admin_can_delete_revoked_spent_and_expired_invites` |
| AC-2 | `unit_tests/test_invites_and_accounts.py::test_admin_can_delete_active_invite_and_it_immediately_stops_working` |
| AC-3 | `unit_tests/test_invites_and_accounts.py::test_admin_can_delete_all_inactive_invites_while_keeping_active_ones` |
| AC-4 | `unit_tests/test_invites_and_accounts.py::test_delete_invite_returns_404_for_missing_id_and_403_for_non_admins` |
| AC-5 | `unit_tests/test_invites_and_accounts.py::test_deleting_invite_preserves_registered_account_and_frees_custom_code` |
| AC-6 | `unit_tests/frontend/account.test.cjs::SPEC-166 admins can delete individual invites or clear inactive ones with confirmation` |
