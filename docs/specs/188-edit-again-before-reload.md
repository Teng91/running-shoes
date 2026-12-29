# SPEC-188：存完後馬上再改同一筆，不必等列表更新

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-187](187-edit-after-inline-save.md)（表格內儲存還沒完成時的同類問題）、[SPEC-155](155-race-results.md)（比賽成績）、[SPEC-186](186-steady-clicks-and-month-typing.md)（按住時不重畫）、[ADR-0007](../adr/0007-draft-rebase-resource-store-and-browser-deadlines.md)

## Problem

v5.8.3 以 Playwright 的 Chromium 與 WebKit 重現。存檔成功後表單關閉，但列表要等重新讀取才更新；API 每個回應延遲 400、800 毫秒、存完 0.1 秒就再打開時，下列情況每次都發生，延遲 150 毫秒時偶爾發生：

1. **跑步表單存完再打開**：顯示存檔前的數字，儲存回 409。改成按「刪除」也回 409。
2. **跑鞋表單存完再打開**：同樣顯示舊資料並回 409；改成雙擊表格內的數字也是。
3. **新增跑步後馬上改那雙鞋**：跑步會改變鞋款的里程與版本，表單仍是舊版本，儲存回 409。

比賽成績存完再按「修改成績」是同樣的寫法。沒有資料被覆蓋，但使用者看到自己剛改掉的舊數字，存檔又被拒絕。

測試這個修正時另外發現：「部分資料載入失敗」提示列在重新讀取時會先消失再出現，沒有等按壓結束（SPEC-186 漏了這一條）。提示列一變，下方整頁跟著移動；瀏覽器沒有補償捲動位置時，按住的按鈕會離開游標，這次點擊就沒有作用。在負載較高的 WebKit 上每次都發生，v5.8.3 也有同樣的程式碼。跑鞋分析視窗載入途中按「關閉」時也一樣：內容剛好到達，視窗變高，按鈕移開，視窗沒有關上。

## Goals

- 存完後馬上再打開同一筆，看到的是剛存的內容，儲存、移動與刪除都成功。
- 跑步改變鞋款後，馬上編輯那雙鞋也成功。
- 同一個欄位在別處改過時仍以 409 擋下。
- 載入失敗提示出現或消失時，不影響正在按的按鈕。

## Non-goals

- 不改 API 與伺服器的版本規則，也不自動重試 409。
- 跑步表單在儲存途中被關掉、又在回應到達前重新打開時，仍可能要求重新載入。
- 新增跑步的請求還沒完成就去改那雙鞋時，仍可能要求重新載入。

## Proposed design

- **跑步**（`runtime/run-controller.mjs`）：`saveEditor()` 收到回應就換掉 `state.rows` 裡的那一筆，再打開時直接是新版本。
- **跑鞋**（`app-shoes.js`）：
  - 表格內編輯、表單儲存與移動都由 `saveShoe()` 送出並記在 `shoeSaves`，取代 SPEC-187 只記表格內儲存的 `inlineSaves` 與 `sendShoeEdit()`。
  - 打開表單或儲存格時，記下當時正在進行的鞋款讀取（`resourceStore.pending('shoes')`）。
  - 表單先接上自己的儲存（`ownLaterSave()`），再接上那次讀取的結果（`reloadedShoe()`），只保留使用者改過的欄位。還在等待時按下儲存、移動或刪除，會等接上後再送出。
  - 使用者改過的欄位在那次讀取裡也變了，就保留原版本，由伺服器回 409。
  - 被拒絕的儲存不會改變鞋款，往前找上一次成功的儲存（SPEC-187 的已知限制）。
- **比賽成績**（`app-race-results.js`）：`keepSavedRace()` 以回應更新畫面使用的那一筆。
- **`resource-store.mjs`**：新增 `pending(resource)`，回傳正在進行的讀取或 `null`。
- **載入失敗提示**：`app-resources.js` 以 `notifyDataHooks('failures', failed)` 通知，`showDataLoadErrors()` 移到 `app-core.js` 並經過 `afterPress`；登出時直接收起。跑步紀錄自己的提示（`app-runs.js` 的 `showRunLoadError()`）也一樣。
- **跑鞋分析與支出**：`openShoeAnalytics()` 與 `loadSpendingData()` 收到回應或錯誤後，先等按壓結束，再確認請求仍有效才顯示；按壓途中已關閉的視窗不再填入內容。

## Security and data isolation

- 沒有新的 API、查詢或儲存內容；伺服器仍以 `user_id` 與 `expected_version` 檢查每次寫入。
- 等待中登出或換帳號時不送出，晚到的回應不寫入新帳號的列表。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 17、備份 v7 不變。
- 上線與 smoke test：部署後由 `release-check` 確認 v5.8.4 的資產。
- 回滾方式與資料相容性：直接部署 v5.8.3 映像即可。

## Acceptance criteria

- [x] AC-1：Given 剛存好一筆跑步，When 列表更新前再打開，Then 顯示剛存的內容，儲存與刪除成功。
- [x] AC-2：Given 剛存好跑鞋表單，When 列表更新前再打開表單、改表格內的數字或移動，Then 顯示剛存的內容並成功。
- [x] AC-3：Given 剛新增跑步，When 列表更新前編輯那雙鞋，Then 等讀取完成後以新版本送出一次，里程不變回舊值。
- [x] AC-4：Given 使用者改的欄位在別處也改過，When 儲存，Then 回 409，資料不被覆蓋；讀取失敗時以畫面上的版本送出。
- [x] AC-5：Given 剛存好比賽成績，When 列表更新前再修改，Then 以新版本送出。
- [x] AC-6：Given 編輯正在等待，When 關閉表單、登出或換帳號，Then 不送出。
- [x] AC-7：Given 載入失敗提示正在顯示，When 按住按鈕時資料重新讀取，Then 提示等到點擊送出後才變動，按鈕照常作用；登出時提示消失。
- [x] AC-8：Given 跑鞋分析還在載入，When 按「關閉」時內容剛好到達，Then 第一次就關閉；支出內容也等按壓結束才顯示。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/run-controller.test.cjs::SPEC-188 a saved run replaces its row, so opening it again starts from what was saved`、`unit_tests/frontend_presses.cjs`（`python3 scripts/task.py frontend-e2e`） |
| AC-2 | `unit_tests/frontend/shoe-edits.test.cjs::SPEC-188 a form or a cell opened again before the reload continues from the saved form`、`unit_tests/frontend_presses.cjs`（`python3 scripts/task.py frontend-e2e`） |
| AC-3 | `unit_tests/frontend/shoe-edits.test.cjs::SPEC-188 after a run changed the shoe, the form and a cell wait for the reload and continue from it`、`unit_tests/frontend_presses.cjs`（`python3 scripts/task.py frontend-e2e`） |
| AC-4 | `unit_tests/frontend/shoe-edits.test.cjs::SPEC-188 a field that also changed elsewhere is refused instead of overwritten`、`unit_tests/frontend/shoe-edits.test.cjs::SPEC-188 a refused save in between does not hide the save before it` |
| AC-5 | `unit_tests/frontend/race-results.test.cjs::SPEC-188 correcting a race again before the list is reloaded starts from what was saved` |
| AC-6 | `unit_tests/frontend/shoe-edits.test.cjs::SPEC-188 closing the form while it waits sends nothing, and a failed reload keeps the shown version`、`unit_tests/frontend/shoe-edits.test.cjs::SPEC-187 an edit that waited is not sent after the account changed` |
| AC-7 | `unit_tests/frontend/steady-clicks.test.cjs::SPEC-188 the load error lines wait for the release, and signing out takes the banner away`、`unit_tests/frontend_presses.cjs`（`python3 scripts/task.py frontend-e2e`） |
| AC-8 | `unit_tests/frontend/steady-clicks.test.cjs::SPEC-188 a loading shoe analysis can be closed: its content waits for the press and is then dropped`、`unit_tests/frontend/steady-clicks.test.cjs::SPEC-188 spending waits for the release, also when it could not be read` |
