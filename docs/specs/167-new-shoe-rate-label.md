# SPEC-167：開穿未滿兩週的鞋標明月均以 14 天估算

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-142](142-review-hardening.md)（新鞋月均依開穿天數，最少 14 天）

## Problem

- SPEC-142 讓近 90 天內第一次穿的鞋以開穿天數計算月均，但不足 14 天時固定以 14 天為分母，避免第一天的長跑被當成整個月都這樣跑。
- 單鞋分析仍寫「依近 90 天實際使用 · 10.9 km／月」與「實際月均 10.9 km」。例如 12/13 第一次跑 5 公里，12/14 看到的月均是 5 ÷ 14 × 30.4375 ≈ 10.9，使用者會以為自己真的跑了 10.9 公里，或以為是依 90 天實際使用算的。

## Goals

- 開穿未滿 14 天、月均以 14 天下限估算時，後端回傳 `forecast_source: "first_14_days"`，前端說明改為「穿著未滿兩週，以 14 天估算」。
- 單鞋分析的「近 30／90 天」卡片同樣標明月均以 14 天估算，不再寫「實際月均」。

## Non-goals

- 不改月均或退役日期的計算方式（分母仍為 14～90 天），也不改 `actual_monthly_km_90_days` 欄位名稱。
- 已退役、近 90 天沒穿與從未跑過的鞋維持原本的 `forecast_source`。

## Proposed design

- `backend/forecasting.py`：`_days_in_use()` 計算第一次跑步到今天（含兩端）的天數，`rate_window_days()` 改用它；有速率的現役鞋若開穿天數小於 `MIN_RATE_DAYS`（14），`forecast_source` 為 `"first_14_days"`，否則仍為 `"recent_90_days"`。
- `backend/schemas.py`：`ShoeOut.forecast_source` 的 Literal 加入 `"first_14_days"`。
- `frontend/app-format.js`：`forecastSourceText('first_14_days')` 回傳「穿著未滿兩週，以 14 天估算」，跑鞋表格的退役日提示與單鞋分析的「預估退役」共用。
- `frontend/app-run-insights.js`：`renderShoeAnalytics()` 在 `first_14_days` 時，「近 30／90 天」卡片的說明寫「月均（未滿兩週，以 14 天估算） X km」，否則維持「實際月均 X km」。

## Security and data isolation

- 只多回傳一個既有欄位的新值，計算仍由 `forecasts_for_shoes()` 以 `user_id` 限定的單一查詢完成，不涉及 secret 或其他使用者資料。

## Migration, rollout, and rollback

- Schema／資料 migration：無；schema 16 與備份 v7 不變。
- 上線與 smoke test：依標準 CI 流程通過 `verify`、`frontend-browser` 與部署後 `release-check`。
- 回滾方式與資料相容性：部署前一版映像即可；舊前端遇到 `first_14_days` 只會少顯示說明文字（`forecastSourceText` 回傳空字串），不影響日期與數字。

## Acceptance criteria

- [x] AC-1：Given 12/13 第一次跑 5 公里的現役鞋，When 12/14 計算退役預估，Then `forecast_source` 為 `"first_14_days"`、月均為 5 ÷ 14 × 30.4375；開穿滿 14 天的鞋仍為 `"recent_90_days"`，同一雙鞋退役後為 `"retired"`，單鞋分析與清單一致。
- [x] AC-2：Given `forecast_source === 'first_14_days'`，When 顯示單鞋分析，Then「預估退役」寫「穿著未滿兩週，以 14 天估算 · 10.9 km／月」、「近 30／90 天」寫「月均（未滿兩週，以 14 天估算） 10.9 km」，不出現「依近 90 天實際使用」或「實際月均」；`recent_90_days` 時仍寫「實際月均」。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_forecasting.py::test_a_pair_worn_under_two_weeks_says_its_rate_uses_the_14_day_floor` |
| AC-2 | `unit_tests/frontend/corrections.test.cjs::SPEC-167 a pair worn under two weeks says its monthly rate uses 14 days` |
