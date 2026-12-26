# SPEC-175：全專案健檢修正、回滾腳本強化與文件同步

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-079](079-email-recovery.md)（Email 綁定與找回密碼）、[SPEC-096](096-activity-types.md)（活動類型與回滾）、[SPEC-143](143-session-renewal.md)（Token 自動續期）、[SPEC-155](155-race-results.md)（比賽紀錄與備份）、[SPEC-160](160-audit-fixes-and-cleanup.md)（帳號切換與工作區隔離）

## Problem

全專案交叉健檢發現多處後端邊界、前端狀態／競態、回滾腳本、依賴與文件漂移問題：

- **後端輸入與併發邊界**：`POST /api/operations` 的 `payload` 含非標準 JSON `NaN`/`Infinity` 會觸發未捕捉 `ValueError`（500），刪除／復原操作也未拒收多餘 `payload` 欄位；帳號併發刪除後，其他寫入端點的 `write_transaction` 撞上 `write_contexts` 外鍵回 500。
- **Strava 與備份還原邊界**：Strava CSV 缺少時間欄時若含匿名空欄 `""`，會誤把空欄讀成 `duration_seconds`；裝備對應接受 JSON 布林值當作 `shoe_id`；備份還原對含非 UTC 偏移的時間戳直接截掉時區、merge 模式累計月跑量未四捨五入、`BackupRaceResult` 未拒收未來日期、跨來源／v1 還原忽略 `run_tombstones.strava_id`。
- **分析、保存與日誌邊界**：編輯已軟刪鞋款的跑步時帶入相同 `shoe_id` 誤回 404；`dashboard_analytics` 檢視 `goal.start_year` 之前的月份時 `daily_average_km` 永遠回 0；`shoe_analytics` 與 `shoe_timeline` 在 `as_of` 之後的跑步與退役預估不一致；`retention.py` 在 `MutationReceipt.recorded_at` 同時間戳時可能多刪；用戶端上傳中途斷線在結構化日誌記成 `status: 500`。
- **前端狀態、競態與過寫**：`clearAuth()` 未重設 `lastSessionRenewal`，跨帳號後會鎖住續期 1 小時；bfcache `pageshow` 未重核 `localStorage` 登入狀態與跨日；`app-workspace.js` 在全頁每個鍵擊都寫 IndexedDB、`renderWorkspaceQueue()` 缺序號、`resumeWorkspaceEditor()` 未防呆缺失欄位；`app-exports.js` 401 登出後仍寫入錯誤且缺逾時與 modal JSON 防連點；`app-spending.js`/`app-goals.js`/`app-pace-charts.js` 失敗未 `markPanelStale()`；`app-race-goal.js`/`app-race-results.js` 與 `app-account.js` 多個操作缺 operation token 與自動更新忙碌保護；`beginInlineEdit()` 覆寫前未先取消舊編輯器。
- **回滾 SQL、依賴與文件**：`rollback_schema_twelve.sql` 殘留 `email_codes` 列會讓 schema-11 刪帳號撞 FK；`rollback_schema_thirteen.sql` 新增月跑量未參考 `entity_sequences` 可能重用已刪 ID；`requirements.in` 不必要的 `pyjwt[crypto]` 拉入 `cryptography`/`cffi`/`pycparser`；`README.md`、`docs/user-guide.md`、`AGENTS.md` 與檢查腳本多處過時或漏檢。

## Goals

- 修正上述後端、前端與回滾腳本邊界問題，每一項都補上具名回歸測試。
- 清除無用的 ORM `relationship`、`RunUpdate` 死分支、`pyjwt[crypto]` 多餘依賴與 `mypy scripts` 型別錯誤。
- 強化循環 import、執行期模組禁用全域與文件連結／命令檢查，並同步過時文件。

## Non-goals

- 不變更資料庫 schema 版本（維持 schema 16）、備份版本（維持 v7）或公開 API 路徑清單。
- 不修改分給 SPEC-174 的 AI 對話／月報／退役時間軸檔案。

## Proposed design

- **後端交易與輸入防護**：`operations.py` 捕捉 `payload_hash` 的 `ValueError` 轉為 `Invalid`（400），並拒絕 `delete`／`history.restore` 的非空 `payload`；`transactions.py` 在 `reserve_user_write` 檢查受影響列數為 0 時丟出 `Unauthorized`（`accounts.delete_account` 維持回 `Conflict`）；`strava_import.py` 不再以 `or ""` 讀取缺失選填欄，`strava_imports.py` 拒絕 `bool`；`runs.py` 僅在 `shoe_id` 變更時檢核未刪除。
- **備份還原與統計一致性**：`account_import.py`、`account_import_changes.py` 與 `account_restore.py` 寫入／比對 SQLite naive `DateTime` 一律正規化為 UTC，merge 累加月跑量 `round(..., 2)`；`backup_contract.py` 拒絕未來日期的 `BackupRaceResult`；`account_import_plan.py` 比對 `run_tombstones.strava_id` 防止跨來源還原復活已刪 Strava 紀錄；`insights.py` 以實際經過日計算 `daily_average_km`、將 `as_of` 之前的實際使用傳入退役預測並移除 `comparison_current` 區域別名；`trends.py` 限制 `Run.date <= as_of`；`retention.py` 改用單一子查詢保留精確筆數；`observability.py` 對無回應的用戶端中斷記為 `499`。
- **前端狀態與保護**：`app-auth.js` 於 `clearAuth()` 重設 `lastSessionRenewal`，並在 `pageshow` 重核登入與續期；`app-dates.js` 在 `pageshow` 執行 `resumeCalendarDay()`；`app-workspace.js` 過濾非追蹤表單事件、補上佇列渲染序號與草稿欄位防呆；`app-exports.js` 套用 `withRequestDeadline`、補上 401 session 檢查與 modal 備份防連點；`app-spending.js`／`app-goals.js`／`app-pace-charts.js` 失敗補 `markPanelStale()`；`app-race-goal.js`／`app-race-results.js`／`app-account.js` 改用 operation token 並對比賽表單註冊 `registerBusyCheck()`；`app-inline-editors.js` 覆寫前取消舊編輯器。
- **腳本、依賴與文件**：更新 `rollback_schema_twelve.sql`（先清除暫時驗證碼）與 `rollback_schema_thirteen.sql`（ID 起點高於 `entity_sequences`）；`claude_stop_hook.py` 隔離子行程群組；`requirements.in` 改用純 `pyjwt`；補齊 `check_docs.py`、`document_contracts.py`、`check_architecture.py` 與 `test_architecture_boundaries.py` 檢查並清零 `mypy scripts`；同步 `README.md`、`docs/user-guide.md` 與 `AGENTS.md`。

## Security and data isolation

- 所有修正均維持既有的 `user_id` 隔離與 `PRAGMA foreign_keys=ON` 約束；移除未使用的 `cryptography`/`cffi`/`pycparser` 原生套件以縮小生產映像攻擊面。
- `README.md` 移除寫死的 Fly Machine ID 並改用安全的 `scripts/database_backup.py` 快照／還原流程。

## Migration, rollout, and rollback

- Schema／資料 migration：無；schema 16 與備份 v7 不變。
- 上線與 smoke test：依標準 CI 流程，部署後由 `release-check` 檢查。
- 回滾方式與資料相容性：直接部署上一版映像即可。

## Acceptance criteria

- [x] AC-1：Given `POST /api/operations` 收到含 `NaN` 的 payload 或非空 delete payload，When 伺服器處理請求，Then 回傳 400 而非 500；帳號已併發刪除時寫入回 `Unauthorized` 而非 FK `IntegrityError`。
- [x] AC-2：Given Strava CSV 含匿名空欄且缺時間欄，或裝備對應含布林值，When 解析與匯入，Then 空欄不會被誤當時間或裝備，布林值被拒收。
- [x] AC-3：Given 備份含非 UTC 偏移時間戳、merge 浮點調整、未來比賽紀錄或已刪 Strava 活動，When 預覽與還原，Then 時間以 UTC 儲存且重匯為 0 異動、月跑量精確進位、未來比賽被拒、已刪 Strava 紀錄不復活。
- [x] AC-4：Given 編輯已軟刪鞋款的跑步、檢視目標起始年前月份、`as_of` 後的跑步、同時間戳回執與用戶端斷線，When 執行對應操作，Then 行為正確且日誌記為 499。
- [x] AC-5：Given 登出切換帳號、bfcache 還原、全頁輸入、並行匯出／佇列渲染、支出／目標載入失敗或同表重複行內編輯，When 前端處理，Then 狀態隔離、過濾非工作區輸入並正確標記過期。
- [x] AC-6：Given Schema 12 → 11 與 13 → 12 回滾腳本執行，When 回滾後刪除帳號或補建月跑量，Then 不觸發外鍵錯誤且不重用低於 `entity_sequences` 的 ID。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_audit_regressions.py::test_operations_rejects_nan_payload_and_nonempty_delete_payload`、`unit_tests/test_audit_regressions.py::test_write_after_concurrent_account_deletion_returns_401_not_500` |
| AC-2 | `unit_tests/test_audit_regressions.py::test_strava_csv_unnamed_column_is_not_parsed_as_duration_or_gear`、`unit_tests/test_audit_regressions.py::test_strava_mapping_rejects_boolean_shoe_ids` |
| AC-3 | `unit_tests/test_audit_regressions.py::test_account_restore_normalizes_offset_timestamps_and_rounds_merge_km`、`unit_tests/test_audit_regressions.py::test_backup_contract_rejects_future_race_result`、`unit_tests/test_audit_regressions.py::test_cross_source_restore_does_not_resurrect_deleted_strava_run` |
| AC-4 | `unit_tests/test_audit_regressions.py::test_update_run_allows_unchanged_soft_deleted_shoe_id`、`unit_tests/test_audit_regressions.py::test_dashboard_daily_average_before_goal_start_year_and_as_of_bounds`、`unit_tests/test_audit_regressions.py::test_retention_receipt_pruning_keeps_exact_cap_on_timestamp_ties`、`unit_tests/test_audit_regressions.py::test_request_context_middleware_logs_499_on_client_disconnect` |
| AC-5 | `unit_tests/frontend/state-resets.test.cjs::SPEC-175 clearAuth resets lastSessionRenewal and pageshow reconciles calendar day`、`unit_tests/frontend/state-resets.test.cjs::SPEC-175 workspace filters unrelated inputs, guards missing draft IDs and ignores stale queue renders`、`unit_tests/frontend/state-resets.test.cjs::SPEC-175 export ignores 401 errors after session reset and blocks duplicate modal backups`、`unit_tests/frontend/state-resets.test.cjs::SPEC-175 spending drops stale charts on reload and marks shoes panel stale on failure`、`unit_tests/frontend/state-resets.test.cjs::SPEC-175 beginInlineEdit cancels a preexisting editor on the same table`、`unit_tests/frontend/state-resets.test.cjs::SPEC-175 race plan load failure marks monthly panel stale without ReferenceError` |
| AC-6 | `unit_tests/test_audit_regressions.py::test_rollback_schema_twelve_clears_email_codes_so_account_deletion_succeeds`、`unit_tests/test_audit_regressions.py::test_rollback_schema_thirteen_never_reuses_deleted_monthly_mileage_id` |
