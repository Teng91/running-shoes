# SPEC-153：比賽結束後保留課表，直到設定下一場比賽

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-119](119-race-training-plan.md)、[SPEC-128](128-race-goal-history.md)

## Problem

- SPEC-119 把課表當成「比賽前的準備」：比賽日一過，`build_plan()` 回傳 null，課表整段消失。跑者在比賽當天輸入成績後，隔天就看不到比賽週和整份課表的結果。
- 比賽週要到週日結束後才判定，比賽在週六或更早時，比賽後幾天仍顯示「本週還差 X km」，像是要人比賽後繼續補量。

## Goals

- 比賽結束後課表繼續顯示，直到跑者設定下一場比賽（目標賽事一次只有一場，改成下一場就換成新的課表）。
- 比賽日一過，每一週（含比賽週）都判定達成、部分完成或未達，之後不再改變；比賽週之後的跑步不算進課表。
- 說明改為比賽結束的總結，不再顯示只對賽前有用的建議（本週進度、預設週數、最長一次不足的建議）。

## Non-goals

- 不保留多場比賽的課表歷史，也不改目標賽事一次一場的設計。
- 不改課表的排法、調整與達成規則。

## Proposed design

- `read_models/race_plan.build_plan()` 不再在比賽後回傳 null，改回傳 `race_over`（比賽日早於今天）；`race_over` 時 `_status()` 判定比賽週，不再顯示為本週。實際跑量本來就只算每週的週一到週日，所以比賽週之後的跑步不影響課表，已結束的週也不會改變。
- `race_preparation()` 只有沒有目標賽事時才回傳 `plan: null`；AI 工具的欄位說明補上 `plan.race_over`。
- 前端 `runtime/race-plan-view.mjs`：`race_over` 時說明開頭改為「比賽已在 12/13 結束：課表從 9/21 開始共 12 週，達成 4 週、部分完成 1 週。課表會保留到你設定下一場比賽；按「調整比賽」改成下一場，就會排新的課表。」，並略過預設週數與最長一次不足的建議。

## Security and data isolation

- 沿用既有的 user-scoped 目標賽事與跑步查詢，不新增查詢、資料表或 secret。

## Migration, rollout, and rollback

- Schema／資料 migration：無；`plan` 新增 `race_over`，比賽後 `plan` 不再是 null。
- 上線與 smoke test：比賽日已過的帳號仍看到課表，比賽週顯示達成狀態，說明開頭是比賽結束的總結。
- 回滾方式與資料相容性：直接回滾 v5.5.5 image；舊前端遇到比賽後的課表會照一般課表顯示（沒有總結文字）。

## Acceptance criteria

- [x] AC-1：Given 週日比賽的 4 週半馬課表與比賽當天輸入的成績，When 比賽當天、隔天與幾個月後取得課表，Then 比賽當天比賽週是本週，隔天 `race_over` 為 true、比賽週依實際跑量判定，幾個月後每週都不變；週六比賽在隔天就判定比賽週。
- [x] AC-2：Given 比賽日已過的目標賽事，When 呼叫 `GET /api/analytics/race`，Then 回應仍有自己的課表且 `race_over` 為 true，沒有目標的帳號 `plan` 仍是 null。
- [x] AC-3：Given `race_over` 的課表，When 顯示課表，Then 課表仍顯示、比賽週顯示達成狀態，說明開頭是比賽結束的總結，且不顯示本週進度、預設週數與最長一次不足的建議。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_race_plan.py::test_the_plan_stays_after_the_race_until_the_next_goal` |
| AC-2 | `unit_tests/test_race_plan.py::test_race_analytics_include_a_user_scoped_plan_that_ignores_hikes` |
| AC-3 | `unit_tests/frontend/pace-analysis.test.cjs::SPEC-153 after the race the plan stays as a record until the next race is set` |
