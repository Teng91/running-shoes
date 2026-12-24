# SPEC-172：輸入法誤送、比賽表單版本與匯出修正

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-065](065-race-readiness.md)（比賽目標）、[SPEC-132](132-report-export-plan-module-fixes.md)（課表模組載入）、[SPEC-142](142-review-hardening.md)（上傳上限）、[SPEC-155](155-race-results.md)（比賽紀錄）、[SPEC-171](171-calendar-day-hints-and-state-cleanup.md)（刪除帳號後的本機資料）

## Problem

第 5 輪全專案檢查找到 8 個問題：

- **聊天室選字時誤送**：`app-agent.js` 的 `agent-compose` 只看 `Enter`，用注音等輸入法按 Enter 選字時，未完成的訊息直接送出。
- **比賽目標可能蓋掉另一台裝置的修改**：表單開著時，背景重讀會把 `raceGoal` 換成新版本，欄位仍是舊值；儲存因此以新版本號送出舊內容，伺服器無從拒絕。刪除也一樣。
- **XLSX 匯出回 500**：鞋款文字含控制字元（例如從 Word 貼上的垂直定位字元）時，openpyxl 拒絕寫入。
- **登入／註冊錯誤顯示「[object Object]」**：422 的 `detail` 是清單，兩個表單直接當成文字。
- **「本機儲存失敗」一直留著**：跑步同步中按清除、移除或重新配對只是暫時被拒絕，卻記成儲存錯誤，直到登出或重新整理才消失。
- **提示沒有更新**：清除本機資料後配速預覽仍是舊值；看過去年份時，長跑說明仍寫「不含本週」。
- **超出 SQLite 範圍的整數回 500**：路徑、查詢或內容裡大於 2^63−1 的 ID、版本與位移，在綁定查詢時才失敗；Strava 鞋款配對寫 `1e400` 也一樣。
- **刪除帳號後可能留下本機資料**：剛好有跑步在同步時，清除被拒絕且錯誤被忽略，草稿與待送紀錄留在裝置上。

## Goals

- 輸入法組字中的 Enter 不送出訊息；一般 Enter 送出、Shift+Enter 換行不變。
- 比賽表單以「欄位內容所屬的版本」儲存與刪除，過期的表單由伺服器回 409。
- 匯出去除試算表不能存放的字元，且不讓控制字元遮住公式開頭。
- 登入與註冊的 422 以中文說明哪個欄位超過限制。
- 同步中的拒絕只顯示在同步狀態列；真正的儲存失敗在清除成功後結束。
- 用戶端送出的每個整數都有上限，超過回 422。
- 刪除帳號一定清除本機資料；瀏覽器清除失敗時告訴使用者。

## Non-goals

- 不改資料庫 schema、備份格式或 API 端點；範圍內但不存在的 ID 仍回 404。
- 不在儲存鞋款時改寫使用者輸入的文字，只在匯出時處理。
- 不移除前端沒有使用的 `GET /api/spending/monthly` 與 `GET /api/running-goal/progress`。

## Proposed design

- **輸入法**（`frontend/app-agent.js`）：`event.isComposing` 或 `event.keyCode === 229` 時不處理。WebKit 在這個 keydown 之前就結束組字，只剩 229 可以分辨。
- **比賽表單**（`frontend/app-race-goal.js`）：`raceFormVersion` 在 `prepareRaceForm()` 填入欄位時一起記下，儲存與刪除都送它；表單開著時欄位與版本都不動。收到 409 時在背景重讀目標，取消後重開即為最新內容。
- **匯出**（`backend/exporting.py`）：`spreadsheet_safe()` 先移除 XML 1.0 不允許的字元，再判斷公式開頭。
- **認證錯誤**（`frontend/app-auth.js`）：`translateError()` 接受 422 的清單並對應 `FIELD_LIMITS_ZH`；`app-account.js` 的 `publicPost()` 共用它。
- **本機工作區**：同步中的拒絕由 TENG-59（PR #249）處理：`workspace-controller.mjs` 標註 `workspace_refusal`，`workspaceActionError()` 只把它寫到同步狀態列，清除成功後結束儲存錯誤並清空同步狀態列；本規格新增 `forget()`，先 detach 再清除且不檢查租約，由 `forgetLocalWorkspace()` 使用；清除成功後呼叫 `formRestored()` 更新配速預覽。
- **長跑說明**（`frontend/app-trend-charts.js`）：最後一週正在進行時才寫「不含本週」，其餘寫「最後 N 個完整週」。
- **整數上限**（`backend/schemas.py`）：新增 `SqliteInteger`，用於 routers、請求 schema 與備份格式的 ID、版本與位移。
- **清理**：課表版面模組只由 `raceFormat.racePlanView()` 載入（原本 `app-pace-charts.js` 與 `app-race-results.js` 各一份）；`app-runs.js` 改用 `appApi.newOperationKey`；移除 `app-goals.js` 重複的失效與 `UploadLimitMiddleware._paths` 用不到的路徑；更正 `app_factory.py` 還原預覽上限的註解。

## Security and data isolation

- 刪除帳號後不再把該帳號的草稿與待送跑步留在共用裝置上；`forget()` 只清除自己帳號的分區。
- 移除控制字元在公式判斷之前進行，`\x01=1+1` 這類內容仍會加上 `'`。
- 不新增資料讀取、權限或 secret；所有查詢仍以 `user_id` 隔離。

## Migration, rollout, and rollback

- Schema／資料 migration：無；schema 16 與備份 v7 不變。
- 上線與 smoke test：依標準 CI 流程通過 `verify`、`frontend-browser` 與部署後 `release-check`。
- 回滾方式與資料相容性：直接部署前一版映像即可，無資料相容問題。

## Acceptance criteria

- [x] AC-1：Given 使用者以輸入法組字，When 按 Enter 選字，Then 不送出訊息；一般 Enter 送出一次，Shift+Enter 不送出。
- [x] AC-2：Given 比賽表單開著且背景讀到更新的目標，When 儲存或刪除，Then 送出表單內容所屬的版本；被 409 拒絕時保留輸入並重讀目標，關閉後重開則使用最新版本。
- [x] AC-3：Given 鞋款文字含控制字元，When 匯出 XLSX 或 CSV，Then 回 200 且去除該字元，藏在控制字元後的公式仍被中和。
- [x] AC-4：Given 帳號或密碼超過上限，When 登入或註冊，Then 顯示中文的欄位限制。
- [x] AC-5：Given 跑步正在同步，When 清除本機資料被拒絕，Then 原因只出現在同步狀態列；真正的儲存失敗保留到清除成功，且清除成功後配速預覽更新、過期的同步訊息消失。
- [x] AC-6：Given 看過去年份或本週已完整，When 顯示長跑說明，Then 寫「最後 N 個完整週」而不是「不含本週」。
- [x] AC-7：Given 整數超出 SQLite 範圍，When 送到任何端點，Then 回 422；範圍內不存在的 ID 仍回 404，且每個請求整數與備份整數都有上限。
- [x] AC-8：Given 有跑步正在同步，When 刪除帳號，Then 本機資料全部清除且不再寫回；清除失敗時通知使用者。
- [x] AC-9：Given 課表模組第一次載入失敗，When 再次需要課表，Then 重新載入一次；目標與已結束比賽共用同一個載入點。
- [x] AC-10：Given 前後端各有一份課表預設週數，When 其中一份改變，Then 測試失敗。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/agent-thinking.test.cjs::SPEC-172 the Enter that picks an input-method candidate never sends the question` |
| AC-2 | `unit_tests/frontend/pace-analysis.test.cjs::SPEC-172 an open race form saves and deletes the goal it shows, not a newer one read behind it`、`unit_tests/frontend/pace-analysis.test.cjs::SPEC-172 a refused race form reads the newest goal behind it and shows it when reopened` |
| AC-3 | `unit_tests/test_api_extra.py::test_exports_drop_characters_a_spreadsheet_cannot_hold` |
| AC-4 | `unit_tests/frontend/auth-editors.test.cjs::SPEC-172 a refused sign-in or sign-up field is named instead of [object Object]` |
| AC-5 | `unit_tests/frontend/workspace.test.cjs::SPEC-172 clearing the local data refreshes the pace preview, a refused clear leaves the form alone`、`unit_tests/frontend/workspace.test.cjs::TENG-59 workspace refusals show sync feedback without setting storage failure`、`unit_tests/frontend/workspace.test.cjs::TENG-59 real storage errors still surface and clearLocalWorkspace clears them on success` |
| AC-6 | `unit_tests/frontend/trends.test.cjs::SPEC-172 the long-run note says "this week" only for the window in progress` |
| AC-7 | `unit_tests/test_api_extra.py::test_numbers_beyond_sqlite_integers_are_refused`、`unit_tests/test_api_extra.py::test_an_unknown_id_within_range_is_still_not_found`、`unit_tests/test_api_extra.py::test_every_integer_a_client_sends_has_an_upper_bound`、`unit_tests/test_strava_import.py::test_strava_import_rejects_a_shoe_mapping_that_is_no_number` |
| AC-8 | `unit_tests/frontend/workspace.test.cjs::SPEC-172 deleting the account wipes a run being synced and nothing comes back`、`unit_tests/frontend/account.test.cjs::SPEC-172 a device copy that could not be wiped is reported after the account is deleted` |
| AC-9 | `unit_tests/frontend/pace-analysis.test.cjs::SPEC-132 the plan module is imported while the page loads and retried after a failed load` |
| AC-10 | `unit_tests/test_race_plan.py::test_the_race_form_mirrors_the_default_plan_lengths` |
