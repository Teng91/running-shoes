# SPEC-183：移除鞋款暱稱

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-023](023-feature-operations-and-application-boundaries.md)（新增暱稱的 schema 3）、[SPEC-136](136-personal-bests.md)（個人最佳的鞋款名稱）、[SPEC-126](126-backup-race-goal.md)（備份版本的相容方式）

## Problem

鞋款暱稱從 v3.6 起就在表單、匯出、備份、選單與個人最佳裡，但沒有人使用。每個顯示鞋名的地方都要多處理一種格式，前後端各有一份，標籤的規則還不一樣（表格另起一行、圖表用括號、選單放最前面）。

## Goals

- 表單、API、匯出、圖表與資料表都不再有暱稱。
- 舊的備份檔照常匯入，舊版 App 送出的表單不會被拒絕。
- 升級只少這一個欄位；要退回上一版時有回滾腳本。

## Non-goals

- 不把既有暱稱搬到其他欄位。需要時可從升級前的備份查到。
- 不改品牌、型號、尺寸與選單的排序。

## Proposed design

- **資料庫**：schema 17 刪除 `shoes.nickname`。稽核 trigger 會列出每個欄位，SQLite 不允許刪除 trigger 引用的欄位，所以在同一個交易先移除三個鞋款 trigger，再刪欄位；啟動流程隨後依目前欄位重建 trigger。
- **名稱**：`shoe_matching.shoe_label()` 與前端 `shoeFormat.shoeName()` 只組合品牌與型號。選單標籤是品牌、型號、購買日期與「已退役」，同款鞋以購買日期分辨。
- **備份**：維持 v7。`backup_contract.BackupShoe` 仍接受 `nickname`（最多 80 字），因為舊檔都有這個欄位，v1 檔案的來源指紋也包含它；匯入時不寫入，也不算差異。新備份不含這個欄位。
- **舊版 App**：`ShoeCreate`／`ShoeUpdate` 會忽略不認得的欄位，還沒更新的 App 照常儲存。

## Security and data isolation

- 沒有新的查詢或寫入，所有鞋款讀寫仍以 `user_id` 限制。
- 異動歷史裡的舊快照可能含有暱稱，只有本人看得到；復原刪除的鞋款時略過模型沒有的欄位。

## Migration, rollout, and rollback

- Schema／資料 migration：16 → 17，刪除 `shoes.nickname`。已填寫的暱稱會消失，只留在升級前的快照與 JSON 備份裡。
- 上線與 smoke test：部署流程先建立快照，部署後由 `release-check` 確認 schema 17。
- 回滾方式與資料相容性：schema 有變，CI 不會自動退回上一版映像。依[維運手冊「Schema 回滾」](../operations.md#schema-回滾)執行 `scripts/rollback_schema_seventeen.sql`（加回空白的暱稱欄位、版本改回 16），再部署 v5.7.24 映像。v5.8.0 匯出的備份可以匯入 v5.7.24，暱稱為空白。

## Acceptance criteria

- [x] AC-1：Given 任何鞋款畫面、選單、圖表或匯出檔，Then 只顯示品牌與型號，表單沒有暱稱欄位，名稱仍經過 escape。
- [x] AC-2：Given 有暱稱與舊 trigger 的 schema 16 資料庫，When 升級並重複啟動，Then 只少這個欄位，里程與版本不變，之後的修改仍寫入異動歷史。
- [x] AC-3：Given schema 17，When 執行回滾腳本，Then 回到 schema 16 並有空白的暱稱欄位，腳本不能重複執行，之後可再次升級。
- [x] AC-4：Given 含暱稱的舊備份，When 新增、重複匯入或以更新模式匯入，Then 成功且不增加版本；新備份不含這個欄位。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/review-cleanup.test.cjs::SPEC-137 the shoe form saves with Enter and closes only through the registries`、`unit_tests/frontend/feature-operations.test.cjs::SPEC-023 shoe selectors distinguish duplicate models and escape their names`、`unit_tests/frontend/highlights.test.cjs::SPEC-040 distance mix stacks bucket counts per active shoe and names the long-run pair` |
| AC-2 | `unit_tests/test_migrations.py::test_schema_seventeen_drops_the_nickname_and_the_rollback_brings_an_empty_one_back` |
| AC-3 | `unit_tests/test_migrations.py::test_schema_seventeen_drops_the_nickname_and_the_rollback_brings_an_empty_one_back` |
| AC-4 | `unit_tests/test_account_restore.py::test_an_archive_from_before_schema_seventeen_restores_without_its_nicknames` |
