# SPEC-192：專案檢查找出的錯誤修正

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-152](152-plan-run-balance.md)（課表每次跑步的上下限）、[SPEC-179](179-version-used-without-a-tag.md)（用過的版號）、[SPEC-093](093-project-review-hardening.md)（AI 對話不占用連線）

## Problem

一份全專案檢查列出一百多項發現。逐項對照程式後，以下是確實會影響使用者或部署的錯誤：

- 匯出失敗時畫面沒有任何訊息；帳號或密碼打錯時顯示英文。
- 還原 10 MB 備份沿用一般請求的 20 秒時限，慢的網路一定失敗。
- 在另一個分頁登入，會清空這個分頁還沒送出的登入表單。
- 連線時新增跑步被伺服器拒絕，表單照樣清空，看起來像已存好；跑步其實停在「待送出」。
- Chart.js 沒載入時，比賽目標表單、熱力圖與花費年份也跟著不能用。
- 減量週的輕鬆跑可能比長距離還長（例如 12 km 週：長距離 4、比賽配速 3、輕鬆 5）。
- 同一雙鞋的壽命進度，鞋櫃用兩位小數、提醒用一位，89.96% 一邊是「準備換鞋」一邊不是。
- 向 OpenRouter 抓模型清單時（最長 30 秒）仍占著資料庫連線。
- `version-check` 不檢查 `cache_name` 是否換新，也不檢查 `service-worker.js` 本身。

## Goals

- 修正上述錯誤，並修正同一份檢查中較小的錯誤與過時文件。
- 每個行為修正都有在舊程式上會失敗的測試。

## Non-goals

- 不做大規模重構：拆分大型 script、減少跨 script 名稱、把模型目錄移出 `llm.py`。這些不改變行為，與修正混在一起會難以檢查與回滾。
- 不改變補鞋建議的規則：同類別有其他現役鞋就不建議補鞋，即使那雙也快到壽命。

## Proposed design

- 課表：`race_plan_runs._given_to_easy_runs()` 在輕鬆跑需要多一次、但每次不到 3 km 時，由品質跑讓出差額，每次品質跑至少留 1 km。
- 壽命進度：`shoe_metrics()` 改用 `lifecycle_usage_percent()`，API 與匯出的進度都是一位小數。
- AI 路由：先取出使用者 ID 與今天的日期，歸還連線，再檢查模型。`llm.configure()` 清除舊的模型清單；沒有 API key 時不核准任何模型。沒有提供工具時，模型寫出的工具呼叫不執行。
- 版本衝突：跑步與月跑量先比對 `expected_version` 再檢查欄位，過期的編輯一律回 409。
- 年度回顧：跨 1 月 1 日的那一週在兩年的回顧都算整週；今年只計算今天以前購入的鞋。
- 圖表：只有 `appCharts.drawChart()` 檢查 Chart.js 是否存在，其他功能照常顯示。
- 新增跑步：伺服器拒絕時，從待送佇列取回，留在表單並顯示原因；連不上伺服器時仍留在佇列。
- 關機：`create_app` 自己開的連線池在結束時關閉，注入的 engine 由呼叫者負責。

## Security and data isolation

- 沒有新的 API 或資料表；新查詢都帶 `user_id`。
- 沒有提供工具的對話不再讀取使用者資料。
- 忘記密碼的寄送請求在重新打開表單時取消，前一個帳號的結果不會顯示給下一個帳號。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 17、備份 v7 不變。
- 上線與 smoke test：部署後由 `release-check` 確認 v5.8.8 的資產。
- 回滾方式與資料相容性：直接部署 v5.8.7 映像即可。

## Acceptance criteria

- [x] AC-1：Given 長距離很短的減量週，When 產生課表，Then 輕鬆跑不超過長距離、每次至少 3 km，總和不變。
- [x] AC-2：Given 進度 89.96% 的鞋，When 讀取鞋櫃與提醒，Then 兩邊都是 90.0%。
- [x] AC-3：Given 連線池只有一條連線，When AI 路由正在抓模型清單，Then 其他請求仍可查詢資料庫。
- [x] AC-4：Given 設定更換或沒有 API key，When 選擇模型，Then 不沿用舊清單，也不核准模型。
- [x] AC-5：Given 沒有提供工具的對話，When 模型仍寫出工具呼叫，Then 不執行，只顯示文字。
- [x] AC-6：Given 過期的跑步或月跑量編輯，When 欄位同時不合理，Then 回 409 而不是 400。
- [x] AC-7：Given 跨年的一週、今年之後才購入的鞋、目標開始前的年份、平手的里程與未來月份，When 讀取統計，Then 數字一致且不受讀取順序影響。
- [x] AC-8：Given 新版號沿用舊的 `cache_name`，或只改了 `service-worker.js`，When 執行 `version-check`，Then 失敗並說明原因。
- [x] AC-9：Given 應用程式關閉，When 連線池由 `create_app` 建立，Then 關閉它；注入的 engine 不動。
- [x] AC-10：Given 匯出失敗、帳密錯誤、沒有本機儲存或較舊的異動載入失敗，When 操作結束，Then 畫面顯示中文原因，已顯示的內容保留。
- [x] AC-11：Given 連線中新增的跑步被伺服器拒絕，When 送出結束，Then 表單保留內容並顯示原因，佇列沒有這筆；連不上時則留在佇列。
- [x] AC-12：Given 未登入的分頁正在輸入，When 另一個分頁登入，Then 輸入內容保留。
- [x] AC-13：Given Chart.js 沒有載入，When 打開各分頁，Then 只缺圖表，卡片、表格與表單照常。
- [x] AC-14：Given 連點邀請碼按鈕、重新打開忘記密碼、按 Escape 取消表格編輯、月報產生中重載模型清單，或還原帳號，When 操作結束，Then 不重複送出、不留下舊結果或草稿，月報選單維持鎖定且報告會更新。
- [x] AC-15：Given 10 MB 的備份，When 預覽或還原，Then 使用檔案傳輸的 90 秒時限。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_race_plan.py::test_quality_runs_give_way_so_easy_runs_stay_under_a_short_long_run` |
| AC-2 | `unit_tests/test_statistics_consistency.py::test_the_shoe_list_and_the_alerts_use_one_rounded_usage` |
| AC-3 | `unit_tests/test_connection_pool.py::test_ai_routes_hold_no_connection_while_the_model_list_is_fetched` |
| AC-4 | `unit_tests/test_llm.py::test_a_new_configuration_forgets_the_model_list_of_the_old_key`、`unit_tests/test_llm.py::test_no_model_is_approved_without_a_key` |
| AC-5 | `unit_tests/test_agent.py::test_a_tool_never_runs_when_none_was_offered` |
| AC-6 | `unit_tests/test_api.py::test_an_out_of_date_edit_is_refused_before_its_fields_are_judged` |
| AC-7 | `unit_tests/test_highlights.py::test_a_week_across_new_year_counts_whole_in_both_reviews`、`unit_tests/test_highlights.py::test_a_year_in_progress_counts_only_shoes_bought_so_far`、`unit_tests/test_goals.py::test_the_years_before_the_goal_have_nothing_to_catch_up_on`、`unit_tests/test_statistics_consistency.py::test_equal_kilometres_order_shoes_by_id`、`unit_tests/test_statistics_consistency.py::test_the_month_before_a_future_month_ends_today`、`unit_tests/test_trends.py::test_a_window_ending_earlier_in_the_latest_week_has_no_later_weeks`、`unit_tests/test_tools.py::test_a_blank_shoe_name_asks_about_every_category` |
| AC-8 | `unit_tests/test_check_version.py::test_a_new_version_needs_a_cache_name_of_its_own`、`unit_tests/test_check_version.py::test_a_changed_service_worker_alone_needs_a_new_version` |
| AC-9 | `unit_tests/test_app_factory.py::test_shutdown_closes_only_the_engines_create_app_opened` |
| AC-10 | `unit_tests/frontend/review-cleanup.test.cjs::SPEC-192 an export error is shown, not only written`、`unit_tests/frontend/auth-editors.test.cjs::SPEC-172 a refused sign-in or sign-up field is named instead of [object Object]`、`unit_tests/frontend/workspace.test.cjs::SPEC-192 clearing without local storage explains itself instead of failing`、`unit_tests/frontend/workspace.test.cjs::SPEC-192 older history that fails to load leaves the rows above it` |
| AC-11 | `unit_tests/frontend/workspace.test.cjs::SPEC-192 a run the server refuses goes back to its form, one it could not reach waits in the queue` |
| AC-12 | `unit_tests/frontend/reliability.test.cjs::SPEC-192 a sign-in elsewhere leaves a signed-out tab and its half-typed form alone` |
| AC-13 | `unit_tests/frontend/review-cleanup.test.cjs::SPEC-192 without Chart.js only the charts are missing` |
| AC-14 | `unit_tests/frontend/account.test.cjs::SPEC-192 a second click on an invite waits for the list instead of asking for a deleted one`、`unit_tests/frontend/account-email.test.cjs::SPEC-192 a code request left behind never answers for the next account`、`unit_tests/frontend/review-cleanup.test.cjs::SPEC-192 Escape in a table cell drops its draft too`、`unit_tests/frontend/crud-reports.test.cjs::SPEC-174 model menus ignore answers of an ended session and only the newest load draws`、`unit_tests/frontend/crud-reports.test.cjs::SPEC-174 the report month follows the account until one is picked, and signing out clears it` |
| AC-15 | `unit_tests/frontend/workspace.test.cjs::SPEC-192 a restore gets the time a 10 MB file needs` |
