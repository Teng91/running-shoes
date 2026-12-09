# SPEC-164：備份下載測試、純模組檢查、函式複雜度與文件更正

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-163](163-backup-retry-race-rules-and-docs.md)（下載重試與比賽規則純模組）、[SPEC-160](160-audit-fixes-and-cleanup.md)（Fly CLI 重試）、[SPEC-102](102-split-account-import.md)（還原步驟函式）、[SPEC-078](078-daily-encrypted-offsite-backup.md)（每日異地備份）

## Problem

檢查 v5.6.6 的修改後，程式沒有錯，但有幾處防護與文件不夠：

- SPEC-163 的測試只驗證 `_fly_command` 重試前會刪檔，沒有驗證 `pull_backup` 下載時真的傳入 `partial`；把那一行拿掉，所有測試照樣通過。
- 「純模組」規則放在單元測試裡，只看直接 import；其他依賴規則都在 `architecture-check`，而且會追到間接依賴。`race_result_rules.py` 若改成透過另一個模組碰到 service，檢查抓不到；`account_import_changes.py` 用相對 import 引用 service 也抓不到。
- `account_import_changes.build_changes`（v5.6.0 起）與 `race_goals.save_race_goal`（SPEC-162 起）的複雜度剛好是 ruff 的上限 9，下一個分支就會讓 lint 失敗；`build_changes` 也不再像 SPEC-102 說的「只依序呼叫步驟函式」。
- 文件：
  - `docs/architecture.md` 的 SPEC-102 段落列的還原步驟少了比賽紀錄與目標賽事。
  - 第 7.1 節還寫「排程…需另行設定」（v4.20.3 起每天自動執行），也沒寫 Fly CLI 重試與下載刪殘檔。
  - README 的每日異地備份段落沒寫重試，也沒說 GitHub 的排程常延後數小時（最近幾次 03:30 排定，實際 09:00～10:00 才開始）。

## Goals

- 測試確認快照與 checksum 的下載都把自己的本機目標交給重試清除，快照指令沒有。
- `architecture-check` 擁有純模組規則：`race_result_rules.py` 連間接依賴都不碰 service／FastAPI，`race_result_rules.py` 與 `account_import_changes.py` 自己（含相對 import）不 import service、SQLAlchemy 或 FastAPI。
- `build_changes` 與 `save_race_goal` 拆成步驟函式，複雜度降到 7 以下，行為不變。
- 更正上述文件。

## Non-goals

- 不改 API、schema、備份格式、前端、重試次數或任何計算結果。
- 不改 `backup_contract` 讀 `services.retention` 上限常數的依賴（所以 `account_import_changes` 的檢查只看它自己的 import）。

## Proposed design

- `unit_tests/test_offsite_backup.py` 的 Fly 替身記錄 `partial`，主流程測試比對每次呼叫：下載是自己的本機目標，快照是 `None`。
- `scripts/check_architecture.py` 新增 `PURE_RULE_MODULES`、`QUERY_FREE_MODULES` 與 `pure_module_violations()`，由 `check_feature_boundaries()` 呼叫；單元測試改成呼叫它，另以暫存目錄驗證間接依賴與相對 import 都會被抓到。
- `build_changes` 依序呼叫 `_goal_changes`、`_race_changes`（先備份的比賽，再目標賽事與同一天的修改）、`_report_changes`；`save_race_goal` 拆出 `_goal_values`、`_expected_version`、`_upsert_goal`，衝突訊息共用 `UPDATED_GOAL`。
- 文件：架構文件的 SPEC-102 段落、第 7.1 節與演進紀錄；README 的每日異地備份段落；AGENTS.md 兩個模組的說明；測試策略、CHANGELOG 與版本說明。

## Security and data isolation

- 只有測試、架構檢查與函式拆分；查詢、帳號範圍、交易與版本衝突的判斷不變。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 16 與備份 v7 不變。
- 上線與 smoke test：`release-check`。
- 回滾方式與資料相容性：直接部署前一版 image，沒有資料相依。

## Acceptance criteria

- [x] AC-1：Given 從 Fly 拉一份備份，When `pull_backup` 建立快照並下載快照與 checksum，Then 兩次下載都把自己的本機目標交給 `_fly_command` 清除，快照指令沒有。
- [x] AC-2：Given 純規則透過另一個模組碰到 service，或還原欄位修改以相對 import 引用 service，When 執行架構檢查，Then 兩者都被列出；清單上的模組改名或刪除時寫出是哪一個，而不是丟出 traceback；目前的程式沒有任何違規。
- [x] AC-3：Given 拆分後的 `build_changes` 與 `save_race_goal`，When 儲存目標與更新模式還原，Then 舊表單仍不能讓已刪除的目標復活，同一天的目標修改仍帶到那天的比賽。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_offsite_backup.py::test_offsite_pull_publishes_only_verified_restore_drilled_private_copy` |
| AC-2 | `unit_tests/test_architecture_boundaries.py::test_pure_rules_are_checked_transitively_and_patches_by_their_own_imports`、`unit_tests/test_architecture_boundaries.py::test_a_renamed_pure_module_is_named_instead_of_crashing`、`unit_tests/test_architecture_boundaries.py::test_pure_race_rules_and_import_patches_need_no_service`、`python3 scripts/task.py architecture-check` |
| AC-3 | `unit_tests/test_race_readiness.py::test_a_stale_form_never_brings_back_a_deleted_race_goal`、`unit_tests/test_account_restore.py::test_an_update_restore_carries_a_same_day_goal_change_to_its_race` |
