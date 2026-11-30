# SPEC-152：課表的每次跑步維持輕鬆為主、距離合理

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-124](124-plan-quality-runs.md)、[SPEC-151](151-plan-run-breakdown.md)

## Problem

SPEC-151 把每週拆成幾次跑之後，掃描 5K 到全馬、每週 3～6 次、週跑量 12～80 km 的組合，發現下列問題：

- 每週只跑 3 次時，長跑和兩次品質跑佔滿全部次數，剩下的量全部加到品質跑上。例如半馬、每週 3 次、30 km 起算的第 6 週排成「長跑 18、穩定 13、比賽配速 13」，整週約 6 成都有配速要求；全馬有時品質跑甚至比長跑還長。
- 5K／10K 的品質跑寫成一次連續跑完：5K 比賽配速至少 5 km，等於每週跑一場 5K；10K、週跑量 60 km 時建議一次 12 km 比 10K 配速還快。
- 說明寫「每週排 N 次」，但跑量少的週為了讓輕鬆跑至少 3 km 會少排幾次，表格和說明對不起來。
- 四捨五入讓每次跑步的合計和週跑量差 0.1 km（例如輕鬆 4.3×3 = 12.9），少數全馬減量週的輕鬆跑只有 2 km。

## Goals

- 每週跑 4 次以上才排第二次品質跑，所以每週一定留有輕鬆跑；剩下的量不再加到品質跑上。
- 品質跑合計最多週跑量的 4 成（取整 km），每次不超過長跑和比賽距離；比賽配速與更快的跑步標明可以分段跑。
- 輕鬆跑每次至少 3 km、不比長跑長：會比長跑長時多排輕鬆跑（每週最多 6 次）；只剩不到 3 km 時，品質跑先讓出距離。
- 每次跑步的距離加起來剛好等於週跑量。
- 說明清楚寫出次數的由來，以及哪些週會少排或多排。

## Non-goals

- 不改週跑量、最長一次、調整（SPEC-123、SPEC-150）、品質跑種類與達成狀態的規則。
- 不排間歇組數、暖身與緩和，也不從跑步紀錄偵測分段跑（紀錄沒有分段資料）。

## Proposed design

- `read_models/race_plan._quality_runs()` 多收每週次數：累積期週跑量 25 km 以上且每週 4 次以上，才加第二次品質跑。
- `_quality_tenths()` 以 0.1 km 為單位決定每次品質跑：週跑量 2 成取整、至少 5 km，但不超過長跑、比賽距離、週跑量 4 成（取整 km）除以次數，以及扣掉長跑後的量；輕鬆跑會不到 3 km 時，品質跑先讓出距離。
- `_week_runs()` 把剩下的量交給輕鬆跑：平均每次會比長跑長時，輕鬆跑增加到每次不超過長跑（全週最多 6 次）。`_split()` 讓每次距離剛好加總：能用 0.1 km 平分就平分；總量是整數時用整數 km（例如 5、4、4）；其他情況用 0.1 km 盡量平分，較長的排前面。
- 前端 `runtime/race-plan-view.mjs`：本週說明的比賽配速與更快的跑步標「可分段」；課表說明改為「每週照課表開始前 4 週平均每週跑的次數排 N 次」，並說明品質跑上限、可以分段跑（分段時整次平均配速較慢，強度欄可能算到較慢的區間），以及跑量少的週少排、輕鬆跑太長時多排。AI 工具的 `plan.weeks.runs`、`plan.runs_per_week` 欄位說明同步更新。

## Security and data isolation

- 只改既有 user-scoped 課表的計算方式，不新增查詢、資料表、欄位或 secret。

## Migration, rollout, and rollback

- Schema／資料 migration：無；`runs` 與 `quality_runs` 的值改變，欄位不變。
- 上線與 smoke test：每週 3 次的課表只有一次品質跑；5K 課表的品質跑不超過 5 km；本週說明的比賽配速標「可分段」。
- 回滾方式與資料相容性：直接回滾 v5.5.4 image；沒有資料相依。

## Acceptance criteria

- [x] AC-1：Given 每週 3 次的半馬課表與每週 4 次、40 km 的 5K 課表，When 取得課表，Then 每週 3 次時只有一次品質跑、其餘是輕鬆跑，5K 的品質跑每次不超過 5 km；各距離與次數的課表品質跑合計都不超過週跑量 4 成，每次不超過長跑與比賽距離。
- [x] AC-2：Given 每週三次 10 km 的跑者、每週 6 次的跑者與全馬的小跑量減量週，When 取得課表，Then 輕鬆跑會比長跑長時多排一次，整數的總量拆成整數 km，品質跑先讓出距離讓輕鬆跑至少 3 km；各課表每週的跑步合計剛好等於週跑量。
- [x] AC-3：Given 有 `runs` 的課表，When 顯示課表，Then 本週說明的比賽配速標「可分段」，課表說明寫出次數的由來、品質跑上限、分段跑，以及少排與多排的情況。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_race_plan.py::test_quality_runs_stay_a_share_of_the_week_and_never_take_what_is_left`、`unit_tests/test_race_plan.py::test_every_week_suggests_runs_per_intensity_zone` |
| AC-2 | `unit_tests/test_race_plan.py::test_easy_runs_never_outgrow_the_long_run_and_the_runs_add_up_exactly`、`unit_tests/test_race_plan.py::test_each_week_is_split_into_as_many_runs_as_the_runner_runs` |
| AC-3 | `unit_tests/frontend/pace-analysis.test.cjs::SPEC-152 race-pace and faster runs may be split and the note explains fewer or extra runs` |
