# SPEC-155：比賽紀錄：記下完賽時間，換下一場目標時保留已結束的比賽與課表

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-119](119-race-training-plan.md)（訓練課表）、[SPEC-126](126-backup-race-goal.md)（備份含目標賽事）、[SPEC-128](128-race-goal-history.md)（目標賽事的異動歷史）、[SPEC-153](153-plan-after-race.md)（比賽後保留課表）

## Problem

- 目標賽事一次只有一場（SPEC-065）。SPEC-153 讓課表在比賽後保留，但跑者一設定下一場比賽，上一場的目標、預估與整份課表就消失，看不到自己這幾場比賽跑得如何、課表完成多少。
- 比賽成績只存在跑步紀錄裡（移動時間，通常和正式成績不同），沒有地方記下正式完賽時間，也無法和當時的目標與預估比較。

## Goals

- 比賽當天起，可以為目前的目標賽事記下正式完賽時間；比賽當天有一筆不短於比賽距離的跑步時，提供它的時間（移動時間）讓跑者一鍵帶入再修改。
- 把目標換成另一場比賽或刪除目標時，比賽日已過的目標自動存成一筆比賽紀錄（沒有完賽時間）；已記錄過時間的比賽不會被覆蓋。
- 「比賽紀錄」列出每一場已結束的比賽：目標、完賽時間與配速、與目標和預估的差距、課表達成／部分完成週數；每一場都可以看課表（依實際跑步重算，和比賽隔天一樣）、修改或清除完賽時間、刪除（可從異動歷史復原）。
- 比賽紀錄納入帳號備份（v7）與 AI 教練的 `race_training_plan` 工具。

## Non-goals

- 不改目標賽事一次一場的設計，也不能同時規劃兩場比賽；不改課表的排法與達成規則。
- 不把比賽紀錄算進個人最佳（個人最佳仍只看跑步紀錄，SPEC-136）。
- 不保存課表的快照：課表一律依跑步紀錄重算，事後修改那幾週的跑步會反映在紀錄裡。

## Proposed design

- 資料：新資料表 `race_results`（schema 16）：複製目標賽事的欄位（名稱、日期、距離、目標時間、參考成績與氣溫、課表週數），加上可為 NULL 的 `finish_seconds` 與 `version`；`(user_id, race_date)` 唯一，每個帳號最多 200 場（`retention.RACE_RESULTS_PER_USER`，額滿時拒絕新增、不自動刪除）。
- 寫入：`services/race_results.py`
  - `record_result`：比賽當天起把目前目標的欄位與完賽時間寫入當天那一筆（有就更新）；
  - `keep_finished_goal`：`race_goals.save_race_goal`（換成不同日期）與 `delete_race_goal` 在同一個交易裡先保存比賽日已過的目標，已存在的那天不變；
  - `update_result`、`delete_result` 以 `expected_version` 檢查。
  - 完賽時間的配速必須在每公里 1:00–60:00。
- 讀取：`read_models/race_results.py`
  - 預估是存下來的參考成績以 Riegel 換算；差距是完賽減目標或預估（負數是比較快）。
  - 課表以 `race_plan.build_plan` 依 `race_plan.training_runs`（和目前課表同一份跑步）重算，列表只讀每場比賽前 30 週到比賽週的跑步。
  - `current_race` 在比賽當天起回傳目前目標的紀錄與比賽當天的跑步。
- API：
  - `GET /api/race-results`（`current` 與 `races`）；
  - `POST /api/race-results`（目前目標，可帶 `expected_goal_version`）；
  - `PUT`／`DELETE /api/race-results/{result_id}`；
  - `GET /api/race-results/{result_id}/plan`（和 `GET /api/analytics/race` 一樣的 `goal`、`zones`、`plan`）。
- 稽核與復原：`race_results` 加入 `audit_schema.AUDITED`；刪除可從異動歷史復原，那天已經又有紀錄時拒絕；事件不放進備份（和目標賽事一樣）。
- 備份 v7：`race_results` 陣列（不含 id 與 version），v6 以前的備份不能帶；還原以比賽日期對應，合併只新增，更新模式覆寫欄位，並受 200 場上限限制；還原預覽有比賽紀錄時列出新增、更新與相同的場數。
- 前端：
  - 新的 `app-race-results.js` 畫出「比賽紀錄」表格、完賽時間表單（比賽當天的跑步可一鍵帶入）與已保存比賽的課表；
  - 課表沿用 `runtime/race-plan-view.mjs`，已保存的比賽（`kept`）不顯示「調整比賽」的建議；
  - 共用格式函式 `paceClock`、`zoneColor`、`zoneRangeText`、`racePlanFormat` 移到 `raceFormat`；
  - 目標賽事的儲存、刪除、跑步變更與異動復原都讓 `race-results` 快取失效。
- AI 工具：`race_training_plan` 加上 `finished_races`（不含參考成績欄位）與欄位說明，沒有目標賽事時也回傳。

## Security and data isolation

- 每個查詢與異動都帶目前帳號的 `user_id`；別人的紀錄 id 一律回 404，課表也只讀自己的跑步。
- 刪除帳號會刪掉 `race_results`（`delete_account` 刪除所有帶 `user_id` 的資料表）；備份不含 id、version 或使用者識別，匯入時驗證欄位、配速、日期唯一與數量上限。
- 不新增 secret 或外部呼叫；AI 工具只讀後端算好的欄位。

## Migration, rollout, and rollback

- Schema／資料 migration：schema 16 新增 `race_results` 資料表（`migrations._migrate_schema_sixteen`），既有資料不變；稽核 trigger 啟動時重建。上線前 CI 會先在 volume 上快照資料庫。
- 上線與 smoke test：`release-check` 確認 schema 16 與 API contract；上線後設定一場已過的比賽、記錄成績、換成下一場，確認「比賽紀錄」出現這兩場且課表可展開。
- 回滾方式與資料相容性：先停止寫入並確認 schema-16 備份，再執行 `scripts/rollback_schema_sixteen.sql`：刪除 `race_results` 與它的異動事件（schema-15 程式不認得這張表，留著會讓刪除帳號因外鍵失敗），schema 改回 15，再回滾到 v5.5.6 image。比賽紀錄保留在快照與 v7 備份；v7 備份不能匯入 v5.5.6。

## Acceptance criteria

- [x] AC-1：Given 目標賽事與比賽當天一筆 21.3 km 的跑步，When 比賽前、當天記錄完賽時間，Then 比賽前回 400；當天 `current` 提供那筆跑步、記錄後回傳完賽配速與目標、預估的差距，再記錄一次更新同一筆，版本不符回 409、配速不合理回 400，別的帳號看不到也不能記錄。
- [x] AC-2：Given 比賽日已過的目標，When 換成另一場、只改目標時間、更換尚未到的比賽、刪除已記錄時間的目標，Then 只有比賽日已過且換成別天或刪除時才保存，已保存的比賽與時間不被覆蓋。
- [x] AC-3：Given 一場已保存的比賽與它前後的跑步，When 幾個月後讀它的課表與列表摘要，Then 課表與比賽隔天建立的課表相同（比賽後的跑步不影響），摘要的達成週數與課表一致，別的帳號讀不到。
- [x] AC-4：Given 一場已保存的比賽，When 依版本修改、清除完賽時間、刪除並從異動歷史復原，Then 版本不符回 409、別的帳號回 404，刪除的紀錄回來；那天又被保存過時復原回 409。
- [x] AC-5：Given 200 場比賽紀錄，When 記錄新的比賽或替換比賽日已過的目標，Then 記錄被拒絕、替換時不再保存，既有紀錄不會被刪。
- [x] AC-6：Given 已保存的比賽，When AI 教練讀 `race_training_plan`（有或沒有目標賽事），Then 回傳相同的 `finished_races`，不含參考成績欄位。
- [x] AC-7：Given 帶有比賽紀錄的帳號，When 匯出並合併或更新還原到另一個帳號，Then 備份是 v7、不含 id 與版本，合併只新增、更新才覆寫，還原預覽列出新增、更新或相同的比賽紀錄數；v6 備份、重複日期、不合理配速或多餘欄位會被拒絕。
- [x] AC-8：Given schema 16 的資料庫，When 執行 `rollback_schema_sixteen.sql` 再升級，Then 回到 15 時 `race_results` 與它的異動事件被移除、目標賽事保留，腳本不能重複執行，再升級後資料表重新建立。
- [x] AC-9：Given 比賽紀錄資料，When 顯示比賽紀錄、記錄或修改成績、看課表與刪除，Then 表格列出差距與課表達成，目前目標用 `expected_goal_version`、已保存的比賽用 `expected_version`，課表沿用同一個排版且不顯示下一場的建議。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_race_results.py::test_a_result_is_recorded_from_race_day_and_compared_with_the_goal_and_prediction` |
| AC-2 | `unit_tests/test_race_results.py::test_a_finished_race_is_kept_when_the_next_goal_replaces_it_or_the_goal_is_deleted` |
| AC-3 | `unit_tests/test_race_results.py::test_a_finished_race_shows_its_plan_as_it_stood_after_the_race` |
| AC-4 | `unit_tests/test_race_results.py::test_a_kept_race_can_be_corrected_deleted_and_recovered_from_history` |
| AC-5 | `unit_tests/test_race_results.py::test_the_history_keeps_at_most_two_hundred_races` |
| AC-6 | `unit_tests/test_race_results.py::test_the_race_plan_tool_lists_finished_races_with_and_without_a_goal` |
| AC-7 | `unit_tests/test_account_restore.py::test_backup_v7_round_trips_finished_races`、`unit_tests/test_account_restore.py::test_only_v7_archives_carry_valid_finished_races`、`unit_tests/frontend/race-results.test.cjs::SPEC-155 a backup preview names the finished races it adds or updates` |
| AC-8 | `unit_tests/test_migrations.py::test_schema_sixteen_adds_finished_races_and_rolls_back_dropping_them` |
| AC-9 | `unit_tests/frontend/race-results.test.cjs::SPEC-155 finished races list their gaps and plan completion, with the goal race waiting to be recorded`、`unit_tests/frontend/race-results.test.cjs::SPEC-155 recording sends the goal version, a correction the race version, and the race-day run fills the time`、`unit_tests/frontend/race-results.test.cjs::SPEC-155 a kept race shows its plan with the goal plan layout and can be deleted` |
