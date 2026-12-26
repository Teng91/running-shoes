# SPEC-178：合併後稽核回歸修正、備份防呆、查詢效能與無障礙強化

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-087](087-session-binding-and-hardening.md)（封鎖 storage 與 session 隔離）、[SPEC-089](089-vendored-audit-and-shoe-index.md)（只讀索引不升 schema）、[SPEC-120](120-plan-weeks-and-indexeddb-retry.md)（自訂課表週數）、[SPEC-147](147-user-timezone.md)（帳號時區）、[SPEC-175](175-audit-reliability-and-doc-fixes.md)（v5.7.19 健檢修正）

## Problem

在 v5.7.18／v5.7.19 合併後進行二次全專案健檢，發現以下跨層回歸、輸入邊界、效能與文件問題：

- **v5.7.19 回歸項目**：
  - `backend/routers/strava.py` 呼叫 `strava_imports.import_runs()` 未包在 `with service_errors():` 內，當帳號併發刪除觸發 `Unauthorized` 時會回傳未處理 500 而非 401。
  - `frontend/app-workspace.js` 以 `window.addEventListener('pagehide', persistWorkspaceDrafts)` 註冊事件，但 `PageTransitionEvent.target` 是 `document`（不在追蹤欄位清單內），導致關閉／切換分頁時 `persistWorkspaceDrafts` 被提早過濾而未儲存草稿。
  - `frontend/app-auth.js` 的 `reconcileStoredAuth()` 在瀏覽器封鎖 `localStorage` 或無法寫入（僅記憶體工作階段）時將讀取到的 `null` 誤判成「他分頁已登出」，在 `pageshow` 誤登出使用者（回歸 SPEC-087）。
- **後端資料邊界與效能**：
  - `BackupRun` 未拒收空白字串 `strava_id`，導致多筆空白字串撞上 SQLite partial unique index 回 500；`BackupGoal` 未將目標公里數四捨五入到 2 位並檢查 `>= 0.01`，傳入 `0.001` 進位成 `0.0` 後會讓儀表板永久 `ZeroDivisionError`。
  - `routers/strava.py` 未正規化 `start_date`/`end_date`（如 `2026-1-5`）即寫入 `strava_imports`，可能破壞 `latest_run_date` 字串比較。
  - `app_factory._asset_response()` 每次靜態檔請求重建 `StaticFiles(...)`；`read_models/pace._rolling()` 為 O(N²)；`read_models/race_results.py` 對每筆比賽重算 `run_days`/`timed_days`；`rate_limit_buckets(window_started)`、`runs(user_id, shoe_id)` 與 `audit_events(user_id, imported_from_backup_id)` 缺少只讀索引。
  - `services/account_import.py` 使用 `assert month_row is not None`（`-O` 會被移除）；`seeding.py` 檢查 `Shoe` 未加 `user_id` 過濾且手動指定 `MonthlyMileage.id`。
- **前端競態、登出清理與無障礙**：
  - `app-race-goal.js` 的 `saveRaceGoal()` 在檢查 session／op 之前即覆寫 `raceGoal`；`app-spending.js` 的 `loadSpendingData()` 在切走分頁後抵達未呼叫 `markPanelStale('shoes')`；`app-dates.js` 跨日／換時區時未重新載入已載入的跑鞋 90 天退役預估與支出月份跨度；`app-account.js` 的 `renderEmailSection()` 繞過 `appApi.authRequest` 且多個按鈕缺少連點鎖；`app-reports.js` 歷史／已存報告請求缺逾時；`app-models.js` 重新整理模型缺登出重設與 op 守衛；`app-monthly-charts.js` 在 `Chart` 未載入時連年份選單與年度回顧一併跳過。
  - 登出重設未清 `app-dashboard.js` 卡片與表格、`app-history.js` 的 `#history-more`、`app-goals.js` 的 `#goal-overview`/`#goal-target-summary`、`app-strava.js` 彈窗欄位；`closeShoeAnalytics()`／`closeRaceHistoryPlan()` 未清標題／副標；`ShoeModal.delete()` 應強制關閉；`inlineEditRow()` 取消時未移除殘留 `<input>`；`app-agent.js` 重試控制項使用 `<div>` 而非 `<button>`，部分錯誤訊息與選單缺少 `role="alert"`／`aria-label`。
- **文件與測試**：
  - `rollback_schema_fourteen.sql` 與 `test_migrations.py` 誤寫 `SPEC-119`（應為 `SPEC-120`）；`unit_tests/test_import_paths.py` 殘留未使用的 `settings_module`；`README.md` 的 `database_backup.py` 同步指令參數錯誤（寫成 `--db`/`--backup-dir`/`--target` 而非 `--source`/`--output-dir`/`--destination`），且多處版本歷程與測試說明過時。

## Goals

- 修正所有上述 v5.7.19 回歸、後端驗證／效能、前端狀態／競態／無障礙與文件問題。
- 以具名後端與前端回歸測試覆蓋每項修正。

## Non-goals

- 不變更資料庫 schema 版本（維持 schema 16，新增索引透過 `_ensure_lookup_indexes` 冪等建立，依 SPEC-089 不升版）、備份版本（維持 v7）或公開 API 路徑清單。
- 不修改 CI／檢查腳本（`verify.yml`、`scripts/task.py`、`check_architecture.py`、`document_contracts.py` 由 SPEC-177 獨立處理），也不進行大規模前端全域命名空間重構或拆分 `app-account.js`。

## Proposed design

- **後端**：`routers/strava.py` 將 `import_runs()` 包進 `with service_errors():` 並以 `strava_import.normalize_date_range()` 正規化日期範圍；`backup_contract.py` 新增空白 `strava_id` 拒收與 `BackupGoal` 公里數四捨五入及 `>= 0.01` 驗證；`app_factory.py` 在 `create_app()` 建立並重用 `app.state.static_files`；`pace.py` 改為雙指標 O(N) 滑動視窗；`race_results.py` 預先抽取 `run_days`/`timed_days`；`models.py` 與 `migrations._ensure_lookup_indexes()` 補齊三條只讀索引；`account_import.py` 以 `Conflict` 取代 `assert`；`seeding.py` 以 `demo_user.id` 範圍查詢並使用 `allocate_id()`。
- **前端**：`app-state.js` 匯出 `appStorage.canReadStorage()` 並讓 `writeStoredValue()` 回傳是否寫入成功，供 `app-session.js` 記錄 `persisted` 與 `app-auth.js` 的 `reconcileStoredAuth()` 守衛，並將 `pageshow` 監聽移至頂層；`app-workspace.js` 以 `() => persistWorkspaceDrafts()` 監聽 `pagehide`；`app-race-goal.js` 在 session／op 驗證後才寫入 `raceGoal`；`app-spending.js` 離頁抵達時標記 `shoes` 分頁過期；`app-dates.js` 在已載入 `shoes` 時跨日重載 `mutation: 'shoe'`；`app-account.js` 補齊 `accountActionLocks` 連點鎖並改經 `appApi.authRequest`；`app-reports.js` 補上 `withRequestDeadline`；`app-models.js`、`app-dashboard.js`、`app-history.js`、`app-goals.js`、`app-strava.js`（含開啟／關閉彈窗解鎖檔案與日期欄位）、`app-run-insights.js`、`app-race-results.js` 補齊重設與清理；`app-shoes.js` 刪除時 `forceClose` 並移除取消的行內輸入框；`app-monthly-charts.js` 僅對 Chart.js 繪圖守衛 `Chart`；`app-agent.js` 與模板補齊語意化 `<button>`、`role="alert"` 與 `aria-label`。
- **文件與測試**：修正 `rollback_schema_fourteen.sql` 與 `test_migrations.py` 的 `SPEC-120` 註解，移除 `test_import_paths.py` 未使用變數，修正 `README.md` 備份還原指令、`docs/architecture.md` 與 `docs/testing-strategy.md`。

## Security and data isolation

- 所有查詢、索引與 `seeding.py` 均嚴格維持 `user_id` 隔離；`app-auth.js` 僅在確認 `localStorage` 可讀時比對憑證，封鎖儲存環境下維持記憶體工作階段不誤登出。
- 產生的 HTML 與模板維持嚴格 CSP，無任何 inline 事件或樣式。

## Migration, rollout, and rollback

- Schema／資料 migration：無；三條新增只讀索引於啟動時由 `_ensure_lookup_indexes()` 以 `CREATE INDEX IF NOT EXISTS` 冪等建立，schema 維持 16、備份維持 v7。
- 上線與 smoke test：依標準 CI 流程，部署後由 `release-check` 驗證。
- 回滾方式與資料相容性：直接部署 v5.7.19 image 即可，新增只讀索引對舊版程式完全透明。

## Acceptance criteria

- [x] AC-1：Given 帳號已併發刪除或上傳未補零的 Strava 日期區間，When 呼叫 `POST /api/runs/import/strava`，Then 併發刪帳號回 401 而非 500，且儲存的起訖日期正規化為 `YYYY-MM-DD`。
- [x] AC-2：Given 備份含低於 `0.01` 的目標公里數或空白字串 `strava_id`，When 解析備份契約，Then 兩者均被驗證拒絕；啟動 migration 時三條新只讀索引均冪等建立且 schema 維持 16。
- [x] AC-3：Given `pagehide` 觸發（`event.target === document`）或瀏覽器封鎖／滿載 `localStorage` 時觸發 `pageshow`，When 前端處理事件，Then `pagehide` 正常儲存草稿且 `pageshow` 不會誤登出。
- [x] AC-4：Given `saveRaceGoal` 在登出後才收到回應、或 `loadSpendingData` 在切離跑鞋分頁後才抵達，When 處理回應，Then 舊回應不覆寫 `raceGoal`，且離頁抵達的支出資料會標記 `shoes` 分頁過期。
- [x] AC-5：Given 登出切換帳號、跨日／換時區重整、Chart.js 載入失敗、帳號設定連點送出或 Strava 匯入後重開彈窗，When 前端執行對應流程，Then 儀表板／目標／歷史／模型狀態完全清空、已載入跑鞋隨跨日重讀、年份選單與年度回顧不受 Chart 缺席影響、連點鎖擋下重複請求，且 Strava 檔案／日期欄位重新解鎖。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_audit_regressions.py::test_strava_import_after_concurrent_account_deletion_returns_401`、`unit_tests/test_audit_regressions.py::test_strava_import_normalizes_unpadded_dates_for_latest_run_date` |
| AC-2 | `unit_tests/test_audit_regressions.py::test_backup_contract_rejects_sub_cent_goal_and_blank_strava_id`、`unit_tests/test_audit_regressions.py::test_startup_migrations_create_spec178_lookup_indexes` |
| AC-3 | `unit_tests/frontend/state-resets.test.cjs::SPEC-178 pagehide persists drafts even when PageTransitionEvent target is document`、`unit_tests/frontend/state-resets.test.cjs::SPEC-178 pageshow does not sign out when localStorage is blocked or write-protected` |
| AC-4 | `unit_tests/frontend/state-resets.test.cjs::SPEC-178 saveRaceGoal ignores late response after sign-out and loadSpendingData marks shoes stale off-tab` |
| AC-5 | `unit_tests/frontend/state-resets.test.cjs::SPEC-178 sign-out resets clear dashboard, history pager, goal overview and agent models`、`unit_tests/frontend/state-resets.test.cjs::SPEC-178 calendar rollover reloads shoe forecasts when shoes were loaded and monthly charts work without Chart`、`unit_tests/frontend/state-resets.test.cjs::SPEC-178 account action locks suppress concurrent duplicate saves and release on finish`、`unit_tests/frontend/state-resets.test.cjs::SPEC-178 Strava inputs unlock when reopening after successful import or mid-import close` |
