# SPEC-180：Strava 極端日期、距離進位與表單錯誤的中文說明

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-047](047-review-hardening-and-decoupling.md)（Strava 日期）、[SPEC-093](093-project-review-hardening.md)（統一四捨五入）、[SPEC-115](115-single-consumer-declarations.md)（品牌配色的宣告位置）、[SPEC-172](172-input-method-race-form-and-exports.md)（登入欄位的中文說明）、[SPEC-178](178-post-audit-regressions-and-hardening.md)

## Problem

v5.7.20 之後的全專案健檢發現：

- Strava CSV 只要有一列的日期在換成帳號時區後超出曆法範圍（台北帳號的 `9999年12月31日 下午11:00:00`、紐約帳號的 `0001年1月1日 上午1:00:00`），預覽與匯入都回 500。其他壞日期（`2026年13月40日`）只略過那一列。原因是 `astimezone()` 丟出 `OverflowError`，`_activity_row()` 只攔 `TypeError` 與 `ValueError`。
- README 寫 Strava 距離「四捨五入到 0.01 km」，程式用 Python 的 `round()`：5005 m 存成 5.00，不是 5.01。手動輸入的距離則是四捨五入。`shoe_metrics()` 的每公里成本等數字也用 `round()`（SPEC-093 只改了 read model）。
- 表單內容被後端拒絕（422）時，畫面顯示 pydantic 的英文：買價填負數是 `Value error, must be non-negative`。SPEC-172 只處理了登入與註冊。
- 品牌配色以大小寫完全相同比對，`ASICS`、`HOKA`、`adidas` 拿到預設色，同品牌不同寫法也各自起算色階。
- 文件：CHANGELOG 5.7.20 與 SPEC-178 把索引寫成 `audit_events(user_id, imported_from_backup_id)`，實際是 `(user_id, imported, id)`；使用指南的「異動歷史與誤刪復原」和畫面上的「異動紀錄與誤刪復原」不同。

## Goals

- 換算後超出曆法範圍的日期只略過自己那一列。
- Strava 距離與 `shoe_metrics()` 使用和輸入端相同的四捨五入。
- 被拒絕的表單欄位一律以中文說明是哪一欄、違反什麼限制。
- 品牌配色不分大小寫。
- 修正兩處文件。

## Non-goals

- 不重算已經匯入的跑步；再次匯入同一份 CSV 也不改既有距離。
- 不改其他模組的 `round()`：它們加總的是已經兩位小數的值，沒有剛好一半的情況。
- 不改 API 回應的形狀與英文 `msg`，也不翻譯由 service 回傳的單句 `detail`。
- 不在這次整理健檢列出的重複程式碼。

## Proposed design

- `strava_import._activity_row()` 一併攔 `OverflowError`。距離先檢查上下限（NaN 與無限大也不會通過），再以 `round_metric()` 換算；順序不能反過來，因為 `Decimal.quantize()` 遇到 `1e300` 會丟出不屬於 `ValueError` 的例外。
- `shoe_metrics.shoe_metrics()` 改用同檔已經使用的 `round_metric()`。
- `app-api.js` 新增 `refusedFieldsText()`：以欄位名稱表與訊息樣式表組成句子，表裡沒有的欄位顯示「輸入資料格式不正確」。`jsonRequest()`、`app-streams.js` 與 `app-auth.js` 的 `translateError()` 共用它，取代 `app-auth.js` 原本的欄位表。
- `unit_tests/fixtures/refused_fields.json` 列出後端實際的訊息與對應中文，Python 測試確認後端真的這樣回答，Node 測試確認翻譯結果；pydantic 升級改了措辭時 Python 測試會先失敗。
- `app-format.js` 的 `BRAND_COLORS` 以小寫品牌為鍵，`shoeColor()` 以小寫比對與計數。

## Security and data isolation

- 沒有新的查詢或寫入。翻譯只輸出固定文字與後端訊息裡的數字，不輸出使用者送出的內容，且一律以 `textContent` 或 `alert` 顯示。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 16、備份 v7 與 API 形狀不變。
- 上線與 smoke test：Asset 5.7.22／shell v187，依標準流程部署後由 `release-check` 驗證。
- 回滾方式與資料相容性：直接部署前一版 image；期間匯入的距離最多差 0.01 km，舊版可正常讀取。

## Acceptance criteria

- [x] AC-1：Given CSV 有一列日期換算後超出曆法範圍、另一列正常，When 預覽與匯入，Then 兩者都回 200，只略過那一列。
- [x] AC-2：Given 5005 m 的活動，Then 存成 5.01 km；Given `1e300`、`inf`、`nan`、0 或負數的距離，Then 計為格式不完整的一列；Given 500 元、800 km 的鞋，Then 每公里成本為 0.63。
- [x] AC-3：Given 後端以 422 拒絕表單或 AI 對話的欄位，Then 畫面以中文說明欄位與限制，不出現英文；後端自己的中文 `detail` 保持原文。
- [x] AC-4：Given 品牌寫成 `ASICS`、`Asics` 或 `asics`，Then 都使用同一組配色並依序取色。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_refused_input.py::test_a_date_outside_the_calendar_skips_only_its_own_row` |
| AC-2 | `unit_tests/test_refused_input.py::test_strava_metres_round_half_up_to_hundredths`、`unit_tests/test_refused_input.py::test_an_unusable_strava_distance_is_an_invalid_row`、`unit_tests/test_refused_input.py::test_shoe_metrics_round_half_up` |
| AC-3 | `unit_tests/test_refused_input.py::test_refused_fields_answer_with_the_messages_the_app_translates`、`unit_tests/frontend/goals-transport.test.cjs::SPEC-180 a refused field is named in Chinese with the limit it broke, never in English`、`unit_tests/frontend/goals-transport.test.cjs::SPEC-180 a refused chat message reads the same in the stream transport`、`unit_tests/frontend/auth-editors.test.cjs::SPEC-172 a refused sign-in or sign-up field is named instead of [object Object]` |
| AC-4 | `unit_tests/frontend/highlights.test.cjs::SPEC-180 a brand gets its colors however it is typed, and its pairs share one palette` |
