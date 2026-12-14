# SPEC-169：每 km 成本比較的 X 軸只寫鞋款、換行顯示完整名稱

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-111](111-frontend-function-length.md)（四張現役鞋圖表共用 view）

## Problem

- 跑鞋頁「每 km 成本比較」的 X 軸標籤寫「品牌 鞋款」，用 `fitChartLabel` 截到圖寬 18%，例如「Mizuno Wave Ride…」「New Balance SC …」。
- Chart.js 預設 `autoSkip` 在標籤太擠時隔一根才畫一個，六雙鞋只看得到三個名稱，其餘柱子不知道是哪雙。

## Goals

- X 軸只寫鞋款（`model`），品牌留在 tooltip 標題（資料標籤仍是「品牌 鞋款」）。
- 每根柱子都有標籤（`autoSkip: false`），名稱依單字換行（最多 3 行），不再以「…」截斷；只有單一單字比一格還寬時才縮短。

## Non-goals

- 不旋轉標籤，不改其他圖表（壽命進度、退役時間軸、圓餅圖）的標籤。
- 不改成本或預期成本的計算。

## Proposed design

- `frontend/app-charts.js`：新增 `wrapChartLabel(label, chart, maxWidth, maxLines = 3)`，以 11px 圖表字型量測，把單字貪婪地排進每行；超過行數時多出的字併入最後一行，每行仍超寬才以 `shortenToWidth` 加「…」。`fitChartLabel` 改用同一個 `shortenToWidth`，行為不變。兩者都經 `appCharts` 提供。
- `frontend/app-shoe-charts.js`：`renderCostChart()` 的 X 軸 ticks 設 `autoSkip: false`，callback 以 `coreData.shoes` 的 `model` 呼叫 `appCharts.wrapChartLabel`，每行寬度為圖寬 ÷ 鞋數 × 0.85。

## Security and data isolation

- 只改前端呈現，資料來自已載入的使用者自己的跑鞋清單；沒有新的請求、secret 或其他使用者資料。

## Migration, rollout, and rollback

- Schema／資料 migration：無；schema 16 與備份 v7 不變。
- 上線與 smoke test：依標準 CI 流程通過 `verify`、`frontend-browser` 與部署後 `release-check`；已安裝 service worker 的使用者要等下一版升 shell 才會看到。
- 回滾方式與資料相容性：部署前一版映像即可。

## Acceptance criteria

- [x] AC-1：Given 三雙鞋「Mizuno Wave Rider 28」「New Balance FuelCell Rebel v4」「New Balance SC Elite v4」，When 畫每 km 成本比較，Then 資料標籤仍含品牌，X 軸 `autoSkip` 為 `false`，每格 96px 時標籤依序為「Wave Rider 28」「FuelCell Rebel／v4」「SC Elite v4」；窄螢幕依單字換行成「Wave／Rider／28」，超過 3 行才把剩下的字併入第 3 行並縮短。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/presentation-shell.test.cjs::SPEC-169 the cost chart names every bar by its model on whole-word lines` |
