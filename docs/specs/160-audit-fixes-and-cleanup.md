# SPEC-160：全面稽核的潛在問題修正與冗餘清理

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-157](157-race-results-review.md)（比賽紀錄跟著目標修改）、[SPEC-141](141-strava-conflict-hike-pace.md)（衝突連結的活動類型）、[SPEC-148](148-public-repo-secret-scope.md)（異地備份）、[SPEC-159](159-ci-test-speed-and-consolidation.md)（CI 分類）

## Problem

一次全盤稽核交叉核實出一批會真實踩到的問題：

- 映像以 `sh -c` 啟動 uvicorn，PID 1 是 shell，不轉發 SIGTERM；部署與休眠只能等 SIGKILL，lifespan 收尾與 SQLite WAL checkpoint 不會執行。
- 登出或換帳號後，帳號刪除密碼、目標賽事表單（下一個帳號可能誤存前一個帳號的比賽）、管理員邀請碼／臨時密碼、完賽時間表單與週負荷 16 週視窗留在畫面或狀態裡。
- 同一天把目標賽事改成別的距離時，已記錄的完賽時間照搬過去（5K 的 23 分鐘變成全馬成績），之後帳號備份匯出因 `BackupRaceResult.validate_finish` 全部失敗。
- 備份還原快速切換模式又換檔時，前一個預覽仍佔住伺服器唯一的預覽名額，第二個預覽得到 429，「套用」按鈕停用（也是 WebKit `frontend_workspace.cjs` 偶發逾時的原因）。
- 舊版開機保險絲以 `style.display` 判斷畫面已顯示，但畫面早已改用 `hidden`，於是 `app-boot.js` 載入失敗時它立刻收掉開機畫面與 12 秒逾時提示，只剩空白頁。
- 異地備份與部署前快照在剛喚醒的機器上偶爾 SSH 失敗，沒有重試，而且逾時、無法啟動 CLI 與非零退出碼都是同一句錯誤。
- 跨午夜或改時區只讓兩個資源失效，比賽準備、比賽紀錄、訓練趨勢、年度回顧、輪替時間線與配速分析停在昨天。
- AI 聊天先扣額度才檢查模型；同一封驗證碼可被兩個並行請求各用一次；LLM client 與中斷的串流沒有明確關閉；還原預覽把健行算成新月份；Strava 補時間以 CSV 的類型而非既有紀錄的類型檢查配速，健行時間會寫進路跑紀錄。
- 本機工作區的暫時錯誤永不清除、會帶到下一個帳號；登出剛好發生在寫入同步租約時，租約要 120 秒後才失效。
- E2E 單一伺服器已用掉 20 次中的 19 次登入額度；開發依賴升級會觸發瀏覽器測試與部署；測試用的 `httpx2` 與正式版本不同。
- 另有一批零引用或重複的程式碼。

## Goals

- 每一項問題以最小修改修正，並各有回歸測試或可執行的檢查。
- 刪除確認零引用的程式碼；外部行為不變。

## Non-goals

- 稽核所列的 `schemas.RunUpdate` 欄位的 `None` 檢查不是死碼：用戶端送出明確的 `null` 時會執行，保留。
- 不改資料庫 schema、API 路由或備份格式。

## Proposed design

- `Dockerfile` 以 `exec uvicorn` 啟動。
- 前端：`resetAuthInputs` 加入 `delete-account-password`；`race-goal-form`、`race-results`、新的 `admin-panel` 與 `weekly-window` feature reset 收起表單並清空值；`resumeCalendarDay` 失效 `CALENDAR_DAY_RESOURCES`（9 個依今天計算的資源）；開機保險絲同時檢查 `hidden` 與 `style.display`。
- 還原控制器讓目前的預覽遇到 429 時依 400／1000／2000 ms 重試；前一個請求照常完成，回來的預覽照舊刪除（中止請求會留下用戶端拿不到 token 的預覽）。
- `follow_goal_edit` 在新距離下配速不合理時清除完賽時間（仍保留比賽與目標欄位）。
- `offsite_backup._fly_command` 最多試 3 次（間隔 10、30 秒），錯誤分別寫出逾時、CLI 無法啟動與退出碼，仍不轉出遠端輸出；部署前快照在 workflow 內重試 3 次。
- `routers/agent.py` 先檢查模型再扣額度；`email_codes._redeem` 在同一交易內比對並刪除相符的驗證碼；`llm.call_llm_stream` 關閉 client，`agent._stream_model_turn` 在 `finally` 關閉 provider 串流。
- `strava_import` 的既有紀錄 tuple 帶入 `activity_type`（`ManualRun`），補時間與連結時以既有紀錄的類型檢查配速。
- `account_import_plan` 的 `new_months` 只計訓練類型的新跑步。
- 工作區：讀取恢復正常時清除讀取錯誤，換帳號時清除儲存錯誤（儲存本身不可用除外）；租約寫入後 session 已結束時立即歸還租約。
- E2E 伺服器放寬登入速率上限；CI 分類把 `requirements-dev.*` 與 `pyproject.toml` 視為不需瀏覽器測試、不部署；開發鎖定檔的 `httpx2` 與正式版同為 2.13.1。
- 清理：`DEFAULT_YEARLY_GOAL_KM`、`highlights._km_between`（改用 `sum_run_distance`）、`insights` 重複的日期過濾與指標計算、`operations` 不可達分支、`goals`／`read_models.shoes` 算完就丟的變數、`routers/runs.py` 重複的 Idempotency-Key 宣告、數個前端死變數與不需要的 `export`、空的 `#race-target-hint`、不會出現元素的 CSS 與重複媒體查詢、頁面載入時第二次 `GET /auth/me`（改由 `appShown` 的 `me` 傳入）與重複設定的日期上限、被 `release_check.py` 取代的 `scripts/smoke_test.py`；`check_architecture` 的 router 寫入檢查涵蓋全部 router，stop hook 的版面檔案改為涵蓋所有前端來源。

## Security and data isolation

- 驗證碼改為單次使用，嘗試次數仍在比對前計入；錯誤訊息不變。
- 登出／換帳號不再留下前一個帳號的密碼欄、邀請碼、臨時密碼或表單資料。
- 異地備份錯誤訊息仍不含遠端輸出或憑證。所有 query 維持 `user_id` 篩選。

## Migration, rollout, and rollback

- Schema／資料 migration：無；schema 16 與備份 v7 不變。
- 上線與 smoke test：照常 `release-check`。
- 回滾：直接部署前一版 image；沒有資料相依。

## Acceptance criteria

- [x] AC-1：Given 已記錄 5K 成績的目標，When 同一天改成全馬，Then 完賽時間被清除且帳號仍可匯出；仍合理的距離保留時間。
- [x] AC-2：Given 一個還原預覽仍佔住伺服器，When 開始新的預覽，Then 新預覽遇到 429 會重試，非目前的預覽不再重試，舊預覽回來後被刪除。
- [x] AC-3：Given 開機畫面與隱藏的兩個畫面，When 舊版保險絲輪詢，Then 不收起開機畫面，直到其中一個畫面真的顯示。
- [x] AC-4：Given 剛喚醒的機器，When Fly CLI 逾時或失敗，Then 依序重試並在錯誤中寫出各次原因，不含遠端輸出。
- [x] AC-5：Given 跨日或改時區，When 回到前景，Then 所有依今天計算的資源失效。
- [x] AC-6：Given 被拒的模型，When 呼叫 AI 聊天，Then 不扣額度。
- [x] AC-7：Given 兩個並行的重設密碼請求帶相同驗證碼，Then 只有一個成功。
- [x] AC-8：Given 用戶端中斷或串流結束，Then provider 串流與 client 被關閉。
- [x] AC-9：Given 慢於 60:00/km 的健行時間，When 補到或連結到既有路跑紀錄，Then 不寫入時間；既有紀錄是健行時寫入。
- [x] AC-10：Given 備份只有健行的月份，When 合併預覽，Then 不算新月份，與實際匯入一致。
- [x] AC-11：Given 同步租約寫入時 session 結束，Then 租約立即歸還，下次登入馬上送出。
- [x] AC-12：Given 任何前端來源變更，Then stop hook 判定需要版面測試；所有 router 都受寫入檢查。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_race_results.py::test_a_same_day_distance_change_clears_a_time_it_makes_implausible` |
| AC-2 | `unit_tests/frontend/workspace.test.cjs::a restore preview retries while an earlier preview still holds the server` |
| AC-3 | `unit_tests/frontend/presentation-shell.test.cjs::the legacy boot poll waits until a view is really shown` |
| AC-4 | `unit_tests/test_offsite_backup.py::test_a_waking_machine_is_retried_and_each_failure_is_named` |
| AC-5 | `unit_tests/frontend/account-timezone.test.cjs::SPEC-147 a new account zone moves the run-date limit and the untouched default run date` |
| AC-6 | `unit_tests/test_reports.py::test_refused_chat_requests_never_spend_the_ai_quota` |
| AC-7 | `unit_tests/test_email_recovery.py::test_a_right_code_is_spent_before_the_slow_password_hash` |
| AC-8 | `unit_tests/test_agent.py::test_a_client_disconnect_closes_the_model_stream`、`unit_tests/test_agent.py::test_call_llm_stream_closes_its_client` |
| AC-9 | `unit_tests/test_strava_manual_match.py::test_backfills_and_automatic_links_check_the_stored_runs_type` |
| AC-10 | `unit_tests/test_account_restore.py::test_merge_preview_counts_no_new_month_for_a_hike` |
| AC-11 | `unit_tests/frontend/workspace.test.cjs::a session that ends while the lease is written gives the lease back` |
| AC-12 | `unit_tests/test_claude_stop_hook.py::test_layout_checks_only_run_for_layout_files`、`python3 scripts/task.py architecture-check` |
