# SPEC-150：課表跟著多跑的量往上排

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-119](119-race-training-plan.md)、[SPEC-121](121-plan-zone-counts-and-taper.md)、[SPEC-123](123-plan-adapts-to-missed-weeks.md)

## Problem

- 課表的起點在開始那天固定（SPEC-119），之後只會在跑不到建議 6 成時往下調（SPEC-123 把「跑得比建議多而往上加量」列為非目標）。持續多跑的跑者看到的建議一直低於自己的實際量。
- 回報的例子：4 週半馬課表從 10/12–11/8 平均 33.0 km 起算，建議 33／36／27／32 km；跑者第 1、2 週都跑了 41 km（多 24%、14%），減量週仍只建議 27 km，比賽週 32 km。
- 4 週的半馬課表只有 2 個累積週，而調整只在累積週、且要先有兩個已結束的週才判斷，所以短課表不論往上或往下都不會調整，減量週與比賽週也從不看實際跑量。

## Goals

- 某週開始前的兩個已結束週都比各自的建議多跑 1 成以上時，這週起從實際跑量往上排，之後的週（含恢復、減量與比賽週）跟著調整。
- 往上調不超過已經跑過的量：以兩週中較小的超出比例放大，所以不會要求比連續兩週實際跑的更多；調升後照常每週最多加 10%，已跑到的量不會再被 50% 上限壓回。
- 調整（往上與 SPEC-123 的往下）在每一週都判斷，包含減量週與比賽週，短課表也會調整。
- 已開始的週目標不變，課表仍是資料的確定函數；課表標示哪一週被調升並說明原因。

## Non-goals

- 不把最長一次跟著往上加：最長一次照原本每週最多加 10% 的規則，調升那週照常成長（長跑突然變長最容易受傷）。
- 不改起點的計算、恢復與減量的比例、強度建議的規則，也不改 SPEC-123 往下調的門檻與算法。
- 不排每天的課表內容。

## Proposed design

- `read_models/race_plan._adapted` 回傳 `("lowered" | "raised", volume, long)` 或 None：
  - 兩週合計不到建議的 60%：沿用 SPEC-123，回傳 `lowered`。
  - 否則取兩週各自「實際／建議」的較小值，至少 1.1（`RAISE_SHARE`）時回傳 `raised`，週跑量水準乘上這個比例，最長一次不變。
- `_planned_weeks` 改為逐週迴圈處理所有週（累積、恢復、減量、比賽），每週的週一用已結束的週判斷；調整後的兩週依新目標評估，所以同一段多跑或缺跑只調整一次。調升後的水準成為新的高峰上限（`peak = max(peak, volume)`），之後的週不會低於已跑過的量。
  - 調升的累積週：週跑量就是調升後的水準，這週不再加 10%；最長一次照常成長，仍不超過週跑量的一半。調降的週維持 SPEC-123（兩者都不成長）。
  - 減量週與比賽週依調整後的水準乘上原本的比例。
- 每週新增 `raised`（布林）；`adjusted` 維持代表往下調（舊前端不會把調升誤標成「已調降」）。
- 前端 `runtime/race-plan-view.mjs` 在階段後面標「已調升」，說明文字指出從第幾週起依實際跑量往上排、最長一次照原本慢慢加。AI 工具 `race_training_plan` 補上 `plan.weeks.raised` 的欄位說明。
- 回報的例子上線後：第 3 週（11/23 開始，判斷時第 1、2 週已結束）由 27 km 改為 36 × 41/36 ≈ 31 km，比賽週由 32 km 改為約 34 km；第 1、2 週不變。

## Security and data isolation

- 只讀目前使用者自己的跑步紀錄，沿用既有的 user-scoped 查詢，不新增查詢、資料表或 secret。

## Migration, rollout, and rollback

- Schema／資料 migration：無；`plan.weeks` 新增 `raised`。
- 上線與 smoke test：連續兩週多跑 1 成以上的課表在之後的週顯示「已調升」，減量與比賽週高於原本；規則上線時，正在進行的週也依新規則重算一次（之後不再變動）。
- 回滾方式與資料相容性：直接回滾 v5.5.2 image；舊前端忽略 `raised`。

## Acceptance criteria

- [x] AC-1：Given 4 週半馬課表從 33 km 起算、第 1、2 週都跑 41 km，When 到了第 3 週，Then 減量週改為 31 km 並標示調升、比賽週約 34 km，第 1、2 週不變，之後的日期也不再變動；只有一週多跑時課表不變。
- [x] AC-2：Given 10K 課表從 20 km 起算、跑者連續兩週跑 36 km，When 到了第 3 週，Then 這週從 36 km 接著排、之後的週不低於 36 km（可超過原本 50% 的上限），最長一次仍照每週 10% 成長，且調升的週有第二次強度跑。
- [x] AC-3：Given 有調升的週，When 顯示課表，Then 該週階段標示「已調升」而不是「已調降」，說明文字指出從第幾週起依實際跑量往上排。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_race_plan.py::test_a_short_plan_follows_a_runner_who_runs_more_into_taper_and_race_week` |
| AC-2 | `unit_tests/test_race_plan.py::test_a_raised_volume_keeps_growing_from_what_was_run_but_never_the_long_run` |
| AC-3 | `unit_tests/frontend/pace-analysis.test.cjs::SPEC-119 the weekly plan lays out backend targets, actual distance and status` |
