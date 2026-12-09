# SPEC-158：私人 repo 的 CI 分鐘數

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-061](061-ci-on-every-push-and-protected-main.md)（取代其中的分支 push 與每週排程；它的 ruleset 在私人 repo 不生效）、[SPEC-048](048-push-to-main-deploy-and-release.md)（自動部署）、[SPEC-116](116-keep-scheduled-workflows-enabled.md)（排程續命）；後續由 [SPEC-159](159-ci-test-speed-and-consolidation.md) 進一步合併瀏覽器 job、加速測試並以 tree SHA 省略重複測試

## Problem

- 2026-12-04 repo 改回私人，GitHub Actions 每個 job 的分鐘數（各自無條件進位到整分鐘）都計入每月 2000 分鐘的免費額度。
- 同一份程式碼被完整測三次：分支 push 一次、pull request 一次（各約 17 分鐘），合併到 `main` 後再測一次才部署（約 23 分鐘）；一個 PR 約 57 分鐘。
- 2026-11-04～12-04 這個 workflow 跑了約 7,600 分鐘（447 次），是額度的將近 4 倍；每週一的排程每月另花約 70 分鐘，異地備份每天的排程續命 job 約 30 分鐘。
- 改回私人後的第一次 PR 執行（2 核 runner）共 20 分鐘：`frontend-layout` 9 分鐘（40 組設定依序跑，WebKit 那一輪約 285 秒，逼近每個引擎 300 秒的時限）、`verify` 與 `frontend-e2e` 各 4 分鐘、`frontend-pwa` 2 分鐘，只跑 10 秒的 `diagnostics-roundtrip` 也算 1 分鐘。
- 改到一半的 PR 每次 push 都跑一次完整 CI；只改文件的 PR 也跑三個瀏覽器 job（約 13 分鐘）。
- GitHub Free 的私人 repo 不能使用 ruleset 或 branch protection（API 回 403，`main` 的 `protected=false`），所以 `main` 可以直接 push，測試沒過或落後 `main` 的 PR 也能合併。

## Goals

- 分支 push 不跑 CI；draft PR 不跑，按「Ready for review」才跑。
- 只改 Markdown 或 `docs/` 的 PR 與 push 只跑 `verify`（含 docs-check），跳過三個瀏覽器 job；這樣的 push 不部署。
- push 到 `main` 照舊跑測試，全部通過才部署：沒有 ruleset，就不能拿 PR 的結果當作 `main` 的結果。
- 拿掉每週一的排程與每天的排程續命 job。
- 版面矩陣暗色只測 3 種尺寸（40 → 26 組），每個引擎的時限調高，避免 2 核 runner 逾時。
- `diagnostics-roundtrip` 併入 `frontend-pwa`，測試 job 從 5 個變 4 個。

## Non-goals

- 除了版面矩陣的暗色尺寸，不改測試內容；不改瀏覽器重跑、部署、回滾或發版步驟。
- 不改異地備份的排程、加密與保留天數。
- 不付費升級，也不設定 ruleset；`.github/rulesets/main.json` 保留為 repo 公開或升級 Pro 時的設定，現在不生效。

## Proposed design

- `verify.yml` 觸發條件改為 `push: branches: [main]`、`pull_request`（`opened`、`synchronize`、`reopened`、`ready_for_review`）、`workflow_dispatch`。
- 測試 job 的條件含 `!github.event.pull_request.draft`；push 與手動執行沒有 PR，條件為真。
- 新的 `changes` job（push 與非 draft 的 PR 執行，權限 `contents: read`、`pull-requests: read`，不 checkout）以 `gh api` 讀檔案清單：PR 讀 `pulls/{n}/files`，push 讀 `compare/{before}...{sha}`（比較超過 300 個檔案時會截斷，一律不算文件）。連改名前的路徑一起，全部符合 `^(docs/.+|[^/]+\.md)$` 才輸出 `docs_only=true`。三個瀏覽器 job `needs: changes`，條件是 `!cancelled()` 且 `docs_only != 'true'`：`changes` 失敗或被跳過（手動執行）時瀏覽器 job 照跑，所以分類出錯只會多測、不會少測。
- `deploy` 的條件：`!cancelled()`、ref 為 `main`、事件是 push 或手動執行，而且 4 個測試 job 沒有失敗、取消或跳過。文件 push 的瀏覽器 job 被跳過，所以不部署；它不改正式映像的內容。
- GitHub 預設會跳過「祖先 job 有被跳過」的 job，即使它直接依賴的 job 成功；手動執行時 `changes` 被跳過，因此 `deploy`、`release-check` 與 `release` 都明確寫出條件。`rollback` 原本就有自己的條件。
- `frontend-pwa` 上傳合成診斷後先刪除本機副本，再以 `actions/download-artifact` 下載並執行 `diagnostics-verify`，驗證的仍是 GitHub 存下再交回的內容；`diagnostics-roundtrip` job 移除。剛上傳的 artifact 可能還下載不到（合併後 main 的第一次執行回報 `No artifacts found for ID`），所以第一次下載失敗時等 20 秒再下載一次，第二次必須成功。
- `unit_tests/frontend_layout.cjs` 以 `LAYOUT_SIZES` 列出每個主題的尺寸：亮色 10 種，暗色 320×740、768×1024、1440×900（暗色只改顏色）。每個引擎的時限從 300 秒調為 420 秒；`check_docs.layout_matrix_count` 依每個主題的清單計算（26）。
- 移除 `offsite-backup.yml` 的 `keep-schedules-enabled` job（SPEC-116）：GitHub 只會停用「公開」repo 60 天沒有 commit 的排程；它每天多算 1 分鐘，也是唯一有 `actions: write` 的 job。

一次測試從 20 分鐘降到約 16 分鐘（只改文件約 5 分鐘）。一個 PR 約 37 分鐘：PR 測一次、合併後在 `main` 再測一次，加上部署約 5 分鐘；原本約 57 分鐘。每月另外少掉每週排程的約 70 分鐘與續命 job 的約 30 分鐘。

## Security and data isolation

- 不改任何 query、mutation、帳號邊界或 secret 範圍；測試 job 仍沒有 secret，只有 `deploy` 與 `rollback` 讀 `FLY_API_TOKEN`。
- 部署前一定在 `main` 的那個 commit 上通過全部測試，部署前快照、release-check 與自動回滾（SPEC-144）不變。
- 文件 PR 與文件 push 不跑瀏覽器測試，但它們只改 Markdown 與 `docs/`，正式映像不含這些檔案。暗色主題在 7 種中間尺寸不再檢查版面，亮色仍涵蓋全部尺寸。
- `changes` job 只有讀 PR 與內容的權限，不 checkout、不用任何 secret。

## Migration, rollout, and rollback

- Schema／資料 migration：無；正式映像內容不變。
- 上線與 smoke test：這個 PR 只觸發 `pull_request`；合併後 `main` 的執行跑 4 個測試 job，全部通過後部署、release-check 與發版。之後的第一個文件 PR 應只跑 `changes` 與 `verify`。
- 回滾方式與資料相容性：revert 這次的 workflow 變更即可恢復分支 push、每週排程與獨立的 `diagnostics-roundtrip` job。

## Acceptance criteria

- [x] AC-1：Given `verify.yml`，When 讀取觸發條件，Then 只有 `main` 的 push、pull request（含 ready for review）與手動執行，沒有排程與 `paths-ignore`。
- [x] AC-2：Given push 到 `main`，When workflow 執行，Then 沒有測試 job 因為是 push 而被跳過，`deploy` 需要 4 個測試 job 全部通過，`release-check` 與 `release` 明確要求上一個 job 成功。
- [x] AC-3：Given `.github/workflows`，When 找出有排程的 workflow 與權限，Then 只有 `offsite-backup.yml` 有排程、它只有 `backup` 一個 job，且沒有 workflow 授予 `actions: write` 或呼叫重新啟用 API。
- [x] AC-4：Given draft PR，When workflow 執行，Then 不跑任何 job，轉成 ready for review 時才跑；Given 只改 Markdown 或 `docs/`（含改名前的路徑）的 PR 或 push，Then 只跑 `changes` 與 `verify`；其他變更（包括 `.github` 裡的 Markdown、超過 300 個檔案的比較）與分類失敗時三個瀏覽器 job 照跑。
- [x] AC-5：Given `frontend-pwa`，When 產生合成診斷，Then 同一個 job 上傳、刪除本機副本、下載並驗證，沒有獨立的 `diagnostics-roundtrip` job。
- [x] AC-6：Given 版面矩陣，When `docs-check` 計算組數，Then 依每個主題自己的尺寸清單得到 26 組（亮色 10、暗色 3、兩個引擎）。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_deploy_workflow.py::test_ci_tests_each_commit_once_including_docs` |
| AC-2 | `unit_tests/test_deploy_workflow.py::test_main_push_checks_tree_verification_and_release_gate`（SPEC-159 改為比對精確 tree SHA 才跳過重複測試）、`unit_tests/test_deploy_workflow.py::test_deploy_runs_only_for_main_after_every_test_job` |
| AC-3 | `unit_tests/test_deploy_workflow.py::test_offsite_backup_keeps_every_scheduled_workflow_enabled`（2026-12-09 repo 重新公開後，續命 job 依 SPEC-116 加回） |
| AC-4 | `unit_tests/test_deploy_workflow.py::test_drafts_run_nothing_and_change_classification_scopes_browser_and_deploy`（SPEC-159 併入 `verify` 並細分範圍）、`unit_tests/test_task_runner.py::test_browser_jobs_are_independent_and_keep_timeout_diagnostics` |
| AC-5 | `unit_tests/test_task_runner.py::test_diagnostics_roundtrip_requires_capture_upload_download_and_content_verification` |
| AC-6 | `unit_tests/test_docs_harness.py::test_docs_harness_reads_layout_matrix_count` |
