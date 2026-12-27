# SPEC-179：已上線但沒有 tag 的版號

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：#281（TENG-79）、[SPEC-048](048-push-to-main-deploy-and-release.md)（自動部署與發版）、[SPEC-144](144-ci-retry-diagnostics-and-rollback.md)（自動回滾）、[SPEC-173](173-version-guard-registry-and-offline-suite.md)（版號檢查）、[SPEC-176](176-deploy-since-live-commit.md)（正式站的 commit）

## Problem

版號檢查與發版都用「有沒有 tag」判斷版號是否用過，但 tag 要等 `release-check` 通過後才建立：

- **同一個版號可以換內容再部署**：`release-check` 失敗並回滾後，版號沒有 tag。用同一個版號修正前端，`version-check` 會通過；回滾前已更新的裝置看到相同的 service worker，留在有問題的版本。
- **缺漏的 tag 不會補上**：是否發版只在 `deploy` job 內判斷。`release` job 失敗後合併只改文件的 PR，不部署也就不發版，`main` 卻是綠燈。
- **缺漏的 GitHub Release 不會補上**：tag 已推送、Release 建立失敗時，重跑看到 tag 就結束並回報成功。

## Goals

- 進過 `main` 的版號視為已使用，殼層內容不同就要升版。
- 正式站的版號缺 tag 或 Release 時，下一次進入 `main` 的 push 會補上，不論它改了什麼。
- 重跑 `release` job 只補缺少的部分。

## Non-goals

- 不補發已被下一個版號取代的舊版：正式站已經不是那個版本。
- 不改部署、快照、`release-check` 與回滾的步驟。
- 不查詢某個 commit 是否真的部署過（見下方取捨）。

## Proposed design

- **版號檢查**（`scripts/check_version.py`）：有 tag 時照舊和 tag 比對。沒有 tag 時取回 `origin` 的 `main`，找出 first-parent 歷史中帶有同一個版號的 commit，殼層和其中任何一個不同就失敗。淺層 checkout 以 `--unshallow` 取回歷史（約 8 MB、3 秒），而且只在版號還沒有 tag 時需要。
- **取捨**：以「進過 `main`」代替「開始部署過」。前者只需要 Git，本機與 CI 結果相同，也不受執行紀錄保留期限或 API 失敗影響。代價是合併後從未部署的版號（例如排隊時被取代）也要升版；歷史上每個版號都只由一個 commit 帶進 `main`，平常的流程不受影響。
- **是否發版**（`verify` job 的 `release_state`）：每次 `main` 的執行都查 tag 與 Release，缺一個就是 `needs_release=true`。查詢失敗也當成缺少，由 `release` job 再確認一次。
- **`release` job 的條件**：`needs_release` 為真，而且這次的 `release-check` 通過；或這次不部署，且 `Classify changed files` 找到正式站的 commit（`live_commit`）。正式站的定義沿用 SPEC-176：部署與檢查都成功、沒有回滾。重跑舊的執行時，正式站可能是更新的版本，`live_commit` 留空，不發版。
- **`release` job 的步驟**：tag 不存在才建立，Release 不存在才發佈。tag 打在通過 `release-check` 的 commit 上；補發時是 `live_commit`，不是只改文件的那個 commit。

## Security and data isolation

- 不涉及使用者資料，沒有新的 secret 或權限；`contents: write` 仍只在 `release` job。
- `deploy` job 不再使用 `GITHUB_TOKEN` 查 tag。

## Migration, rollout, and rollback

- Schema／資料 migration：無；App 殼層沒有改變，不升版號。
- 上線與 smoke test：這個 PR 改了 `verify.yml`，合併後會照常部署；目前的版號已有 tag 與 Release，所以執行紀錄應為 `needs_release=false`，`release` job 被跳過。
- 回滾方式與資料相容性：revert 即可；缺漏的 tag 或 Release 可手動補上。

## Acceptance criteria

- [x] AC-1：Given 版號沒有 tag 但已進過 `main`，When 殼層內容不同，Then `version-check` 失敗並列出檔案，淺層 checkout、`main` 已 revert 時也一樣；內容相同或已升版時通過。
- [x] AC-2：Given 前一次部署與檢查成功但 `release` 失敗，When 只改文件的 push 進入 `main`，Then 執行 `release`，tag 打在正式站的 commit；重跑舊的執行時不發版。
- [x] AC-3：Given tag 或 Release 只有一個存在，When `main` 的執行檢查，Then `needs_release=true`；兩者都在時為 `false`。
- [x] AC-4：Given tag 已推送而 Release 建立失敗，When 重跑 `release`，Then 建立 Release 且 tag 不變；反過來缺 tag 時只補 tag。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_check_version.py::test_a_deployed_version_without_a_tag_cannot_carry_another_shell`、`unit_tests/test_check_version.py::test_an_untagged_version_stays_used_after_a_revert` |
| AC-2 | `unit_tests/test_deploy_workflow.py::test_docs_only_push_can_release_what_an_earlier_run_deployed`、`unit_tests/test_deploy_workflow.py::test_main_push_checks_tree_verification_and_release_gate` |
| AC-3 | `unit_tests/test_deploy_workflow.py::test_main_asks_for_a_release_while_the_tag_or_the_release_is_missing` |
| AC-4 | `unit_tests/test_deploy_workflow.py::test_rerunning_the_release_job_adds_only_what_is_missing` |
