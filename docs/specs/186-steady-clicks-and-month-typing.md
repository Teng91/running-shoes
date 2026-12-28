# SPEC-186：按下按鈕時畫面不動，年份打到一半不讀取

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-185](185-theme-form-loss-and-strava-date-edits.md)（同一類「點擊被吃掉」）、[SPEC-046](046-cold-start-purchase-date-warnings-and-browser-probe.md)（購鞋日提醒）、[SPEC-156](156-shared-state-ownership.md)（`appShell`）

## Problem

v5.8.1 總檢查時以 Playwright 的 Chromium 與 WebKit 重現，按鈕按住 80～90 毫秒：

1. **跑鞋表格雙擊里程後，直接按另一列的「編輯」沒反應**。輸入框在按下的瞬間失去焦點，表格立刻重建，按鈕在放開前已被換掉，瀏覽器就不送出 `click`。沒改數字時每次都發生。
2. **從別的視窗切回來，第一下就按「編輯」可能沒反應**。取得焦點會重新讀取資料並重畫。回應比放開滑鼠早時（實測約 60 毫秒內）4 次有 4 次失敗。
3. **Safari 上，日期早於購鞋日時第一次按「新增」或「儲存」沒反應**。Safari 在按下按鈕時才回報輸入的日期，提醒文字出現後把按鈕往下推 16～42 px。
4. **Chromium 用鍵盤輸入月份的年份會閃過載入錯誤**。年份打到一半時欄位依序是 0002、0020、0202，每次都讀取，跑步列表得到 6 個 422，月報多 3 個請求。

前三項原因相同：按下與放開之間，被按的按鈕被換掉或移走。

## Goals

- 按下與放開之間畫面不重畫、不移動，第一次點擊就有效。
- 由外殼統一處理，之後的新功能不必各自防範。
- 年份還沒打完時不讀取，也不顯示錯誤。

## Non-goals

- 用鍵盤（空白鍵）按按鈕時不延後重畫。
- 按住超過 1 秒才放開時不保證，避免畫面一直停住。
- 月份打到一半的有效值（例如先出現 1 月再變 12 月）仍會各讀一次。
- 表格內的修改還在儲存時就開啟同一雙鞋的編輯表單，仍會在儲存時被要求重新載入（既有行為，不會覆蓋資料；v5.8.3 由 [SPEC-187](187-edit-after-inline-save.md) 修正）。

## Proposed design

- **`appShell.afterPress(draw)`**（`app-core.js`）：沒有按住時立即執行；按住時排隊，等 `click` 送出後依序執行。`pointerdown`／`mousedown` 開始，`pointerup`／`mouseup`／`pointercancel` 結束。滑鼠的 `click` 與放開在同一個事件內，所以等 0 毫秒；觸控的 `click` 較晚，等 100 毫秒。收不到放開事件（例如跳出右鍵選單）時 1 秒後自動結束。
- **重畫入口**：`refreshPanels()` 與 `renderActivePanel()` 經過 `afterPress`。讀取資料後才重畫的 `loadPanelData()`、首頁分析、年度目標與總跑量，先 `await new Promise(appShell.afterPress)` 再確認請求仍是最新的。
- **日期提醒**：購鞋日提醒與比賽課表說明只在 `change` 動作裡經過 `afterPress`。
- **登出**：`resetPanelRendering()` 丟棄還在排隊的重畫，不會在登出後讀取資料（SPEC-185 的 401 問題）。
- **編輯表單**：按鈕的 `data-index` 對應畫出當時的那一列，`shoeInRow()` 再以鞋款 ID 取最新資料，延後重畫期間到達的新版本不會造成版本衝突。
- **月份**：`appCalendar.isChosenMonth()` 只接受 API 允許的 1900～2100 年。未完成時跑步列表沿用上次讀取的月份，月報不讀取。離開欄位時（`focusout`）恢復成列表或報告的月份。清空跑步月份仍代表本月。

## Security and data isolation

- 沒有新的 API、查詢或儲存內容。
- 排隊的重畫屬於當時的登入，登出或換帳號時丟棄。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 17、備份 v7 不變。
- 上線與 smoke test：部署後由 `release-check` 確認 v5.8.2 的資產。
- 回滾方式與資料相容性：直接部署 v5.8.1 映像即可。

## Acceptance criteria

- [x] AC-1：Given 按住按鈕，When 資料到達或表格需要重畫，Then 重畫等到點擊送出後才執行；放開事件遺失時 1 秒後自動執行；登出時丟棄。
- [x] AC-2：Given 跑鞋表格正在編輯里程，或剛切回視窗，When 第一次按「編輯」，Then 開啟正確的表單，內容是該鞋款的最新資料。
- [x] AC-3：Given 剛輸入早於購鞋日的日期，When 第一次按「新增」，Then 紀錄送出，提醒在點擊後才出現。
- [x] AC-4：Given 月份欄位的年份還沒打完，When 欄位回報變更，Then 不讀取也不顯示錯誤；打完後只讀取一次；離開欄位時恢復原本的月份。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/steady-clicks.test.cjs::SPEC-186 a redraw asked for during a press runs right after its click`、`unit_tests/frontend/steady-clicks.test.cjs::SPEC-186 a touch waits for its late click, and a press without a release ends by itself`、`unit_tests/frontend/steady-clicks.test.cjs::SPEC-186 panels and their reads wait for the release; signing out drops what still waits` |
| AC-2 | `unit_tests/frontend/steady-clicks.test.cjs::SPEC-186 the edit button opens the newest data of the shoe its row was drawn for`、`unit_tests/frontend_presses.cjs`（`python3 scripts/task.py frontend-e2e`） |
| AC-3 | `unit_tests/frontend/steady-clicks.test.cjs::SPEC-186 the hints of a date field appear after the press that reported the date`、`unit_tests/frontend_presses.cjs`（`python3 scripts/task.py frontend-e2e`） |
| AC-4 | `unit_tests/frontend/steady-clicks.test.cjs::SPEC-186 an unfinished year asks for no runs, and leaving the field shows the listed month again`、`unit_tests/frontend/steady-clicks.test.cjs::SPEC-186 an unfinished year asks for no report, and leaving the field loads the month again`、`unit_tests/frontend_presses.cjs`（`python3 scripts/task.py frontend-e2e`） |
