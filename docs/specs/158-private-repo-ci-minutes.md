# SPEC-158：私人 repo 的 CI 每個 commit 只測一次

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-061](061-ci-on-every-push-and-protected-main.md)（取代其中的分支 push 與每週排程）、[SPEC-048](048-push-to-main-deploy-and-release.md)（自動部署）、[SPEC-116](116-keep-scheduled-workflows-enabled.md)（排程續命）

## Problem

- 2026-12-04 repo 改回私人，GitHub Actions 每個 job 的分鐘數（各自無條件進位到整分鐘）都計入每月 2000 分鐘的免費額度。
- 同一份程式碼被完整測三次：分支 push 一次、pull request 一次（各約 17 分鐘），合併到 `main` 後再測一次才部署（約 23 分鐘）；一個 PR 約 57 分鐘。分支跟上 `main` 時前兩次會再各跑一次。
- 2026-11-04～12-04 這個 workflow 跑了約 7,600 分鐘（447 次），是額度的將近 4 倍；每週一的排程每月另花約 70 分鐘。

## Goals

- 分支 push 不跑 CI；pull request 測試「分支合併進目前 `main`」的結果，這也是 ruleset 的必要檢查。
- push 到 `main` 不再重跑 5 個測試 job，直接快照、部署、release-check、發版。
- 拿掉每週一的排程。
- 手動執行（`workflow_dispatch`）照舊先跑完整測試；在 `main` 上全部通過才部署。

## Non-goals

- 不改測試內容、瀏覽器重跑、部署、回滾或發版步驟，也不合併 job（必要檢查的名稱不變）。
- 不改異地備份的排程、加密與保留天數。
- 不改 ruleset。

## Proposed design

- `verify.yml` 觸發條件改為 `push: branches: [main]`、`pull_request`、`workflow_dispatch`。
- 5 個測試 job 加上 `if: github.event_name != 'push'`。
- `deploy` 的條件：`!cancelled()`、ref 為 `main`，且事件是 push，或是手動執行並且沒有任何測試 job 失敗、取消或跳過。
- GitHub 預設會跳過「祖先 job 有被跳過」的 job，即使它直接依賴的 job 成功；因此 `release-check` 與 `release` 明確寫出 `!cancelled()` 與上一個 job 成功的條件。`rollback` 原本就有自己的條件。
- 為什麼合併後不必重測：ruleset 要求 PR 的 5 個測試 job 通過，且分支必須跟上最新 `main`（strict）；合併後的 `main` 就是 PR 已測過的合併結果。`main` 也不能直接 push。
- 移除 `offsite-backup.yml` 的 `keep-schedules-enabled` job（SPEC-116）：GitHub 只會停用「公開」repo 60 天沒有 commit 的排程，私人 repo 不需要每天重新啟用；它每天多算 1 分鐘，也是唯一有 `actions: write` 的 job。

每個 PR 從約 57 分鐘降到約 40 分鐘（PR 17 分鐘＋部署約 5 分鐘＋分支跟上 `main` 時的重測），每月少掉每週排程的約 70 分鐘與續命 job 的約 30 分鐘。

## Security and data isolation

- 不改任何 query、mutation、帳號邊界或 secret 範圍；測試 job 仍沒有 secret，只有 `deploy` 與 `rollback` 讀 `FLY_API_TOKEN`。
- 少掉的保護：合併後的 commit 不再單獨測試。它與 PR 測過的合併結果相同；部署後仍有 release-check 與自動回滾（SPEC-144），部署前仍有資料庫快照。

## Migration, rollout, and rollback

- Schema／資料 migration：無；正式映像內容不變。
- 上線與 smoke test：這個 PR 本身只觸發 `pull_request` 一次；合併後 `main` 的執行應略過 5 個測試 job，直接完成部署、release-check 與發版。
- 回滾方式與資料相容性：revert 這次的 workflow 變更即可恢復分支 push、合併後重測與每週排程。

## Acceptance criteria

- [x] AC-1：Given `verify.yml`，When 讀取觸發條件，Then 只有 `main` 的 push、pull request 與手動執行，沒有排程與 `paths-ignore`。
- [x] AC-2：Given push 到 `main`，When workflow 執行，Then 5 個測試 job 被跳過，`deploy`、`release-check` 與 `release` 仍依序執行；手動執行時任何測試 job 沒通過就不部署；ruleset 仍要求 5 個測試 job 且分支必須跟上 `main`。
- [x] AC-3：Given `.github/workflows`，When 找出有排程的 workflow 與權限，Then 只有 `offsite-backup.yml` 有排程、它只有 `backup` 一個 job，且沒有 workflow 授予 `actions: write` 或呼叫重新啟用 API。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_deploy_workflow.py::test_ci_tests_each_commit_once_including_docs` |
| AC-2 | `unit_tests/test_deploy_workflow.py::test_a_push_to_main_deploys_without_testing_again`、`unit_tests/test_deploy_workflow.py::test_deploy_runs_only_for_main_after_every_test_job` |
| AC-3 | `unit_tests/test_deploy_workflow.py::test_the_private_repository_runs_only_the_daily_backup_on_a_schedule` |
