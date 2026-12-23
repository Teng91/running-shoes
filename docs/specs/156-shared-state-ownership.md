# SPEC-156：共用狀態各有一個擁有者：外殼、表單、行內編輯與圖表收進命名空間

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-100](100-architecture-ratchet.md)（只准變少的耦合基準）、[SPEC-149](149-app-api-namespace.md)（transport 命名空間）、[SPEC-154](154-shared-namespaces-and-complexity.md)（共用狀態命名空間）

## Problem

SPEC-154 之後仍有 97 個跨 script 共用名稱，其中幾個是可寫入的共用狀態：

- **外殼的重繪快取**：5 個功能直接刪除外殼的 `renderedPanels`。
- **共用圖表表**：7 個功能自己 `new Chart(...)`、寫入並刪除共用的 `chartInstances` 物件；外殼重設時整個換掉它。
- **分析年份 `selectedYear`**：由 `app-resources.js`（月跑量到達時）與 `app-monthly-charts.js`（年份選單）兩處寫入，`app-goals.js` 讀取。
- **`dashboardAnalyticsRequest`**：由目標、資料資源與跑步洞察三個 script 遞增。
- **讀別的 script 的內部資料**：
  - 帳號設定直接呼叫工作區的 `localWorkspace.controller`；
  - 工作區直接走訪行內編輯的 `inlineEditors`；
  - 支出功能自己檢查資料 store `coreDataStore`。
- **零散的頂層名稱**：
  - 外殼 7 個（`loadData`、`refreshPanels`…）；
  - 表單 5 個（`readForm`、`getFormDraft`…）；
  - 行內編輯 5 個；
  - 換鞋門檻 2 個。

## Goals

- 每個可寫入的共用狀態只在擁有它的 script 出現：
  - `renderedPanels` 只在 `app-core.js`，其他功能呼叫 `appShell.markPanelStale(name)`；
  - 圖表只在 `app-charts.js` 的 `drawnCharts`，功能用 `appCharts.drawChart(key, canvasId, config)` 與 `appCharts.dropCharts(...keys)`；
  - 分析年份只在 `app-monthly-charts.js`，其他功能讀 `analysisYear()`；
  - `dashboardAnalyticsRequest` 只在 `app-run-insights.js`；
  - `localWorkspace` 只在 `app-workspace.js`（帳號刪除時呼叫 `forgetLocalWorkspace()`）；
  - `inlineEditors` 只在 `app-inline-editors.js`（工作區讀 `appInlineEdits.activeInlineDraft()`）；
  - `coreDataStore` 只在 `app-resources.js`。
- 收成凍結命名空間（成員沿用原名稱，和 SPEC-149 相同）：
  - `appShell`（外殼 7 個）；
  - `appForms`（表單 5 個）；
  - `appInlineEdits`（行內編輯 5 個）；
  - `appCharts`（`drawChart`、`dropCharts`、`dropAllCharts`、`chartList`、`fitChartLabel`、`reviewCard`）；
  - 換鞋門檻移到 `shoeFormat`。
- 跨 script 名稱由 97 降為 77，基準跟著調低。

## Non-goals

- 不改任何畫面、圖表內容、資料載入順序、API 或後端。
- 不改 `app-lifecycle.js` 的註冊函式（`registerPanel`、`registerUiActions` 等）與 `coreData`、`esc`、`captureAuthSession` 這些全站共用的唯讀介面。
- 不拆大檔（`app-account.js`、`schemas.py`），另案處理。

## Proposed design

- **`app-charts.js`**：`drawnCharts` Map；`drawChart()` 先移除同 key 的舊圖再畫；`dropCharts()`、`dropAllCharts()`、`chartList()`。21 處 `chartInstances.x = new Chart(...)` 改為 `appCharts.drawChart('x', 'canvas-id', ...)`；外殼的 `resetPanelRendering()` 改呼叫 `appCharts.dropAllCharts()`。
- **`app-core.js`**：新增 `markPanelStale(name)`，檔尾宣告 `appShell`；17 個 script 改經它呼叫外殼。`appShell` 的成員在使用時才呼叫外殼的函式，和原本的直接呼叫完全相同，所以頁面檢查替換的函式（例如 `frontend_safety.cjs` 的 `loadData`）仍會被每個呼叫端用到。
- **`app-lifecycle.js`**：`appForms` 宣告在表單函式之後。`formSnapshotMatches` 在原生模組載入後才指定，所以命名空間以箭頭函式呼叫當下的版本。
- **`app-inline-editors.js`**：新增 `activeInlineDraft()`（原本在工作區的迴圈）與 `appInlineEdits`；開著的編輯器 `inlineEditors` 不再外露。
- **分析年份**：
  - `runtime/core-data.mjs` 的月跑量 patch 只回傳資料（移除 `chooseMileageYear`）；`app-resources.js` 不再寫年份。
  - `app-monthly-charts.js` 擁有 `selectedYear`、`chooseAnalysisYear()`（同樣的規則：保留有紀錄的年份，否則最新有紀錄的年份，否則帳號的今年）與 `analysisYear()`。
  - 它在月跑量到達的 data hook 選年份，在帳號重設時清空。
- **`dashboardAnalyticsRequest`** 宣告在 `app-run-insights.js`：目標儲存與資料異動原本已讓 `dashboard-analytics` 資源失效（進行中的讀取不再是 current），所以移除它們額外的遞增。
- **`applyCoreResource()`**：store 尚未安裝時不做事，支出重設不必再檢查 store。
- **測試**：
  - `helpers.installApiNamespace()` 也為 `appShell`、`appForms`、`appInlineEdits`、`appCharts` 安裝讀取 context 同名 binding 的 Proxy；
  - 測試沒有真正的登記表時，`drawChart`／`dropCharts` 以 context 的 `Chart` 畫圖並記在它的 `chartInstances`，`markPanelStale` 刪除 context 的 `renderedPanels`；
  - `analysisYear()` 讀 context 的 `selectedYear`。
- **`scripts/architecture_ratchet.json`**：`cross_script_names` 97 → 77。

## Security and data isolation

- 不改資料邊界、權限、請求或 secret；身分仍只經 `captureAuthSession()`（SPEC-154）。
- 帳號刪除後清除本機草稿與佇列的行為不變，只是由工作區自己的 `forgetLocalWorkspace()` 執行。

## Migration, rollout, and rollback

- Schema／資料 migration：無（schema 16 不變）。
- 上線與 smoke test：`release-check` 的匿名 boot 與資產檢查；上線後切換分頁與主題、換年份、新增跑步、看跑步洞察與單鞋分析、儲存目標，確認圖表都會重畫。
- 回滾方式與資料相容性：直接回滾 v5.6.0 image；前端資產隨 image 一起換，沒有資料或 API 相依。

## Acceptance criteria

- [x] AC-1：Given 真正的 `app-lifecycle.js`、`app-inline-editors.js`、`app-charts.js`，When 讀取命名空間並畫圖，Then `appForms`、`appInlineEdits`、`appCharts` 是凍結物件；同 key 再畫會取代舊圖，`dropCharts`、`dropAllCharts` 會移除，`chartList` 列出目前的圖；`appForms.formSnapshotMatches` 會使用之後才載入的比對函式。
- [x] AC-2：Given 每個其他 script，When 去掉註解後搜尋，Then `renderedPanels`、`drawnCharts`、`selectedYear`、`dashboardAnalyticsRequest`、`localWorkspace`、`inlineEditors`、`coreDataStore` 與換鞋門檻只出現在擁有它們的 script，也沒有其他 script 直接 `new Chart(` 或使用 `chartInstances`；跨 script 名稱基準是 77。
- [x] AC-3：Given 月跑量資料，When store 套用它並由年份選單選年份，Then store 只保存資料，年份照原本的規則選出（保留有紀錄的年份、否則最新年份、否則今年；v5.7.11 起，使用者選過的年份在選單仍提供時也保留）。
- [x] AC-4：Given 既有的前端回歸、版面、CRUD 與 PWA 測試，When 改經命名空間與擁有者，Then 全部照舊通過（圖表、重畫、年份切換、草稿與帳號刪除的行為不變）。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/registries.test.cjs::SPEC-156 shared state has one owner: the shell, forms, inline edits and charts are frozen namespaces` |
| AC-2 | `unit_tests/frontend/registries.test.cjs::SPEC-156 shared state has one owner: the shell, forms, inline edits and charts are frozen namespaces`、`python3 scripts/task.py architecture-check` |
| AC-3 | `unit_tests/frontend/core-data.test.cjs::SPEC-094 shoes arrive as sorted copies and monthly history keeps or picks the shown year` |
| AC-4 | `unit_tests/frontend/streams-rendering.test.cjs::panel rendering is lazy, reused, and invalidated by data or theme changes`、`python3 scripts/task.py frontend-layout` |
