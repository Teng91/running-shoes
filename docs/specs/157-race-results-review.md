# SPEC-157：比賽紀錄的審查修正：比賽當天換目標、還原、復原上限與共用欄位清單

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-155](155-race-results.md)（比賽紀錄）、[SPEC-128](128-race-goal-history.md)（目標賽事的異動歷史）、[SPEC-126](126-backup-race-goal.md)（備份含目標賽事）

## Problem

- 比賽當天就能記錄成績（`record_result`），但要到隔天換目標或刪除目標時才會保存比賽（`keep_finished_goal` 以「比賽日已過」判斷）。跑者比完當天沒先記成績就設定下一場，這場比賽和它的課表就消失了。
- 以備份「更新模式」還原時，`account_import._import_race_goal` 直接改寫目前目標。目前目標已經比完、備份的目標是另一天時，舊比賽沒有存成比賽紀錄；異動歷史只能復原刪除，所以也救不回來。
- 從異動歷史復原比賽紀錄沒有檢查 200 場上限：刪一場、新增一場再復原，會有 201 場。
- 記錄成績時複製了當下的目標；之後同一天的目標改名稱或目標時間，換下一場時保存的仍是舊內容（那天已經有紀錄，`keep_finished_goal` 不覆寫）。
- 目標賽事的欄位清單寫在三個地方（`backup_contract.RACE_GOAL_FIELDS`、`read_models/race_results.GOAL_FIELDS`、`race_readiness.race_goal_values`），`services/history.py` 兩份都用，新增欄位時容易漏改。
- 還原的確認對話框只寫會覆寫紀錄、月份調整、目標及月報，沒提目標賽事與比賽紀錄。
- `test_pace_analysis` 把 2026-12-01 寫死成「未來的跑步」，到了那天 API 就把它算進來，每次測試都失敗。

## Goals

- 比賽當天起換成別天的比賽或刪除目標，都會保存這場比賽，和記錄成績的規則一致。
- 更新模式還原把目標換成別天時，先保存已到比賽日的目前目標；備份裡同一天的比賽紀錄優先。
- 復原比賽紀錄受 200 場上限限制。
- 同一天的目標修改會帶到那天已記錄的比賽（完賽時間不變）。
- 目標賽事欄位只有一份清單 `models.RACE_GOAL_COLUMNS`。
- 還原預覽與確認對話框說明會覆寫目標賽事與比賽紀錄，以及保留比完的目標。
- 測試不再依賴今天的日期。

## Non-goals

- 不改課表的 `race_over`（仍是比賽日隔天起），也不改比賽紀錄的 API、schema 或備份格式。
- 重新設定一場已保存比賽那天的目標時，不改已保存的紀錄（只有修改「同一個目標、同一天」才同步）。

## Proposed design

- `services/race_results.py`
  - `keep_finished_goal`：比賽日不晚於今天就保存（原本是早於今天）；先 `flush`，讓同一個交易裡已加入的比賽（還原先匯入的備份比賽）算進數量並佔住那天。
  - 新的 `ensure_room`：額滿時以 `HISTORY_FULL` 拒絕，`record_result` 與 `history._restore_race_result` 共用。
  - 新的 `follow_goal_edit`：目標修改後若那天已有紀錄，就把目標欄位寫進紀錄並遞增版本；內容沒變時不動版本。
- `services/race_goals.save_race_goal`：在 upsert 前記下原本的比賽日；日期沒變時呼叫 `follow_goal_edit`。
- `services/account_import.py`：先匯入備份的比賽紀錄，再處理目標賽事；更新模式改了 `race_date` 時，先以帳號的今天（`read_models/account_clock.account_today`）呼叫 `keep_finished_goal`。還原預覽的 `policy` 說明這條規則。
- `services/history.py`：復原比賽紀錄時，那天已有紀錄回 409，額滿回 400。
- `models.RACE_GOAL_COLUMNS` 是目標賽事欄位的唯一清單：`race_readiness.race_goal_values`、`read_models/race_results`、`services/race_results`、`services/history` 與 `backup_contract.RACE_GOAL_FIELDS` 都用它。
- 前端 `app-account-restore.js` 的確認對話框加上目標賽事與比賽紀錄。

## Security and data isolation

- 新的查詢都帶 `user_id`；還原只寫接收帳號，`account_today` 讀的是接收帳號的時區。
- 不新增 secret、外部呼叫或欄位；備份內容不變。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 16 與備份 v7 不變。
- 上線與 smoke test：`release-check`；上線後在比賽當天把目標換成下一場，確認「比賽紀錄」出現這場。
- 回滾方式與資料相容性：直接部署 v5.6.1 image，沒有資料相依。

## Acceptance criteria

- [x] AC-1：Given 今天比賽的目標，When 換成別天的比賽或刪除目標，Then 這場比賽保存（沒有時間）；比賽在明天時不保存。
- [x] AC-2：Given 今天已記錄成績的目標，When 改名稱與目標時間（同一天），Then 紀錄跟著改、時間不變、版本加一；沒有改變內容時版本不變。
- [x] AC-3：Given 刪除後的比賽紀錄與已滿的 200 場，When 從異動歷史復原，Then 回 400 且數量不變；有空位時可以復原。
- [x] AC-4：Given 比賽日已過的目前目標，When 以更新模式還原另一天目標的備份，Then 舊目標存成比賽紀錄，預覽說明這條規則；備份帶有同一天的比賽時保留備份的那筆；目標尚未到比賽日時不保存。
- [x] AC-5：Given 目標賽事欄位，When 讀備份格式、目標與兩張資料表，Then 都是 `models.RACE_GOAL_COLUMNS`。
- [x] AC-6：Given 任何日期執行測試，When 跑步分析的 API 讀「未來的跑步」，Then 那筆仍在今天之後。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_race_results.py::test_a_race_is_kept_on_race_day_and_follows_edits_of_its_goal` |
| AC-2 | `unit_tests/test_race_results.py::test_a_race_is_kept_on_race_day_and_follows_edits_of_its_goal` |
| AC-3 | `unit_tests/test_race_results.py::test_a_full_history_refuses_to_recover_a_deleted_race` |
| AC-4 | `unit_tests/test_account_restore.py::test_an_update_restore_keeps_the_finished_goal_it_replaces` |
| AC-5 | `unit_tests/test_account_restore.py::test_race_goal_columns_have_one_list` |
| AC-6 | `unit_tests/test_pace_analysis.py::test_pace_analysis_is_time_weighted_user_scoped_and_ignores_the_future` |
