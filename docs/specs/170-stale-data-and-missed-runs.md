# SPEC-170：Strava 不再漏跑步、連續天數跨年、過期分頁不寫錯資料

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-038](038-training-trends-and-shoe-rotation.md)（連續天數）、[SPEC-065](065-race-readiness.md)（目標賽事版本）、[SPEC-155](155-race-results.md)（比賽紀錄）、[SPEC-162](162-race-goal-edge-fixes.md)（刪除後的舊表單）

## Problem

- **Strava 匯入會默默漏掉跑步**：匯入視窗的起始日是上次匯入結束日的隔天，而結束日通常就是匯入當天。匯出 CSV 之後、匯入當天（含）之前的跑步不在那份檔案裡，下一份檔案又被起始日濾掉，畫面沒有任何提示。重現：5 天前匯出、3 天前匯入，今天的新檔有 3 筆新跑步，預設區間只匯得進 1 筆。
- **「目前連續」在元旦歸零**：`training_trends` 只用所選年份的跑步算連續天數，12 月起天天跑的人在 1 月 1 日變成 0 或 1 天，`training_trends` AI 工具拿到同一個數字；12 月 31 日當天整格也被隱藏。
- **載入失敗一次就一直停在錯誤**：跑步日誌的「進階分析」與跑鞋頁的「跑步里程」卡片失敗後，切走再回來不會重讀。
- **過期分頁會蓋掉新的目標賽事**：刪除目標再設定新目標，版本又從 1 開始；另一個分頁還開著舊目標（版本 1）時，儲存或刪除會通過版本檢查，改到新目標。
- **比賽紀錄的 ID 會重用**：刪掉最新一筆後，下一筆拿到同一個 ID 與版本 1；還開著舊紀錄的分頁會把完賽時間寫到另一場比賽。

## Goals

- 匯入視窗從上次匯入帶進來的最後一筆跑步當天開始；檔案中尚未匯入、但不在日期區間內的活動，預覽一定說出筆數與日期。
- 連續天數跨過 1 月 1 日繼續累計；進行中的年份（含 12 月 31 日）顯示目前連續，其他年份沒有這個數字。
- 失敗的讀取在下次顯示該分頁時重試。
- 刪除過的目標賽事版本與比賽紀錄 ID 不再給新的資料。

## Non-goals

- 不自動匯入區間外的活動：使用者可能刻意排除手動記錄的期間，由使用者調整日期。
- 不改日期區間的驗證、重複／已刪除／手動紀錄的比對規則。
- 不改 schema 版本與備份格式；不回頭修正過去已寫入的資料。

## Proposed design

- **Strava**：`read_models/runs.recent_strava_imports()` 每筆多回 `latest_run_date`：該帳號在那次結束日（含）以前最後一筆有 Strava ID 的跑步。`app-strava.js` 的 `stravaDefaultRange()` 以它為起始日、今天為結束日；那次沒有存進任何跑步時用那次的起始日，沒有匯入過則沿用上次記住的區間或近 13 個月。重疊的那天由 Strava ID 判定重複，不會重複匯入。
- `strava_import.filter_rows()` 改回傳區間內與區間外兩組；`strava_preview.build_preview()` 以 `outside_new_count`、`outside_new_first_date`、`outside_new_last_date` 回報區間外的新活動，不含已匯入、已刪除、與手動紀錄相符或待選擇的活動；健行與步行只在勾選匯入時計入。
- **連續天數**：`trends.days_run_before()` 由新到舊讀取前一年底的連續天數，遇到第一個空白日就停；`run_streaks()` 從它接著算，因此「最長連續」是這一年中達到過的最長長度，年度回顧用同一個數字。`current_days` 在非進行中的年份為 `null`，前端只依它決定是否顯示。
- **載入失敗**：`loadDashboardAnalytics()` 與 `renderRunTotalCard()` 失敗時呼叫 `appShell.markPanelStale()`，與其他圖表相同。
- **ID 與版本**：`audit_schema._DELETED_FLOORS` 列出刪除時要墊高 `entity_sequences` 的資料：`race_results` 用 ID，`race_goals` 用版本（序號名稱 `race_goal_versions`）。`identifiers.allocate_id()` 配置比賽紀錄 ID，`identifiers.first_race_goal_version()` 給新目標的起始版本；儲存、歷史復原與備份匯入三條路徑都使用。
- `dataRefreshPolicy` 移除只有測試使用的 `monthly` 規則（手動編輯月跑量已於 SPEC-039 移除）。

## Security and data isolation

- `latest_run_date`、`days_run_before()` 與區間外比對都以 `user_id` 篩選，測試放入另一個帳號的跑步確認不受影響。
- `entity_sequences` 是全站序號，只有名稱與數字，不含帳號資料；序號變大不透露是誰刪除。
- 不涉及 secret、外部內容或權限。

## Migration, rollout, and rollback

- Schema／資料 migration：無；schema 16 與備份 v7 不變。`entity_sequences` 已存在，稽核 trigger 每次啟動重建，啟動時依現有 `race_results` 的最大 ID 同步序號。
- 上線與 smoke test：依標準 CI 流程通過 `verify`、`frontend-browser` 與部署後 `release-check`。
- 回滾方式與資料相容性：部署前一版映像即可；舊版會重建自己的 trigger，並忽略多出的兩個序號。

## Acceptance criteria

- [x] AC-1：Given 一次匯入的結束日晚於 CSV 的匯出日，When 讀取匯入紀錄並打開匯入視窗，Then 每筆紀錄回傳結束日以前最後一筆 Strava 跑步的日期，起始日是那一天、結束日是今天；沒有存進跑步的匯入從它自己的起始日重來，別的帳號與手動紀錄不影響。
- [x] AC-2：Given CSV 有區間外的活動，When 預覽，Then 回報並顯示其中尚未匯入的筆數與日期範圍，已匯入、已刪除、與手動紀錄相符的不算，未勾選的健行與步行不算；區間外的活動不會寫入。
- [x] AC-3：Given 從 12 月 13 日起天天跑，When 在 12 月 31 日、1 月 1 日與 1 月 2 日讀取趨勢，Then 目前連續為 19、19、21 天，斷掉後歸零；最長連續不小於目前連續；過去與未來年份的 `current_days` 為 `null`，前端在 12 月 31 日仍顯示、在其他年份不顯示。
- [x] AC-4：Given 「跑步里程」卡片或「進階分析」載入失敗，When 使用者再次回到該分頁，Then 重新讀取；成功的結果不會被重畫清掉。
- [x] AC-5：Given 目標賽事刪除後又設定、匯入或復原了新的目標，When 舊分頁以刪除前的任何版本儲存或刪除，Then 回 409，新目標不變；沒有刪除過目標時仍從版本 1 開始。
- [x] AC-6：Given 刪除最新一筆比賽紀錄後又保存或復原比賽，When 舊分頁以舊 ID 寫入完賽時間，Then 回 404，其他比賽的時間不變；啟動時序號一定大於現有的最大 ID。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_strava_import.py::test_history_tells_the_last_run_a_strava_import_reached`、`unit_tests/frontend/strava-resources.test.cjs::SPEC-170 the next Strava import starts at the last imported run, not after the last range` |
| AC-2 | `unit_tests/test_strava_import.py::test_strava_preview_tells_new_activities_outside_the_range`、`unit_tests/frontend/strava-resources.test.cjs::SPEC-170 the Strava preview tells how many new activities the dates leave out` |
| AC-3 | `unit_tests/test_trends.py::test_streaks_continue_across_new_year`、`unit_tests/frontend/trends.test.cjs::SPEC-170 the current streak shows through 31 December and never for another year` |
| AC-4 | `unit_tests/frontend/corrections.test.cjs::SPEC-170 a failed run total and a failed run-log analysis are read again when shown again` |
| AC-5 | `unit_tests/test_race_readiness.py::test_a_form_opened_on_a_deleted_goal_never_overwrites_the_next_goal`、`unit_tests/test_account_restore.py::test_an_imported_race_goal_starts_above_a_deleted_one` |
| AC-6 | `unit_tests/test_race_results.py::test_a_deleted_races_id_is_never_given_to_another_race`、`unit_tests/test_migrations.py::test_startup_keeps_race_result_ids_above_the_stored_ones` |
