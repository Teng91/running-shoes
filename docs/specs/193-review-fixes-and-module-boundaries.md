# SPEC-193：檢查找出的錯誤修正與模組拆分

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-019](019-reliable-requests-and-release-gates.md)（帶 key 的重試）、[SPEC-155](155-race-results.md)（比賽紀錄）、[SPEC-156](156-shared-state-ownership.md)（跨檔名稱只減不增）、[SPEC-192](192-review-fixes.md)（前一次檢查）

## Problem

v5.8.8 之後的檢查找出這些錯誤：

- 舊的 CRUD 路由帶 `Idempotency-Key`、但沒有 `expected_version` 時，不會留下回執，重試會再寫一次。帶 key 而 ID 是 0 或負數時回 400，不帶 key 則回 404。
- 第一次建立跑量目標時，帶著過期的版本號也能存檔。
- 累積里程超過 1,000,000 km 的帳號無法下載備份。
- 比賽日的一鍵帶入會提供配速不合理的時間，按下儲存才被拒絕。
- 還原預覽沒有算進「先保留已結束的目標」那一場，數量剛好到上限時，預覽說可以、套用卻失敗。
- 預設帳號以 `demo` 註冊時，啟動時仍會想再建立一個 `Demo`。
- 模型排行裡只要有一列的 token 數是無限大，整份模型清單就讀不到。
- 刪除比賽後，如果清單重新讀取失敗，刪掉的那一列還留在畫面上，可以再刪一次。
- 跑鞋視窗等待前一次儲存時連按 Enter，會詢問或送出兩次。
- 異動歷史重新打開失敗後，「載入更早的異動」還留著，接的是已經不在畫面上的清單。
- 回到前景時，瀏覽器同時送出 focus 與 visibilitychange，資料同步兩次。
- 登出後，跑步清單與訓練圖的標題還是前一個帳號看過的日期。

前端仍有 70 個跨檔直接使用的名稱，`app-account.js`、`schemas.py`、`llm.py`、`check_architecture.py` 各自混著好幾種責任。

## Goals

- 修正上述錯誤，每一項都有在 v5.8.8 的程式上會失敗的測試。
- 依責任拆開大檔案，跨檔名稱降到 31 個。公開的匯入路徑與 API 不變。
- 用真實的載入順序執行整個頁面，讓「某個 script 在載入時就出錯」的問題在 Node 測試裡就被發現。

## Non-goals

- 不改 API 形狀、資料表與備份格式。
- 不把 classic script 改成打包後的模組。

## Proposed design

- 帶 key 的寫入：一律經過 `execute_operation()`。沒有版本號時，先查回執，沒有才在同一個寫入交易內讀取目前版本，所以資料改變後重試仍會重播第一次的回應。
- 備份：`backup_contract.MAX_ARCHIVED_TOTAL_KM`（1,000,000,000 km）是累積里程的上限；手動輸入的上限不變。
- 比賽：`race_day_run()` 以目標距離檢查 `is_plausible_duration()`；`summarize_import()` 把會自動保留的比賽算進數量。
- 刪除比賽：`dropDeletedRace()` 先把那一列從畫面移除，再重新讀取。
- 前景同步：`scheduleWorkspaceForegroundSync()` 把同一次返回的事件合併成一次，登出時取消。
- 前端命名空間：`appSession`、`appAuth`、`appWorkspace`、`appBoot`、`appResources`、`appDates`、`appAccount` 都是凍結物件。功能登記一律經過 `appFeatures`；過期讀取用 `appRequests.create()` 的票號判斷；啟動工作用 `appBoot.registerBootTask()` 登記順序。
- 草稿：跑步表單也用 `registerWorkspaceForm()` 登記自己的儲存、還原與清除，工作區不再有它的特例。
- 拆檔：
  - `app-admin.js` 與 `app-account-security.js` 由 `app-account.js` 分出，跑鞋儲存的順序與版本接續移到 `runtime/shoe-save-controller.mjs`。
  - `schema_common.py`、`schema_account.py`、`schema_shoe.py`、`schema_goal.py`、`schema_run.py` 由 `schemas.py` 分出；`llm_protocol.py`、`llm_stream.py` 由 `llm.py` 分出。原本的匯入路徑都保留，匯入一律寫出名稱，不用 `import *`。
  - `errors.py`、`fingerprints.py`、`retention.py` 移到 `backend/` 根目錄，純規則不必再依賴 services。
  - `architecture_frontend.py` 由 `check_architecture.py` 分出；`runtime_support.py` 是瀏覽器偵測與中斷訊號處理的共用程式。

## Security and data isolation

- 沒有新的 API 或資料表。讀取目前版本與預覽數量的查詢都帶 `user_id`。
- 登出會清空跑步清單、圖表標題與尚未執行的前景同步。登出後才完成的還原不會重畫下一個帳號的畫面。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 17、備份 v7 不變。
- 上線與 smoke test：部署後由 `release-check` 確認 v5.8.9 的資產。
- 回滾方式與資料相容性：直接部署 v5.8.8 映像即可。累積里程超過 1,000,000 km 的備份檔要用 v5.8.9 以後的版本還原。

## Acceptance criteria

- [x] AC-1：Given 帶 key、沒有版本號的更新或刪除，When 資料改變後以同一個 key 重試，Then 重播第一次的回應，不再寫入。
- [x] AC-2：Given 帶 key 而 ID 不可能存在，When 更新或刪除，Then 回 404，與不帶 key 相同。
- [x] AC-3：Given 帳號還沒有跑量目標，When 以大於 0 的版本號建立，Then 回 409。
- [x] AC-4：Given 累積里程超過 1,000,000 km 的帳號，When 下載備份再還原，Then 成功；超過備份上限的數字回 400。
- [x] AC-5：Given 比賽當天的跑步時間以目標距離計算並不合理，When 讀取比賽資料，Then 不提供一鍵帶入。
- [x] AC-6：Given 還原會先保留已結束的目標，When 預覽，Then 那一場算進比賽數量上限。
- [x] AC-7：Given 帳號名稱是 `demo`，When 建立預設資料，Then 使用既有帳號，不再建立另一個。
- [x] AC-8：Given 一列 token 數不是有限數字，或搜尋結果不是 JSON 物件，When 讀取，Then 略過那一筆，其他照常。
- [x] AC-9：Given 比賽已刪除，When 清單重新讀取失敗，Then 那一列仍然立刻消失。
- [x] AC-10：Given 跑鞋視窗正在等待前一次儲存，When 連按兩次儲存、移動或刪除，Then 只詢問與送出一次。
- [x] AC-11：Given 異動歷史重新讀取失敗，When 顯示原因，Then 不再提供「載入更早的異動」。
- [x] AC-12：Given 回到前景時收到兩個事件，When 同步，Then 只同步一次；登出後不同步。
- [x] AC-13：Given 登出，When 下一個帳號登入，Then 標題回到預設，前一個帳號晚完成的還原不重畫。
- [x] AC-14：Given Strava 匯入被拒，When 顯示結果，Then 視窗內說明原因並可重新送出。
- [x] AC-15：Given 跑步與目標表單都有草稿，When 重新打開，Then 各自由登記的表單還原；已進入佇列的跑步不再存成草稿。
- [x] AC-16：Given 依 `assets.json` 順序載入所有 script，When 頁面啟動，Then 登入畫面打開，跑鞋匯出與帳號備份可以使用。
- [x] AC-17：Given 驗證程序正在清理子程序，When 再收到一次中斷，Then 清理照常完成。
- [x] AC-18：Given 拆檔後的模組，When 執行 `architecture-check`，Then 沒有新的跨檔名稱、循環匯入或跨模組的私有函式。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_operations.py::test_a_keyed_update_without_a_version_replays_after_the_row_changed`、`unit_tests/test_operations.py::test_a_keyed_delete_without_a_version_replays_once` |
| AC-2 | `unit_tests/test_operations.py::test_a_keyed_write_to_an_impossible_id_is_not_found` |
| AC-3 | `unit_tests/test_operations.py::test_the_first_goal_refuses_a_version_that_never_existed` |
| AC-4 | `unit_tests/test_account_restore.py::test_an_account_past_a_million_kilometres_still_restores_its_own_backup`、`unit_tests/test_account_restore.py::test_an_archive_total_no_account_can_reach_is_refused` |
| AC-5 | `unit_tests/test_race_results.py::test_a_race_day_run_the_result_form_would_refuse_is_not_offered` |
| AC-6 | `unit_tests/test_account_restore.py::test_the_race_limit_counts_the_finished_goal_an_update_keeps` |
| AC-7 | `unit_tests/test_migrations.py::test_seed_finds_a_demo_account_under_another_spelling` |
| AC-8 | `unit_tests/test_llm.py::test_a_ranking_row_without_a_finite_token_count_is_skipped`、`unit_tests/test_agent.py::test_search_payload_rejects_invalid_or_unrelated_output` |
| AC-9 | `unit_tests/frontend/race-results.test.cjs::SPEC-193 a deleted race leaves the table at once, also when the list cannot be read again` |
| AC-10 | `unit_tests/frontend/shoe-edits.test.cjs::SPEC-193 pressing twice while the form waits for an earlier save asks and sends once` |
| AC-11 | `unit_tests/frontend/workspace.test.cjs::SPEC-193 a history that cannot be opened again offers no older rows` |
| AC-12 | `unit_tests/frontend/workspace.test.cjs::SPEC-193 returning to the page syncs once, and not at all after the sign-out` |
| AC-13 | `unit_tests/frontend/state-resets.test.cjs::SPEC-193 a sign-out puts the chart and run list titles back to those of the empty page`、`unit_tests/frontend/workspace.test.cjs::SPEC-193 a restore that ends after the sign-out redraws nothing for the next account` |
| AC-14 | `unit_tests/frontend/state-resets.test.cjs::SPEC-178 Strava inputs unlock when reopening after successful import or mid-import close` |
| AC-15 | `unit_tests/frontend/workspace.test.cjs::SPEC-193 a run and a goal draft both return through the form that registered them`、`unit_tests/frontend/workspace.test.cjs::SPEC-193 a run already in the queue is not saved as a draft again; the next one is` |
| AC-16 | `unit_tests/frontend/page-boot.test.cjs::SPEC-193 every script loads in page order and the sign-in page opens`、`unit_tests/frontend/page-boot.test.cjs::SPEC-193 the started page exports shoes and the account data` |
| AC-17 | `unit_tests/test_claude_stop_hook.py::test_a_second_signal_does_not_interrupt_the_cleanup` |
| AC-18 | `unit_tests/test_architecture_boundaries.py::test_frontend_coupling_matches_the_recorded_ratchet`、`unit_tests/test_architecture_boundaries.py::test_backend_modules_have_no_import_cycle_even_for_type_checking`、`unit_tests/test_architecture_boundaries.py::test_private_helpers_are_checked_across_subpackages_aliases_and_full_paths` |
