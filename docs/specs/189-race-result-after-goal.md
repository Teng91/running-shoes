# SPEC-189：改完比賽目標後，可以馬上記錄成績

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-188](188-edit-again-before-reload.md)（存完後馬上再改同一筆）、[SPEC-155](155-race-results.md)（比賽成績）、[SPEC-162](162-race-goal-edge-fixes.md)（當天改目標會更新已記錄的比賽）

## Problem

比賽當天儲存比賽目標後，目標換成新版本，當天已記錄的比賽也可能換成新版本（SPEC-162）。成績表單仍使用打開時那份清單的版本。在 v5.8.4 以真實後端重現：API 回應延遲 400 毫秒時，改完目標就打開成績表單，過 3 秒再儲存，Chromium 與 WebKit 每次都回 409，要求重新載入。

以隨機操作測試（12 個隨機使用者、約 1,000 次操作）發現；除此之外沒有其他被拒絕的操作。沒有資料被覆蓋。

## Goals

- 改完比賽目標後，不必等清單更新就能記錄、修改或刪除成績。
- 表單打開期間清單才更新時也一樣。
- 完賽時間在別處改過時仍以 409 擋下。

## Non-goals

- 不改 API 與伺服器的版本規則，也不自動重試 409。
- 目標的儲存請求還沒完成就送出成績時，仍可能要求重新載入。

## Proposed design

- `app-race-results.js` 的 `loadRaceResults()` 是讀取清單的唯一入口：已讀取就用現有的，正在讀取就等它，失效後則重新讀取。畫面與表單共用同一次讀取。
- 儲存與刪除前，`withNewestVersion()` 以最新清單裡同一場比賽的版本送出。表單只改完賽時間，所以只有完賽時間與打開時相同、比賽日沒有改變才接續；否則保留原版本，由伺服器回 409。
- 清單讀取失敗時以畫面上的版本送出。等待時關閉表單就不送出。
- 晚到的儲存結果只關閉自己的表單，不關閉後來打開的另一場比賽。

## Security and data isolation

- 沒有新的 API、查詢或儲存內容；伺服器仍以 `user_id` 與版本檢查每次寫入。
- 等待中登出或換帳號時不送出。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 17、備份 v7 不變。
- 上線與 smoke test：部署後由 `release-check` 確認 v5.8.5 的資產。
- 回滾方式與資料相容性：直接部署 v5.8.4 映像即可。

## Acceptance criteria

- [x] AC-1：Given 比賽當天剛改完目標，When 清單更新前後儲存或刪除成績，Then 等清單讀取完成，以新版本送出一次並成功。
- [x] AC-2：Given 完賽時間在別處改過、比賽改到別天或清單讀取失敗，When 儲存，Then 以原版本送出，不覆蓋別處的修改；比賽已不存在時不送出。
- [x] AC-3：Given 儲存正在等待清單，When 關閉表單，Then 不送出，按鈕恢復可用。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/race-results.test.cjs::SPEC-189 a result saved right after the goal of its day waits for the list and continues from it` |
| AC-2 | `unit_tests/frontend/race-results.test.cjs::SPEC-189 a time changed elsewhere, a race moved to another day or a failed list keeps the shown version` |
| AC-3 | `unit_tests/frontend/race-results.test.cjs::SPEC-189 closing the form while it waits sends nothing` |
