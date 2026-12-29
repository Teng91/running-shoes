# SPEC-190：Chrome 首次載入變快，重新載入時畫面不再跳動

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-054](054-security-headers-and-page-csp.md)（頁面 CSP）、[SPEC-137](137-frontend-review-cleanup.md)（原生模組預先載入）、[SPEC-186](186-steady-clicks-and-month-typing.md)（按下按鈕時畫面不動）、[SPEC-188](188-edit-again-before-reload.md)（存完後馬上再改同一筆）

## Problem

1. **Chrome 第一次打開很慢。** 線上實測 Chromium 要 8–12 秒，WebKit 約 2.3 秒。頁面以 `<meta>` 設定 CSP 時，Chromium 不會提前尋找後面的 `<script src>`，43 個程式檔只能逐一下載。模擬 150 毫秒延遲時為 7.6 秒，拿掉 CSP `<meta>` 則是 2.0 秒。
2. **資料重新載入時，下面的內容會跳動。** 跑步頁的洞察卡片、月份頁的目標進度與跑鞋頁的花費，每次重讀都先換成一行「載入中」，資料回來再換回卡片。以真實後端量測，下方的按鈕分別移動 75、約 270 與 203 px（手機 88、360 與 312 px），網路越慢，錯位越久。使用者剛好在這時按下，就會按空或按到別的地方。CI 的 `frontend-e2e` 曾在 WebKit 連續兩次停在「存完跑步再按編輯」，與這個現象相符。
3. **剛刪除的跑步仍留在清單上。** 清單更新前再刪一次，會跳出英文訊息「Run not found」。
4. **日期提示的瀏覽器測試不穩定。** 前一步留下的重畫會讓提示在按下之前就出現，測試誤判為按住時才出現。

## Goals

- Chromium 平行下載啟動時的程式檔，CSP 不放寬。
- 同一個月份或年份的內容在重新讀取時留在原位。
- 刪除跑步後，那一列立刻消失；找不到資料的訊息使用中文。
- 瀏覽器測試等畫面靜止後才開始，並驗證重新載入時不移動。

## Non-goals

- 不合併或壓縮程式檔，不改 Service Worker 與快取規則。
- 第一次讀取、換月份或換年份時仍顯示「載入中」。
- 帳號與管理功能的英文訊息已由前端對照表翻譯，維持不變。

## Proposed design

- `build_frontend.py` 的 `startup_preloads()` 為頁面上每個 `<script src>` 產生 `<link rel="preload" as="script">`，網址與執行順序相同，後面接原生模組的 `modulepreload`（SPEC-137）。
- `app-run-insights.js`、`app-goals.js` 與 `app-spending.js` 各自記住畫面上是哪一段期間（花費只記是否已顯示）。同一段期間重讀時保留內容，換期間、讀取失敗或登出後才清空。
- 刪除成功後，run controller 移除該列並立即重畫，再重新讀取。
- 找不到跑步、跑鞋與月份里程的 404 改為中文訊息；狀態碼與 `code` 不變。
- `frontend_presses.cjs` 的 `idle()` 改為連續 100 毫秒沒有請求才算完成，日期提示則比較按下與放開時的狀態。

## Security and data isolation

- CSP 內容不變，預先載入的都是同源檔案。
- 登出或換帳號時清除畫面與期間紀錄，下一個帳號不會看到前一個帳號的數字。
- 沒有新的 API、查詢或儲存內容。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 17、備份 v7 不變。
- 上線與 smoke test：部署後由 `release-check` 確認 v5.8.6 的資產，並量測 Chromium 首次載入時間。
- 回滾方式與資料相容性：直接部署 v5.8.5 映像即可。

## Acceptance criteria

- [x] AC-1：Given 頁面有 CSP `<meta>`，When 瀏覽器讀取 `<head>`，Then 每個啟動程式檔都已列出，網址與後面的 `<script>` 相同、順序一致。
- [x] AC-2：Given 洞察卡片、目標進度或花費已顯示，When 同一段期間重新讀取，Then 內容留著，下方的元素不移動；換期間、失敗或登出後不留下舊數字。
- [x] AC-3：Given 清單在滑鼠移到按鈕時開始重讀，When 按下編輯，Then 表單打開。
- [x] AC-4：Given 剛刪除一筆跑步，When 清單還沒更新，Then 那一列已消失，不能再打開；找不到資料時顯示中文訊息。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/review-cleanup.test.cjs::SPEC-137 every native module is preloaded at the URL its import builds` |
| AC-2 | `unit_tests/frontend/steady-clicks.test.cjs::SPEC-190 the insight cards and the goal progress stay while they are read again`、`unit_tests/frontend/steady-clicks.test.cjs::SPEC-190 spending stays while it is read again, and a new account starts empty`、`unit_tests/frontend_presses.cjs`（`python3 scripts/task.py frontend-e2e` 的 `checkReloadKeepsPlace`） |
| AC-3 | `unit_tests/frontend/steady-clicks.test.cjs::SPEC-190 the insight cards and the goal progress stay while they are read again`、`unit_tests/frontend_presses.cjs`（`python3 scripts/task.py frontend-e2e` 的 `checkReloadKeepsPlace`） |
| AC-4 | `unit_tests/frontend/run-controller.test.cjs::SPEC-190 a deleted run leaves the list before the list is read again`、`unit_tests/test_runs_api.py::test_missing_rows_are_reported_in_the_language_of_the_app` |
