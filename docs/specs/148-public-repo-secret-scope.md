# SPEC-148：公開 repo 的 secret 範圍、公鑰加密備份與漏洞回報

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-048](048-push-to-main-deploy-and-release.md)（自動部署）、[SPEC-061](061-ci-on-every-push-and-protected-main.md)（受保護的 main）、[SPEC-078](078-daily-encrypted-offsite-backup.md)（每日加密異地備份）、[SPEC-087](087-session-binding-and-hardening.md)（Actions 釘選 commit）

## Problem

- `FLY_API_TOKEN` 與 `BACKUP_PASSPHRASE` 是 repository secret。GitHub 會把 repository secret 交給任何分支上、任何改過的 workflow：能推分支的人（包括 Coding Agent 開的分支）只要在分支上改 workflow，就能讀到正式站的部署金鑰。workflow 只在 `main` 部署，但這只是 workflow 自己的條件，不是 GitHub 的權限邊界。
- 每日異地備份以對稱通行碼加密，再上傳到公開 repo 的 artifact，任何登入 GitHub 的人都能下載。CI 必須持有能解密的通行碼：通行碼一旦外洩（例如上述的分支 workflow 讀走），過去 30 天的公開備份（含所有帳號與密碼 hash）都能解開。
- repo 沒有 `SECURITY.md`，也沒有開 GitHub 的私下漏洞回報；發現漏洞的人只能開公開 issue。
- 外部 Actions 都已釘選 commit SHA（SPEC-087），但只有測試檢查；GitHub 的 repo 設定沒有強制。

## Goals

- 讀 `FLY_API_TOKEN` 的部署、回滾與異地備份 job 都宣告 `environment: production`，其他 job 都不宣告；environment 只允許 `main` 使用，所以這三個 job 只能在 `main` 執行，token 也能放進 environment secret。2026-12-09 起 token 已放進 environment secret（見 rollout 的現況）。
- 異地備份改用 [age](https://age-encryption.org) 公鑰加密：CI 只有公鑰（repository variable `BACKUP_AGE_RECIPIENT`），整個 workflow 沒有任何能解密 artifact 的東西；私鑰只在維護者手上。
- 因為 runner 解不開，加密前先確認打包內容（`.db`、`.db.sha256`、`manifest.json`），加密後確認輸出是 age 格式才上傳；明文在任何結果下都會刪除。
- 新增 `SECURITY.md` 並開啟 private vulnerability reporting；repo 設定強制 Actions 釘選完整 SHA。

## Non-goals

- 不改部署流程、快照、回滾條件、備份排程或保留天數。
- 不改正式站的程式、API、schema 或前端行為；不換掉 Fly deploy token 的種類（README 記載的 token 本來就是只限這個 app 的 deploy token）。
- 不重新加密既有的 `.tar.gz.enc` artifact；它們 30 天內自然到期。
- 不為 environment 加人工核准：合併到 `main` 本身就需要通過檢查的 PR（SPEC-061）。

## Proposed design

- `verify.yml`：`deploy` 與 `rollback` 加上 `environment: {name: production, url: https://running-shoes.fly.dev}`；secret 名稱不變，所以步驟不用改。
- `offsite-backup.yml` 的 `backup` job：
  - `environment: production`（續命的 `keep-schedules-enabled` 不拿任何 secret，不宣告）。
  - 第一步檢查 `vars.BACKUP_AGE_RECIPIENT` 符合 `^age1[ac-hj-np-z02-9]{58}$`（age X25519 公鑰的 bech32 格式），不符就在任何資料離開 Fly 前失敗。
  - 在任何持有 token 的步驟之前，以 Ubuntu 簽章套件安裝 `age`。
  - 加密步驟：`tar` 打包到 runner 暫存檔，列出內容確認三個檔案都在，`age --encrypt --recipient` 產生 `.tar.gz.age`；`trap … EXIT` 在成功或失敗時都刪除明文快照與暫存檔；輸出的第一行不是 `age-encryption.org/v1` 就刪除輸出並失敗。只上傳 `*.tar.gz.age`。
- `SECURITY.md`：支援的版本、私下回報連結、測試規範（只用自己的帳號、不做阻斷服務、不碰 secret 與備份）與範圍。
- GitHub repo 設定（不在 Git 內，README 記載指令）：建立 `production` environment 並限制部署分支為 `main`；開啟 private vulnerability reporting；Actions 設定 `sha_pinning_required`。

## Security and data isolation

- 不改任何 query、mutation 或帳號邊界；備份仍是完整資料庫，只是換成公鑰加密。
- environment secret 只交給宣告該 environment、且 ref 符合分支規則的 job；分支上改過的 workflow 宣告 `production` 也會在開始前被 GitHub 拒絕。repository 層級的 `FLY_API_TOKEN` 刪除後，這個邊界才完整（見 rollout）。
- 公鑰不是秘密，放在 repository variable 中；能改 variable 的人本來就能改 workflow。私鑰遺失就無法解密備份，所以 README 要求存在密碼管理器並另留離線副本。
- age 使用 X25519 + ChaCha20-Poly1305，內容有驗證；舊的 `openssl enc -aes-256-cbc` 沒有完整性驗證，只靠封存內的 `.sha256`。

## Migration, rollout, and rollback

- Schema／資料 migration：無（schema 15 不變）；正式映像內容不變。
- 上線前（維護者）：以 `age-keygen` 產生金鑰，私鑰存入密碼管理器，公鑰設為 repository variable `BACKUP_AGE_RECIPIENT`；在 `production` environment 新增 `FLY_API_TOKEN`。
- 上線與 smoke test：合併後的部署 job 在 `production` environment 中執行，release-check 照常；在 Actions 手動觸發一次 `offsite-backup`，下載 artifact 並以私鑰解密、執行 `database_backup.py drill`。確認後刪除 repository 層級的 `FLY_API_TOKEN`；`BACKUP_PASSPHRASE` 等最後一份 `.tar.gz.enc` 到期（30 天）後再刪除，期間舊備份仍以原指令解密。
- 現況（2026-11-29）：age 加密、公鑰 variable、`SECURITY.md`、私下回報與 `sha_pinning_required` 都已上線；手動觸發的備份以私鑰解密並通過還原演練。`FLY_API_TOKEN` 則仍是 repository secret：新產生的 deploy token 存進 `production` environment 後，CI 的 `fly ssh console` 連續兩次失敗；同樣方式產生的 token 在本機（沒有任何 Fly 登入資料）可以 SSH，原因待查。因此環境 secret 已刪除、兩把新 token 已撤銷，部署與備份照舊使用原本的 repository secret，「分支上的 workflow 讀不到 token」這層保護尚未生效。
- 現況（2026-12-09）：已完成。新的 deploy token `github-actions-env` 存進 `production` environment secret 後，手動觸發的 `offsite-backup` 成功（SSH 快照、還原演練、age 加密與上傳）；刪除 repository 層級的 `FLY_API_TOKEN` 後再跑一次也成功，所以 job 用的確實是 environment secret。11-29 的失敗應與 token 無關：正式站閒置時休眠（`auto_stop_machines = "suspend"`），`fly ssh console` 對休眠的機器回 `app running-shoes has no started VMs`，本機用維護者自己的登入也一樣；當時的腳本沒有重試也不寫原因，現在的 `offsite_backup.py` 會重試並寫出結束碼。舊 token 已不在任何 secret 中，待維護者以 `fly tokens revoke` 撤銷。
- 回滾方式與資料相容性：revert 這次的 workflow 變更即可回到通行碼加密；若已刪除 repository 層級的 secret，要先把 `FLY_API_TOKEN`（與 `BACKUP_PASSPHRASE`）加回 repository secret。已上傳的 `.tar.gz.age` 仍可用私鑰解密。

## Acceptance criteria

- [x] AC-1：Given 兩個 workflow，When 找出讀取 `secrets.FLY_API_TOKEN` 的 job，Then 正好是 `deploy`、`rollback` 與異地備份的 `backup`，它們都宣告 `environment: production`，其他 job 都不宣告任何 environment。
- [x] AC-2：Given 異地備份 workflow，When 檢查步驟，Then 第一步在任何資料離開 Fly 前驗證 `BACKUP_AGE_RECIPIENT` 是 age 公鑰，`age` 在持有 token 的步驟前安裝，workflow 中沒有通行碼、`openssl enc`、解密指令或私鑰，且只上傳 `*.tar.gz.age`。
- [x] AC-3：Given 加密步驟與一個替身 `age`，When 快照完整、缺少 manifest 或輸出不是 age 格式，Then 只有完整時產生一個以 `age-encryption.org/v1` 開頭的檔案；其他情況失敗且不留下可上傳的檔案；三種情況下明文快照與暫存檔都被刪除。
- [x] AC-4：Given repo 根目錄，When 檢查 `SECURITY.md`，Then 它指向 GitHub 私下回報、說明支援版本與測試規範，且 README 連到它。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_deploy_workflow.py::test_fly_token_jobs_run_in_the_production_environment` |
| AC-2 | `unit_tests/test_deploy_workflow.py::test_daily_offsite_backup_uploads_only_an_encrypted_archive` |
| AC-3 | `unit_tests/test_deploy_workflow.py::test_offsite_encrypt_step_uploads_only_an_age_file_and_removes_the_plain_copy`（Linux CI） |
| AC-4 | `unit_tests/test_deploy_workflow.py::test_security_policy_offers_private_reporting` |
