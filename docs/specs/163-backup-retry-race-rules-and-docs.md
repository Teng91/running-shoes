# SPEC-163：異地備份下載重試、比賽規則純模組與文件補齊

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-160](160-audit-fixes-and-cleanup.md)（異地備份重試）、[SPEC-162](162-race-goal-edge-fixes.md)（還原時比賽紀錄跟著目標）、[SPEC-148](148-public-repo-secret-scope.md)（異地備份）

## Problem

檢查 v5.6.3～v5.6.5 的修改後，找到一個程式風險、一處耦合與幾處沒跟上的文件：

- SPEC-160 讓異地備份的 Fly 呼叫失敗時重試，但下載每次都寫到同一個本機路徑。`flyctl ssh sftp get` 不覆寫已存在的本機檔案，所以下載中途斷線時，留下的半個檔案會讓後面兩次重試都失敗；只有連線一開始就被拒絕時重試才有用。
- SPEC-162 讓 `services/account_import_changes`（純計算的欄位修改）為了一個純函式 `goal_edit_patch` import `services/race_results`，把交易與資料庫程式也拉進來。
- 文件：
  - `docs/architecture.md` 的演進紀錄停在 v5.6.2，還寫「對五個寫入 router」做寫入檢查（SPEC-160 起是全部 router）。
  - `docs/testing-strategy.md` 少了 SPEC-159～162 的章節，還寫「5 個測試 job」（SPEC-159 起是 2 個）。
  - SPEC-159 在 CHANGELOG 與版本說明裡沒有任何紀錄。
  - README 沒寫驗證碼用過即失效（SPEC-160），更新模式還原的項目漏了比賽紀錄（SPEC-155），也沒寫還原時同一天的目標修改會帶到比賽（SPEC-162）。

## Goals

- 下載每次嘗試前先刪掉前一次留下的本機檔案，讓重試從乾淨的狀態開始。
- `goal_edit_patch` 移到不碰資料庫的 `backend/race_result_rules.py`，儲存目標與還原共用；`account_import_changes` 不依賴任何 service。
- 補齊上述文件，內容以目前的行為為準。

## Non-goals

- 不改 API、schema、備份格式、前端或任何計算結果。
- 不改重試次數與間隔（3 次，10、30 秒）。

## Proposed design

- `scripts/offsite_backup._fly_command` 新增 `partial: Path | None`：每次嘗試前 `unlink(missing_ok=True)`；`pull_backup` 下載快照與 checksum 時傳入本機路徑。快照指令不傳。
- 新模組 `backend/race_result_rules.py` 只依賴 `models` 與 `run_metrics`，提供 `goal_edit_patch`；`services/race_results.follow_goal_edit` 與 `services/account_import_changes._follow_goal_edit` 從這裡 import。
- 文件：`docs/architecture.md` 補 v5.6.3～v5.6.6 的演進紀錄與模組表；`docs/testing-strategy.md` 補 SPEC-159～163 章節並更正 job 數；CHANGELOG 與版本說明補 SPEC-159；README 補驗證碼、還原與比賽紀錄的說明與目錄樹。

## Security and data isolation

- 刪除的只有本次下載在 staging 目錄裡自己產生的檔案；已發布的備份與遠端快照不受影響，錯誤訊息仍不轉述遠端輸出。
- 模組搬移不改任何查詢；比賽紀錄的寫入仍在原本的帳號範圍與交易內。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 16 與備份 v7 不變。
- 上線與 smoke test：`release-check`；異地備份由下一次每日排程驗證。
- 回滾方式與資料相容性：直接部署前一版 image；異地備份腳本 revert 即可，沒有資料相依。

## Acceptance criteria

- [x] AC-1：Given 第一次下載中途斷線留下半個檔案、flyctl 拒絕覆寫既有檔案，When 重試，Then 第二次嘗試前半個檔案已刪除，下載成功。
- [x] AC-2：Given `race_result_rules.py` 與 `services/account_import_changes.py`，When 檢查 import，Then 兩者都不依賴任何 service、SQLAlchemy 或 FastAPI，比賽紀錄與還原的行為不變。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_offsite_backup.py::test_a_download_cut_off_midway_is_retried_from_a_clean_file` |
| AC-2 | `unit_tests/test_architecture_boundaries.py::test_pure_race_rules_and_import_patches_need_no_service`、`unit_tests/test_account_restore.py::test_an_update_restore_carries_a_same_day_goal_change_to_its_race` |
