# SPEC-165：CI 只為正式映像的輸入部署，只跑在 verify 的腳本不跑瀏覽器

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-159](159-ci-test-speed-and-consolidation.md)（CI 檔案分類）、[SPEC-160](160-audit-fixes-and-cleanup.md)（帳號切換的重設）、[SPEC-164](164-review-followups.md)（架構檢查的純模組規則）

## Problem

- 檔案分類用「不部署清單」（denylist）：沒列出的檔案一律部署。所以只改 `scripts/check_architecture.py` 這類從不進正式映像的檢查腳本（例如 PR #145），也會跑完整瀏覽器測試（約 10 分鐘），合併後還重新部署同一份程式碼。
- README 寫完整 PR 測試約 8–9 分鐘；v5.6.3 實測 `verify` 約 2.5 分鐘、`frontend-browser` 約 10 分鐘（版面矩陣 5、E2E 3.5、PWA 與診斷約 1 分鐘），E2E 重跑一次再加約 3.5 分鐘。
- SPEC-160 加的幾個帳號切換重設（目標賽事表單、管理員面板、本機工作區錯誤）沒有回歸測試。

## Goals

- 是否部署改看允許清單：只有正式映像與部署流程的輸入改動才部署，檔案清單取不到或被截斷時照常部署。
- 只在 `verify` 執行的腳本（架構、文件、密鑰檢查、ratchet、stop hook、備份與回滾 SQL）不觸發瀏覽器測試。
- README 寫實測的 CI 時間。
- 補上 SPEC-160 重設的回歸測試。

## Non-goals

- 不改瀏覽器套件本身，也不改它們依序執行的方式（2 核 runner）。
- 不改產品行為、API、schema 或備份格式。

## Proposed design

- `verify.yml` 的分類：`verify_only` 列出只在 `verify` 跑的腳本，併入 `non_browser_re` 與 `backend_only_re`。`deploy_re` 是允許清單：`backend/`、`frontend/`、`Dockerfile`、`.dockerignore`、`fly.toml`、`requirements.txt`、`package(-lock).json`、映像內的 `scripts/database_backup.py` 與 `*.sql`、`scripts/release_check.py`、`scripts/release_browser.cjs`、`unit_tests/api_contract.json`、`.github/workflows/verify.yml` 與 `.github/actions/`。沒有清單或出現 `(too many files)` 時是 `browser_scope=all`、`deploy_needed=true`。
- `unit_tests/test_deploy_workflow.py` 的分類表加上檢查腳本、備份腳本、回滾 SQL、建置腳本、release-check、其他 workflow、版號、`requirements.txt` 與截斷清單。
- `unit_tests/frontend/state-resets.test.cjs` 執行 `race-goal-form`、`admin-panel`、`local-workspace` 的重設。
- 一併收進 PR #145：架構檢查遇到改名的純模組時寫出模組名稱而不當掉，以及 AGENTS、README 與測試策略的文字。

## Security and data isolation

- 不碰使用者資料；正式映像的內容與部署流程不變，只是不再為映像外的檔案重新部署。

## Migration, rollout, and rollback

- Schema／資料 migration：無；schema 16 與備份 v7 不變。
- 上線與 smoke test：照常 `release-check`。
- 回滾：revert workflow 變更，或直接部署前一版 image；沒有資料相依。

## Acceptance criteria

- [x] AC-1：Given 只改檢查腳本、文件或 Python 測試，When 分類，Then 不跑瀏覽器、不部署；改映像內的備份腳本只部署；改回滾 SQL 與後端只跑 E2E 並部署。
- [x] AC-2：Given 建置腳本、其他 workflow 或 PR 範本，Then 跑完整瀏覽器測試但不部署；release-check、`verify.yml`、版號與 `requirements.txt` 會部署。
- [x] AC-3：Given 沒有檔案清單或清單被截斷，Then 跑全部並部署。
- [x] AC-4：Given 登出或換帳號，Then 目標賽事表單收起並清空、管理員面板關閉並清掉邀請碼與臨時密碼，本機工作區的儲存錯誤清除（儲存從未開啟時保留）。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_deploy_workflow.py::test_drafts_run_nothing_and_change_classification_scopes_browser_and_deploy` |
| AC-2 | `unit_tests/test_deploy_workflow.py::test_drafts_run_nothing_and_change_classification_scopes_browser_and_deploy` |
| AC-3 | `unit_tests/test_deploy_workflow.py::test_drafts_run_nothing_and_change_classification_scopes_browser_and_deploy` |
| AC-4 | `unit_tests/frontend/state-resets.test.cjs::SPEC-160 a sign-out closes the race goal form and empties its fields`、`unit_tests/frontend/state-resets.test.cjs::SPEC-160 a sign-out closes the admin panel and drops every code it showed`、`unit_tests/frontend/state-resets.test.cjs::SPEC-160 a storage error stays with the account that met it, unless storage never opened` |
