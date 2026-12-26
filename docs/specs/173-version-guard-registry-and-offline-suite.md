# SPEC-173：版號檢查、功能登記的命名空間與穩定的離線測試

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-101](101-panel-registry.md)（分頁登記）、[SPEC-106](106-resource-cache-hooks.md)（載入順序）、[SPEC-156](156-shared-state-ownership.md)（共用狀態的擁有者）、[SPEC-159](159-ci-test-speed-and-consolidation.md)（CI）

## Problem

全專案檢查後留下的項目：

- **改了前端卻沒升版號，已安裝的 App 收不到**：版號不變時 service worker 逐位元相同，瀏覽器不會更新快取。#258～#262 都已部署，但要到 5.7.15 才會到這些裝置；沒有任何檢查會提醒。
- **WebKit 離線測試不穩定**：`frontend_workspace.cjs` 在本機重複執行 15 次有 5 次失敗。斷網是以「接受連線後切斷」模擬，WebKit 因此不停重連，偶爾留下一條從未送出請求的連線，請求一直等到逾時。
- **斷線時顯示英文**：登入、註冊與其他請求連不上伺服器時，畫面直接顯示瀏覽器的 `Failed to fetch` 或 `Load failed`。
- **登記表的內部容器外露**：`app-core.js` 與 `app-actions.js` 直接讀 `app-lifecycle.js` 的 `panelHooks`、`resourceReaders`、`dataHooks` 與 `UI_ACTIONS`；`app-monthly-charts.js` 清掉屬於 `app-trend-charts.js` 的四張圖。
- **重複或沒有用到的程式碼**：年度目標的「× 12」、圖表字型、AI 教練的錯誤事件各寫了多份；`toolSeq`、`_fly_attempt()` 的 `stage` 與 `check_docs.py` 的 99 條路徑沒有作用。

## Goals

- App 殼層的檔案和已發佈的同版號內容不同時，PR 的必要檢查失敗並指出檔案。
- 離線測試不再依賴 WebKit 的重連行為，也不再有測試自己造成的競態。
- 連線失敗以中文說明，重試與串流的判斷不變。
- 登記表的容器只在 `app-lifecycle.js` 內使用；每個圖表 script 只清自己畫的圖。

## Non-goals

- 不改 API、資料庫 schema 或備份格式。
- 不把 `register*()` 收進命名空間：載入順序檢查（SPEC-106）依靠頂層的直接呼叫。
- 不放寬 CI 的重試或逾時來掩蓋失敗。

## Proposed design

- **版號檢查**（`scripts/check_version.py`、`version-check`）：讀 `origin` 上 `v<版號>` 的 tag，以 `git diff` 比對 `shell_asset_paths()` 的檔案。版號還沒發佈就通過；內容不同就失敗。讀不到 `origin` 也失敗，不當成通過。淺層 checkout 才用 `--depth=1`，不會把完整的本機 repo 變淺，也不建立 tag。CI 在 `verify` job 的測試前執行，且在 `deploy` job 的 checkout 後、快照與部署前無條件以標準函式庫直接重跑 `python3 scripts/check_version.py`（配合 `main` 的 `production` concurrency 序列化），避免 PR 在前一版打 tag 前通過後，合併到 `main` 因 `tree_verified=true` 跳過檢查而沿用已發佈版號部署；它需要網路，也不該在開發途中一直擋住 Stop hook，所以不放進 `verify` 任務。
- **離線測試**（`unit_tests/offline_origin.cjs`，離線工作區與 PWA 測試共用）：斷網時關閉測試用的伺服器，恢復時在同一個 port 重新監聽，請求立刻得到「拒絕連線」。恢復連線後等 App 自己的同步結果，不再另外觸發一次；選擇還原檔前等欄位可用；月份只觸發一次 `change`。PWA 測試不再需要為 WebKit 準備 503 與截斷內容兩種假回應；更新檢查卡住時仍只恢復一次，而且有候選版本還沒安裝完時不恢復。
- **連線錯誤**（`frontend/app-api.js`）：`fetchResponse()` 把 `fetch` 的 `TypeError` 換成中文訊息，仍是 `TypeError` 並以 `cause` 保留原因，因此 GET 重試一次與串流的判斷不變；取消與逾時原樣傳出。
- **功能登記**（`frontend/app-lifecycle.js`）：外殼、更新、對話框與動作分派只經凍結的 `appFeatures` 使用登記表。跨 script 的共用名稱由 77 降到 70。
- **圖表**：`app-monthly-charts.js` 只清自己的四張；`app-trend-charts.js` 在分頁重畫時先清自己的四張再載入，畫面行為不變。字型由 `appCharts.chartFont()` 提供。
- **清理**：匯入改用 `goal_progress.yearly_goal_km()`；AI 教練共用 `_MISSING_DATABASE_EVENT`；移除 `toolSeq` 與 `stage`；`check_docs.py` 只保留目錄樹盤點沒有涵蓋的 27 條路徑。

## Security and data isolation

- 不新增資料讀取、權限或 secret。版號檢查只讀公開的 tag，不寫入遠端。
- 連線錯誤的訊息不含網址或伺服器內容。

## Migration, rollout, and rollback

- Schema／資料 migration：無；schema 16 與備份 v7 不變。
- 上線與 smoke test：依標準 CI 流程，部署後由 `release-check` 檢查。
- 回滾方式與資料相容性：直接部署 v5.7.15 映像即可。

## Acceptance criteria

- [x] AC-1：Given 殼層檔案和已發佈的同版號不同，When 執行 `version-check`，Then 失敗並列出檔案；內容相同、只改後端或版號尚未發佈時通過。
- [x] AC-2：Given 沒有 tag 的淺層 checkout，When 執行檢查，Then 結果相同；連不上 `origin` 時失敗。
- [x] AC-3：Given 需要跑測試的 CI 或準備部署的 `main` push，When `verify` 或 `deploy` job 執行，Then 在完整測試與正式環境快照／部署之前檢查版號（即使 `tree_verified=true` 仍會重檢），且不得忽略失敗。
- [x] AC-4：Given 連不上伺服器，When 登入或送出其他請求，Then 顯示中文說明；GET 仍重試一次，取消原樣傳出。
- [x] AC-5：Given 功能已登記，When 外殼繪製、載入或通知，Then 只經 `appFeatures`，其他 script 不使用登記表的容器。
- [x] AC-6：Given 訓練分析分頁重畫，When 清除舊圖，Then 每個 script 只清自己畫的圖，趨勢圖在載入前清空。
- [x] AC-7：Given 匯入備份的跑量目標，When 預覽與寫入，Then 年度目標與共用函式的結果相同。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_check_version.py::test_only_a_changed_shell_under_a_released_version_fails`、`unit_tests/test_check_version.py::test_same_tree_passes_before_release_tag_and_fails_after` |
| AC-2 | `unit_tests/test_check_version.py::test_a_shallow_checkout_without_tags_is_compared_like_in_ci`、`unit_tests/test_check_version.py::test_an_unreachable_origin_fails_instead_of_passing` |
| AC-3 | `unit_tests/test_deploy_workflow.py::test_verify_requires_a_new_version_for_a_changed_app_shell` |
| AC-4 | `unit_tests/frontend/reliability.test.cjs::SPEC-173 a connection that fails is explained in Chinese on sign-in and on every other request` |
| AC-5 | `unit_tests/frontend/registries.test.cjs::SPEC-173 the shell asks the registry through appFeatures and cannot change it` |
| AC-6 | `unit_tests/frontend/registries.test.cjs::SPEC-173 each chart script drops only the charts it draws, and trends clear before they load` |
| AC-7 | `unit_tests/test_account_restore.py::test_imported_goals_store_the_shared_annual_target` |

離線測試的做法由 `unit_tests/test_browser_harness.py::test_offline_suites_refuse_connections_instead_of_dropping_them` 固定；穩定性以 `python3 scripts/task.py frontend-e2e`、`python3 scripts/task.py frontend-pwa` 與重複執行確認。
