# SPEC-151：課表把每週拆成幾次跑、每次多遠

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-119](119-race-training-plan.md)、[SPEC-124](124-plan-quality-runs.md)、[SPEC-150](150-plan-follows-extra-volume.md)

## Problem

- 課表每週只給總跑量、最長一次和「比賽配速 1 次，其餘輕鬆跑」。跑者看到「建議 31 km、最長 13 km、比賽配速 1 次」，不知道 31 km 要分幾次、每次多遠，看起來像整週只跑一次。
- 強度欄的「輕鬆」建議永遠是 0（SPEC-124 用 0 代表「其餘」），顯示成「輕鬆 1/0」，讀起來像建議不要輕鬆跑。

## Goals

- 每週列出建議的每一次跑步與距離：1 次長跑（最長一次）、品質跑（比賽配速、穩定或更快）各多遠、輕鬆跑幾次各多遠；比賽週是比賽加幾次輕鬆跑。
- 每週次數依跑者自己的習慣：課表開始前 4 週平均每週跑的次數，限制在 3～6 次；和起點一樣在課表開始後固定。
- 強度欄的建議次數由這些跑步加總，長跑算輕鬆、比賽算比賽配速，所以「輕鬆」也有建議次數。
- 本週說明列出每一次的距離與品質跑的配速範圍。

## Non-goals

- 不指定哪一天跑哪一次，也不排間歇組數、暖身與緩和（同 SPEC-124）。
- 不改週跑量、最長一次、調整（SPEC-123、SPEC-150）與品質跑種類的規則；達成狀態仍只看週跑量與最長一次。

## Proposed design

- `read_models/race_plan.runs_per_week()`：起點期間的跑步筆數除以 4、四捨五入，限制在 3～6；課表回傳 `runs_per_week`。
- `_week_runs()` 為每週排出 `runs`（`kind` 與 `km`）：
  - 一般週：`long`（最長一次）＋ SPEC-124 的品質跑（`race`、`steady` 或 `fast`），每次為週跑量的 2 成取整、至少 5 km，但不超過扣掉長跑後的量；剩下的平分成 `easy`，最多排到每週次數，每次至少 3 km（不足 3 km 時只排一次）。沒有空位排輕鬆跑時，剩下的量平分到品質跑。
  - 比賽週：`event`（比賽距離）＋ 其餘的量平分成輕鬆跑（規則同上）。
- `quality_runs` 改由 `runs` 加總：`long` 算 `easy`、`event` 算 `race`。比賽週因此建議比賽配速 1 次（比賽本身）與輕鬆跑次數。
- 前端 `runtime/race-plan-view.mjs`：表格在「最長一次」後新增「建議怎麼跑」欄（如「長跑 13 · 比賽配速 6 · 輕鬆 6×2」，相同的連續跑步合併），本週說明改為「本週建議跑 4 次：長跑 13 km、比賽配速 6 km（5:31–5:56）、輕鬆 6 km × 2。」，說明文字講每週次數的由來；沒有 `runs`／`runs_per_week` 的舊回應沿用 SPEC-124 的文字。AI 工具補上 `plan.weeks.runs` 與 `plan.runs_per_week` 的欄位說明。
- 回報的 4 週半馬（每週 4 次）：減量週 31 km 拆成長跑、比賽配速與兩次輕鬆跑，比賽週為比賽 21.1 km 加三次約 4.3 km 的輕鬆跑。

## Security and data isolation

- 次數來自既有的 user-scoped 跑步查詢（起點期間的訓練活動），不新增查詢、資料表或 secret。

## Migration, rollout, and rollback

- Schema／資料 migration：無；`plan` 新增 `runs_per_week`，`plan.weeks` 新增 `runs`，`quality_runs.easy` 與比賽週的 `quality_runs.race` 不再固定為 0。
- 上線與 smoke test：課表表格出現「建議怎麼跑」欄，本週說明列出每次距離，強度欄的輕鬆跑有建議次數。
- 回滾方式與資料相容性：直接回滾 v5.5.3 image；舊前端忽略新欄位，強度欄的輕鬆跑會多出建議次數。

## Acceptance criteria

- [x] AC-1：Given 課表開始前每週跑 4 次的 4 週半馬課表，When 取得課表，Then 每週有 4 次跑步（長跑、品質跑、輕鬆跑；比賽週是比賽加輕鬆跑），距離合計等於週跑量，強度建議次數由這些跑步加總。
- [x] AC-2：Given 沒有紀錄的新手、每天跑兩次的跑者與排不下輕鬆跑的週，When 取得課表，Then 每週次數維持在 3～6 次，排不下輕鬆跑時品質跑分掉剩下的量，比賽週剩下的量不足時只排一次輕鬆跑。
- [x] AC-3：Given 有 `runs` 的課表，When 顯示課表，Then 表格的「建議怎麼跑」欄列出各次距離並合併相同的連續跑步，本週說明列出每次距離與品質跑配速，輕鬆跑也有建議次數。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_race_plan.py::test_each_week_is_split_into_as_many_runs_as_the_runner_runs`、`unit_tests/test_race_plan.py::test_every_week_suggests_runs_per_intensity_zone` |
| AC-2 | `unit_tests/test_race_plan.py::test_run_counts_stay_between_three_and_six_and_short_weeks_drop_easy_runs` |
| AC-3 | `unit_tests/frontend/pace-analysis.test.cjs::SPEC-151 each week lists its runs and this week says how far each one is` |
