# SPEC-176：部署判斷和正式站目前的 commit 比對

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：#274（TENG-74）、[SPEC-048](048-push-to-main-deploy-and-release.md)（自動部署）、[SPEC-144](144-ci-retry-diagnostics-and-rollback.md)（自動回滾）、[SPEC-159](159-ci-test-speed-and-consolidation.md)（檔案分類）、[SPEC-165](165-ci-scope-allowlist.md)（部署允許清單）

## Problem

- **`main` 綠燈但正式站沒有更新**：`verify.yml` 只看這次 push 改了什麼。前一次改後端的執行在排隊時被取代、在部署前失敗，或因 `[skip ci]` 沒跑，接著合併只改文件的 PR 時得到 `deploy_needed=false`，前一次的修改留在 `main` 但沒有上線，也沒有警告。
- **失敗的 `gh api` 輸出被當成檔案清單**：`|| true` 忽略結束碼，而 `gh` 失敗前仍會印出已取得的頁或錯誤 JSON。PR 清單只取到文件檔名時得到 `browser_scope=none`；比對 API 回 404 時，錯誤 JSON 被當成檔名，得到 `deploy_needed=false`。兩者都違反「任何錯誤都改跑全部」。

## Goals

- `main` 的執行會部署正式站還沒有的修改，不論它來自哪一次 push。
- 要部署的修改都經過對應範圍的瀏覽器測試。
- 查不到正式站的 commit，或任何 API 呼叫失敗時，跑全部並部署。

## Non-goals

- 不改用 `queue: max`：它只能避免排隊時被取代，處理不了失敗與 `[skip ci]`。
- 不改部署、快照、release-check、回滾與發版的步驟，也不改允許清單的內容。
- 不自動判斷失敗的部署是否值得重試。

## Proposed design

`verify` job 的 `Classify changed files`：

- **正式站的 commit**（`live_commit`）：依最近一次嘗試的開始時間由新到舊看 `main` 已完成的 push 與手動執行（最多 50 次，不含自己），略過 `deploy` job 沒有開始的。第一個開始過部署的執行，若部署與 `release-check` 成功而且沒有啟動過 `rollback`，就是正式站的 commit；否則視為未知。看所有嘗試，所以回滾後單獨重跑 `release-check` 通過也不算。
- 不使用 `production` environment 的 deployment 紀錄，因為 `offsite-backup` 也使用它。
- **是否部署**：以 `正式站的 commit...這次的 commit` 的檔案套用原本的允許清單。未知、API 失敗、分歧或達 300 個檔案時部署。
- **瀏覽器範圍**：要部署時，以這次 push 與所有尚未部署的檔案一起決定；不部署時只看這次 push，所以累積的測試檔改動不會讓每次文件合併都跑瀏覽器。「同一份 tree 已測過」沿用這個範圍，PR 沒跑過需要的套件就在 `main` 補跑。
- **重跑舊的執行**：正式站已是同一個或更新的 commit 時，只看那次 push 自己的檔案（與先前相同），重跑只改文件的舊執行不會把舊程式放回去。
- **失敗的呼叫**：`gh api` 結束碼不是 0 就丟棄輸出，改為「未知清單」。

## Security and data isolation

- 不涉及使用者資料。`verify` 只用既有的 `contents`、`pull-requests` 與 `actions` 讀取權限，沒有新的 secret。
- 只採計 `main` 上 push 與手動觸發的執行，fork 的 PR 執行不會被當成部署紀錄。

## Migration, rollout, and rollback

- Schema／資料 migration：無。
- 上線與 smoke test：這個 PR 改了 `verify.yml`，合併後會照常部署；執行紀錄的 `Live commit:` 應為前一次部署的 commit。
- 行為變更：上一次部署失敗或已回滾時，下一次合併一定會再部署。若問題出在程式本身，應先合併修正或 revert。
- 回滾方式與資料相容性：revert workflow 變更即可；遇到漏部署時可手動執行 `Verify and deploy`（選 `main`）。

## Acceptance criteria

- [x] AC-1：Given 前一次影響映像的執行被取代、失敗或沒有執行，When 只改文件的 push 進入 `main`，Then 部署，且瀏覽器範圍涵蓋前一次的修改；前面只有不影響映像的修改時不部署。
- [x] AC-2：Given 前一次部署失敗、被取消或已回滾，When 只改文件的 push 進入 `main`，Then 部署；前一次部署並檢查成功時不部署。
- [x] AC-3：Given 查不到正式站的 commit，或 `gh api` 失敗（包含已印出部分清單），When 分類，Then 跑全部瀏覽器測試並部署。
- [x] AC-4：Given 正式站已是同一個或更新的 commit，When 重跑只改文件的舊執行，Then 不部署。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_deploy_workflow.py::test_docs_only_push_deploys_what_an_earlier_run_left_undeployed` |
| AC-2 | `unit_tests/test_deploy_workflow.py::test_only_a_checked_deploy_that_was_not_rolled_back_counts_as_live` |
| AC-3 | `unit_tests/test_deploy_workflow.py::test_unknown_live_commit_or_failed_calls_deploy_and_test_everything` |
| AC-4 | `unit_tests/test_deploy_workflow.py::test_rerunning_an_old_docs_only_push_never_puts_old_code_back` |
