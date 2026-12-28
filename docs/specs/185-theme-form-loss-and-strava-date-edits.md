# SPEC-185：登入前切換主題保留表單，改日期不再鎖住匯入或吃掉點擊

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-082](082-theme-choice.md)（登入頁的主題按鈕）、[SPEC-108](108-session-module-and-run-drafts.md)（401 事件）、[SPEC-184](184-review-fixes-and-operations-guide.md)（一次處理一份上傳）

## Problem

v5.8.0 逐一操作所有按鈕時發現，都以 Playwright 的 Chromium 與 WebKit 重現：

1. **登入前切換主題會清空表單**（正式站 12 次測試都發生）：在登入、註冊或忘記密碼頁按「淺色／深色」，或裝置自動切換深淺色時，`setThemePreference()` 重畫跑步分頁並讀取 `/api/analytics/home`。沒有 token 的請求得到 401，觸發 `auth-session-expired`，登出流程清空輸入並回到登入頁。
2. **Strava 匯入視窗用鍵盤輸入日期會被鎖住**：Chromium 每打一個數字就送出 `change`，每次都重新上傳整份 CSV。輸入起訖兩個日期共上傳 17 次，超過每分鐘 10 次的上限後顯示「Strava 匯入過於頻繁」，「匯入」停用。
3. **改完日期後第一次按按鈕沒反應**，兩個原因：
   - WebKit 在按下按鈕、日期欄失去焦點時才送出 `change`。預覽立刻清空，視窗縮小，按鈕在放開前已移走。
   - `refreshDateLimits()` 在每次 `pointerdown` 重寫所有日期欄的 `max`。Chromium 對有焦點的日期欄寫入 `max` 時，即使值相同也會捲回該欄位。跑步頁的新增表單也受影響。

## Goals

- 沒登入時切換主題只換顏色，不讀取帳號資料，三個表單的內容都保留。
- 連續輸入一個日期只上傳一次檔案。
- 改完日期後第一次按「取消」「匯入」或頁面上的其他按鈕就有效。

## Non-goals

- 不調整後端的上傳次數與「一次處理一份」限制，也不自動重試 429。
- 每個數字之間停頓超過 0.8 秒時仍會各自預覽。
- 不改 401 的登出流程。

## Proposed design

- **主題**：`setThemePreference()` 在沒有 token 時只套用主題，不重畫分頁。登入時 `refreshPanels()` 會以目前的主題重畫全部分頁。其他重畫入口原本就先檢查登入狀態。
- **日期預覽**：`strava-controller.mjs` 新增 `schedulePreview(start)`，最後一次呼叫後 0.8 秒（`PREVIEW_DELAY_MS`）才開始。新的預覽、開始匯入、關閉視窗與登出都會取消等待。`app-strava.js` 只有日期欄經過它，選檔與勾選健行仍立即預覽。日期改回原值時保留目前的預覽與鞋款選擇。
- **等待期間**：畫面不變，按鈕不會移動。這時按「匯入」不會送出舊範圍的結果：`importStrava()` 既有的比對發現輸入已變更，會先重新預覽。
- **日期上限**：`refreshDateLimits()` 只在值不同時寫入 `max`。跨午夜與換時區照常更新。

## Security and data isolation

- 沒有新的 API、查詢或儲存內容。沒登入的頁面少一個必定失敗的請求。
- 等待中的預覽隨視窗與登出取消，不會以下一個帳號的身分上傳。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 17、備份 v7 不變。
- 上線與 smoke test：部署後由 `release-check` 確認 v5.8.1 的資產。
- 回滾方式與資料相容性：直接部署 v5.8.0 映像即可。

## Acceptance criteria

- [x] AC-1：Given 沒登入且登入、註冊或忘記密碼表單填到一半，When 按主題按鈕或裝置切換深淺色，Then 主題改變、表單與內容保留，且不送出讀取帳號資料的請求；登入後切換主題照常重畫圖表。
- [x] AC-2：Given Strava 匯入視窗已有預覽，When 連續輸入一個日期，Then 停下後只上傳一次；改回原日期不上傳；選檔、開始匯入或關閉視窗會取消等待。
- [x] AC-3：Given 剛改過日期，When 第一次按「取消」或跑步列表的「編輯」，Then 動作立即生效，頁面不捲回日期欄；日期改變時上限仍會更新。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/visual-theme.test.cjs::SPEC-185 changing the theme while signed out draws no panel, so a half-filled form survives`、`unit_tests/frontend_sessions.cjs`（`python3 scripts/task.py frontend-e2e`） |
| AC-2 | `unit_tests/frontend/strava-resources.test.cjs::SPEC-185 typed dates preview once after a pause; a preview, an import or closing drops the wait`、`unit_tests/frontend/strava-resources.test.cjs::SPEC-185 a new date leaves the Strava window untouched until its preview starts` |
| AC-3 | `unit_tests/frontend/run-controller.test.cjs::SPEC-185 a press writes a date limit only when the day changed`、`unit_tests/frontend_strava_ownership.cjs`（`python3 scripts/task.py frontend-e2e`） |
