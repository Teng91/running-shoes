# SPEC-159：加速測試並合併 CI job 以進一步節省私人 repo 分鐘數

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-158](158-private-repo-ci-minutes.md)（私人 repo 的 CI 分鐘數）、[SPEC-144](144-ci-retry-diagnostics-and-rollback.md)（瀏覽器重跑與自動回滾）、[SPEC-048](048-push-to-main-deploy-and-release.md)（自動部署與發版）

## Problem

- SPEC-158 之後實測一個 PR 仍耗約 44 分鐘（PR 19 分鐘 + 合併到 `main` 25 分鐘）：
  - `verify` 耗 262–276 秒（5 分鐘），其中 `pytest` 單獨佔 208.6 秒；主要因為 `bcrypt.gensalt()` 預設 12 rounds 在測試 fixture 與帳密測試中重複執行數百次。
  - 三個瀏覽器 job（`frontend-layout`、`frontend-e2e`、`frontend-pwa`）各自拉一次 2.5 GB Playwright container（33–52 秒）、各自跑一次 `browser-setup`（18–24 秒、安裝完整 `requirements-dev.txt` 且無快取）、各自無條件進位到整分鐘。
  - `frontend_layout.cjs` 與 `frontend_e2e.cjs` 在 2 核 runner 上串列跑 WebKit 與 Chromium。
  - `changes` 只跑 3–5 秒卻計費 1 分鐘；`release` 在沒有升版號的 push 仍跑 13 秒計費 1 分鐘；`deploy` 跑 67 秒多付 1 分鐘；`release-check` 不需要 Python 第三方套件卻仍安裝 `requirements-dev.txt`。
  - 合併已綠燈且未落後 `main` 的 PR 時，`main` 再跑完全相同的測試。

## Goals

- 測試期間改用低成本 bcrypt rounds（4 rounds）並快取 fixture 雜湊值，正式程式碼不變，且保留驗證正式預設 rounds（12）的測試；`verify` 加上 `.mypy_cache` 快取。
- `frontend_layout.cjs` 與 `frontend_e2e.cjs` 平行執行 WebKit 與 Chromium 引擎。
- 三個瀏覽器測試與合成診斷往返合併為單一 `frontend-browser` job；`browser-setup` 只安裝執行期 `requirements.txt`（`release-check` 設 `install-python-deps: "false"` 跳過 pip）並快取 pip 與 npm 下載。合成診斷改在長測試前上傳、結束後下載，避免 20 秒等待重試。
- 檔案變更分類併入 `verify`（移除獨立 `changes` job），細分 `browser_scope`（`none` / `e2e_only` / `all`）與 `deploy_needed`（非正式映像檔改動不部署），任何錯誤或截斷皆 fail-closed 回退全測與部署。
- `push` 到 `main` 時以精確 Git `tree.sha` 驗證近期成功的 `pull_request` run 是否已通過所有必要步驟，完全吻合才跳過重複測試直接部署；草稿 PR、未通過、落後 `main`、直接 push 與手動執行仍執行完整測試。
- `deploy` 合併喚醒與讀取 schema（避免重複 `/health/ready` 請求）並檢查 `package.json` 版號是否已有 tag；沒有新版號時跳過 `release` job。

## Non-goals

- 不減少任何測試項目或覆蓋率門檻（仍為 92% branch coverage）。
- 不改變正式環境密碼雜湊強度、secret 權限隔離（只有 `deploy`、`rollback`、`offsite-backup` 讀 `FLY_API_TOKEN`；只有 `release` 有 `contents: write`）、部署前快照與自動回滾邏輯。
- 不更動 `offsite-backup.yml` 每日排程。

## Proposed design

- `unit_tests/conftest.py` 以 `autouse` fixture `fast_bcrypt_in_tests` 在一般測試把 `bcrypt.gensalt` 預設 rounds 設為 4，並清除 `backend.services.accounts._unknown_user_hash` 快取；`unit_tests/test_auth.py::test_password_hash_and_verify` 標記 `@pytest.mark.default_bcrypt_rounds` 驗證正式預設值仍為 `$2b$12$`。
- `unit_tests/frontend_layout.cjs` 以 `Promise.all([run(webkit, 'webkit'), run(chromium, 'chromium')])` 平行執行；`unit_tests/frontend_e2e.cjs` 在 Chromium 真實 CRUD 後以 `Promise.all` 同時跑 Chromium 與 WebKit 的 8 組測試套件。
- `.github/actions/browser-setup/action.yml` 新增 `install-python-deps` 輸入（預設 `"true"`），啟用 `setup-node` 的 `cache: npm` 與 `actions/cache` 快取 `~/.cache/pip`（不開啟會觸發容器內 host-shebang pip 的 `setup-python` `cache: pip`），並改裝 `requirements.txt`。`release-check` 傳入 `install-python-deps: "false"`。
- `.github/workflows/verify.yml`：
  - `verify`（`contents: read`、`pull-requests: read`、`actions: read`，無 secret）先分類變更檔案再於 `main` push 執行 `tree_check`；未命中時才 checkout 與跑完整 `scripts/task.py verify`（含 `.mypy_cache` 快取）。
  - `frontend-browser`（`needs: verify`）共用單一 Playwright 容器：若 `browser_scope != 'e2e_only'` 先執行 `diagnostics-generate`、上傳並刪除本機副本，再依序執行 `frontend-layout`、`frontend-e2e`、`frontend-pwa`（各自保留單次重跑與第一次診斷上傳），最後下載並執行 `diagnostics-verify`。`browser_scope == 'e2e_only'` 時只跑 `frontend-e2e`。
  - `deploy` 條件要求 `verify` 成功、`deploy_needed == 'true'`，且 `frontend-browser` 成功或因 `tree_verified == 'true'` / `browser_scope == 'none'` 合法跳過。`Wake production, record running release and check version tag` 單次 `/health/ready` 同時取得 `schema_version` 並以 `gh api` 檢查 tag 輸出 `needs_release`。
  - `release` 條件要求 `release-check` 成功且 `needs.deploy.outputs.needs_release == 'true'`。
- `.github/rulesets/main.json` 同步為 `verify` 與 `frontend-browser`。

## Security and data isolation

- `backend/credentials.py` 未改動，正式環境仍使用 bcrypt 預設 12 rounds；`test_password_hash_and_verify` 明確斷言 `$2b$12$`。
- `verify` 新增的 `actions: read` 為唯讀權限且不接觸任何 secret；`tree_check` 同時檢查 Git `tree.sha` 與每個必要步驟的 `conclusion == "success"`，任何 API 錯誤、草稿 PR 或樹狀雜湊不符皆回退完整測試。
- `FLY_API_TOKEN` 與 `production` environment 範圍、匿名 `release-check`、自動回滾與 `contents: write` 隔離維持不變。

## Migration, rollout, and rollback

- Schema／資料 migration：無；正式 Docker 映像內容不變。
- 回滾方式：revert 本次 workflow 與測試加速變更即可還原 SPEC-158 的分拆 job 結構與原測試設定。

## Acceptance criteria

- [x] AC-1：Given Python 測試套件，When 執行一般測試與 `@pytest.mark.default_bcrypt_rounds` 測試，Then 正式 `get_password_hash` 仍產生 `$2b$12$` 雜湊，且測試套件維持 92% 以上 branch coverage。
- [x] AC-2：Given `verify.yml` 的檔案變更分類，When 僅改動文件／Python 測試、後端程式碼或前端／CI 檔案（含空清單與手動執行），Then 依規則正確輸出 `browser_scope`（`none` / `e2e_only` / `all`）與 `deploy_needed`（`false` / `true`），且不再有獨立 `changes` job。
- [x] AC-3：Given `push` 到 `main`，When `tree_check` 比對近期成功 PR run，Then 只有精確 `tree.sha` 一致且該 `browser_scope` 的必要步驟皆成功時才輸出 `verified=true`；草稿 PR、步驟不足、落後 `main` 或手動執行皆輸出 `verified=false`。
- [x] AC-4：Given `frontend-browser` 與 `browser-setup`，When 檢查 workflow 與 composite action，Then 三個瀏覽器套件與診斷往返共用單一容器、各自保留單次重跑與失敗診斷、`browser-setup` 只裝 `requirements.txt` 且 `release-check` 跳過 pip 安裝。
- [x] AC-5：Given `deploy` 與 `release`，When `package.json` 版號已有對應 tag，Then `deploy` 輸出 `needs_release=false` 使 `release` 跳過，且 `deploy` 單次 `/health/ready` 同時取得 schema 版本。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_auth.py::test_password_hash_and_verify` |
| AC-2 | `unit_tests/test_deploy_workflow.py::test_drafts_run_nothing_and_change_classification_scopes_browser_and_deploy`、`unit_tests/test_deploy_workflow.py::test_ci_tests_each_commit_once_including_docs` |
| AC-3 | `unit_tests/test_deploy_workflow.py::test_tree_sha_check_only_skips_when_exact_tree_passed_required_steps`、`unit_tests/test_deploy_workflow.py::test_main_push_checks_tree_verification_and_release_gate` |
| AC-4 | `unit_tests/test_task_runner.py::test_browser_ci_pins_runtime_and_preserves_failure_diagnostics`、`unit_tests/test_task_runner.py::test_diagnostics_roundtrip_requires_capture_upload_download_and_content_verification`、`unit_tests/test_task_runner.py::test_browser_jobs_are_independent_and_keep_timeout_diagnostics`、`unit_tests/test_deploy_workflow.py::test_browser_jobs_retry_once_with_a_visible_warning` |
| AC-5 | `unit_tests/test_deploy_workflow.py::test_deploy_runs_only_for_main_after_every_test_job`、`unit_tests/test_deploy_workflow.py::test_a_failed_release_check_rolls_back_only_when_the_schema_did_not_move`、`unit_tests/test_deploy_workflow.py::test_only_the_deploy_and_rollback_jobs_receive_the_fly_token` |
