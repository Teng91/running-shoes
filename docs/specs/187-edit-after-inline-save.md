# SPEC-187：表格內儲存還沒完成時，可以接著編輯同一雙鞋

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-186](186-steady-clicks-and-month-typing.md)（當時列為 Non-goal）、[SPEC-026](026-inline-edit-ownership-and-report-generations.md)（表格內編輯與版本）

## Problem

v5.8.2 以 Playwright 的 Chromium 與 WebKit 重現，API 每個回應延遲 60、150、300 毫秒：

1. **在跑鞋表格改完里程，馬上按同一列的「編輯」**：表單顯示舊數字，儲存時回 409「鞋款已被更新，請重新載入後再編輯」。表單留在畫面上，再按一次仍是 409。
2. **連續改同一列的兩格**（例如總里程後接著預期壽命）：第二格回 409，輸入的數字消失。

兩種情況每次都發生，且都沒有別人改過資料。原因相同：第二次編輯使用畫出當時的版本，而使用者自己的第一次儲存已經讓版本加一。

## Goals

- 接著編輯同一雙鞋時不會被自己剛才的儲存擋下。
- 表單在儲存完成後顯示新的數字，已輸入的內容保留。
- 別台裝置或其他分頁的修改仍以 409 擋下，不被覆蓋。

## Non-goals

- 不改 API 的版本規則，也不自動重試 409。
- 三次編輯都在第一次儲存完成前送出，且中間那次被拒絕（例如里程低於日誌合計）時，最後一次仍可能要求重新載入，不會覆蓋資料（v5.8.4 由 [SPEC-188](188-edit-again-before-reload.md) 修正，並以 `saveShoe()` 取代下面的 `inlineSaves` 與 `sendShoeEdit()`）。

## Proposed design

- **`inlineSaves`**（`app-shoes.js`）：記住每雙鞋最近一次表格內儲存的 Promise，以及它從哪個版本開始。
- **`ownLaterSave(shoe)`**：等待那次儲存，只有「畫面上的版本」到「儲存後的版本」之間全是本頁自己的儲存時才回傳結果。儲存失敗，或畫面上的版本更舊（期間有別處的修改）時回傳 `null`。
- **`sendShoeEdit(shoe, send)`**：表格內編輯、表單儲存、移動與刪除都經過它，以 `ownLaterSave()` 的版本送出，否則用畫面上的版本。沒有表格內儲存時直接送出，與以前相同。
- **表單**：`_followInlineSave()` 在儲存完成後以既有的 `_rebase()` 換上新資料，只保留使用者改過的欄位。
- **登出**：功能重設時清空 `inlineSaves`；等待中的編輯在換帳號後不送出。

## Security and data isolation

- 沒有新的 API、查詢或儲存內容；伺服器仍以 `user_id` 與 `expected_version` 檢查每次寫入。
- 等待前後以 `requireAuthSession()` 確認是同一次登入。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 17、備份 v7 不變。
- 上線與 smoke test：部署後由 `release-check` 確認 v5.8.3 的資產。
- 回滾方式與資料相容性：直接部署 v5.8.2 映像即可。

## Acceptance criteria

- [x] AC-1：Given 同一列的第一格還在儲存，When 接著改其他格，Then 依序儲存，全部成功且沒有 409。
- [x] AC-2：Given 表格內的修改還在儲存，When 打開同一雙鞋的表單，Then 儲存完成後表單顯示新的數字，已輸入的內容保留；在完成前就儲存、移動或刪除也會成功。
- [x] AC-3：Given 鞋款在別處改過，或表格內的儲存被拒絕，When 接著編輯，Then 仍以畫面上的版本送出並回 409，資料不被覆蓋；較舊的草稿不會被換到新版本。
- [x] AC-4：Given 編輯正在等待表格內的儲存，When 登出或換帳號，Then 不送出。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/shoe-edits.test.cjs::SPEC-187 two cells of one row edited in a row are both saved`、`unit_tests/frontend_presses.cjs`（`python3 scripts/task.py frontend-e2e`） |
| AC-2 | `unit_tests/frontend/shoe-edits.test.cjs::SPEC-187 a form opened during the save shows the saved shoe and keeps what was typed`、`unit_tests/frontend/shoe-edits.test.cjs::SPEC-187 saving, moving or deleting before the inline save arrives continues from it`、`unit_tests/frontend_presses.cjs`（`python3 scripts/task.py frontend-e2e`） |
| AC-3 | `unit_tests/frontend/shoe-edits.test.cjs::SPEC-187 a refused inline save and a change from elsewhere still protect the data`、`unit_tests/frontend/shoe-edits.test.cjs::SPEC-187 a draft older than a change from elsewhere is not moved onto the newer save` |
| AC-4 | `unit_tests/frontend/shoe-edits.test.cjs::SPEC-187 an edit that waited is not sent after the account changed` |
