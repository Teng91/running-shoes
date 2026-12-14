# SPEC-168：AI 助理與月均佔比圓餅圖標明新鞋月均以 14 天估算

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-167](167-new-shoe-rate-label.md)（開穿未滿兩週的鞋標明月均以 14 天估算）、[SPEC-050](050-recent-shoe-share.md)（近 90 天月均里程佔比）

## Problem

- SPEC-167 讓開穿未滿 14 天的鞋回傳 `forecast_source: "first_14_days"`，單鞋分析與跑鞋表格也標明「穿著未滿兩週，以 14 天估算」，但還有兩個地方沒有跟上。
- AI 助理：`shoe_usage_analytics` 會把 `first_14_days` 與 `actual_monthly_km_90_days` 交給模型，系統提示卻沒有說明任何 `forecast_source` 值，工具說明也寫「近期實際里程與實際退役預測」。例如 12/13 第一次跑 5 公里，12/14 問 AI，它可能回答「近 90 天實際月均 10.9 km」，正是 SPEC-167 在畫面上修掉的誤解。
- 跑鞋頁「近 90 天月均里程佔比」圓餅圖：同一雙鞋的扇形提示寫「近 90 天月均 10.9 km」，沒有標明是以 14 天估算。

## Goals

- 系統提示說明每個 `forecast_source` 值：`first_14_days` 時必須說「穿著未滿兩週，以 14 天估算」，不可稱為實際月均；`idle_90_days`、`no_runs`、`retired` 沒有退役日期，不自行推估。
- `shoe_usage_analytics` 的工具說明不再寫「實際退役預測」，改為指出 `forecast_source` 說明月均依據。
- 圓餅圖的扇形提示在 `first_14_days` 時加上「（未滿兩週，以 14 天估算）」。

## Non-goals

- 不改月均、退役日期或圓餅圖合計的計算方式，也不改 `actual_monthly_km_90_days` 欄位名稱或工具回傳的欄位。
- 圓餅圖中間的「近 90 天月均」合計與扇形上的公里數標籤不另加註記。

## Proposed design

- `backend/agent.py`：`SYSTEM_PROMPT` 的資料來源說明新增一行，逐一解釋 `recent_90_days`、`first_14_days`、`idle_90_days`、`no_runs` 與 `retired`。
- `backend/tools/tool_definitions.py`：`shoe_usage_analytics` 的說明改為「以 JSON 取得跑鞋的穿著次數、近期實際里程、月均與退役預測；`forecast_source` 說明月均依據。」
- `frontend/app-shoe-charts.js`：`renderValueChart()` 依 `coreData.shoes` 的 `forecast_source` 記下哪些扇形是估算值，tooltip 依 `ctx.dataIndex` 加上「（未滿兩週，以 14 天估算）」。

## Security and data isolation

- 沒有新增查詢或欄位；工具仍透過 `insights.batch_shoe_analytics()` 以 `user_id` 限定讀取，圓餅圖只讀已載入的跑鞋清單。不涉及 secret 或其他使用者資料。

## Migration, rollout, and rollback

- Schema／資料 migration：無；schema 16、備份 v7 與 API 形狀不變。
- 上線與 smoke test：依標準 CI 流程通過 `verify`、`frontend-browser` 與部署後 `release-check`。
- 回滾方式與資料相容性：部署前一版映像即可；舊前端的圓餅圖只少一段提示文字，數字不變。

## Acceptance criteria

- [x] AC-1：Given 昨天第一次跑 5 公里的現役鞋，When AI 呼叫 `shoe_usage_analytics`，Then 結果的 `forecast_source` 為 `"first_14_days"`、月均為 5 ÷ 14 × 30.4375；工具說明提到 `forecast_source` 且不再寫「實際退役預測」；系統提示逐一說明五個 `forecast_source` 值，並要求 `first_14_days` 說「穿著未滿兩週，以 14 天估算」、不可稱為實際月均。
- [x] AC-2：Given 跑鞋清單中一雙 `first_14_days`、一雙 `recent_90_days` 的鞋，When 顯示「近 90 天月均里程佔比」的扇形提示，Then 前者寫「近 90 天月均 10.9 km（未滿兩週，以 14 天估算）」，後者維持「近 90 天月均 30 km」。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_tools.py::test_shoe_usage_analytics_tells_the_agent_a_new_pair_is_estimated_over_14_days` |
| AC-2 | `unit_tests/frontend/presentation-shell.test.cjs::SPEC-168 the share doughnut says a pair worn under two weeks is estimated over 14 days` |
