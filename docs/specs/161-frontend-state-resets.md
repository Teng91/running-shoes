# SPEC-161：換帳號清空分析頁與帳號設定，跨午夜的點擊不吃掉重新整理

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-160](160-audit-fixes-and-cleanup.md)（換帳號清除表單與邀請碼）、[SPEC-147](147-user-timezone.md)（帳號時區與今天）、[SPEC-079](079-email-recovery.md)（email 綁定）

## Problem

再次審查前端狀態後，找到四個 SPEC-160 沒涵蓋的地方：

- 分析頁的個人最佳、比賽卡片、每週課表、年度回顧、熱力圖與各圖說明只在新資料到達時才換掉。同一分頁換帳號後，下一個帳號先看到前一個帳號的成績；載入失敗（離線、伺服器錯誤）時一直留著。跑鞋頁的輪替時間線與距離分布說明也會列出前一個帳號的鞋名。
- 帳號設定的 email 欄位、驗證碼、狀態（「驗證碼已寄到 xxx@…」）與改密碼、登出所有裝置、刪除帳號、時區的狀態文字，登出後不清除，下一個帳號打開設定就看到前一個人的 email。
- 匯出對話框是唯一登出時不關閉的對話框：登入過期或在其他分頁登出時，它蓋在登入表單上，登入下一個帳號後還開著。
- 跨午夜後，點擊、Enter 或打開跑步／Strava 表單會先更新日期上限並記下新的一天；之後 focus 或 visibility 變化時判斷「日期沒變」，倒數、連續天數與目標進度等依今天計算的結果不會重新整理。

## Goals

- 登出或換帳號時，分析頁與跑鞋頁依資料畫出的卡片、表格與說明清空，進行中的載入作廢。
- 帳號設定的輸入欄與狀態文字清空，進行中的 email 查詢作廢。
- 登出時關閉匯出對話框並清除錯誤文字。
- 日期上限與畫面結果各自記住自己的那一天：任何順序的點擊都不會讓跨午夜的重新整理被略過。

## Non-goals

- 不改 API、schema、備份格式或任何計算。
- 標題中的年份（例如「2026 年跑步熱力圖」）只是年份，不清除。

## Proposed design

- `app-pace-charts.js` 的 `race-prep`、`app-trend-charts.js` 的 `weekly-window` 重設時清空卡片、表格與說明；`app-monthly-charts.js` 新增 `year-review`、`app-shoe-charts.js` 新增 `shoe-chart-notes` 重設，並遞增各自的請求編號。
- `app-account.js` 新增 `account-settings` 重設：清空 email 與驗證碼欄位、六個狀態文字，隱藏「移除 email」，遞增 `emailRequestId`。
- `app-exports.js` 的 `account-export` 重設呼叫 `closeExportModal()` 並清除 `export-error`。
- `app-dates.js` 新增 `lastResultsDay`：`refreshDateLimits()` 只更新日期上限；`resumeCalendarDay()` 以自己的日期判斷是否換日，換日才作廢依今天計算的資源並重畫。

## Security and data isolation

- 純前端畫面狀態：同一台裝置換帳號時不再顯示前一個帳號的成績、比賽與 email。沒有新的請求、欄位或 secret。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 16 與備份 v7 不變。
- 上線與 smoke test：`release-check`；上線後在同一分頁登出再登入另一個帳號，確認分析頁與帳號設定沒有前一個帳號的內容。
- 回滾方式與資料相容性：直接部署前一版 image，沒有資料相依。

## Acceptance criteria

- [x] AC-1：Given 已畫出分析頁與跑鞋圖說明，When 登出或換帳號，Then 個人最佳、比賽卡片、課表、熱力圖、年度回顧與各說明清空，進行中的載入作廢。
- [x] AC-2：Given 帳號設定填了 email 與驗證碼並顯示狀態，When 登出，Then 欄位與所有狀態文字清空，「移除 email」隱藏。
- [x] AC-3：Given 匯出對話框開著，When 登出，Then 對話框關閉、錯誤文字清除。
- [x] AC-4：Given 頁面開著跨過午夜，When 第一個動作是點擊或打開表單、之後 focus，Then 依今天計算的資源作廢並重畫一次。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/state-resets.test.cjs::SPEC-161 the analysis tab and shoe chart notes forget the previous account` |
| AC-2 | `unit_tests/frontend/state-resets.test.cjs::SPEC-161 account settings drop the typed email, its code and every status line` |
| AC-3 | `unit_tests/frontend/state-resets.test.cjs::SPEC-161 a sign-out closes the export dialog and clears its error` |
| AC-4 | `unit_tests/frontend/state-resets.test.cjs::SPEC-161 a click after midnight leaves the redraw of date-based results to the next focus` |
