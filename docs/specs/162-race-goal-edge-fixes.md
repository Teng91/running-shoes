# SPEC-162：還原時比賽紀錄跟著同一天的目標更新，舊表單不再復活已刪除的目標

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-157](157-race-results-review.md)（比賽當天換目標、同一天的目標修改帶到比賽）、[SPEC-155](155-race-results.md)（比賽紀錄）、[SPEC-065](065-race-readiness.md)（目標賽事與版本檢查）

## Problem

審查後端邊界情況時，找到兩個目標賽事的缺口和一行過時註解：

- 在畫面上修改目標賽事、日期不變時，那天已記錄的比賽跟著更新（SPEC-157 的 `follow_goal_edit`）。以備份「更新模式」還原時，目標在同一天被改成別的距離或目標時間，比賽紀錄卻不動：目標是半馬，那天的比賽仍是全馬，差距也用舊的目標時間算。
- 在一個分頁刪除目標賽事後，另一個分頁的舊表單帶著舊版本號儲存，伺服器找不到目標就直接新增，已刪除的目標被復活；刪除時版本不符會回 409，儲存卻不會。
- `account_restore.discard_expired_previews` 的註解寫每個帳號最多 64 MiB，實際上限是每份備份 10 MiB、每個帳號的預覽合計 30 MiB。

## Goals

- 更新模式還原在同一天改了目標時，那天的比賽紀錄跟著更新，規則和儲存目標相同：時間保留，新距離下配速不合理的時間清除；備份帶有那天的比賽時，以備份的那筆為準。還原預覽把這筆算進「將更新的比賽紀錄」，並在說明裡寫出規則。
- 儲存目標時帶了版本號、目標卻已不存在，回 409「比賽目標已被刪除，請重新載入後再設定」；沒有目標的表單照舊送版本 0 新增。
- 註解改用常數名稱，不再寫死數字。

## Non-goals

- 不改 schema、備份格式、前端或 API 形狀。
- 只新增模式的還原照舊不覆寫既有的目標與比賽紀錄。

## Proposed design

- `services/race_results.goal_edit_patch(row, goal)`：同一天的目標修改要寫進那天比賽的欄位（沒變時為空），配速不合理的時間設為 `None`；`follow_goal_edit` 改用它。
- `services/account_import_changes.build_changes`：目標有變、`race_date` 沒變、帳號那天有比賽且備份沒有那天的比賽時，以 `goal_edit_patch` 算出比賽的修改放進 `changes.race_results`，預覽與執行共用。
- `services/account_import._import_race_results`：更新模式套用 `changes.race_results` 的每一筆修改（備份的比賽與跟著目標的比賽）。
- `services/race_goals.save_race_goal`：目前沒有目標且 `expected_version` 大於 0 時回 `Conflict`。
- 還原預覽的 `policy` 加上「同一天的目標修改時，那天的比賽紀錄跟著更新」。

## Security and data isolation

- 新的讀寫都在原本的帳號範圍內：還原只改接收帳號的比賽紀錄，目標儲存只查自己的目標。沒有新的欄位、請求或 secret。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 16 與備份 v7 不變。
- 上線與 smoke test：`release-check`。
- 回滾方式與資料相容性：直接部署前一版 image，沒有資料相依。

## Acceptance criteria

- [x] AC-1：Given 目標與那天的比賽是全馬，When 以更新模式還原同一天半馬目標的備份，Then 比賽紀錄變成半馬並保留時間，預覽算進一筆更新並說明規則；新距離下配速不合理的時間清除；備份帶有那天的比賽時以備份為準。
- [x] AC-2：Given 目標已在其他分頁刪除，When 舊表單帶著舊版本號儲存，Then 回 409 且目標仍是刪除狀態；送版本 0 時新增目標。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_account_restore.py::test_an_update_restore_carries_a_same_day_goal_change_to_its_race` |
| AC-2 | `unit_tests/test_race_readiness.py::test_a_stale_form_never_brings_back_a_deleted_race_goal` |
