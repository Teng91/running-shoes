# SPEC-171：跨午夜預設日期、表單即時提示與殘留狀態清理

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-017](017-consistent-statistics-and-feature-lifecycles.md)（跨日草稿）、[SPEC-046](046-cold-start-purchase-date-warnings-and-browser-probe.md)（早於購買日提醒）、[SPEC-096](096-activity-types.md)（運動類型與配速）、[SPEC-147](147-user-timezone.md)（帳號時區）、[SPEC-155](155-race-results.md)（比賽紀錄課表）、[SPEC-161](161-frontend-state-resets.md)（跨帳號狀態重置）

## Problem

第 4 輪全專案檢查重現了 9 個可觀察到的狀態殘留或未同步問題：

- **跨午夜後，新增跑步的預設日期仍停在昨天**：`resumeCalendarDay()` 會更新頁首日期與 `max` 上限，但未像 `account-timezone` 一樣把還停在舊預設值的 `#run-date`（與跨月時的 `#run-month`）前進到今天，容易記錯天。
- **配速預覽在恢復草稿或換鞋自動切運動類型後過期**：`formRestored`／`restored` 只呼叫 `updateRunActivityHint()`，恢復後的配速預覽為空；`onRunShoeChange()` 依鞋款自動改運動類型後未重算配速，從路跑換成健行鞋仍留著路跑的「配速不合理（每公里 1:00–60:00）」。
- **點月曆選日期不顯示「早於購買日」提醒**：`selectRunCalendarDate()` 直接設 `#run-date` 值，未更新購買日提醒。
- **刪除帳號後，IndexedDB 仍留著跑步草稿**：`deleteAccount()` 先 `forgetLocalWorkspace()` 清掉紀錄，隨後 `signOutWithNotice()` 觸發 `sessionEnding`（`persistWorkspaceDrafts()`），因工作區尚未 detach 又把表單草稿寫回 IndexedDB。
- **換帳號後看得到前一人的「比賽目標已儲存。」**：`race-goal-form` 重置未清 `#race-settings-status`。
- **比賽紀錄裡展開的課表不會隨新資料更新**：`renderRaceHistory()` 只重畫表格列，補記課表期間內的跑步再回到分析頁，已展開的課表仍顯示舊數字。
- **雙擊里程未修改就離開仍送出 PUT**：`inlineEditRow()` 未比較新舊值，版本從 0 變 1 且異動歷史多出一筆無變更更新。
- **Strava 換成格式錯誤的檔案後仍留著前一個檔案的健行筆數**：`previewStravaFile()` 未清除 `#strava-walk-hike`。
- **更新匯入拒絕 v1 備份的錯誤訊息過時**：`backend/services/account_restore.py` 仍寫「v2/v3」，實際支援 v2～v7（畫面為「v2 以後」）。

## Goals

- 跨午夜時，仍停在舊預設值且沒有進行中草稿的 `#run-date` 與 `#run-month` 跟隨新的今天前進；使用者選過的日期、月份與草稿保持不動。
- 跑步表單的購買日提醒、運動類型說明與配速預覽收斂為單一更新函式，在換鞋、草稿恢復與點月曆選日期時同步更新。
- 刪除帳號清除本機工作區後立即 detach，登出流程不再把草稿回寫 IndexedDB。
- 登出／切換帳號清空比賽目標狀態文字；比賽紀錄刷新時同步重載已展開的課表；未變更的行內編輯不送 PUT；Strava 預覽重置時清掉前檔的健行提示並保留使用者勾選；更新匯入錯誤訊息改為「v2 以後」。

## Non-goals

- 不改資料庫 schema、備份格式或 API 端點契約。
- 不移除 SPEC-039 明訂保留的月跑量寫入 API。
- 不動仍在使用的 `ruff` `# noqa` 標記（`pyproject.toml` 啟用 `BLE` 與 `E4`）。

## Proposed design

- **跨午夜與時區共用規則**（`frontend/app-dates.js`）：抽出 `followCalendarDay(previous, today)`，在 `#run-km` 與 `#run-duration` 皆為空且值仍等於舊預設日／月時前進到新的今天；`resumeCalendarDay()` 在更新 `lastResultsDay` 後呼叫它，`account-timezone` 直接共用 `resumeCalendarDay`。
- **跑步表單提示統一**（`frontend/app-runs.js`、`frontend/app-run-insights.js`）：新增 `updateRunFormHints(prefix)` 一次更新 `updateRunDateWarning`、`updateRunActivityHint` 與 `updateRunPacePreview`，用於 `onRunShoeChange`、`openRunModal`、`run-editor` 重置、`formRestored` 與 `restored`，並透過既有的凍結命名空間 `runLog.updateRunFormHints` 供 `selectRunCalendarDate()` 呼叫（不新增跨檔頂層名稱）。
- **本機工作區清除即解除掛載**（`frontend/app-workspace.js`）：`forgetLocalWorkspace()` 在 `finally` 立即執行 `localWorkspace.controller?.detach()` 並清空 `localWorkspace.editors`，使後續 `sessionEnding` 不再寫入。
- **其餘狀態與文案**：`app-race-goal.js` 的 reset 清空 `#race-settings-status`；`app-race-results.js` 抽出 `loadRaceHistoryPlan(race)`，在 `renderRaceResults()` 取得新資料物件時重載已展開的課表（同快取物件不重複發請求）；`app-shoes.js` 的 `inlineEditRow()` 只在數值實際變更時送 `PUT`；`app-strava.js` 的 `previewStravaFile()` 以 `renderStravaWalkHike(null)` 隱藏並清空健行說明但不改 `#strava-include-walks.checked`；`backend/services/account_restore.py` 改為「更新匯入需要 v2 以後的帳號資料檔；舊版檔案請選擇只新增」。
- **清理**：移除 `backend/routers/exports.py`、`backend/services/exports.py`、`frontend/app-exports.js` 與 `frontend/app-monthly-charts.js` 的不可達／多餘程式碼，並更新 `account_restore.py`、`middleware.py`、`models.py` 與 `search_tool.py` 的過時註解。

## Security and data isolation

- `forgetLocalWorkspace()` 立即 detach 可避免已刪除帳號的草稿殘留在共用裝置的 IndexedDB；`race-goal-form` 重置清空狀態文字，避免前一帳號的提示洩漏給下一帳號。
- 不新增跨帳號資料讀取或新權限；`preview_restore` 仍以 `user_id` 隔離。

## Migration, rollout, and rollback

- Schema／資料 migration：無；schema 16 與備份 v7 不變。
- 上線與 smoke test：依標準 CI 流程通過 `verify`、`frontend-browser` 與部署後 `release-check`。
- 回滾方式與資料相容性：直接部署前一版映像即可，無資料相容問題。

## Acceptance criteria

- [x] AC-1：Given 使用者停留在頁面上且 `#run-date`、`#run-month` 仍在預設今天、無跑步草稿，When 跨過午夜（含跨月與跨日後先點擊）並回到前景，Then `#run-date` 與 `#run-month` 前進到新的今天；若有進行中草稿或手動選過日期／月份則保持不動。
- [x] AC-2：Given 使用者已輸入距離與時間，When 切換鞋款自動改變運動類型，或從本機工作區恢復新增／編輯跑步草稿，Then 配速預覽依最新運動類型與值同步更新。
- [x] AC-3：Given 已選好鞋款，When 點擊月曆中早於該鞋購買日的日期，Then 立即顯示早於購買日提醒，點購買日當天或之後則隱藏。
- [x] AC-4：Given 使用者在新增跑步表單填寫草稿後刪除帳號，When 刪除完成並登出，Then 本機 IndexedDB 紀錄已清空且不會在 `sessionEnding` 回寫。
- [x] AC-5：Given 前一帳號剛儲存比賽目標顯示狀態文字，When 登出或切換帳號，Then `#race-settings-status` 清空。
- [x] AC-6：Given 比賽紀錄的課表處於展開狀態，When 比賽紀錄資源重新載入（新資料），Then 已展開的課表重新向後端讀取並更新數字；使用同一快取重畫時不重複發請求，若該筆比賽已移除則收合。
- [x] AC-7：Given 在跑鞋表格雙擊里程進入行內編輯，When 未改變數值（或輸入等值文字）即離開，Then 不送 `PUT`、不重載資料，僅重畫表格恢復顯示。
- [x] AC-8：Given 先前預覽過含健行的 Strava CSV 並勾選「也匯入健行與步行」，When 改選格式錯誤或空白的檔案，Then 隱藏並清空健行說明，且保留使用者的勾選狀態。
- [x] AC-9：Given 以更新模式預覽 v1 帳號備份檔，When 後端拒絕，Then 錯誤訊息說明需要「v2 以後」而非「v2/v3」。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/state-resets.test.cjs::SPEC-171 crossing midnight advances an untouched run date and month without touching picks or drafts` |
| AC-2 | `unit_tests/frontend/run-pace.test.cjs::SPEC-171 changing shoes or restoring a run draft updates the pace preview` |
| AC-3 | `unit_tests/frontend/run-pace.test.cjs::SPEC-171 picking a date on the run calendar updates the pre-purchase warning` |
| AC-4 | `unit_tests/frontend/workspace.test.cjs::SPEC-171 deleting an account clears and detaches the local workspace so sign-out never re-saves drafts` |
| AC-5 | `unit_tests/frontend/pace-analysis.test.cjs::SPEC-171 resetting the race goal form clears the saved status for the next account` |
| AC-6 | `unit_tests/frontend/race-results.test.cjs::SPEC-171 refreshing race history reloads an open race plan` |
| AC-7 | `unit_tests/frontend/resource-editing.test.cjs::SPEC-171 blurring an unchanged inline edit sends no PUT and refreshes the table` |
| AC-8 | `unit_tests/frontend/strava-resources.test.cjs::SPEC-171 previewing a broken or empty Strava file clears the previous walk-hike note without unchecking the box` |
| AC-9 | `unit_tests/test_account_restore.py::test_update_restore_error_mentions_v2_and_later` |
