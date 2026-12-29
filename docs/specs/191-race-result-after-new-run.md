# SPEC-191：新增跑步又改目標後，也能馬上記錄比賽成績

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-189](189-race-result-after-goal.md)（改完比賽目標後馬上記錄成績）、[SPEC-188](188-edit-again-before-reload.md)（存完後馬上再改同一筆）

## Problem

SPEC-189 讓成績在送出前先等最新的比賽清單。等待途中，如果那次讀取又被作廢，`loadPanelData()` 會回傳空值，程式便退回用畫面上的舊版本送出，伺服器回 409。新增跑步後，跑步清單較晚到達就會作廢比賽清單。

以真實後端重現：比賽當天新增跑步、修改比賽目標、馬上記錄成績，每個回應最慢 900 毫秒時，82 次中有 27 次被拒絕，Chromium 與 WebKit 都會發生。沒有資料被覆蓋。

## Goals

- 等待中的清單被作廢時，繼續等到有效的清單再送出。
- 完賽時間在別處改過時，仍以 409 擋下（SPEC-189）。

## Non-goals

- 不改 API、伺服器的版本規則與共用的讀取機制。
- 目標的儲存請求還沒完成就送出成績時，仍可能要求重新載入。

## Proposed design

- `app-race-results.js` 的 `newestRaceResults(wanted)` 在讀取被作廢時重新讀取，最多 5 次。讀取失敗、表單已關閉、登出或換帳號時停止。
- `withNewestVersion()` 改用這個結果；拿不到清單時的行為與 SPEC-189 相同。

## Security and data isolation

- 沒有新的 API、查詢或儲存內容；伺服器仍以 `user_id` 與版本檢查每次寫入。
- 登出或換帳號後不再讀取，也不送出。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 17、備份 v7 不變。
- 上線與 smoke test：部署後由 `release-check` 確認 v5.8.7 的資產。
- 回滾方式與資料相容性：直接部署 v5.8.6 映像即可。

## Acceptance criteria

- [x] AC-1：Given 儲存或刪除成績正在等待清單，When 那次讀取被作廢一次或多次，Then 等到有效的清單，以新版本送出一次。
- [x] AC-2：Given 儲存正在等待清單，When 表單已關閉，Then 不送出也不再讀取，按鈕恢復可用。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/race-results.test.cjs::SPEC-191 a list that is out of date again before it arrives is read once more` |
| AC-2 | `unit_tests/frontend/race-results.test.cjs::SPEC-191 a list that is out of date again before it arrives is read once more` |
