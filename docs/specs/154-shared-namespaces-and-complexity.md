# SPEC-154：共用狀態收進命名空間、功能之間不再直接引用、複雜度上限降到 9

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-100](100-architecture-ratchet.md)（只准變少的耦合基準）、[SPEC-145](145-frontend-feature-decoupling.md)（共用格式化命名空間）、[SPEC-149](149-app-api-namespace.md)（transport 命名空間）

## Problem

- `architecture_ratchet.json` 記錄 118 個被其他 script 使用的頂層名稱，其中 23 個來自 `app-state.js`：本機儲存、運動類型與配速上下限、日曆，以及只有一個 script 在用的主題狀態與支出年份。讀功能的程式時看不出 `localDateISO` 或 `readStoredValue` 從哪裡來。
- `authToken` 被 8 個 script 直接讀取，`currentUser` 被 5 個，token 從很多地方流出；`app-agent.js` 與 `app-reports.js` 甚至自己組 `Authorization` 標頭。
- 功能之間仍有直接引用：`app-run-insights.js` 直接讀 `app-runs.js` 的 `runController.state`、`selectedRunMonth`、`RUN_PAGE_SIZE` 與 `runShoe`，能改寫跑步紀錄的狀態；`app-strava.js` 用 `runShoe`／`allRunShoes`；`shoeLabel` 放在生命週期 bridge 裡；新帳號引導直接呼叫 goals 的 `toggleGoalSettings`。
- `read_models/race_plan.py` 長到 443 行，其中約 100 行是 SPEC-151／152 把一週拆成每次跑步的純計算。
- 後端與開發工具有 7 個函式剛好卡在複雜度上限 10。

## Goals

- `app-state.js` 對其他 script 提供三個凍結命名空間：`appStorage`（`readStoredValue` 等 4 個）、`runRules`（運動類型與配速上下限 6 個）、`appCalendar`（`appCalendarDate`、`localDateISO`）；成員沿用原本名稱，和 SPEC-149 的 `appApi` 一樣。主題狀態搬到唯一使用它的 `app-core.js`，支出年份搬到 `app-spending.js`。
- 其他 script 只透過 `captureAuthSession()` 讀身分：`token`（請求標頭）、`name`（顯示用、伺服器的拼法）、`account`；`authToken`、`currentUser` 只屬於 `app-session.js`。agent 與月報串流改用 `appApi.authHeaders()`。
- `app-runs.js` 對其他功能只提供唯讀的 `runLog`：`runPage()` 回傳凍結的當頁快照（rows、summary、offset、hasMore、day），另有 `selectedRunMonth`、`runShoe`、`allRunShoes`、`RUN_PAGE_SIZE`；跑步洞察與 Strava 不再碰 run controller。`shoeLabel` 移到 `shoeFormat`；新帳號引導的「設定目標」改用 goals 自己註冊的 `open-goal-settings` UI action。
- 跨 script 名稱由 118 降為 97，基準跟著調低。
- 把課表一週拆成每次跑步的計算移到 `read_models/race_plan_runs.py`（純計算，不查資料庫、不看日期）；`race_plan.py` 只呼叫 `runs_per_week()` 與 `week_targets()`。
- 拆開 7 個複雜度 10 的函式（`run_agent_stream`、`call_llm_stream`、`_migrate_legacy_owner`、`check_docs.main`、`inventory_errors`、`pull_backup` 與一個備份驗證測試），ruff 上限由 10 降為 9。

## Non-goals

- 不改任何畫面、API、計算結果、請求行為或課表的排法；不改 schema。
- 不改 `app-lifecycle.js` 的註冊函式（`registerPanel` 等），也不把 classic script 改成 ES module。
- 不移除被命名空間引用的頂層函式：它們留在原處，測試仍可抽出單一函式。

## Proposed design

- `app-state.js` 檔尾宣告 `appStorage`、`runRules`、`appCalendar`；19 個 script 的 56 處裸名稱改成 `命名空間.名稱`。`app-session.js` 載入時用 `appStorage.readStoredValue` 讀 token。
- `captureAuthSession()` 多回傳 `name`；9 個 script 的 `authToken`／`currentUser` 改為 `captureAuthSession().token`／`.name`（同一函式裡已經取得 session 時直接用它）。
- `app-runs.js` 檔尾：`function runPage()` 與 `const runLog = Object.freeze({ RUN_PAGE_SIZE, selectedRunMonth, runPage, runShoe, allRunShoes })`。
- 測試：`helpers.installApiNamespace(context)` 為 `appApi`、`appStorage`、`runRules`、`appCalendar`、`runLog` 安裝 Proxy，讀成員時回傳 context 自己的同名 binding（含測試以 `const` 宣告的名稱），`runLog.runPage()` 沒有替身時讀 context 的 `runController.state`；`captureAuthSession` 的替身缺 `token`／`name` 時補上讀取 context 的 `authToken`／`currentUser` 的 getter，並回傳替身原本的物件，讓 `value === session` 的判斷照舊成立。
- `scripts/architecture_ratchet.json`：`cross_script_names` 118 → 97；`pyproject.toml`：`max-complexity` 10 → 9。

## Security and data isolation

- 身分只從 `app-session.js` 的 `captureAuthSession()` 讀出，其他 script 無法讀到或改寫 `authToken` 變數本身（SPEC-109 的寫入檢查不變）；請求標頭統一由 transport 的 `authHeaders()` 產生。
- 跑步洞察與 Strava 拿到的是凍結快照，不能改寫 run controller 的狀態或請求編號。
- 不改資料邊界、權限、secret、備份或外部內容；後端只是函式拆分，查詢與交易不變。

## Migration, rollout, and rollback

- Schema／資料 migration：無（schema 15 不變）。
- 上線與 smoke test：`release-check` 的匿名 boot 與資產檢查；上線後登入、切換主題、新增一筆跑步、翻頁、看跑步洞察與月報、開 Strava 匯入的鞋款選單，並在新帳號引導按「設定目標」。
- 回滾方式與資料相容性：直接回滾前一版 image；前端資產隨 image 一起換，沒有資料或 API 相依。

## Acceptance criteria

- [x] AC-1：Given 載入 `app-state.js` 與 `app-session.js`，When 讀取命名空間與 `captureAuthSession()`，Then `appStorage`、`runRules`、`appCalendar` 是凍結物件且成員就是原本的函式與常數，session 帶有 `token` 與 `name`。
- [x] AC-2：Given `assets.json` 的每個其他 script，When 去掉註解後搜尋 app-state 的命名空間成員、主題狀態與支出年份、`authToken`／`currentUser` 與 run log 的名稱，Then 一個裸名稱都找不到（主題只在 `app-core.js`、支出年份只在 `app-spending.js`）；跨 script 名稱基準是 97。
- [x] AC-3：Given `runLog`，When 讀取 `runLog.runPage()` 並嘗試修改，Then 拿到凍結快照、run controller 不變；`shoeLabel` 屬於 `shoeFormat`；新帳號引導的「設定目標」由 goals 的 `open-goal-settings` 切到訓練分析並打開目標設定，引導程式不再提到 goals 或分頁函式。
- [x] AC-4：Given 一個規劃好的週（累積期 33 km、長跑 13 km、每週 4 次、半馬）與一個比賽週，When 呼叫 `race_plan_runs.week_targets()`，Then 拆成長跑 13、穩定 6、比賽配速 6、輕鬆 8 與比賽加 3 次輕鬆、距離剛好加總，且模組只依賴 `race_readiness` 與 `rounding`。
- [x] AC-5：Given `pyproject.toml`，When 執行 ruff，Then C901 上限是 9 且沒有任何豁免。
- [x] AC-6：Given 既有的前端回歸、課表、Agent、migration 與瀏覽器測試，When 改經命名空間與拆開的函式，Then 全部照舊通過。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/registries.test.cjs::SPEC-154 shared state helpers, the identity and the run log are frozen namespaces other scripts read` |
| AC-2 | `unit_tests/frontend/registries.test.cjs::SPEC-154 shared state helpers, the identity and the run log are frozen namespaces other scripts read`、`python3 scripts/task.py architecture-check` |
| AC-3 | `unit_tests/frontend/registries.test.cjs::SPEC-154 shared state helpers, the identity and the run log are frozen namespaces other scripts read`、`unit_tests/frontend/onboarding.test.cjs::SPEC-084 the step buttons open the shoe form, the run form, Strava and the goal settings` |
| AC-4 | `unit_tests/test_race_plan.py::test_a_week_is_split_into_runs_without_the_plan_or_the_database` |
| AC-5 | `unit_tests/test_architecture_boundaries.py::test_backend_complexity_is_linted_and_exemptions_only_shrink` |
| AC-6 | `unit_tests/frontend/reliability.test.cjs::SPEC-087 a browser that blocks site storage still starts and keeps the login in memory`、`python3 scripts/task.py frontend-e2e` |
