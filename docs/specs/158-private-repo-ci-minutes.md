# SPEC-158：私人 repo 的 CI 每個 commit 只測一次

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-061](061-ci-on-every-push-and-protected-main.md)（取代其中的分支 push 與每週排程）、[SPEC-048](048-push-to-main-deploy-and-release.md)（自動部署）、[SPEC-116](116-keep-scheduled-workflows-enabled.md)（排程續命）

## Problem

- 2026-12-04 repo 改回私人，GitHub Actions 每個 job 的分鐘數（各自無條件進位到整分鐘）都計入每月 2000 分鐘的免費額度。
- 同一份程式碼被完整測三次：分支 push 一次、pull request 一次（各約 17 分鐘），合併到 `main` 後再測一次才部署（約 23 分鐘）；一個 PR 約 57 分鐘。分支跟上 `main` 時前兩次會再各跑一次。
- 2026-11-04～12-04 這個 workflow 跑了約 7,600 分鐘（447 次），是額度的將近 4 倍；每週一的排程每月另花約 70 分鐘。
- 改回私人後的第一次 PR 執行（2 核 runner）共 20 分鐘：`frontend-layout` 9 分鐘（40 組設定依序跑，WebKit 那一輪約 285 秒，逼近每個引擎 300 秒的時限）、`verify` 與 `frontend-e2e` 各 4 分鐘、`frontend-pwa` 2 分鐘，只跑 10 秒的 `diagnostics-roundtrip` 也算 1 分鐘。
- 改到一半的 PR 每次 push 都跑一次完整 CI；只改文件的 PR 也跑三個瀏覽器 job（約 13 分鐘）。

## Goals

- 分支 push 不跑 CI；pull request 測試「分支合併進目前 `main`」的結果，這也是 ruleset 的必要檢查。
- push 到 `main` 不再重跑測試 job，直接快照、部署、release-check、發版。
- 拿掉每週一的排程。
- 手動執行（`workflow_dispatch`）照舊先跑完整測試；在 `main` 上全部通過才部署。
- draft PR 不跑任何 job，按「Ready for review」才跑。
- 只改 Markdown 或 `docs/` 的 PR 只跑 `verify`（含 docs-check），跳過三個瀏覽器 job。
- 版面矩陣暗色只測 3 種尺寸（40 → 26 組），每個引擎的時限調高，避免 2 核 runner 逾時。
- `diagnostics-roundtrip` 併入 `frontend-pwa`，必要檢查從 5 個變 4 個。

## Non-goals

- 除了版面矩陣的暗色尺寸，不改測試內容；不改瀏覽器重跑、部署、回滾或發版步驟。
- 不改異地備份的排程、加密與保留天數。
- 不改 ruleset。

## Proposed design

- `verify.yml` 觸發條件改為 `push: branches: [main]`、`pull_request`（`opened`、`synchronize`、`reopened`、`ready_for_review`）、`workflow_dispatch`。
- 測試 job 加上 `github.event_name != 'push' && !github.event.pull_request.draft`；手動執行沒有 PR，條件為真。
- 新的 `changes` job（只在非 draft 的 PR 執行，權限 `contents: read`、`pull-requests: read`，不 checkout）以 `gh api` 讀 PR 的檔案清單，連改名前的路徑一起，全部符合 `^(docs/.+|[^/]+\.md)$` 才輸出 `docs_only=true`。三個瀏覽器 job `needs: changes`，條件是 `!cancelled()` 且 `docs_only != 'true'`：`changes` 失敗或被跳過（手動執行）時瀏覽器 job 照跑，所以分類出錯只會多測、不會少測。它不是必要檢查。
- 被條件跳過的必要檢查在 GitHub 算通過，所以文件 PR 仍可合併；draft 本來就不能合併，轉成 ready 時會重新執行。
- `frontend-pwa` 上傳合成診斷後先刪除本機副本，再以 `actions/download-artifact` 下載並執行 `diagnostics-verify`，驗證的仍是 GitHub 存下再交回的內容；`diagnostics-roundtrip` job 移除，`.github/rulesets/main.json` 與 GitHub 上的 ruleset 同步改為 4 個必要檢查。
- `unit_tests/frontend_layout.cjs` 以 `LAYOUT_SIZES` 列出每個主題的尺寸：亮色 10 種，暗色 320×740、768×1024、1440×900（暗色只改顏色）。每個引擎的時限從 300 秒調為 420 秒；`check_docs.layout_matrix_count` 依每個主題的清單計算（26）。
- `deploy` 的條件：`!cancelled()`、ref 為 `main`，且事件是 push，或是手動執行並且沒有任何測試 job 失敗、取消或跳過。
- GitHub 預設會跳過「祖先 job 有被跳過」的 job，即使它直接依賴的 job 成功；因此 `release-check` 與 `release` 明確寫出 `!cancelled()` 與上一個 job 成功的條件。`rollback` 原本就有自己的條件。
- 為什麼合併後不必重測：ruleset 要求 PR 的測試 job 通過，且分支必須跟上最新 `main`（strict）；合併後的 `main` 就是 PR 已測過的合併結果。`main` 也不能直接 push。
- 移除 `offsite-backup.yml` 的 `keep-schedules-enabled` job（SPEC-116）：GitHub 只會停用「公開」repo 60 天沒有 commit 的排程，私人 repo 不需要每天重新啟用；它每天多算 1 分鐘，也是唯一有 `actions: write` 的 job。

一次 PR 的 CI 從 20 分鐘降到約 16 分鐘（只改文件約 5 分鐘），合併後部署約 5 分鐘；原本一個 PR 要測三次、約 57 分鐘。每月另外少掉每週排程的約 70 分鐘與續命 job 的約 30 分鐘。

## Security and data isolation

- 不改任何 query、mutation、帳號邊界或 secret 範圍；測試 job 仍沒有 secret，只有 `deploy` 與 `rollback` 讀 `FLY_API_TOKEN`。
- 少掉的保護：合併後的 commit 不再單獨測試。它與 PR 測過的合併結果相同；部署後仍有 release-check 與自動回滾（SPEC-144），部署前仍有資料庫快照。文件 PR 不跑瀏覽器測試，但它只改 Markdown 與 `docs/`，正式映像不含這些檔案。暗色主題在 7 種中間尺寸不再檢查版面，亮色仍涵蓋全部尺寸。
- `changes` job 只有讀 PR 與內容的權限，不 checkout、不用任何 secret。

## Migration, rollout, and rollback

- Schema／資料 migration：無；正式映像內容不變。
- 上線與 smoke test：合併前先把 GitHub 上 main 的 ruleset 必要檢查改成 4 個（移除 `diagnostics-roundtrip`，否則 PR 會一直等它）。這個 PR 本身只觸發 `pull_request`；合併後 `main` 的執行應略過 4 個測試 job，直接完成部署、release-check 與發版。之後的第一個文件 PR 應只跑 `changes` 與 `verify`。
- 回滾方式與資料相容性：revert 這次的 workflow 變更即可恢復分支 push、合併後重測與每週排程；若恢復 `diagnostics-roundtrip` job，要先把它加回 GitHub 上的 ruleset。

## Acceptance criteria

- [x] AC-1：Given `verify.yml`，When 讀取觸發條件，Then 只有 `main` 的 push、pull request 與手動執行，沒有排程與 `paths-ignore`。
- [x] AC-2：Given push 到 `main`，When workflow 執行，Then 測試 job 被跳過，`deploy`、`release-check` 與 `release` 仍依序執行；手動執行時任何測試 job 沒通過就不部署；ruleset 仍要求全部測試 job 且分支必須跟上 `main`。
- [x] AC-4：Given draft PR，When workflow 執行，Then 不跑任何 job，轉成 ready for review 時才跑；Given 只改 Markdown 或 `docs/`（含改名前的路徑）的 PR，Then 只跑 `changes` 與 `verify`，其他 PR（包括 `.github` 裡的 Markdown）與分類失敗時三個瀏覽器 job 照跑。
- [x] AC-5：Given `frontend-pwa`，When 產生合成診斷，Then 同一個 job 上傳、刪除本機副本、下載並驗證，沒有獨立的 `diagnostics-roundtrip` job，ruleset 要求 4 個測試 job。
- [x] AC-6：Given 版面矩陣，When `docs-check` 計算組數，Then 依每個主題自己的尺寸清單得到 26 組（亮色 10、暗色 3、兩個引擎）。
- [x] AC-3：Given `.github/workflows`，When 找出有排程的 workflow 與權限，Then 只有 `offsite-backup.yml` 有排程、它只有 `backup` 一個 job，且沒有 workflow 授予 `actions: write` 或呼叫重新啟用 API。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_deploy_workflow.py::test_ci_tests_each_commit_once_including_docs` |
| AC-2 | `unit_tests/test_deploy_workflow.py::test_a_push_to_main_deploys_without_testing_again`、`unit_tests/test_deploy_workflow.py::test_deploy_runs_only_for_main_after_every_test_job` |
| AC-3 | `unit_tests/test_deploy_workflow.py::test_the_private_repository_runs_only_the_daily_backup_on_a_schedule` |
| AC-4 | `unit_tests/test_deploy_workflow.py::test_drafts_run_nothing_and_documentation_only_pull_requests_skip_the_browser_jobs`、`unit_tests/test_task_runner.py::test_browser_jobs_are_independent_and_keep_timeout_diagnostics` |
| AC-5 | `unit_tests/test_task_runner.py::test_diagnostics_roundtrip_requires_capture_upload_download_and_content_verification`、`unit_tests/test_deploy_workflow.py::test_main_ruleset_requires_a_green_pull_request_without_bypass` |
| AC-6 | `unit_tests/test_docs_harness.py::test_docs_harness_reads_layout_matrix_count` |
