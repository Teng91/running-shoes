# 維運手冊

自己部署、發版、備份與還原時看這份。功能說明與本機開發在 [README](../README.md)，日常操作在[使用指南](user-guide.md)，各版本的相容性與回滾在 [release-notes.md](release-notes.md)。

- [Docker 部署](#docker-部署)
- [Fly.io 部署流程](#flyio-部署流程)、[第一次建立管理員帳號](#第一次建立管理員帳號)
- [日常開發流程、自動部署與發版](#日常開發流程自動部署與發版spec-048)、[production environment 與 FLY_API_TOKEN](#一次性設定production-environment-與-fly_api_token)、[手動部署](#手動部署備援)
- [資料庫備份、驗證與還原](#資料庫備份驗證與還原)、[Fly 外部備份與隔離還原演練](#fly-外部備份與隔離還原演練)、[每日加密異地備份](#每日加密異地備份spec-078)
- [Schema 回滾](#schema-回滾)
- [PWA 升級與離線邊界](#pwa-升級與離線邊界)
- [同步雲端資料到本地](#同步雲端資料到本地)

## Docker 部署

Docker build context 排除 SQLite 主檔、WAL／SHM、DB 備份、backups 目錄與 `.env`；正式資料只保留在掛載 volume。

```bash
# 1. Build image
docker build -t running-shoes .

# 2. 啟動 container（資料持久化）
#    SECRET_KEY 必要，請產生一次後保存（例如 openssl rand -hex 32）：換新值會讓所有人重新登入、email 驗證碼失效
#    ADMIN_USERNAMES 是之後能產生邀請碼的帳號；要用 AI 功能再加 -e OPENROUTER_API_KEY=...
docker run -d -p 8000:8000 -v shoes-data:/data \
  -e SECRET_KEY="<保存好的 64 字元密鑰>" \
  -e ADMIN_USERNAMES="<你的帳號>" \
  --name running-shoes running-shoes

# 3. 在任何裝置瀏覽器開啟
open http://你的IP:8000
```

## Fly.io 部署流程

第一次部署至少需要設定 JWT 簽章密鑰；AI 功能另需 OpenRouter 金鑰：

正式環境的 `SECRET_KEY` 至少要 32 bytes，缺少或太短時服務會拒絕啟動；下方指令產生 64 個字元。

```bash
# 必要：自動產生 256-bit JWT 簽章密鑰
fly secrets set SECRET_KEY="$(openssl rand -hex 32)"

# 必要：AI 助手功能需要 OpenRouter API 金鑰
# 取得: https://openrouter.ai/keys
read -rsp 'OPENROUTER_API_KEY: ' OPENROUTER_KEY_VALUE && echo
fly secrets set OPENROUTER_API_KEY="$OPENROUTER_KEY_VALUE"
unset OPENROUTER_KEY_VALUE

# 建議：管理員帳號（產生邀請碼、替忘記密碼的人產生臨時密碼）；註冊預設需要邀請碼
fly secrets set ADMIN_USERNAMES="<你的帳號>"

# 選填：寄送驗證碼的 Gmail（先開兩步驟驗證，再到 https://myaccount.google.com/apppasswords 建立應用程式密碼）
# 也可以在 Fly 網頁的 Secrets 頁面設定，密碼就不會留在終端機紀錄
fly secrets set SMTP_USERNAME="<專用 Gmail>" SMTP_PASSWORD="<應用程式密碼>"
```

### 第一次建立管理員帳號

註冊預設是邀請制（`REGISTRATION_MODE=invite`），邀請碼只有 `ADMIN_USERNAMES` 裡的帳號能產生，但全新的資料庫一個帳號都沒有。尚未註冊的管理員名稱只有全新部署的**第一個帳號**能在開放註冊時取得（SPEC-093）。第一次請暫時開放註冊，自己註冊完再關掉：

```bash
# Fly.io：設定管理員名稱並暫時開放註冊（設定 secret 會自動重新部署）
fly secrets set ADMIN_USERNAMES="<你的帳號>" REGISTRATION_MODE=open
# 打開網站，用上面那個名稱註冊；側邊欄出現「邀請碼管理」就代表是管理員
# 註冊完立刻改回預設的邀請制
fly secrets unset REGISTRATION_MODE
```

本機或 Docker 一樣：在 `.env` 或 `-e` 加上 `REGISTRATION_MODE=open`，註冊完移除並重新啟動。開放期間任何知道網址的人都能註冊，第一個註冊的人可能搶先取得管理員名稱，所以請部署後立刻完成，並確認自己看得到「邀請碼管理」。之後其他人用你在「邀請碼管理」產生的邀請碼註冊；要增加管理員時，請對方先用一般名稱註冊，再把那個名稱加入 `ADMIN_USERNAMES`。

全新空資料庫不需要 `MIGRATION_PASSWORD`。只有升級尚未綁定使用者的舊版資料庫，或明確啟用 `SEED_DATA=true` 範例資料時才需要設定：

```bash
read -rsp 'MIGRATION_PASSWORD: ' MIGRATION_PASSWORD_VALUE && echo
fly secrets set MIGRATION_PASSWORD="$MIGRATION_PASSWORD_VALUE"
unset MIGRATION_PASSWORD_VALUE
```

### 日常開發流程、自動部署與發版（SPEC-048）

之後不必在本機執行 `fly deploy`：**PR 合併進 `main` 就會自動部署**。repo 是公開的，`main` 受 ruleset `Protect main`（`.github/rulesets/main.json`）保護：只能透過 PR 合併，PR 要跟上 `main`，且 `verify` 與 `frontend-browser` 都通過（被跳過也算通過）；不能 force push 或刪除 `main`。合併後 `main` 會檢查精確 Git tree SHA 是否已在 PR 通過所有必要步驟，通過才省略重複測試直接部署；未測過或落後 `main` 仍會完整重測。`.github/workflows/verify.yml` 依序執行，前一步沒過，後面就不跑：

1. **測試**：`verify`（變更分類、後端、前端、文件與安全檢查）通過後跑 `frontend-browser`（合併版面矩陣、CRUD E2E、PWA 與 diagnostics 往返）。三個瀏覽器套件與部署後檢查遇到失敗會自動重跑一次，因為 CI 的 WebKit 偶爾回報內部錯誤；重跑通過仍會留下黃色警告，真正的錯誤兩次都會失敗。
2. **部署前快照**：在 Fly 主機上用 `scripts/database_backup.py create` 建立並驗證一份資料庫快照（`/data/backups/predeploy`，保留最新 10 份）。快照失敗就不部署。快照留在 Fly 的 volume 上，不會下載到 GitHub。
3. **部署**：`flyctl deploy --remote-only --ha=false`（SQLite 只能跑一台機器）。
4. **部署後檢查**：匿名、唯讀的 `release-check`（跳過 pip 安裝），比對正式站與這個 commit 的資產、API 與離線 shell。
5. **發版**：只有 `package.json`（須與 `frontend/assets.json` 相同）的版號缺 tag 或 GitHub Release 時，才啟動 `release` job 補上缺少的部分，Release 內容取自 `CHANGELOG.md` 對應段落；兩者都有時直接跳過。上一次部署與檢查成功但發版失敗時，下一次合併即使不部署也會補發（SPEC-179）。

由 Coding Agent 完成的工作，PR 的必要檢查都通過後就直接合併，不再另外詢問，並等上面的步驟全部成功、新版號的 tag 與 GitHub Release 都建好才算完成；檢查沒過，或已說明要先看過的 PR 不合併（規則在 [`AGENTS.md`](../AGENTS.md)）。

部署後，開著 App 的裝置會在回到前景、取得焦點或 30 分鐘內偵測到新版，並在安全時自動換上（SPEC-059）；使用中的畫面會顯示「有新版本」提示，想馬上換可以按「立即更新」。

其他行為：

- 只有 pull request 跑完整測試，測的是「分支合併進目前 `main`」後的結果，不部署；推到分支但還沒開 PR 時不跑；draft PR 也不跑，按「Ready for review」才跑，改到一半先開 draft 不花分鐘數。同一個 PR 有更新的 push 時，舊的那次會被取消。
- 合併到 `main` 後先比對精確 Git `tree.sha` 是否已在近期成功的 PR run 通過所有必要步驟（SPEC-159）：吻合才略過重複測試直接部署；直接 push、草稿 PR、落後 `main` 或手動執行仍會完整重測。只有正式映像與部署流程的輸入（`backend/`、`frontend/`、`Dockerfile`、`.dockerignore`、`fly.toml`、`requirements.txt`、版號、`unit_tests/api_contract.json`、映像內的備份與回滾腳本、release-check 腳本、`verify.yml` 與 `.github/actions/`）改動才部署；清單外的改動不部署，檔案清單取不到或被截斷時照常部署（SPEC-165）。比對的起點是正式站目前的 commit，不是這次 push 之前的 commit（SPEC-176）：前一次執行被取代、失敗或因 `[skip ci]` 沒跑時，下一次合併即使只改文件也會把它補部署，並補跑需要的瀏覽器測試。
- 改到 App 殼層（`index.html`、`styles.css`、script、模組、圖示等）的 PR 必須升版號，否則 `verify` job 的版號檢查會失敗。合併到 `main` 時即使略過重複測試也會再查一次，因為同一個版號可能剛被另一個 PR 發佈；失敗就不部署：版號不變時 service worker 不變，已安裝的 App 收不到修改（SPEC-173）。版號進過 `main` 就算用過：部署後回滾、沒有 tag 的版號也不能換內容再用，修正時要再升一版（SPEC-179）。升版要改 `package.json`、`package-lock.json` 與 `frontend/assets.json`（含 `cache_name`），再執行 `build_frontend.py --write`。
- `verify` 內建檔案變更分類（不另開 job）：純 Markdown／`docs/`／Python 測試／開發依賴（`requirements-dev.*`、`pyproject.toml`）／只在 `verify` 跑的腳本（架構、文件、密鑰、版號檢查、ratchet、stop hook、備份與回滾 SQL）跳過 `frontend-browser`；純後端改動只跑 `frontend-e2e`；其他改動或分類異常時跑完整瀏覽器測試。
- 公開 repo 的 Actions 分鐘數不計費；實測（v5.6.3）完整 PR 測試約 12–13 分鐘（`verify` 約 2.5 分鐘，`frontend-browser` 約 10 分鐘：版面矩陣 5 分鐘、E2E 3.5 分鐘、PWA 與診斷約 1 分鐘，瀏覽器套件依序跑），E2E 重跑一次再加約 3.5 分鐘；純後端約 7 分鐘、純文件或只改檢查腳本約 2.5 分鐘；已綠燈 PR 合併後 `main` 部署約 3–4 分鐘。
- 沒有排程執行；依賴弱點掃描在每個 PR 的 `verify` 裡執行，Dependabot 另外會開升級 PR。
- commit 訊息含 `[skip ci]` 時整個 workflow 都不跑；PR 會因為缺少必要檢查而無法合併。
- main 的執行一次跑一個，正在部署的不會被取消；排隊時 GitHub 只保留最新的一個，中間那次會被跳過，它的修改由最新的那次一起部署（SPEC-176）。上一次部署失敗、部署後檢查沒過或已回滾時，下一次合併一定會再部署；若問題出在程式本身，請先合併修正或 revert，再合併其他 PR。
- 想手動重新部署：GitHub → Actions → Verify and deploy → Run workflow（選 `main`）。偶發失敗時用 **Re-run failed jobs**，後面被跳過的部署與發版會跟著重跑。
- 權限分開：只有部署、回滾與異地備份 job 引用 `FLY_API_TOKEN`，它們在只允許 `main` 的 `production` environment 中執行，而且不安裝專案依賴；只有發版 job 能寫入 repo；測試與部署後檢查都沒有任何 secret。

發新版時：修 bug 加第三碼、加功能加第二碼，同時改 `package.json`、`package-lock.json`（根目錄兩處）與 `frontend/assets.json`（含 `cache_name`），然後執行 `python3 scripts/build_frontend.py --write`，並在 `CHANGELOG.md` 寫好 `## [版號] - 日期` 段落。

#### 一次性設定：production environment 與 FLY_API_TOKEN

部署、回滾與異地備份 job 宣告 `environment: production`，這個 environment 只允許 `main`，所以它們只能在 `main` 上執行（SPEC-148）。`FLY_API_TOKEN` 是這個 environment 的 **environment secret**，沒有 repository 層級的同名 secret：GitHub 只把它交給宣告 `production` 且 ref 符合分支規則的 job，分支上改過的 workflow 宣告 `production` 也會在開始前被拒絕，所以能推分支的人讀不到它。

1. 建立 environment：GitHub repo → **Settings → Environments → New environment**，名稱 `production`；**Deployment branches and tags** 選 **Selected branches and tags**，只加 `main`。用 GitHub CLI 也可以：

   ```bash
   gh api -X PUT repos/Teng91/running-shoes/environments/production \
     -F 'deployment_branch_policy[protected_branches]=false' \
     -F 'deployment_branch_policy[custom_branch_policies]=true'
   gh api -X POST repos/Teng91/running-shoes/environments/production/deployment-branch-policies \
     -f name=main -f type=branch
   ```

2. 建立只能部署這個 app 的 deploy token，存成 `production` 的 environment secret，token 不會出現在畫面上：

   ```bash
   fly tokens create deploy -a running-shoes -n github-actions-env -x 8760h | gh secret set FLY_API_TOKEN --env production
   ```

   也可以在 Fly 網頁 → `running-shoes` → **Tokens** 建立 deploy token，再到 **Settings → Environments → production → Environment secrets → Add secret** 新增 `FLY_API_TOKEN`，值貼上整串（以 `FlyV1 ` 開頭）。
3. 記下到期日（上例 8760h 為一年）。到期後部署 job 會在快照步驟失敗；照第 2 步重新產生並覆蓋這個 secret，再手動觸發一次 `offsite-backup` 確認新 token 能 SSH，最後以 `fly tokens list -a running-shoes` 找出舊 token 並 `fly tokens revoke <ID>`。
4. 不要再新增 repository 層級的 `FLY_API_TOKEN`：它會交給任何分支上的 workflow，等於取消這層保護。
5. `fly ssh console` 只能連到執行中的機器。正式站閒置時會休眠（`auto_stop_machines = "suspend"`），SSH 會回 `app running-shoes has no started VMs`，這和 token 無關；workflow 會先打 `/health/ready` 把機器叫醒，手動 SSH 前也要先這樣做。

目前的 token（名稱 `github-actions-env`）建立於 2026-12-09，**2027-12-09 到期**。

沒有設定這個 secret 時，部署 job 會在第一步明確失敗，測試照常執行。

repo 另外開啟了 private vulnerability reporting（[SECURITY.md](../SECURITY.md)），Actions 設定強制外部 action 釘選完整 commit SHA：

```bash
gh api -X PUT repos/Teng91/running-shoes/private-vulnerability-reporting
gh api -X PUT repos/Teng91/running-shoes/actions/permissions \
  -F enabled=true -f allowed_actions=all -F sha_pinning_required=true
```

#### 手動部署（備援）

GitHub Actions 無法使用時，仍可在裝好 Fly CLI 的電腦上手動部署：

```bash
# 先建立異地快照，驗證 checksum 與隔離還原；備份目錄必須位於 Git 外
python3 scripts/offsite_backup.py --app running-shoes \
  --output-dir ~/.local/share/running-shoes/backups

fly deploy --ha=false

# 部署後匿名唯讀檢查 schema、API、資產 hash/MIME、boot 與離線 shell
python3 scripts/task.py release-check --base-url https://running-shoes.fly.dev
```

自動部署前的快照只存在 Fly 的 volume 上，不能防範 volume 本身遺失；異地備份由每天的 `offsite-backup.yml` 自動完成（見下方「每日加密異地備份」），也可以隨時用上面的 `offsite_backup.py` 手動下載到 Git 以外的私人位置。

Fly 與 Docker 會呼叫 `/health/ready`；只有 SQLite 可讀且 schema version 正確才會回 200。
所有 HTTP response 也會附上 `X-Request-ID`，server log 只記錄 method、path、status、耗時與
request ID，不會記錄 Authorization、request body 或使用者資料。

部署架構：

```
git push main ──→ GitHub Actions：測試 → 資料庫快照 → flyctl deploy
                                                    │
                                              Fly.io Builder
                                                    │
                                              Dockerfile 建置
                                                    │
                                         ┌──────────┴──────────┐
                                         │                     │
                         requirements.txt（鎖版+雜湊）     COPY backend/
                         pip --require-hashes             COPY frontend/
                                         │                     │
                                         └──────────┬──────────┘
                                                    │
                                            Python 3.13 容器
                                            uvicorn 啟動
                                                    │
                                        ┌───────────┴───────────┐
                                        │                       │
                              HTTP 請求 (port 8000)      SQLite 持久卷
                              HTTPS (自動)               /data/shoes.db
                                        │                       │
                                        └───────────┬───────────┘
                                                    │
                                              使用者瀏覽器
                                         https://你的app.fly.dev
```

### 資料庫備份、驗證與還原

本機或已下載的 SQLite 都使用同一個工具；它透過 SQLite backup API 取得交易一致快照、
建立 SHA-256 checksum、執行 `PRAGMA quick_check`，並確認必要資料表存在：

```bash
# 建立備份並只保留最近 14 份 managed snapshots
venv/bin/python scripts/database_backup.py create \
  --source shoes.db --output-dir backups --keep 14

# 下載或移動後再次驗證 checksum 與 SQLite integrity
venv/bin/python scripts/database_backup.py verify \
  --backup backups/shoes-YYYYMMDDTHHMMSSffffffZ.db
```

還原會覆蓋目標資料庫，因此必須先停止所有連線到該資料庫的 server／worker。工具要求明確輸入
`RESTORE`，取得 SQLite 獨占鎖，而且在覆蓋前會自動建立 `pre-restore` 安全快照；目標忙碌時會拒絕還原。
還原透過 SQLite backup API 處理，不直接替換主檔或手動刪除 WAL／SHM，避免殘留 WAL 蓋回舊資料；完成後再驗證目標：

```bash
venv/bin/python scripts/database_backup.py restore \
  --backup backups/shoes-YYYYMMDDTHHMMSSffffffZ.db \
  --destination shoes.db --confirm RESTORE
```

Fly volume 裡的 `/data/backups` 仍和正式資料位於同一個基礎設施，不能當成唯一備份；重要版本
應使用 `fly ssh sftp get` 下載到另一個裝置或受控儲存空間，下載後再執行 `verify`。未經停寫與
還原演練，不要直接替換運行中的 `/data/shoes.db`。

### Fly 外部備份與隔離還原演練

已有 Fly CLI 登入且 Machine 啟動時，可用同一支跨平台 Python 工具建立一致快照、下載 DB／checksum、
驗證並執行隔離還原演練；不覆蓋本機開發 DB，也不會對正式站進行還原：

```bash
python3 scripts/offsite_backup.py --app running-shoes \
  --output-dir ~/.local/share/running-shoes/backups

# 對既有快照重新演練，目的地只能是工具建立的 OS 暫存目錄
python3 scripts/database_backup.py drill --backup /absolute/path/to/snapshot.db
```

Windows 使用 `py -3` 與自己的專用儲存路徑即可。多台 Fly Machine 時可加 `--machine <id>`；
Machine 若已停止，先用 `fly machine start <id> -a running-shoes` 啟動。工具只使用既有的 Fly CLI
認證，不要求把 token 加入命令、程式或備份 manifest。

完成的備份目錄包含 `.db`、`.db.sha256` 與 `manifest.json`。只有 checksum、完整 SQLite integrity、
資料表筆數／內容摘要、schema（含 index/view/trigger）與 schema version 都通過隔離還原比較，才發布完成目錄；
下載或演練失敗只清理本次 private staging，既有本地備份不刪除。遠端 `/data/backups/offsite` 保留最近 14 份 managed snapshots。

完整 SQLite **包含所有帳號與密碼 hash**，不同於帳號匯出 JSON。不得提交 Git，也不得以明文上傳 artifacts（每日備份只上傳加密檔）；
工具拒絕 Git 目錄，備份目錄 0700、檔案 0600，Windows 另需管理 ACL。建議啟用磁碟加密。
本機副本可應付 Fly Volume 故障，但不能同時抵抗本機遺失。

### 每日加密異地備份（SPEC-078）

`.github/workflows/offsite-backup.yml` 排定每天 03:30（台北時間）自動執行，也可以在 Actions 頁手動觸發。GitHub 的排程不保證準時，實際開始時間常晚好幾個小時：

1. 用 `offsite_backup.py` 從 Fly 下載一致快照到 GitHub runner 的暫存目錄，驗證 checksum、完整性並做隔離還原演練。每次 Fly CLI 呼叫最多試 3 次（間隔 10、30 秒），剛喚醒的機器偶爾 SSH 失敗也接得上；下載中途斷線時，重試前先刪掉留下的半個檔案。
2. 把 `.db`、`.sha256`、`manifest.json` 打包並確認三個檔案都在，再用 [age](https://age-encryption.org) 以公鑰 `BACKUP_AGE_RECIPIENT` 加密；明文不論成功或失敗都會刪除，輸出不是 age 格式就不上傳（SPEC-148）。
3. 只上傳 `.tar.gz.age` 為 artifact，保留 30 天。

repo 是公開的，任何登入 GitHub 的人都看得到 artifact 和 log，所以只上傳加密檔，log 只印檔名與大小。CI 只有公鑰，整個 workflow 沒有能解密備份的東西：就算 CI 的 secret 外洩，備份也解不開。私鑰只在你手上。公開前已刪除 2026-11-29 以前以通行碼加密的舊 artifact，現存的備份都是 age 公鑰加密。

設定（只需一次）：

1. 安裝 age（Windows：`winget install FiloSottile.age`；macOS：`brew install age`；Debian／Ubuntu：`sudo apt install age`），產生金鑰：

   ```bash
   age-keygen -o running-shoes-backup.key
   ```

   畫面印出的 `Public key: age1…` 是公鑰。`running-shoes-backup.key` 是私鑰：把整個檔案內容存進密碼管理器並另留一份離線副本，然後刪除這個檔案；不要放進 Git、GitHub 或 Fly。**私鑰遺失就無法解密任何備份。**
2. 把公鑰設成 repository variable（不是 secret，公鑰可以公開）：**Settings → Secrets and variables → Actions → Variables → New repository variable**，名稱 `BACKUP_AGE_RECIPIENT`；或 `gh variable set BACKUP_AGE_RECIPIENT --body "age1…"`。
3. 沒有這個 variable 或格式不對時，workflow 會在第一步失敗，不會產生任何備份。下載快照用的 `FLY_API_TOKEN` 與部署共用。

換金鑰：產生新的一組、更新 `BACKUP_AGE_RECIPIENT`；舊私鑰保留到用它加密的最後一份 artifact 到期（30 天）為止。

排程續命（SPEC-116）：公開 repo 連續 60 天沒有 commit 時，GitHub 會悄悄停用所有排程 workflow。同一個 workflow 的 `keep-schedules-enabled` job 每天以 `GITHUB_TOKEN` 重新啟用 `offsite-backup.yml`（唯一有排程的 workflow），不產生 commit；只有這個 job 有 `actions: write`，失敗只發警告，不影響備份。repo 私人時 SPEC-158 移除過它，2026-12-09 repo 重新公開時加回。GitHub 沒有文件保證這會重設 60 天計時；若仍收到排程停用的通知信，執行 `gh workflow enable offsite-backup.yml`。

還原：從 Actions 執行頁下載 artifact（zip 解開後是 `.tar.gz.age`），把私鑰從密碼管理器暫存到 Git 以外的私人位置，然後：

```bash
age --decrypt --identity /path/to/private/running-shoes-backup.key \
  running-shoes-<時間>.tar.gz.age | tar -xzf - -C /path/to/private/restore
python3 scripts/database_backup.py drill --backup /path/to/private/restore/shoes-<時間>.db
```

用完刪除暫存的私鑰。

### Schema 回滾

`release-check` 失敗時，CI 只在 schema 版本沒變的情況下自動退回上一版映像。schema 有變時要手動回滾，因為舊程式讀不了新的資料表。每個版本會失去什麼，先看 [release-notes.md](release-notes.md) 與對應腳本開頭的說明。以 schema 17 → 16 為例：

```bash
# 1. 建立並驗證異地快照（含還原演練）；機器休眠時先開一次網站喚醒
python3 scripts/offsite_backup.py --app running-shoes \
  --output-dir ~/.local/share/running-shoes/backups

# 2. 找出上一版映像
fly releases -a running-shoes --image

# 3. 執行回滾腳本；schema 版本不是 17 時會失敗，不改任何資料
fly ssh console -a running-shoes -C \
  "python -c 'import pathlib, sqlite3; sqlite3.connect(\"/data/shoes.db\").executescript(pathlib.Path(\"scripts/rollback_schema_seventeen.sql\").read_text(encoding=\"utf-8\"))'"

# 4. 立刻部署上一版映像
fly deploy -a running-shoes --image <上一版映像> --rollback --ha=false
```

第 3 步到第 4 步之間請不要使用網站。新版程式若在這段時間重新啟動，會再升級一次，這時重做第 3、4 步。一次退好幾版時，由新到舊依序執行每一個腳本。

### PWA 升級與離線邊界

App 開著時會在回到前景、取得焦點、網路恢復與每 30 分鐘檢查一次新部署（SPEC-049）。新 shell 完整安裝並啟用後（SPEC-059）：

- App 在背景、回到前景後還沒有任何點擊或按鍵，或已閒置 5 分鐘時，自動重新載入成新版。
- AI 正在回答、月報產生中、有彈窗或行內編輯開著、有請求還沒完成、AI 輸入框或登入表單還有文字時先等待，每分鐘再檢查一次。
- 使用中的畫面顯示「有新版本」提示，可按「立即更新」馬上換。表單草稿本來就會保留；完成的 AI 對話存在這個分頁的 sessionStorage，重新載入後還在，關閉分頁、登出或換帳號就清除。
- 自動重新載入後若仍不是新版，同一個分頁不再自動重試，只保留提示，避免反覆重整。
- 第一次升到 v4.14.0 時，各裝置跑的仍是舊版程式，需要再手動更新最後一次。

每次發布須一併更新 HTML 的 `app-asset-version`、資產 query revision 與 SW cache 名稱。
安裝先檢查所有資源及 HTML revision，成功後才啟用；導覽不將新 HTML 塞入舊 cache。
新版資產下載失敗時保留完整舊 shell，恢復網路後重新更新；清理只限本 app 的 cache，不快取 API。
首次安裝必須連網；完成安裝且此帳號已載入鞋款後，可離線查看最近快照、恢復草稿與新增跑步至本機佇列；伺服器統計須連線同步。首次從舊 worker 遷移時亦應保持連線，
讓新 worker 完整安裝後再重新開啟。`frontend-pwa` 使用本機 fixture、不連正式站，也不等同 iPhone 實機驗證。

### 同步雲端資料到本地

雲端是 source of truth。本地開發想用最新資料時：

```bash
# 1. 停掉本地 server（避免 SQLite 檔案被鎖）
#    Ctrl+C 結束 venv/bin/python -m backend.run

# 2. 查看 Fly Machine ID 與狀態
fly status -a running-shoes

# 3. 把下方換成上一步顯示的 Machine ID；若 STATE 是 stopped，再啟動它
FLY_MACHINE_ID=<你的 Machine ID>
fly machine start "$FLY_MACHINE_ID" -a running-shoes

# 4. 在雲端用 database_backup.py 建立非 WAL、交易一致的暫存快照
fly ssh console --machine "$FLY_MACHINE_ID" -a running-shoes -C \
  "python scripts/database_backup.py create --source /data/shoes.db --output-dir /data/tmp-sync"

# 5. 下載快照到暫存路徑（fly ssh sftp get 不會直接覆蓋既有的 ./shoes.db）
rm -f ./shoes.snapshot.db
REMOTE_SNAPSHOT=$(fly ssh console --machine "$FLY_MACHINE_ID" -a running-shoes -C \
  "python -c 'from pathlib import Path; print(max(Path(\"/data/tmp-sync\").glob(\"*.db\"), key=lambda p: p.stat().st_mtime))'" \
  | tr -d '\r\n')
fly ssh sftp get "$REMOTE_SNAPSHOT" ./shoes.snapshot.db \
  --machine "$FLY_MACHINE_ID" \
  -a running-shoes

# 6. 用 database_backup.py 安全還原到本機（自動備份既有檔並清理 -wal/-shm）
venv/bin/python scripts/database_backup.py restore --backup ./shoes.snapshot.db --destination ./shoes.db --confirm RESTORE
rm -f ./shoes.snapshot.db

# 7. 刪除雲端暫存快照（不會刪到正式的 /data/shoes.db）
fly ssh console --machine "$FLY_MACHINE_ID" -a running-shoes -C \
  "rm -rf /data/tmp-sync"

# 8. 重新啟動本地 server
venv/bin/python -m backend.run
```

**注意**：
- 本地 server 必須先停，否則 SQLite 鎖住會抓不下來
- 雲端是 source of truth — 本地被覆蓋後，本地的未同步更動會被洗掉
- `FLY_MACHINE_ID` 要換成當次 `fly status` 顯示的 ID；重新部署後 Machine ID 可能改變
- 專案設定了 `auto_stop_machines = "suspend"`（SPEC-099），閒置後自動暫停是正常行為；`fly machine start` 也能喚醒暫停中的機器；若 SFTP 顯示 `no started VMs`，重新執行步驟 3～5 即可
- 新版 Fly CLI 的啟動指令是 `fly machine start`，不是 `fly start` 或 `flyctl start`
- 不要在服務運行時直接複製 `/data/shoes.db`；先用 SQLite backup API 建立快照，才能避免下載途中遇到寫入交易而取得不一致的檔案

反向同步（local → 雲端）目前沒有自動化流程，直接對雲端 UI 操作即可。
