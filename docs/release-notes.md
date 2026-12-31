# 版本說明

各版本上線時的行為變更、資料相容性與回滾說明，依版本由新到舊排列。
每版的摘要見 [CHANGELOG.md](../CHANGELOG.md)；目前的功能與操作方式以 [README](../README.md) 為準。
這裡保留當時的文字，後續版本可能已調整其中的行為。

### 距離比賽超過 24 週時，課表說明不再建議超出上限的週數（TENG-104，v5.8.12）

- 行為：尚未自訂課表週數（`weeks_chosen: false`）且比賽尚未結束時，`frontend/runtime/race-plan-view.mjs` 只在距離比賽不超過 24 週且範例週數與距離預設不同時，才附上「，例如從本週開始的 N 週」；超過 24 週時說明停在「按『調整比賽』可以改成 4～24 週。」。課表數字與 API 不變。
- 回滾：直接部署前一版 image 即可。Asset 5.8.12／shell v202，schema 17、備份 v7 與 API 形狀不變。

### 還原跑步草稿時保留鞋款（TENG-103，v5.8.11）

- 新增跑步：草稿比跑鞋清單早還原時，先記住鞋款，清單出現後再選回；等待期間儲存的草稿也保留鞋款。鞋款不在清單裡時仍顯示「原鞋款已刪除，請重新選擇」，之後的清單若有這雙鞋會自動選回。
- 舊版已經存成沒有鞋款的草稿無法補回，需要重新選擇。
- 回滾：直接部署前一版 image 即可。Asset 5.8.11／shell v201，schema 17、備份 v7 不變。

### 中間有一次儲存被拒絕，之後仍能繼續改同一雙鞋（TENG-102，v5.8.10）

- 行為：列表更新前連續修改同一雙鞋時，被拒絕的儲存不再打斷版本接續，之後的表格內編輯與表單都從最後一次成功的儲存繼續。
- 版本檢查：伺服器規則不變；鞋款在別處改過時仍回 409。
- 回滾：直接部署前一版 image 即可。Asset 5.8.10／shell v200，schema 17、備份 v7 與 API 形狀不變。

### 檢查找出的錯誤修正與模組拆分（SPEC-193，v5.8.9）

- API：
  - 舊的更新與刪除路由帶 `Idempotency-Key` 時，沒有 `expected_version` 也會留下回執，重試只重播第一次的回應。帶 key 而 ID 是 0 或負數時，由 400 改為 404，與不帶 key 相同。
  - 帳號還沒有跑量目標時，以大於 0 的 `expected_version` 建立會回 409。
  - 比賽當天的跑步時間以目標距離計算不合理時，不再提供一鍵帶入。
- 備份：累積里程超過 1,000,000 km 的帳號可以下載與還原備份，上限是 1,000,000,000 km。還原預覽會把先保留下來的已結束目標算進比賽數量。
- 課表：每週最多 6 次仍放不下時，該週長跑會調高到整數公里，讓輕鬆跑不比長跑長（TENG-96）。
- 畫面：刪除的比賽立刻從清單消失；跑鞋視窗連按只送出一次；回到前景只同步一次；登出後圖表與清單的標題回到預設。
- 開發：前端跨檔名稱由 70 個降到 31 個，功能改用凍結的命名空間；`schemas.py`、`llm.py`、`app-account.js`、`check_architecture.py` 依責任拆檔，原本的匯入路徑不變。
- 回滾：直接部署前一版 image 即可。超過 1,000,000 km 的備份檔要用 v5.8.9 以後的版本還原。Asset 5.8.9／shell v199，schema 17、備份 v7 不變。

### 專案檢查找出的錯誤修正（SPEC-192，v5.8.8）

- API：`GET /api/shoes` 的 `usage_percent` 與匯出的「生命進度(%)」由兩位小數改為一位，與提醒一致。
- 版本檢查：跑步與月跑量的更新先比對 `expected_version`，過期時回 409，即使欄位也不合理（以前回 400）。
- 課表：長距離很短的減量週，品質跑讓出距離給輕鬆跑，每次至少留 1 km；每週總里程與長距離不變。已開始的課表也會照新規則顯示。
- 年度回顧：跨 1 月 1 日的那一週在兩年都算整週，去年的最長連續週數與最高週跑量可能和以前不同。
- 新增跑步：伺服器拒絕時留在表單，不再進入待送佇列。更新前已在佇列裡的跑步不受影響。
- AI：沒有 `OPENROUTER_API_KEY` 時不核准任何模型。
- 回滾：直接部署前一版 image 即可。Asset 5.8.8／shell v198，schema 17、備份 v7 不變。

### 新增跑步又改目標後，也能馬上記錄比賽成績（SPEC-191，v5.8.7）

- 行為：儲存或刪除成績時，如果等待中的比賽清單又過期，會重新讀取後再送出，最多 5 次。
- 版本檢查：與 v5.8.5 相同，完賽時間在別處改過時仍會要求重新載入。
- 回滾：直接部署前一版 image 即可。Asset 5.8.7／shell v197，schema 17、備份 v7 與 API 形狀不變。

### Chrome 首次載入變快，重新載入時畫面不再跳動（SPEC-190，v5.8.6）

- 載入：頁面開頭列出所有啟動程式檔，Chromium 會平行下載。CSP 不變。
- 重新讀取：洞察卡片、目標進度與花費會保留到新資料出現。第一次讀取、換月份或換年份時仍顯示「載入中」。
- 刪除跑步後，該列立刻消失。找不到跑步、跑鞋或月份里程的 404 訊息改為中文，狀態碼與 `code` 不變。
- 帳號備份下載與還原共用一個名額，忙碌時立即回 429（TENG-92）。
- 無法解析的 Strava CSV、層數過多的 JSON 與不完整的 Unicode 字元回 400，不再是 500；還原預覽不再把已刪除的月份算成新增（TENG-93）。
- 回滾：直接部署前一版 image 即可。Asset 5.8.6／shell v196，schema 17、備份 v7 與 API 形狀不變。

### 改完比賽目標後，可以馬上記錄成績（SPEC-189，v5.8.5）

- 行為：比賽當天改完目標後，成績的儲存與刪除會等比賽清單更新，再以新版本送出。
- 版本檢查：完賽時間在別處改過，或比賽改到別天時，仍會要求重新載入。
- 回滾：直接部署前一版 image 即可。Asset 5.8.5／shell v195，schema 17、備份 v7 與 API 形狀不變。

### 存完後馬上再改同一筆，不必等列表更新（SPEC-188，v5.8.4）

- 行為：跑步、跑鞋與比賽成績存完後馬上再打開，顯示的是剛存的內容，儲存、移動與刪除都接續新版本。新增跑步後馬上編輯那雙鞋時，按儲存會等鞋款資料更新後再送出。
- 版本檢查：跑鞋表單只在使用者改過的欄位沒有別的變動時接續；同一個欄位在別處改過時仍會要求重新載入。
- 載入失敗提示、跑鞋分析與支出：按住按鈕時不變動，等點擊送出後才顯示。
- 回滾：直接部署前一版 image 即可。Asset 5.8.4／shell v194，schema 17、備份 v7 與 API 形狀不變。

### 表格內儲存還沒完成時，可以接著編輯同一雙鞋（SPEC-187，v5.8.3）

- 行為：表格內的修改還在儲存時，接著改同一列的其他格、打開表單儲存、移動或刪除，都會等它完成再送出。表單在儲存完成後換成新的數字，已輸入的內容保留。
- 版本檢查：只接續本頁自己的儲存；鞋款在別台裝置或其他分頁改過時，仍會要求重新載入。
- 回滾：直接部署前一版 image 即可。Asset 5.8.3／shell v193，schema 17、備份 v7 與 API 形狀不變。

### 按下按鈕時畫面不動，年份打到一半不讀取（SPEC-186，v5.8.2）

- 點擊：按下與放開之間到達的資料先不重畫，等點擊送出後才更新畫面，最多延後 1 秒。適用所有分頁；日期早於購鞋日的提醒與比賽課表說明也在點擊後才出現。
- 月份：跑步紀錄與月報的月份只接受 1900～2100 年。年份還沒打完時不讀取，離開欄位時恢復成目前列表或報告的月份。清空跑步月份仍代表本月。
- 登入：重設密碼成功後立即解除該帳號的登入鎖定（TENG-88）；大量同時登入失敗不再占滿資料庫連線而讓全站停擺（TENG-87）。
- 回滾：直接部署前一版 image 即可。Asset 5.8.2／shell v192，schema 17、備份 v7 與 API 形狀不變。

### 登入前切換主題保留表單，改日期不再鎖住匯入或吃掉點擊（SPEC-185，v5.8.1）

- 主題：沒登入時切換主題只換顏色，不再讀取帳號資料，登入、註冊與忘記密碼表單的內容保留。登入後照常重畫圖表。
- Strava 匯入：改日期後停下 0.8 秒才重新預覽，連續輸入只上傳一次；改回原日期時保留目前的預覽與鞋款選擇。等待時按「匯入」會先重新預覽，不會匯入舊範圍。選檔與勾選健行仍立即預覽。每分鐘 10 次的上限不變。
- 點擊：日期欄的上限只在日期改變時更新，按下按鈕時頁面不再捲回剛編輯的日期欄。
- 回滾：直接部署前一版 image 即可。Asset 5.8.1／shell v191，schema 17、備份 v7 與 API 形狀不變。

### 移除鞋款暱稱與總檢查修正（SPEC-183、SPEC-184，v5.8.0）

- 移除：鞋款暱稱。表單、CSV／XLSX 匯出、選單、圖表、個人最佳與 API 回應都不再有這個欄位。**升級後已填寫的暱稱會消失**，需要時請在升級前下載 JSON 備份；升級前的資料庫快照也有。
- 相容性：還沒更新的 App 送出的暱稱會被忽略，不影響儲存。備份維持 v7，v1～v7 的舊檔都能匯入，暱稱略過；新備份不含暱稱。
- 行為：圖表或分析讀取失敗時，頁面上方立即顯示提示與「重新載入」；比賽準備與配速趨勢各自顯示。跑步沒改日期時不再檢查是否晚於今天。邀請碼 ID 不重用。AI 對沒有「我」的年份問句先查個人資料。
- 還原：v5.8.0 部署前產生、還沒套用的還原預覽，部署後仍可套用（20 分鐘內）；預覽期間資料有變動時照舊需要重新產生。
- 回滾：schema 有變，**CI 不會自動退回上一版**。依[維運手冊「Schema 回滾」](operations.md#schema-回滾)先確認快照，執行 `scripts/rollback_schema_seventeen.sql`（加回空白的暱稱欄位、schema 改回 16），再部署 v5.7.24 映像。Asset 5.8.0／shell v190，schema 17、備份 v7。

### 綁定 email 時拒絕多了符號的地址（TENG-84，v5.7.24）

- 行為：`POST /api/auth/email/request` 對含 `,;:<>()[]"\` 或控制字元，以及信件不會原樣寄達的地址回 400 `Invalid email address`，不寄信也不產生驗證碼。App 送出前先用瀏覽器的 email 格式檢查提示。
- 同版上線：每 IP 限流與登入鎖定把 IPv6 的 `/64` 網段視為同一來源（TENG-82），IPv4 不變。
- 同版上線：Strava 與備份上傳先驗證登入才讀取內容，未登入直接回 401（SPEC-182、TENG-83）。
- 同版上線：網址過長時回首頁，不再回 500；未處理的錯誤改回中性的 JSON，並帶 `X-Request-ID` 與安全標頭（TENG-85）。
- 既有資料：不修改已綁定的 email。先前綁到多了符號的地址時，仍可用帳號名稱申請重設密碼；要改用正確的 email，請在「資料與同步」重新綁定。
- 回滾：直接部署前一版 image 即可。Asset 5.7.24／shell v189，schema 16、備份 v7 與 API 形狀不變。

### 圖表讀取、防連點、登入流程與鞋款統計各只寫一份（SPEC-181，v5.7.23）

- 行為：畫面、API 與統計數字不變。圖表讀取失敗時 console 的文字統一為「載入…失敗」與「…資料格式錯誤」。
- 修正：同一個分頁登出再登入另一個帳號時，前一個帳號晚到的請求不再解開下一個帳號進行中的同名帳號動作（例如寄送驗證碼、儲存時區）。
- 回滾：直接部署前一版 image 即可。Asset 5.7.23／shell v188，schema 16、備份 v7 與 API 形狀不變。

### Strava 極端日期、距離進位與表單錯誤的中文說明（SPEC-180，v5.7.22）

- Strava 匯入：日期換成帳號時區後超出曆法範圍的活動計為格式不完整的一列，其餘照常預覽與匯入，不再回 500。
- 進位：Strava 公尺換算公里與鞋款的每公里成本、折數、使用率改為四捨五入，和手動輸入一致。只影響之後匯入的跑步與當下計算的數字，已儲存的距離不重算，再次匯入同一份 CSV 也不改。
- 畫面：後端拒絕表單欄位時以中文說明欄位與限制（表單、AI 對話與登入共用）；品牌配色不分大小寫，原本拿到預設色的 `ASICS`、`HOKA`、`adidas` 會換成品牌色。
- 回滾：直接部署前一版 image 即可。Asset 5.7.22／shell v187，schema 16、備份 v7 與 API 形狀不變。

### 匯出與月報的逾時涵蓋下載內容（TENG-80，v5.7.21）

- 匯出跑鞋、下載帳號資料、讀取月報與月報清單、啟動時的登入檢查，逾時都算到內容讀完為止。先前收到標頭後就不再計時，網路在下載途中卡住時按鈕會一直停用，要重新整理頁面。
- 匯出與帳號資料的時限是 90 秒，含伺服器產生檔案的時間；其他維持 20 秒。超過 90 秒才能下載完的極慢網路會顯示逾時，先前則會繼續等待。
- 下載期間 App 不會自動更新；登出會中止下載。
- 回滾：直接部署 v5.7.20 image 即可，沒有 schema 或資料變更。Asset 5.7.21／shell v186，schema 16、備份 v7 與 API 形狀不變。

### 合併後稽核回歸修正、備份防呆、查詢效能與無障礙強化（SPEC-178，v5.7.20）

- 回歸修正：`POST /api/runs/import/strava` 改經 `service_errors()` 捕捉 `Unauthorized`（併發刪帳號回 401 而非 500）；`app-workspace.js` 的 `pagehide` 改以無參 wrapper 儲存草稿，不再因 `event.target === document` 而略過；`app-auth.js` 僅在 `localStorage` 可讀且登入成功持久化時於 `pageshow` 比對憑證，封鎖或無法寫入儲存環境不再誤登出。
- 後端驗證與效能：備份契約拒收空白 `strava_id` 與進位後低於 `0.01` 的目標公里數；Strava 匯入儲存前正規化起訖日期；`app_factory` 重用單一 `StaticFiles`；`pace._rolling()` 改為 O(N) 滑動視窗、`race_results` 預先抽取跑步日期集；啟動時冪等建立 3 條只讀索引（`idx_rate_limit_window_started`、`idx_runs_user_shoe`、`idx_audit_user_imported_id`，不升 schema）；`account_import` 以 `Conflict` 取代 `assert`；`seeding` 補齊 `user_id` 範圍與 `allocate_id()`。
- 前端與無障礙：修正比賽目標登出後寫入、支出離頁抵達未標記過期、跨日未更新跑鞋 90 天退役預估與 Chart.js 缺席時跳過年份選單／年度回顧；補齊帳號設定連點鎖、月報歷史逾時、模型刷新重設與多項登出／關閉彈窗清理（含 Strava 匯入後重開解鎖）；AI 重試改用 `<button>` 並為錯誤訊息與控制項補上 `role="alert"`／`aria-label`。
- 文件：修正 `README.md` 雲端同步 `database_backup.py` 參數，並同步架構與測試策略文件。
- 回滾：直接部署 v5.7.19 image 即可，新增只讀索引對舊版程式完全透明。Asset 5.7.20／shell v185，schema 16、備份 v7 與 API 形狀不變。

### 全專案健檢修正、回滾腳本強化與文件同步（SPEC-175，v5.7.19）

- 後端：`POST /api/operations` 拒收 `NaN`/`Infinity` 與刪除／復原的多餘欄位；併發刪帳號後的寫入回 401 而非 500；Strava CSV 不再把匿名空欄誤讀成時間、裝備對應拒收布林值；備份還原以 UTC 正規化帶偏移的時間戳、精確進位 merge 月跑量、拒收未來日期的比賽紀錄，且跨來源／v1 還原尊重已刪 Strava 墓碑；編輯已軟刪鞋款的跑步可保留原 `shoe_id`；目標起始年前月份正確回報日均跑量，`shoe_analytics` 與 `shoe_timeline` 對齊 `as_of`；回執修剪在同時間戳時維持精確上限；用戶端上傳中途斷線記為 `499`。
- 前端：登出重設續期節流，bfcache 還原重核登入與跨日；工作區不再因聊天或密碼輸入而逐字寫入 IndexedDB，並補齊佇列渲染序號與草稿欄位防呆；匯出補上逾時、登出 401 隔離與 modal 連點鎖；支出／目標／課表載入失敗會標記分頁過期，比賽表單與帳號操作補上 operation token 與自動更新保護；行內編輯覆寫前先取消舊編輯器。
- 維運與依賴：`rollback_schema_twelve.sql` 清除暫時驗證碼以避免回滾後刪帳號撞 FK、`rollback_schema_thirteen.sql` 遵循 `entity_sequences` 不重用已刪 ID；移除未使用的 `pyjwt[crypto]`（`cryptography`/`cffi`/`pycparser`）；同步 `README.md`（含雲端同步改用 `database_backup.py`）、`docs/user-guide.md` 與 `AGENTS.md`。
- 回滾：直接部署 v5.7.18 image 即可，沒有 schema 或資料變更。Asset 5.7.19／shell v184，schema 16、備份 v7 與 API 形狀不變。

### 未寫完的 AI 內容、退役時間軸與晚到的狀態（SPEC-174，v5.7.18）

- 模型達到長度上限、被供應商中止或連線中途關閉時，月報顯示「報告未儲存」與原因，同月份原本的報告不變；AI 對話保留已收到的文字並附上原因，該則回答不列入後續對話的上下文。先前已存成一半的月報不會自動修復，重新產生即可。
- 今天沒有可用的免費模型時，聊天室不送出訊息，輸入的文字留在欄位裡。
- 退役時間軸只涵蓋實際日期前後各一個月；沒有可以預估的跑鞋時顯示說明。
- 離線新增別的月份的跑步時，畫面留在原本的月份；恢復連線並同步後，選擇那個月份就能看到。
- 月報的預設月份跟著帳號時區與日期更新；自己選過的月份不變，登出後回到預設。
- 對未知的非 API 路徑使用 POST、PUT、PATCH 或 DELETE 時回 404 JSON；GET 仍回首頁。靜態檔支援 `If-None-Match`，`service-worker.js` 與首頁仍一律送完整內容。
- 回滾：直接部署 v5.7.17 image 即可，沒有 schema 或資料變更。Asset 5.7.18／shell v183，schema 16、備份 v7 與 API 形狀不變。

### 版號檢查的時機、備份暫存檔與 PWA 離線測試（SPEC-173，v5.7.17）

- App 的畫面、功能與 API 不變；升版只是讓這些修改有對應的 tag 與 release。
- 合併到 `main` 時一律再檢查版號，即使同一份內容已在 PR 測過：同一個版號可能剛被另一個 PR 發佈。失敗時不建立快照，也不部署；升版後重新合併即可（#265）。只改 `.dockerignore` 也會部署。
- `scripts/database_backup.py` 的快照改為非 WAL 模式，備份、`verify` 與 `drill` 後只留下 `.db` 與 `.sha256`；超過一天的 `.tmp-shoes-*` 會在下次對同一個目錄備份時清除（#266）。還原後 App 開啟資料庫會自行切回 WAL，既有備份仍可還原。
- 測試：PWA 與離線工作區測試共用 `unit_tests/offline_origin.cjs`，以拒絕連線模擬斷網。
- 回滾：直接部署 v5.7.16 image 即可，沒有 schema 或資料變更。Asset 5.7.17／shell v182，schema 16、備份 v7 與 API 形狀不變。

### 版號檢查、連線錯誤說明與穩定的離線測試（SPEC-173，v5.7.16）

- 連不上伺服器時，登入、註冊與其他操作顯示「無法連線到伺服器，請檢查網路後重試。」，不再是瀏覽器的英文訊息。重試、離線佇列與 AI 串流的行為不變。
- CI 的 `verify` job 新增 `version-check`：App 殼層的檔案和同版號的 release tag 不同時，PR 無法合併。升版後即可通過；只改後端、測試或文件不受影響。
- 開發：外殼改經 `appFeatures` 使用功能登記表，功能的 `register*()` 用法不變；畫布文字的字型用 `appCharts.chartFont(size, weight)`。
- 測試：`frontend_workspace.cjs` 以拒絕連線模擬斷網，WebKit 不再偶爾卡住。
- 回滾：直接部署 v5.7.15 image 即可，沒有 schema 或資料變更。Asset 5.7.16／shell v181，schema 16、備份 v7 與 API 形狀不變。

### 比賽準備載入失敗、註冊後斷線提示與晚到回應（v5.7.15）

- 設了目標賽事，且同一天有兩筆同距離的路跑、其中一筆沒有時間時，`GET /api/analytics/race` 不再回 500，AI 教練的 `race_training_plan` 也恢復正常；既有紀錄不必修改。
- 註冊成功但自動登入時斷線，會回到登入畫面並提示「註冊成功！請登入」，不必再註冊一次。
- 儲存跑量目標後，同一頁的每週目標線、年度累計目標線與年度回顧百分比立即更新（TENG-65）。
- 比賽紀錄儲存或刪除遇到版本衝突（409）時自動重讀並保留已輸入的內容；刪除最後一筆後仍看得到結果訊息；較早的課表讀取晚失敗時，不再關掉較新的課表（TENG-66）。
- 帳號設定與管理員視窗的晚到錯誤不再寫進下一個登入的帳號；邀請碼到期日依帳號時區顯示（TENG-67）。
- 部署設定：數字環境變數留空等於沒有設定，會使用預設值；填了不是整數的內容時，伺服器仍拒絕啟動，錯誤會指出變數名稱。
- 回滾：直接部署 v5.7.14 image 即可，沒有 schema 或資料變更；若已把數字環境變數設成空值，回滾前要先移除它，否則舊版無法啟動。Asset 5.7.15／shell v180，schema 16、備份 v7 與 API 形狀不變。

### 輸入法誤送、比賽表單版本與匯出修正（SPEC-172，v5.7.14）

- 聊天室輸入框在輸入法組字中按 Enter 只選字，不再送出未完成的訊息。
- 比賽目標表單開著時，若另一台裝置改了目標，儲存或刪除會被拒絕（409），不再覆寫；取消後重開表單即可看到最新內容。
- 匯出 CSV／XLSX 時會去除試算表不能存放的控制字元，資料庫裡的文字不變；過去因此失敗的 XLSX 匯出可以直接重試。
- 登入、註冊、重設與更改密碼時，超過長度上限會以中文說明欄位。
- 跑步同步中按「清除此帳號的本機資料」等操作，原因只顯示在同步狀態列；刪除帳號則不受同步影響，一定清除，瀏覽器清除失敗時會提示手動清除網站資料。
- API：大於 2^63−1 的 ID、版本與位移由 500 改回 422；備份檔內的 ID 也套用同樣上限。範圍內不存在的 ID 仍回 404。
- 瀏覽器的本機資料庫出錯時，會保留真正的原因，並照 SPEC-120 重試 WebKit 的內部錯誤（TENG-58）。
- 回滾：直接部署 v5.7.13 image 即可，沒有 schema 或資料變更。Asset 5.7.14／shell v179，schema 16、備份 v7 與 API 形狀不變。

### 跨午夜預設日期、表單提示與狀態清理（SPEC-171，v5.7.13）

- 跨午夜回到畫面時，還停在舊預設值且沒有草稿的新增跑步日期（與跨月時的檢視月份）會自動前進到今天；手動選過的日期、月份與草稿維持不變。
- 恢復跑步新增／編輯草稿、換鞋自動切換運動類型，或點月曆選擇日期時，配速預覽、運動類型說明與「早於購買日」提醒同步更新。
- 刪除帳號清除本機工作區後立即 detach，隨後的登出不再把草稿回寫 IndexedDB；登出或切換帳號時也清空比賽目標的儲存狀態文字。
- 比賽紀錄在資料刷新時會一併重讀已展開的課表；跑鞋表格雙擊編輯未改值就離開不再送出無變更 `PUT`；Strava 改選無效檔案時會清掉前檔的健行筆數提示並保留勾選狀態；更新匯入拒絕 v1 備份的錯誤訊息改為「v2 以後」。
- 移除匯出路由／服務、前端匯出模式對應與年份選單的冗餘程式碼，並更新四處過時註解。
- 回滾：直接部署 v5.7.12 image 即可，沒有 schema 或資料變更。Asset 5.7.13／shell v178，schema 16、備份 v7 與 API 形狀不變。

### Strava 漏匯入、跨年連續天數與過期分頁（SPEC-170，v5.7.12）

- 打開 Strava 匯入視窗時，起始日改為上次匯入帶進來的最後一筆跑步當天（原本是上次結束日的隔天），結束日仍是今天；重疊的活動依 Strava ID 顯示為重複。過去因此漏掉的跑步，用新的匯出檔預覽時會看到「檔案裡還有 N 筆尚未匯入的活動不在這段日期內」，把起始日調早即可補匯入。
- `GET /api/runs/import/strava/history` 新增 `latest_run_date`；`POST /api/runs/import/strava/preview` 新增 `outside_new_count`、`outside_new_first_date`、`outside_new_last_date`。`filtered_out` 仍是區間外的全部筆數。
- 連續天數跨過 1 月 1 日繼續累計；`streaks.longest_days` 是這一年中達到過的最長長度，可能包含前一年底接續的天數，因此跨年的年份在熱力圖與年度回顧的數字可能變大。`streaks.current_days` 只有進行中的年份有值，其他年份為 `null`。
- 「跑步里程」卡片與「進階分析」載入失敗後，回到分頁會重新讀取。
- 刪除目標賽事後，新目標的版本從更高的數字開始，不再固定為 1；比賽紀錄的 ID 不再重用。還開著舊資料的分頁會收到 409 或 404，重新載入即可。
- 回滾：直接部署 v5.7.11 image 即可，沒有 schema 或資料變更；`entity_sequences` 多出的 `race_results`、`race_goal_versions` 兩列會被舊版忽略。Asset 5.7.12／shell v177，schema 16、備份 v7 不變，API 只新增欄位。

### 訓練分析頁空白、分析年份跳回與已刪除鞋款標示（v5.7.11）

- 訓練趨勢或比賽準備的資料在使用者離開分頁後才到，或比賽準備、個人最佳、比賽紀錄載入失敗時，回到訓練分析分頁會重畫並重新讀取，不必重新整理頁面。
- 使用者在年份選單選過的年份，在選單仍提供它時不再因資料重新載入而跳回有紀錄的最新年份；選單的年份與預設年份不變。
- `POST /api/runs/import/strava/preview` 的 `manual_conflicts[].candidates[].shoe_name` 對已刪除鞋款回傳「鞋款已刪除」；年度堆疊圖、月曆與年度回顧也用同一個名稱。
- 回滾：直接部署 v5.7.10 image 即可，沒有 schema 或資料變更。Asset 5.7.11／shell v176，schema 16、備份 v7 與 API 形狀不變。

### 刪除鞋款的復原、使用者 ID 不再重用與刪除鞋款名稱遮蔽（v5.7.10）

- 刪除鞋款後再刪除或改配它的跑步，鞋款與跑步都能從異動歷史復原：復原改比對鞋款欄位（不含 `version`、`mileage`），並保留目前里程；刪除後真的被編輯過的鞋款仍會拒絕。刪鞋確認文字改為說明可以復原（PR #241）。
- 刪除帳號的使用者 ID 不再給下一個註冊者：註冊與 demo seed 改用 `identifiers.allocate_id(db, "users")`，啟動時依既有帳號同步 `entity_sequences` 的 `users` 序號；`backup_id` 檢查保留為第二道防線（PR #241）。
- 個人最佳成績、月報、首頁與 Agent 年度回顧共用 `shoe_label()`，已刪除鞋款一律顯示「鞋款已刪除」，成績照常計入（TENG-51、PR #240）。
- OpenRouter 模型清單抓取失敗會寫入 `running_shoes.llm` 日誌，60 秒內沿用過期快取或空清單；手動重新整理仍立即重試（TENG-52、PR #239）。
- 回滾：直接部署 v5.7.9 image 即可，舊版會忽略 `entity_sequences` 多出的 `users` 列；回滾期間使用者 ID 會恢復成可能重用，再升級時序號只增不減。Asset 5.7.10／shell v175，schema 16、備份 v7 與 API 形狀不變。

### Stop Hook 預算由逾時上限推導與架構文件補齊演進紀錄（v5.7.9）

- `scripts/claude_stop_hook.py`：`HOOK_BUDGET_SECONDS` 改由 `HOOK_TIMEOUT_SECONDS` 扣掉 `HOOK_KILL_HEADROOM_SECONDS`（30 秒）算出，數值仍是 570 秒；`unit_tests/test_claude_stop_hook.py` 核對 `HOOK_TIMEOUT_SECONDS` 與 `.claude/settings.json` 的 Stop hook `timeout` 相同（PR #235）。
- `docs/architecture.md` 的演進順序補上 v5.6.9～v5.7.8；`AGENTS.md` 說明 `release-check` 也保留並上傳重跑與失敗的診斷資料（PR #235）。
- 回滾：只改開發工具與文件，直接部署 v5.7.8 image 即可；Asset 5.7.9／shell v174，schema 16、備份 v7 與 API 形狀不變。

### 交易巢狀辨識、帳號身分驗證強化與 429 錯誤碼統一（v5.7.8）

- `backend/services/transactions.py`：`write_transaction()` 改以 `application_transaction` 鍵是否存在判斷巢狀交易，外層 `user_id=None` 時內層不再提早 commit；不同 scope（含 `None` 與具體帳號互換）一律拋 `RuntimeError`（PR #230、#227、TENG-45）。
- `backend/app_factory.py`：錯誤碼對照抽成 `HTTP_ERROR_CODES` 並補上 `429 → rate_limited`；直接請求 `/index.html` 改走 `_index_response()`，帶 `Cache-Control: no-cache, must-revalidate`（PR #231、#229、TENG-47）。
- `backend/services/accounts.py`：`logout_everywhere()` 與 `set_timezone()` 以 `id + backup_id + token_version` 條件寫入並檢查列數，帳號已刪除、被取代或 session 已撤銷時回 409；刪除帳號只清 `account_rate_limit_buckets()` 列出的 (scope, key) 限流桶（PR #232、#228、TENG-46）。
- `backend/services/email_codes.py`：`request_password_reset()` 查詢與簽發收進同一 `write_transaction` 並只用交易內取得的信箱寄信；`_redeem()` 先在交易內確認請求帳號仍存在，不符回 409／`BAD_CODE`（PR #233、#226、TENG-44）。
- 回滾：無 schema 或資料遷移，直接部署 v5.7.7 image 即可；新增的 409 回應僅出現在帳號併發變動時。Asset 5.7.8／shell v173，schema 16、備份 v7 與既有 API 形狀不變（`429` 的 `error.code` 由 `http_error` 改為 `rate_limited`）。

### Stop Hook 總逾時預算與訊號回收、架構棘輪補漏、CI 診斷上傳與瀏覽器程序清理（v5.7.7）

- `scripts/claude_stop_hook.py`、`scripts/claude_stop_hook_launcher.cjs`：整個 Stop Hook 改為共用 570 秒單調時鐘總逾時預算，動態縮短 `browser_runner.py` watchdog 並於不足 90 秒時跳過版面檢查，逾時或收到 `SIGTERM`／`SIGINT`／`SIGHUP` 時轉送訊號並回收子程序樹（PR #218、#217、TENG-39）。
- `scripts/check_architecture.py`：`frontend_function_lengths()` 於宣告行核對函式主體大括號平衡，修正單行頂層函式吞併後續 14 個函式的計數盲點；`complexity_exemptions()` 改以 `tokenize` 涵蓋 `backend/`、`scripts/` 與 `unit_tests/` 並攔截無碼 `# noqa` 與檔級 `# ruff: noqa`（PR #224、#219、TENG-40）。
- `.github/workflows/verify.yml`：`release-check` 重跑前搬移 `.artifacts/browser` 至 `.artifacts/browser-release-check-first-attempt`，並新增 `release-check-first-attempt` 與 `release-check-failure-diagnostics` 兩個 artifact 上傳步驟，避免部署失敗回滾時診斷資料遺失（PR #222、#220、TENG-41）。
- `scripts/browser_runner.py`：`run_browser_command()` 在 POSIX 主執行緒安裝 `SIGTERM`／`SIGHUP` handler 以執行 `finally` 清理，`stop_process_tree()` 在根行程提早退出時仍回收同群組及脫離後代程序並忽略單一 PID 的 `PermissionError`（PR #223、#221、TENG-42）。
- 回滾：無 schema、資料或應用執行期變更，直接部署 v5.7.6 image 即可。Asset 5.7.7／shell v172，schema 16、備份 v7 與既有 API 形狀不變。

### 網路搜尋連結驗證、月報快照遮蔽已刪除鞋款與 Agent 工具邊界修復（v5.7.6）

- `backend/tools/search_tool.py`：`_normalize_url()` 必須有主機名、不得含 userinfo、埠號須在 0–65535，netloc 只以主機與埠號重組，`https://adidas.com.tw@evil.com/phish` 這類連結不再成為來源連結（PR #213、#208、TENG-25）。
- `backend/read_models/report_snapshot.py`：`_month_run_stats()` 排除已軟刪除鞋款，已刪除或找不到的鞋款一律顯示「鞋款已刪除」，不再把原鞋名寫進 `stats_json` 與 LLM 提示詞，孤立 `shoe_id` 也不再拋 `KeyError` 中斷月報（PR #214、#211、TENG-28）。
- `backend/agent.py`、`agent_planner.py`、`agent_protocol.py`、`agent_tools.py`、`tools/legacy_calls.py`：非字串 `"tool"` 值不再中斷 SSE 串流；長訊息預取搜尋改取最後有內容的子句並限 120 字且經 `_execute_tool_safely` 隔離；未知工具回傳結構化 `unknown_tool` 失敗；本機擋下的重複／超限 `web_search` 不計入來源查詢與失敗次數；`nearing_end_of_life` 的 `threshold` 為布林或非有限數時回退 0.8（PR #215、#210、TENG-27）。
- 回滾：無 schema 或資料遷移，直接部署 v5.7.5 image 即可。Asset 5.7.6／shell v171，schema 16、備份 v7 與既有 API 形狀不變。

### 帳號安全修復：改密碼作廢驗證碼、刪除帳號失敗鎖定、綁定信箱驗證身分（v5.7.5）

- `backend/services/accounts.py`：`change_password()` 與 `admin_reset_password()` 遞增 `token_version` 時於同一交易刪除該帳號全部 `email_codes`，改密碼前寄出的重設碼不能再覆寫新密碼（PR #204、#202、TENG-23）。
- `backend/routers/auth.py`：`POST /api/auth/delete-account` 的密碼確認納入與 `/login`、`/change-password` 共用的失敗鎖定（每來源＋帳號 15 分鐘 10 次、單帳號 100 次），答錯仍回 400（PR #205、#203、TENG-24）。
- `backend/services/email_codes.py`：綁定、移除信箱與寄送綁定驗證碼改以 `id + backup_id + token_version` 條件寫入並檢查列數，帳號已刪除、ID 被重用或已登出所有裝置時回 409（PR #206、#201、TENG-22）；移除零呼叫的 `reset_password()` 薄包裝（PR #200、#197、TENG-20）。
- `README.md`、`docs/architecture.md`：認證、限流與 LLM 說明對齊程式碼現況（PR #199、#198、TENG-21）。
- 回滾：無 schema 或資料遷移，直接部署 v5.7.4 image 即可；新增的 409 回應僅出現在帳號併發變動時。Asset 5.7.5／shell v170，schema 16、備份 v7 與既有 API 形狀不變。

### 每 km 成本比較的 X 軸只寫鞋款、換行顯示完整名稱（SPEC-169，v5.7.4）

- `frontend/app-charts.js` 新增 `appCharts.wrapChartLabel`（依單字換行、最多 3 行，單一單字超寬才加「…」），`fitChartLabel` 改用同一個 `shortenToWidth`，行為不變；`frontend/app-shoe-charts.js` 的 `renderCostChart()` 關閉 X 軸 `autoSkip`，標籤只寫鞋款，資料標籤與 tooltip 仍是「品牌 鞋款」（PR #195、SPEC-169）。
- 回滾：只改前端呈現，直接部署 v5.7.3 image 即可；Asset 5.7.4／shell v169，schema 16、備份 v7 與 API 形狀不變。

### 帳號安全修復與 24 字元邀請碼註冊一致性（v5.7.3）

- `backend/services/email_codes.py` 與 `backend/routers/password_notices.py`：`notify_password_changed` 改接收實際被更改帳號的 ID，`_account()` 查無綁定 email 時回退查帳號名稱，修正含 `@` 帳號的通知信錯寄與重設查詢（PR #193、#188、TENG-18）；`confirm_email_binding` 清除該帳號既有驗證碼，且 `reset_password` 核對驗證碼當初寄送的 email 與 `backup_id`（PR #191、#186、TENG-16）。
- `backend/services/accounts.py`：`delete_account()` 與 `admin_reset_password()` 在無鎖 bcrypt 後重新核對 `backup_id`（與密碼雜湊／`token_version`），防止併發刪除重建導致誤刪或誤改重用 ID 的帳號（PR #192、#187、TENG-17）。
- `backend/schemas.py`、`frontend/templates/index.html` 與 `frontend/templates/admin-modal.html`：統一邀請碼輸入長度上限為 `INVITE_CODE_INPUT_MAX_LENGTH = 24`（前端 `maxlength="24"`），修正含連字號或空白的 20 碼自訂邀請碼無法註冊（PR #190、#189、TENG-19）。
- 回滾：無 schema 或資料遷移，直接部署 v5.7.2 image 即可；Asset 5.7.3／shell v168，schema 16、備份 v7 與既有 API 相容。

### 新鞋月均標明以 14 天估算、文件檢查與 release-check 重導向修復（SPEC-167、SPEC-168，v5.7.2）

- `backend/forecasting.py`：開穿未滿 14 天的現役鞋 `forecast_source` 回傳 `"first_14_days"`（`ShoeOut` Literal 同步新增），月均與退役日期的計算方式不變；`frontend/app-format.js` 的 `forecastSourceText` 與 `app-run-insights.js` 的單鞋分析改寫「穿著未滿兩週，以 14 天估算」（PR #183、SPEC-167）。
- `backend/agent.py` 的 `SYSTEM_PROMPT` 逐一說明五個 `forecast_source` 值，`first_14_days` 不可稱為實際月均；`shoe_usage_analytics` 工具說明不再寫「實際退役預測」；`frontend/app-shoe-charts.js` 的「近 90 天月均里程佔比」扇形提示加上「（未滿兩週，以 14 天估算）」（PR #184、SPEC-168）。
- `scripts/document_contracts.py` 的 `settings_environment_variables()` 改以 AST 掃描 `backend/settings.py` 的 helper 讀取（PR #181、#180、TENG-15）；`scripts/release_check.py` 的 `fetch_public()` 在送出重導向請求前即以 `validate_origin()` 阻擋跨來源重導向（PR #182、#179、TENG-14）。
- 回滾：無 schema 或資料變更，直接部署 v5.7.1 image 即可；舊前端遇到 `first_14_days` 只少顯示說明文字，日期與數字不變。Asset 5.7.2／shell v167，schema 16、備份 v7 與 API 形狀不變。

### 資料庫備份災難還原、憑證掃描強化、架構守衛與 Stop Hook 修復（v5.7.1）

- `scripts/database_backup.py`：`restore` 支援覆寫已損毀／為空／缺表的資料庫並保留 `*.pre-restore-*.db`，`create` 改先於 `.tmp-shoes-*.db` 驗證通過再原子就位，`verify` 對異常 `.sha256` 一律回報 `ValueError`（PR #174、#170、TENG-10）。
- `scripts/check_secrets.py` 新增 `age` 私鑰、Fly.io token 與 GitHub fine-grained PAT 掃描規則並補齊 `unit_tests/test_check_secrets.py`（PR #175、#171、TENG-11）。
- `scripts/check_architecture.py` 的 `private_import_violations()` 改解析完整 `backend...` 模組路徑，涵蓋子套件、別名與相對匯入（PR #176、#172、TENG-12）；`scripts/claude_stop_hook_launcher.cjs` 與 `scripts/claude_stop_hook.py` 修正 Python 回退探測並改經 `browser_runner.py` 回收逾時瀏覽器子程序（PR #177、#173、TENG-13）。
- 回滾：無 schema、資料或 API 變更，直接部署 v5.7.0 image 即可；Asset 5.7.1／shell v166，schema 16 不變。

### 邀請碼永久刪除與清除、本機工作區與時區修復及 Node.js 24.24.0 升級（SPEC-166，v5.7.0）

- `backend/services/invites.py` 抽出共用有效判斷條件（`_active_expression`／`_is_active`），新增 `delete_invite`（不限狀態永久刪除單筆）與 `delete_inactive_invites`（同一寫入交易內條件式刪除全部失效碼）；`backend/routers/admin.py` 新增 `POST /api/admin/invites/{invite_id}/delete` 與 `POST /api/admin/invites/delete-inactive`（僅管理員可用），保留原 `DELETE /api/admin/invites/{invite_id}` 停用語意不變（PR #161、#160、TENG-6）。
- `frontend/app-account.js` 於每列 `.invite-actions` 顯示「刪除」（可使用列同時保留「停用」），清單上方在有失效碼時顯示「清除失效邀請碼（N）」；刪除前皆先跳確認視窗（可使用碼額外提醒目前仍可使用），取消不送出，失敗時於 `#invite-result` 顯示錯誤訊息。
- 前端可靠性修復：`workspace-controller.mjs` `flush()` 與 `app-workspace.js` `syncWorkspace()` 支援併發重掃與保留刷新失敗提示（PR #167、TENG-8）；`app-workspace.js` 非同步儲存錯誤改檢查 `isCurrentAuthSession` 防跨帳號污染（PR #168、TENG-9）；`app-auth.js`／`app-dates.js`／`app-runs.js` 改為先套用帳號時區再重繪並於跨月時自動重載跑步紀錄（PR #166、TENG-7）。
- 安全更新：升級 Node.js 至 `24.24.0`（PR #162）。
- 回滾：無 schema 或資料相依，直接部署 v5.6.9 image 即可；Asset 5.7.0／shell v165，schema 16、備份 v7 與既有 API 相容，已註冊帳號不受影響。

### 跑鞋壽命門檻統一、AI 工具與串流收尾修復及活文件同步（v5.6.9）

- `backend/shoe_metrics.py` 新增 `lifecycle_usage_percent` 與 `shoe_lifecycle`，讓各 read model 在 80%／90% 門檻與 1 位小數取位一致（PR #154、TENG-2）。
- `backend/agent_protocol.py` 的 `tool_done_event` 改依工具 `status`／`error` 代碼區分資料庫與搜尋工具錯誤（PR #156、TENG-3）；`backend/llm.py` 的 `_close_quietly` 攔截關閉例外以避免 client 連線池洩漏並保留原 `LLMError`（PR #152、TENG-1）。
- 清理 AI／LLM 死碼與冗餘（PR #157、TENG-4）、同步 `docs/user-guide.md` v7 備份與比賽紀錄及 `README.md` CI 說明（PR #158、TENG-5），以及 repo 重新公開後 `FLY_API_TOKEN` 切回 `production` environment 與恢復排程保活（PR #153、PR #155）。
- 回滾：直接部署 v5.6.8 image；Asset 5.6.9／shell v164，schema 16、備份 v7 與 API 形狀不變。

### CI 部署允許清單與只跑在 verify 的腳本（SPEC-165，v5.6.8）

- `verify.yml` 的檔案分類以 `deploy_re` 允許清單決定 `deploy_needed`，取代原本的不部署清單；沒有檔案清單或出現 `(too many files)` 時仍是 `browser_scope=all`、`deploy_needed=true`。`verify_only` 列出的檢查、備份腳本與回滾 SQL 不觸發瀏覽器測試。
- `scripts/check_architecture.pure_module_violations()` 對不存在的純模組回報名稱（原 PR #145）。
- 回滾：revert workflow 變更或直接部署 v5.6.7 image；沒有資料、schema 或 API 相依。

### 備份下載測試、純模組檢查、函式複雜度與文件更正（SPEC-164，v5.6.7）

- `scripts/check_architecture.pure_module_violations()`：`race_result_rules.py` 追到間接依賴都不碰 `backend.services`、FastAPI 或 Starlette；`race_result_rules.py` 與 `services/account_import_changes.py` 自己的 import（含相對 import）不含 service、SQLAlchemy、FastAPI 或 Starlette。`account_import_changes` 只看自己的 import，因為 `backup_contract` 從 `services.retention` 取上限常數（v5.6.6 說它「不再依賴任何 service」指的是直接依賴）。
- `account_import_changes.build_changes` 依序呼叫 `_goal_changes`、`_race_changes`、`_report_changes`；`race_goals.save_race_goal` 拆出 `_goal_values`、`_expected_version`、`_upsert_goal`，衝突訊息共用 `UPDATED_GOAL`。行為與錯誤訊息不變。
- 回滾：直接部署前一版 image；schema 16、備份 v7 與 API 不變。

### 異地備份下載重試、比賽規則純模組與文件補齊（SPEC-163，v5.6.6）

- `scripts/offsite_backup._fly_command` 的 `partial` 參數：下載每次嘗試前先刪掉前一次留下的本機檔案；快照指令不受影響，錯誤訊息仍不轉述遠端輸出。
- `goal_edit_patch` 移到新的 `backend/race_result_rules.py`（只依賴 `models` 與 `run_metrics`），`services/race_results` 與 `services/account_import_changes` 從這裡 import；`account_import_changes` 不再依賴任何 service。
- 文件：架構文件、測試策略、CHANGELOG、版本說明與 README 補上 v5.6.3 以來沒寫到的部分。
- 回滾：直接部署前一版 image；schema 16、備份 v7 與 API 不變。

### 還原時比賽紀錄跟著同一天的目標更新、舊表單不再復活已刪除的目標（SPEC-162，v5.6.5）

- `services/race_results.goal_edit_patch` 是同一天修改目標時寫進那天比賽的欄位規則，`follow_goal_edit` 與更新模式還原共用；`account_import_changes.build_changes` 在備份沒有那天的比賽時把這筆修改放進 `changes.race_results`，預覽的 `updated_race_results` 與 `policy` 隨之更新。
- `services/race_goals.save_race_goal`：沒有目標卻帶了大於 0 的 `expected_version` 時回 409。
- 回滾：直接部署前一版 image；schema 16、備份 v7 與 API 形狀不變。

### 換帳號清空分析頁與帳號設定、跨午夜的點擊不吃掉重新整理（SPEC-161，v5.6.4）

- `app-pace-charts.js`（`race-prep`）、`app-trend-charts.js`（`weekly-window`）的重設清空依資料畫出的卡片、表格與說明；新增 `year-review`（`app-monthly-charts.js`）、`shoe-chart-notes`（`app-shoe-charts.js`）與 `account-settings`（`app-account.js`）重設，`account-export` 重設關閉匯出對話框。
- `app-dates.js` 以 `lastResultsDay` 記住畫面結果的日期，`refreshDateLimits()` 只更新日期上限，換日由 `resumeCalendarDay()` 自己判斷。
- 回滾：直接部署前一版 image；schema 16、備份 v7 與 API 不變。

### 全面稽核的修正與清理（SPEC-160，v5.6.3）

- `Dockerfile` 以 `exec uvicorn` 啟動，Fly 的 SIGTERM 直接送到 uvicorn。
- `services/race_results.follow_goal_edit`：同一天修改目標距離後配速不合理的完賽時間設為 `NULL`（版本照常遞增），備份 v7 驗證不再失敗。
- `services/email_codes._redeem` 在計入嘗試的同一交易內比對並刪除相符的驗證碼；`routers/agent.py` 先解析模型再扣 AI 額度。
- `strava_import.ManualRun`／`StoredRuns` 帶入既有紀錄的 `activity_type`，補時間與連結以它檢查配速（取代 SPEC-141 以 Strava 類型檢查的規則）；`account_import_plan` 的 `new_months` 只計訓練類型。
- `scripts/offsite_backup.py` 的 Fly 呼叫最多 3 次（10、30 秒間隔），錯誤分別寫出原因；`verify.yml` 的部署前快照重試 3 次。變更分類把 `requirements-dev.*`、`pyproject.toml` 視為不需瀏覽器測試與部署。
- 前端：還原預覽遇到 429 時重試；新的 feature reset 清掉帳號相關表單與狀態；`resumeCalendarDay` 失效 9 個依今天計算的資源；同步租約在 session 結束時歸還；開機保險絲改看 `hidden`（shell 的 inline script hash 隨之更新）。
- 移除 `scripts/smoke_test.py`；`check_architecture` 的 router 寫入檢查改為掃描全部 router。
- 回滾：直接部署前一版 image；schema 16、備份 v7 與 API 不變。

### CI 測試加速與合併 job（SPEC-159，v5.6.3）

- `unit_tests/conftest.py` 的 `fast_bcrypt_in_tests` 讓一般測試用 4 rounds bcrypt；`test_password_hash_and_verify` 以 `default_bcrypt_rounds` 標記確認正式預設仍是 `$2b$12$`。
- `verify` 內建檔案分類，輸出 `browser_scope`（`none`／`e2e_only`／`all`）與 `deploy_needed`，取代獨立的 `changes` job；任何錯誤或截斷都回到全測與部署。
- `frontend-layout`、`frontend-e2e`、`frontend-pwa` 與診斷往返合併為一個 `frontend-browser` job，共用一個 Playwright 容器，各自保留一次重跑與第一次失敗的診斷；`browser-setup` 只裝 `requirements.txt` 並快取 pip／npm，`release-check` 跳過 pip。
- `main` 的 push 以精確 Git `tree.sha` 比對近期成功的 PR run，必要步驟都通過才跳過重複測試；`deploy` 一次 `/health/ready` 取得 schema，並檢查版號是否已有 tag，沒有新版號時跳過 `release`。`.github/rulesets/main.json` 的必要檢查改為 `verify` 與 `frontend-browser`。
- 回滾：revert workflow 與測試設定；正式映像內容不變。

### 私人 repo 的 CI 分鐘數（SPEC-158，v5.6.3）

- `verify.yml` 只由 `main` 的 push、pull request 與手動執行觸發，拿掉每週排程。GitHub 免費方案的私人 repo 不能用 ruleset（`main` 沒有強制保護），所以 push 到 `main` 照舊跑全部測試，`deploy` 需要 4 個測試 job 全部通過；`deploy`、`release-check` 與 `release` 明確寫出條件，因為 GitHub 預設會跳過祖先被跳過的 job（手動執行時 `changes` 被跳過）。部署前快照、release-check 與自動回滾不變。
- 移除 `offsite-backup.yml` 的 `keep-schedules-enabled` job（SPEC-116）：GitHub 只停用公開 repo 的閒置排程，私人 repo 不需要；沒有 workflow 再授予 `actions: write`。
- draft PR 不跑任何 job（`pull_request` 加上 `ready_for_review`）；新的 `changes` job 讀 PR 的檔案清單或 push 的比較，只改 Markdown 或 `docs/` 時三個瀏覽器 job 跳過（這樣的 push 不部署），`changes` 失敗時照跑。
- 版面矩陣暗色只測 320、768、1440 寬（40 → 26 組），每個引擎的時限 300 → 420 秒；`diagnostics-roundtrip` 併入 `frontend-pwa`（先刪本機副本再下載驗證）。
- 回滾：revert workflow 變更；沒有資料、schema 或映像相依。

### 比賽紀錄的審查修正（SPEC-157，v5.6.2）

- `services/race_results.keep_finished_goal` 改為比賽日不晚於今天就保存，所以比賽當天換目標或刪除目標也會留下比賽；它先 `flush`，讓同一交易已加入的比賽佔住那天。新的 `ensure_room` 讓記錄成績與異動歷史復原共用 200 場上限，`follow_goal_edit` 把同一天的目標修改寫進已記錄的比賽並遞增版本。
- `services/account_import.py` 先匯入備份的比賽紀錄、再處理目標賽事；更新模式把目標換成別天時，先以接收帳號的今天保存已到比賽日的目前目標。
- `models.RACE_GOAL_COLUMNS` 取代三份目標賽事欄位清單；API、schema 16 與備份 v7 不變。
- 回滾：直接部署 v5.6.1 image；沒有資料或 schema 相依。

### 共用狀態各有一個擁有者（SPEC-156，v5.6.1）

- 前端重構，畫面、API 與資料都不變。`app-charts.js` 擁有所有 Chart.js 圖表（`appCharts.drawChart(key, canvasId, config)` 取代同 key 的舊圖），外殼以 `appShell.markPanelStale()` 讓晚到的資料重畫分頁。
- `runtime/core-data.mjs` 的月跑量 patch 不再選年份；`app-monthly-charts.js` 在月跑量到達時以同樣的規則選年份，目標進度讀 `analysisYear()`。
- `dashboardAnalyticsRequest` 只在 `app-run-insights.js`：目標儲存與資料異動原本就讓 `dashboard-analytics` 失效，所以移除它們額外的遞增。
- 回滾：直接部署 v5.6.0 image；沒有資料或 schema 相依。

### 比賽紀錄與共用命名空間（SPEC-155、SPEC-154，v5.6.0）

- Schema 16 新增 `race_results`：複製目標賽事的欄位，加上可為 NULL 的 `finish_seconds`；`(user_id, race_date)` 唯一，每帳號最多 200 場（額滿時拒絕新增，不會自動刪除）。資料表在啟動時建立，既有資料不變；稽核 trigger 啟動時重建，刪除可從異動歷史復原。
- `services/race_goals.py` 把目標換成別天的比賽或刪除目標時，在同一個交易裡先以 `services/race_results.keep_finished_goal` 保存比賽日已過的目標（已存在的那天不變）。`POST /api/race-results` 比賽當天起記錄完賽時間，配速必須在每公里 1:00–60:00。
- `read_models/race_results.py` 以存下的參考成績算預估與差距，並以 `race_plan.build_plan` 與新的 `race_plan.training_runs` 重算每場的課表；AI 工具 `race_training_plan` 新增 `finished_races`。
- 帳號備份升為 v7 並包含 `race_results`（不含 id 與版本）；v6 以前的備份照常匯入，但不能帶比賽紀錄。v7 備份不能匯入 v5.5.6 以前的版本。
- 前端新增 `app-race-results.js`；`paceClock`、`zoneColor`、`zoneRangeText` 與 `racePlanFormat` 移到 `raceFormat`。SPEC-154 的命名空間、`runLog`、`race_plan_runs.py` 與複雜度上限 9 只是重構，畫面與 API 不變。
- 回滾：先停止寫入並確認 schema-16 備份，執行 `scripts/rollback_schema_sixteen.sql`（刪除 `race_results` 與它的異動事件，schema 改回 15；schema-15 程式不認得這張表，留著會讓刪除帳號因外鍵失敗），再部署 v5.5.6 image。比賽紀錄保留在部署前的快照與 v7 備份。

### 比賽結束後保留課表，直到設定下一場比賽（SPEC-153，v5.5.6）

- `read_models/race_plan.build_plan()` 比賽日過後不再回傳 null，改回傳 `race_over`；`race_over` 時 `_status()` 也判定比賽週。實際跑量只算每週的週一到週日，所以比賽週之後的跑步不影響課表。`race_preparation()` 只有沒有目標賽事時 `plan` 才是 null。
- 前端課表說明在 `race_over` 時以比賽結束的總結開頭，並略過預設週數與最長一次不足的建議；AI 工具補上 `plan.race_over` 的欄位說明。
- 回滾：直接部署 v5.5.5 image；沒有資料或 schema 相依，舊前端遇到比賽後的課表會照一般課表顯示。

### 課表的每次跑步維持輕鬆為主、距離合理（SPEC-152，v5.5.5）

- `read_models/race_plan._quality_runs()` 多收每週次數：每週 4 次以上才加第二次品質跑，所以每週一定有輕鬆跑；SPEC-151「排不下輕鬆跑時品質跑分掉剩下的量」的規則移除。
- `_quality_tenths()` 以 0.1 km 計算品質跑：週跑量 2 成取整、至少 5 km，但不超過長跑、比賽距離與週跑量 4 成（取整 km）÷ 次數；輕鬆跑會不到 3 km 時品質跑先讓出距離。
- `_week_runs()` 的輕鬆跑平均會比長跑長時多排（全週最多 6 次）；`_split()` 讓每次距離加起來剛好等於週跑量（能平分就平分，整數總量用整數 km，其餘以 0.1 km 盡量平分）。
- 前端本週說明的比賽配速與更快的跑步標「可分段」，課表說明改為「每週照課表開始前 4 週平均每週跑的次數排 N 次」並說明品質跑上限、分段跑與少排／多排；AI 工具欄位說明同步。
- 回滾：直接部署 v5.5.4 image；沒有資料或 schema 相依。

### 課表把每週拆成幾次跑、每次多遠（SPEC-151，v5.5.4）

- `read_models/race_plan.runs_per_week()` 以起點期間的訓練活動筆數 ÷ 4（四捨五入，3～6）決定每週次數，課表開始後固定；`_week_runs()` 排出每週的 `runs`：長跑（最長一次）、SPEC-124 的品質跑（週跑量 2 成取整、至少 5 km、不超過扣掉長跑後的量）、其餘平分成輕鬆跑（每次至少 3 km，排不下時品質跑分掉剩下的量）；比賽週是 `event` 加輕鬆跑。
- `quality_runs` 改由 `runs` 加總（`long` 算 `easy`、`event` 算 `race`），所以 `easy` 不再固定為 0，比賽週也建議比賽配速 1 次（比賽本身）。
- 前端課表表格在「最長一次」後新增「建議怎麼跑」欄，本週說明列出每次距離；舊回應沒有 `runs`／`runs_per_week` 時沿用 SPEC-124 的文字。AI 工具補上欄位說明。
- 回滾：直接部署 v5.5.3 image；沒有資料或 schema 相依，舊前端只會在強度欄多看到輕鬆跑的建議次數。

### 課表跟著多跑的量往上排（SPEC-150，v5.5.3）

- `read_models/race_plan._adapted` 回傳 `lowered`／`raised`：兩週合計不到建議的 60% 時沿用 SPEC-123 往下調；否則兩週各自「實際／建議」的較小值至少 1.1 時，週跑量水準乘上這個比例（最長一次不變），並成為之後的高峰上限。調升的累積週不再另加 10%，但最長一次照常成長。
- `_planned_weeks` 改為逐週處理所有階段，減量週與比賽週也在週一依已結束的週判斷；過去 4 週半馬只有 2 個累積週、從不調整的情況因此消失。調降也會發生在減量與比賽週（例如減量前兩週幾乎沒跑）。
- 回報的課表（33 km 起算，第 1、2 週各 41 km）：第 3 週減量 27 → 31 km，比賽週 32 → 34 km；已結束的週不變。規則上線時，正在進行的週依新規則重算一次，之後不再變動。
- API：`plan.weeks` 新增 `raised`；`adjusted` 仍只代表往下調，舊前端不會把調升標成「已調降」。AI 工具補上欄位說明。
- 回滾：直接部署 v5.5.2 image；沒有資料或 schema 相依。

### 前端 transport 收進 appApi 命名空間（SPEC-149，v5.5.2）

- `app-api.js` 檔尾新增凍結的 `appApi`（`API_BASE`、`apiGet`／`apiPost`／`apiPut`／`apiDelete`／`apiUpload`、`authHeaders`、`authRequest`、`authenticatedFetch`、`responseSession`、`jsonRequest`、`newOperationKey`、`readAuthenticatedBody`、`readAuthenticatedError`、`withRequestDeadline`）；原本的頂層函式保留，`appApi` 只是引用它們。
- 其他 24 個 script 的 98 處裸名稱改為 `appApi.<名稱>`；`app-streams.js` 改以 `appApi.responseSession(response)` 取代直接讀 `authenticatedResponses`。`registries.test.cjs` 確認其他 script 不再用 `app-api.js` 的任何頂層名稱；`architecture_ratchet.json` 的 `cross_script_names` 由 132 降為 118。
- 測試以 `helpers.installApiNamespace()` 讓 `appApi.X` 解析為 context 自己的 `X`，既有替身寫法不變。
- 回滾：直接部署 v5.5.1 image；沒有資料、API 或 schema 相依。

### 公開 repo 的 secret 範圍與公鑰加密備份（SPEC-148，v5.5.1）

- `verify.yml` 的 `deploy`、`rollback` 與 `offsite-backup.yml` 的 `backup` 宣告 `environment: production`；`production` 的部署分支規則只有 `main`。`FLY_API_TOKEN` 要存成這個 environment 的 secret，並刪除 repository 層級的同名 secret，限制才完整（environment secret 優先於同名的 repository secret，但沒宣告 environment 的 job 仍讀得到後者）。
- 異地備份：`vars.BACKUP_AGE_RECIPIENT` 必須是 `age1…` 公鑰，否則第一步失敗。runner 以 Ubuntu 套件安裝 `age`，打包後先確認 `.db`、`.db.sha256`、`manifest.json`，`age --encrypt --recipient` 產生 `.tar.gz.age`，第一行不是 `age-encryption.org/v1` 就刪除並失敗；`trap` 保證明文刪除。CI 不再能解密 artifact，所以「上傳前解密一次」改為加密前的內容檢查與加密後的格式檢查；完整的還原演練仍在加密前由 `offsite_backup.py` 執行。
- 相容性：v5.5.0 以前的 `.tar.gz.enc` artifact 仍以原指令解密（`openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass env:BACKUP_PASSPHRASE -in <檔案> | tar -xzf - -C <目錄>`），最後一份在上線後 30 天到期，之後才刪除 `BACKUP_PASSPHRASE`。
- GitHub 設定（不在 Git 內）：`production` environment、private vulnerability reporting 與 Actions 的 `sha_pinning_required`；指令在 README「一次性設定：production environment 與 FLY_API_TOKEN」。
- 回滾：revert 這次的 workflow 變更即可回到通行碼加密；若已刪除 repository 層級的 `FLY_API_TOKEN` 或 `BACKUP_PASSPHRASE`，要先加回 repository secret。正式映像與 schema 15 不變。

### 帳號時區（SPEC-147，v5.5.0）

- Schema 15 在 `users` 加上 `timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Taipei'`，既有帳號的「今天」與 v5.4 相同。`clock.py` 以 `zoneinfo` 計算每個帳號的日期（`user_today(user)`、`local_today(zone)`），只有 user id 的讀取模型、`services/runs.py` 與 AI 工具經 `read_models/account_clock.py` 讀時區；`tzdata` 加入 `requirements.in`，slim 映像不依賴系統時區資料庫。
- 跑步日期上限：request schema 只擋晚於 UTC+14 今天的日期，`services/runs.reject_future_run_date()` 依帳號的今天回 422，訊息帶時區與當天日期。Strava 解析、匯出檔名與密碼變更通知改用帳號時區；舊 UTC 日期修正只對 `Asia/Taipei` 帳號進行。
- API：`GET /api/auth/me` 多了 `timezone`，新增 `PUT /api/auth/timezone`（`{"timezone": "Asia/Tokyo"}` → `{"timezone", "today"}`，不合法的名稱回 422）。帳號備份格式維持 v6，時區不在備份內，匯入不改變接收帳號的時區。
- 前端：`APP_UTC_OFFSET_MINUTES` 改為 `DEFAULT_ACCOUNT_TIMEZONE` 與依時間點以 `Intl.DateTimeFormat` 計算的偏移；`app-account.js` 依帳號識別碼記住時區，以 window 事件 `account-timezone` 通知 `app-state.js` 與 `app-dates.js`；「資料與同步」新增時區選單。
- 回滾：停止寫入並驗證 schema-15 備份後執行 `scripts/rollback_schema_fifteen.sql`，再部署 v5.4 image；欄位保留，所有帳號回到台灣日曆，再升級時沿用各帳號的時區。Asset 5.5.0／shell v148。

### 執行環境升級到 Python 3.13（SPEC-146，v5.4.1）

- `Dockerfile` 的基底改為 `python:3.13-slim@sha256:7249d558…`（3.13.18、Debian trixie 的多架構 index）；`verify.yml`、`offsite-backup.yml` 與 `.github/actions/browser-setup` 的 `setup-python` 改為 3.13。部署與回滾 job 不安裝 Python，沒有變動。
- Ruff `target-version = "py313"`、mypy `python_version = "3.13"`；Ruff 新目標的兩個 UP043 只把 `agent.run_agent_stream` 與 `services/reports.generate_report` 的 `Generator[X, None, None]` 改成 `Generator[X]`。
- 鎖定檔以 `--python-version 3.13` 重新編譯：版本與雜湊不變，`httpx2-jsfetch` 少了 `python_full_version >= '3.12'` 條件；`uvloop`／`colorama` 的平台條件保留。`test_ci_lint_and_lock_files_target_the_image_python_version` 以 Dockerfile 的版本比對 `.github` 下的 `setup-python`、`pyproject.toml` 與 README 的編譯指令。
- 3.13 的 `ssl.create_default_context()` 預設多了 `VERIFY_X509_STRICT` 與 `VERIFY_X509_PARTIAL_CHAIN`，SPEC-085 的 STARTTLS 檢查更嚴格；Gmail 的 STARTTLS 已確認相容，上線後寄一次 email 驗證碼確認。
- 本機虛擬環境建議以 3.13 重建（`python3.13 -m venv venv` 或 Windows 的 `py -3.13 -m venv venv`），再以 `--require-hashes` 安裝 `requirements-dev.txt`。
- 沒有 schema、API 或帳號備份格式變更，可直接回滾至 v5.4.0 image（Python 3.11）；映像內的 bytecode 跟著映像走，volume 只有 SQLite 資料。Asset 5.4.1／shell v147。

### Review 強化、登入續期、CI 回滾與前端解耦（SPEC-142～145，v5.4.0）

- `UploadLimitMiddleware` 對每個 `/api/` 寫入請求套用 `Settings.max_api_body_bytes`（1 MiB），上傳路徑的 11 MB／64 MiB 不變；超過回 413 `too_large`。讀完內容後的 `receive()` 交回原連線，SSE 照常偵測中斷。
- `forecasting.rate_window_days()`：第一筆跑步在近 90 天內的鞋，月均以開穿天數（14～90 天）計算；`actual_monthly_km_90_days` 欄位名稱不變，值對新鞋變大。
- `POST /api/auth/refresh`：token 帶 `auth_time`，續期沿用它，效期不超過登入後 30 天。舊版忽略 `auth_time`，已續期的 token 照常有效到期滿。
- `llm.current_config()` 未注入時不讀環境；SPA fallback 不提供 `templates/`、`css/`、`assets.json`；lifespan 每小時清除過期的還原預覽。
- `verify.yml`：瀏覽器重跑保留 `<job>-first-attempt` artifact；新增只在 release-check 失敗時執行的 `rollback` job（schema 未變才自動部署上一版映像）。
- 前端新增 `app-format.js`（release-check 資產 59 → 60）；`app-goals.js` 改在 `app-monthly-charts.js` 之後載入。
- 沒有 schema 變更，可直接回滾至 v5.3.7 image。Asset 5.4.0／shell v146。

### Strava 衝突連結的健行配速上限（SPEC-141，v5.3.7）

- `strava_import.manual_matches()` 的衝突帶上 Strava 活動類型（只在伺服器端，預覽回應不變）；`resolve_conflicts()` 依該類型的配速上限決定是否補移動時間。
- 沒有 schema 或 API 變更，可直接回滾至 v5.3.6 image。Asset 5.3.7／shell v145。

### 記錄被吞掉的例外與模組私有函式（SPEC-140，v5.3.6）

- `services/reports.py`（logger `running_shoes.reports`）在準備、模型串流與儲存失敗時記錄 traceback 與年月；`agent._execute_tool_safely` 記錄工具名稱與 traceback，不記參數。使用者訊息與 SSE 事件不變。
- `strava_import.normalize_gear` 與 `schemas.validate_completed_run_date` 改為公開名稱；`architecture-check` 新增 `private_import_violations()`。
- 沒有 schema 或 API 變更，可直接回滾至 v5.3.5 image。Asset 5.3.6／shell v144。

### 讀取模型分層與健行／步行配速上限（SPEC-139，v5.3.5）

- `run_metrics.max_pace_seconds_per_km()`：路跑與越野跑每公里最慢 60:00，健行與步行 120:00；`is_plausible_duration()` 多了選填的 `activity_type`。新增、編輯（`services/runs._check_effective_pace()` 依編輯後的距離、時間與類型檢查）、Strava 解析與補時間，以及前端 `plausibleRunPace()` 都使用同一規則。
- `deleted_strava_ids` 從 `services/run_identity.py` 移到 `read_models/strava_preview.py`；`db_tools` 的鞋名對照改用 `read_models/shoes.shoe_names()`。`architecture-check` 新增「讀取模型不依賴 services」與「tools 不呼叫 `.query`」。
- 沒有 schema 或 API 路由變更，可直接回滾至 v5.3.4 image；回滾後已存的慢速健行照常顯示。Asset 5.3.5／shell v143。

### 課表強度欄統一為實際／建議格式（SPEC-124，v5.3.4）

- `runtime/race-plan-view.mjs` 的 `zoneText()` 改為所有有紀錄或有建議的區間都顯示 `${actual}/${target}`（例如 `輕鬆 1/0`、`比賽配速 0/1`），包括建議次數為 0 的區間與未開始的週；達成加粗與「—」條件不變。
- 沒有 schema 或 API 變更，可直接回滾至 v5.3.3 image。Asset 5.3.4／shell v142。

### 移除跑鞋「月跑量」欄位（SPEC-138，v5.3.3）

- `shoe-modal.html`、`app-shoes.js` 與 `app-workspace.js` 移除 `#f-monthly` 欄位與相關草稿／移動處理；`ShoeModal.move()` 只送 `is_retired` 與 `expected_version`，不再把退役鞋的 `monthly_km` 歸零或於回到現役時補平均。
- `forecasting.retirement_forecast` 與 `ShoeOut.forecast_source` 以 `"no_runs"` 取代 `"planned_monthly_km"`：從無跑步紀錄的新鞋與近 90 天沒穿的鞋一樣不產生退役日期（`null`／`0.0`），前端 `forecastSourceText` 與單鞋分析顯示「—」與「還沒有跑步紀錄，不預估」。
- `read_models/shoes.list_my_shoes`、`tools/tool_definitions.py` 與 `agent.py` 移除 `assigned_monthly_km`；`exporting.generate_shoe_rows` 移除「月跑量(km)」欄。
- 資料庫 `shoes.monthly_km` 欄位、寫入 schema 相容性與 v1–v6 帳號備份格式不變。沒有 schema 變更，可直接回滾至 v5.3.2 image。Asset 5.3.3／shell v141。

### 前端 review 修正（SPEC-137，v5.3.2）

- 新增 `--warning-text`、`--strava-text` token，錯誤字改用 `--danger-text`；刪除未使用的 `--cyan`、`--green`、`--yellow`、`--radius-sm`、`--boot-card` 與 `.inline-add`、`.metric-source` 等規則；14 條元件層級的 `[hidden]` 規則由全域規則取代；啟動畫面的版面只寫在 inline critical style。
- 跑鞋視窗改成 `<form data-submit="save-shoe" novalidate>`，刪除、移動、儲存與關閉都經 `registerUiActions`／`registerDialog('modal', { backdrop: true })`；點背景仍會關閉（原本由自己的監聽處理）。
- 隱私說明移到 `templates/auth-privacy.html`，logo 改用一個 `<symbol>`；inline style 改成 class，登入畫面、主畫面與註冊、重設密碼表單改用 `hidden` 屬性切換。`fetchRunPages()` 已移除。
- `build_frontend.py` 在 `<head>` 為每個原生模組產生 `modulepreload`；`initializeFeatureLifecycle`、`initializeDataResources` 以 `Promise.all` 載入兩個模組。
- 沒有收斂響應式斷點，也沒有延後載入 Chart.js 或合併 script，理由見 SPEC-137 的 Non-goals。
- 沒有 schema 變更，可直接回滾至 v5.3.1 image。Asset 5.3.2／shell v140。

### 個人最佳的跑步距離（SPEC-136，v5.3.1）

- `app-pace-charts.personalBestCard()` 的最佳成績與第 2、3 名都以「日期 · 跑步距離」標示，不再只在 `from_longer_run` 時才寫距離；API 不變（`from_longer_run` 仍回傳）。
- 沒有 schema 變更，可直接回滾至 v5.3.0 image。Asset 5.3.1／shell v139。

### 個人最佳（SPEC-136，v5.3.0）

- 新的 `read_models/personal_bests.py` 與唯讀 API `GET /api/analytics/personal-bests`：只讀有時間的路跑，不短於該距離 99% 的跑步以平均配速換算成 5K、10K、15K、半馬的時間，每個距離取最快 3 筆，同秒數時日期早的在前。紀錄沒有分段，所以算不出一場跑步中最快的一段；較長跑步換算出的時間不會比它的平均配速快。
- 訓練分析分頁在比賽準備上方顯示四張卡片（不需要 Chart.js）；快取 `personal-bests` 跟著 `dashboard` 失效。「設為比賽參考成績」由 `app-race-goal.js` 填入參考距離與時間並清掉氣溫，不自動儲存。`cross_script_names` 維持 153。
- 沒有 schema 變更，可直接回滾至 v5.2.7 image。Asset 5.3.0／shell v138。

### 對話框、更新忙碌判斷與重繪改由功能登記（SPEC-135，v5.2.7）

- `app-lifecycle.js` 新增 `registerDialog`／`closeDialog` 與 `registerBusyCheck`／`featureBusy`；七個對話框各自登記，點背景關閉改由 `initializeDialogs()` 統一監聽，仍只有紀錄編輯、匯出、跑鞋分析、資料與同步四個會關；`appUpdateBusy()` 只剩開著的對話框加 `featureBusy()`，`reportGenerationController` 移到 `app-reports.js`。
- `app-agent.js` 以 `onAuthView({ appShown })` 恢復對話與載入模型，`restoreAgentChat()` 不會重複加入同一份對話；`app-auth.js`、`app.js` 不再呼叫 AI 功能。
- `app-core.refreshPanels(resource)` 取代看板的 `render()`，並以資料 hook 的 `refreshed` 通知入門卡；年度目標儲存與跨日刷新也經過它，所以「資料日期」會跟著更新。`cross_script_names` 163 → 153。
- 沒有 schema 變更，可直接回滾至 v5.2.6 image。Asset 5.2.7／shell v137。

### 帳號識別碼的瀏覽器設定、回滾腳本與前端解耦（SPEC-134，v5.2.6）

- `app-onboarding.js`、`app-strava.js`、`app-agent.js` 以 `captureAuthSession().account`（SPEC-129 的 `aid`）作為 localStorage／sessionStorage 的鍵；舊的名稱鍵中只有「略過引導」會被同名帳號接手一次，Strava 日期範圍回到預設、AI 對話暫存捨棄（重新整理後不恢復一次）。
- Dockerfile 以 `scripts/*.sql` 複製所有回滾腳本，基底 `python:3.11-slim` 以 digest 固定，`.github/dependabot.yml` 新增每月一個 docker PR。
- `raceGoalSaving` 移到 `app-race-goal.js`、`registrationMode` 移到 `app-account.js`（註冊表單只讀 `#reg-invite-group` 的 `data-required`）；`app-auth.js` 提供 `signOutWithNotice`／`showLoginNotice`；`formatLocalTimestamp` 移到 `app-dates.js`。`cross_script_names` 166 → 163。
- 沒有 schema 變更，可直接回滾至 v5.2.5 image。Asset 5.2.6／shell v136。

### 月報額度、報告清單、支出平均與下載連結（SPEC-133，v5.2.5）

- `routers/reports.generate_monthly_report` 先驗證月份與模型再扣 AI 額度；`app-reports.loadReportHistory()` 以請求序號忽略舊回應；`spending.average_monthly_paid` 以月份金額總和計算；匯出 60 秒後才釋放 blob URL。
- 檢查另外提到的兩項維持原狀：較新的月報請求失敗不恢復舊請求的儲存資格（SPEC-026 的設計）；備份內月報與 Strava 匯入時間沿用 UTC 無時區格式，避免改變 v6 檔案。
- 沒有 schema 變更，可直接回滾至 v5.2.4 image。Asset 5.2.5／shell v135。

### 月報、跑鞋匯出與課表模組載入修正（SPEC-132，v5.2.4）

- `app-reports.loadSavedReport()` 在產生月報期間不讀取已儲存的報告。
- `app-exports.doExport()` 在收到檔案後確認登入工作階段未改變才下載。
- `app-pace-charts.js` 載入時就呼叫 `loadRacePlanModule()`；`renderRacePlan` 等待它，失敗時重試一次。所有 native module 都在頁面載入時匯入，新的 service worker 刪掉舊快取後，舊頁面不會再載入新版模組。
- 沒有 schema 變更，可直接回滾至 v5.2.3 image。Asset 5.2.4／shell v134。

### README 開發歷程與重設密碼次數分組（SPEC-131，v5.2.3）

- `email_codes.attempt_key()` 對不存在的識別字：含 `@` 轉小寫，其他用 `accounts.username_key()`，取代 `casefold()`；存在的帳號仍是 `user:<id>`。
- README 開發歷程新增 v5.1–5.2。沒有 schema 變更，可直接回滾至 v5.2.2 image。Asset 5.2.3／shell v133。

### 程式碼檢查修正（SPEC-130，v5.2.2）

- `agent._record_assistant_turn` 以 `legacy_calls.first_call_end()` 把文字工具呼叫的紀錄截到第一個呼叫結束；`llm._merged_name()` 處理重複或累積送出的串流工具名稱。
- `search_tool` 在任何一次成功回應後清除錯誤；`request_failed` 的 `error` 固定為 `search provider unavailable`，原文寫入伺服器 log。
- `settings.account_name_key()` 同時用於 `ADMIN_USERNAMES`、`is_admin()` 與 `accounts.username_key()`。
- `invites._unused_generated_code()` 最多抽 5 次；`routers/strava._preview_upload` 在排除健行與步行時把它們算進 `total_rows`。
- 檢查提到的「晚上12:15 解析為中午」不修：ICU 的 zh-Hant 時段把 00:00–05:00 寫成「凌晨」或「午夜」，「晚上」只涵蓋 19–24 點。
- 沒有 schema 變更，可直接回滾至 v5.2.1 image。Asset 5.2.2／shell v132。

### 本機資料依帳號識別碼分區（SPEC-129，v5.2.1）

- `app-session.js` 讀取伺服器簽發的 token 內容（不驗證簽章，只用來分區與顯示）：`startAuthSession` 以 `sub` 作為帳號名稱，`captureAuthSession()` 多了 `account`（`aid`，也就是 `backup_id`）。
- `app-workspace.js` 的 IndexedDB 分區從 `origin|輸入的名稱` 改為 `origin|aid:<backup_id>`；`workspace-controller.attach(account, isLegacy)` 先以 `app-local-store.adopt()` 在一個交易內把同網站、名稱只差 A–Z 大小寫的舊分區併入（新分區已有的紀錄優先，lease 隨紀錄移動）。
- 舊分區是在這版之前存的，無法分辨是否來自已刪除的同名帳號，所以會併入一次；舊帳號的待送跑步送出時會因鞋款不屬於新帳號被伺服器拒絕，顯示為需處理。之後新舊帳號不再共用分區。
- 沒有 schema 或 API 變更。回滾到 v5.2.0 後，舊版讀 `origin|名稱` 分區，看不到這版之後存在 `aid:` 分區的草稿與待送跑步（資料仍在 IndexedDB，升回這版即可看到）。Asset 5.2.1／shell v131。

### 目標賽事的異動歷史與誤刪復原（SPEC-128，v5.2.0）

- `audit_schema.AUDITED` 加入 `race_goals`，啟動時建立 `audit_race_goals_insert`／`update`／`delete` trigger；`history.can_restore` 允許復原刪除事件，`_restore_race_goal` 在帳號沒有目標賽事時以原欄位重建（版本加 1），已有時回 409。
- 帳號備份只匯出 `ARCHIVED_HISTORY_ENTITIES`（鞋款、跑步、月跑量、跑量目標）的歷史，v6 格式不變，舊版仍能匯入新下載的備份。
- 沒有 schema 變更。回滾至 v5.1.1 image 時，舊版啟動不會刪除新的 trigger，之後的目標賽事異動仍會寫入 `race_goals` 事件，而舊版下載備份會因不認得這種歷史而失敗。回滾後請在正式資料庫執行一次：`DROP TRIGGER IF EXISTS audit_race_goals_insert; DROP TRIGGER IF EXISTS audit_race_goals_update; DROP TRIGGER IF EXISTS audit_race_goals_delete; DELETE FROM audit_events WHERE entity = 'race_goals';`（先備份）。Asset 5.2.0／shell v130。

### 訓練課表排版移到 native module（SPEC-127，v5.1.1）

- 新的 `runtime/race-plan-view.mjs` 匯出 `racePlanView(race, format)`，回傳課表表格列（HTML）與說明文字；`esc`、`paceClock`、`zoneColor`、`zoneRangeText`、`raceShortDate`、`raceDistanceName` 由呼叫端注入，所以 classic script 共用名稱維持 166 個。
- `app-pace-charts.js` 第一次顯示課表時以 `import()` 載入模組（同時列入 service worker 預先快取），載入期間若已有更新的請求就不寫入。畫面與文字不變。
- 沒有 schema 或 API 變更，可直接回滾至 v5.1.0 image。Asset 5.1.1／shell v129。

### 帳號備份包含目標賽事（SPEC-126，v5.1.0）

- 備份格式 v6 新增 `race_goal`（`BackupRaceGoal`，沿用 `RaceGoalUpdate` 驗證）；v6 以前的檔案不可帶它，指紋去掉這個欄位，與先前相同。
- 預覽 summary 新增 `new_race_goal`、`updated_race_goal`、`unchanged_race_goal`；匯入行為與跑量目標相同。
- 沒有 schema 變更。回滾至 v5.0.6 image 後，舊版會拒絕 v6 檔案：重新下載備份（v5），或把檔案的 `version` 改為 5 並刪除 `race_goal`。Asset 5.1.0／shell v128。

### 留白的課表週數由後端決定（SPEC-125，v5.0.6）

- `services/race_goals.save_race_goal` 收到 `plan_weeks: null` 時，以 `read_models/race_plan.suggested_plan_weeks` 存入剩下週數（最多距離預設、至少 4 週），與網頁 `suggestedPlanWeeks` 相同；SPEC-120 以前存成 null 的目標不改寫，仍用距離預設週數。
- 還原模式文字改為「v2 以後」，README 開發歷程與課表說明補齊。
- 沒有 schema 變更，可直接回滾至 v5.0.5 image。Asset 5.0.6／shell v127。

### 課表每週建議強度次數（SPEC-124，v5.0.5）

- 每週新增 `quality_runs`（各強度區間的建議次數，`easy` 一律 0 代表其餘輕鬆跑）：比賽週全為 0；其他週 `race` 1，累積與高峰週跑量至少 25 km 時再加 1 次 `Profile.second_quality`（5K／10K 為 `fast`、半馬／全馬為 `steady`）。
- 前端強度欄改為「實際／建議」，達到建議的區間加粗；未開始的週顯示建議次數。本週說明列出建議次數與區間配速；AI 工具補上欄位說明。
- 沒有 schema 變更，可直接回滾至 v5.0.4 image。Asset 5.0.5／shell v126。

### 課表依實際執行調整之後的週（SPEC-123，v5.0.4）

- `_planned_weeks` 接收已結束各週的實際跑量與最長一次；累積期的週在它的週一，若前兩週合計不到建議的 60%，週跑量降為前兩週平均（至少 15 km）、最長一次降為前兩週最長（至少 5 km、不超過週跑量一半），之後照常每週最多加 10%。調降後的兩週都依新目標評估，同一段缺跑只調降一次；只會往下調。
- 每週新增 `adjusted`。基準與已開始的週不變；尚未開始的週會隨實際紀錄變動。補登或刪除過去的跑步紀錄時，依新的紀錄重新計算。
- 沒有 schema 變更，可直接回滾至 v5.0.3 image。Asset 5.0.4／shell v125。

### 課表保留長跑並說明怎樣排得到長距離（SPEC-122，v5.0.3）

- `_planned_weeks` 的長跑上限改為距離預設高峰與起點長跑取大者；之前 10K 課表會把 20 km 的長跑降到 14 km。
- `plan` 新增 `long_weeks_needed`（從本週以後開始仍排得到的最短週數）與 `long_base_needed_km`（課表尚未開始時需要的平常週跑量），只在 `long_below_threshold` 時有值；前端與 AI 工具依此提示。
- 沒有 schema 變更，可直接回滾至 v5.0.2 image。Asset 5.0.3／shell v124。

### 排程 workflow 每天續命（SPEC-116，v4.29.12）

- `offsite-backup.yml` 新增 `keep-schedules-enabled` job，與 `backup` 平行執行，job 權限只有 `actions: write`，以 `GITHUB_TOKEN` 呼叫 `PUT /repos/{repo}/actions/workflows/{file}/enable` 重新啟用 `offsite-backup.yml` 與 `verify.yml`；失敗只印 `::warning::`。備份 job 仍只有 `contents: read`。
- 尚未證實 enable 會重設 GitHub 的 60 天計時；若仍收到排程停用通知信，改用 repo 以外的 cron 呼叫 `workflow_dispatch`。

Asset 4.29.12／shell v118、schema 13 不變，可直接回滾至 v4.29.11 image；移除這個 job 不影響備份。

### 課表的每週強度次數與減量修正（SPEC-121，v5.0.2）

- 課表每週新增 `zone_runs`（有填時間的路跑依目標配速分到四個強度區間的次數），移除 `race_pace_km`；前端「強度（次）」欄取代「比賽配速段」。
- 減量週與比賽週改以最後的累積週跑量計算；之前用理論上限，4 週課表會出現減量週 37 km 高於高峰週 36 km。
- 沒有 schema 變更，可直接回滾至 v5.0.1 image。Asset 5.0.2／shell v123。

### 課表週數與 IndexedDB 重試（SPEC-120，v5.0.1）

- Schema 14 新增 `race_goals.plan_weeks`（可為 null）。`PUT /api/race-goal` 接受嚴格整數 4～24 或 null；`race_plan` 以它決定課表長度，null 沿用距離預設，回應新增 `weeks_chosen`、`default_weeks`、`weeks_until_race`。
- 前端表單留白時送出「剩餘週數，最多到預設」，所以新設定的課表從本週開始；既有目標不自動改寫，畫面提示到「調整比賽」設定。
- `app-local-store.js` 開啟或交易遇到 WebKit 的 `UnknownError` 時關閉壞掉的連線、開新連線重試一次；中止的交易沒有寫入，不會重複套用。
- 回滾：停止寫入並驗證 schema-14 備份後執行 `scripts/rollback_schema_fourteen.sql`，再部署 v5.0.0 image；欄位保留但 schema-13 程式不讀。Asset 5.0.1／shell v122。

### 比賽訓練課表（SPEC-119，v5.0.0）

- `backend/read_models/race_plan.py` 依目標賽事距離排出 8／10／12／16 週課表（5K／10K／半馬／全馬），起點是課表開始前 4 週的平均週跑量（最低以 15 km 起算），累積週每週最多加 10%、每 4 週一次恢復週（8 成），高峰後減量，最後一週是比賽週。最長一次每週最多加 10%（至少 1 km）、不超過當週一半，全程上限依距離為 10／14／19／32 km。
- 課表開始後起點就固定，已過的週次不會因為之後的紀錄改變；每週以路跑與越野跑（不含健行與步行）對照實際跑量與最長一次，達到 9 成算達成、跑量 6 成算部分完成。
- `GET /api/analytics/race` 新增 `plan`；AI 工具 `race_training_plan` 回傳同一份資料。前端在比賽準備卡片下方顯示課表與說明。
- 沒有 schema 變更，API 只新增欄位。Asset 5.0.0／shell v121、schema 13 不變，可直接回滾至 v4.29.14 image。

### AI 模型清單的排行榜備援（SPEC-118，v4.29.14）

- `backend/llm.py` 的 `_fetch_free_models` 先取本日總使用量前 50 名中的免費工具模型；交集為空時，改取整份當日排行榜中用量最高的 5 個免費工具模型（`_FALLBACK_MODEL_LIMIT`）。
- 價格與工具支援仍以即時目錄為準，不在當日排行榜上的模型不列入；整份排行榜都沒有時，仍沿用一小時內的舊清單，之後停止 AI 呼叫。

Asset 4.29.14／shell v120、schema 13 不變，可直接回滾至 v4.29.13 image。

### 現役與退役跑鞋表格對齊（SPEC-117，v4.29.13）

- 退役跑鞋表格新增「預估退役」欄，退役鞋顯示「已退役」；兩張表改由 `app-dashboard.js` 的 `shoeTableRow` 產生，並共用 `shoe-list-table` 的 `<colgroup>` 欄寬（`06-shoes.css`）。
- 退役鞋仍不預估退役日（SPEC-055），API 與資料不變。

Asset 4.29.13／shell v119、schema 13 不變，可直接回滾至 v4.29.12 image。

### 單一使用者的宣告歸位（SPEC-115，v4.29.11）

- `BRAND_COLORS` 從 `app-state.js` 移到 `app-dashboard.js`；`byDate`（`app-state.js`）與 `fmtMoney`（`app-dashboard.js`）移到 `app-spending.js`；`monthRuns` 從 `app-runs.js` 移到 `app-run-insights.js`。
- 其餘單一使用者的名稱是模組 API、初始化函式或鏡像常數，刻意保留。`scripts/architecture_ratchet.json` 為 166 個名稱、0 對、沒有長函式。

Asset 4.29.11／shell v117、schema 13 不變，可直接回滾至 v4.29.10 image。

### 前端沒有超過 80 行的函式（SPEC-114，v4.29.10）

- `app-shoe-charts.js` 的 `renderShoeTimeline`、`app-reports.js` 的 `generateReport`、`app-local-store.js` 的 `openLocalWorkspaceStore`、`runtime/workspace-controller.mjs` 的 `createWorkspaceController` 拆成具名步驟。
- `scripts/architecture_ratchet.json` 的 `long_functions` 清空；本機資料庫仍是 `running-shoes-workspace` v1，紀錄格式不變。

Asset 4.29.10／shell v116、schema 13 不變，可直接回滾至 v4.29.9 image。

### 介面動作由功能自行登記（SPEC-113，v4.29.9）

- `app-lifecycle.js` 新增 `UI_ACTIONS` 登記表與 `registerUiActions()`；88 個動作搬到擁有處理函式的 21 個 script，`app-actions.js` 只剩委派分派，並在所有功能載入後凍結表格。
- 重複的動作名稱或凍結後的登記會丟出錯誤，不會被靜靜忽略。`scripts/architecture_ratchet.json` 為 170 個名稱、0 對。
- 同版也包含 SPEC-112（前端測試替身優先）。

Asset 4.29.9／shell v115、schema 13 不變，可直接回滾至 v4.29.8 image。

### 前端函式長度上限（SPEC-111，v4.29.8）

- `check_architecture.frontend_function_lengths()` 與 `function_length_violations()`：前端頂層函式上限 80 行，`scripts/architecture_ratchet.json` 的 `long_functions` 記錄仍超過的 4 個函式與行數。
- `app-agent.js` 的 `sendAgentMessage` 拆出 `showAgentRequest`、`createAgentTurn`、`handleAgentEvent` 與各事件處理、`finishAgentAnswer`、`showAgentFailure`；`app-shoe-charts.js` 的 `renderCharts` 拆出四張圖的函式。
- 同版也包含 SPEC-110（`scripts/`、`unit_tests/` 套用 C901）。

Asset 4.29.8／shell v114、schema 13 不變，可直接回滾至 v4.29.7 image。

### 登入身分單一寫入點（SPEC-109，v4.29.7）

- `app-session.js` 新增 `startAuthSession()`、`endAuthSession()`；`app-auth.js` 不再直接改寫身分，登入操作的世代改以 `captureAuthSession()` 讀取。
- `check_architecture.session_write_violations()` 擋住 `app-session.js` 以外的身分寫入。
- `reportLoadRequestId`、`reportLoadController`、`reportGenerationRequestId` 移到 `app-reports.js`，`shoeAnalyticsRequestId` 移到 `app-run-insights.js`。`scripts/architecture_ratchet.json` 為 237 個名稱、0 對。

Asset 4.29.7／shell v113、schema 13 不變，可直接回滾至 v4.29.6 image。

### 登入身分獨立與跑步草稿登記（SPEC-108，v4.29.6）

- 新 script `frontend/app-session.js`（在 `app-state.js` 之後載入）擁有 `authToken`、`currentUser`、`authGeneration` 與 `captureAuthSession()`／`isCurrentAuthSession()`／`requireAuthSession()`；`app-auth.js` 只留登入表單與帳號切換。
- 401：`app-api.js` 同步發出 window 事件 `auth-session-expired`，`app-auth.js` 監聽後登出並顯示登入畫面。
- `app-auth.js` 新增 `onAuthView()`；`app-workspace.js` 新增 `registerWorkspaceRuns()`，跑步編輯改用 `registerWorkspaceEditor('run', …)`。
- 前端沒有互相使用的 script；`scripts/architecture_ratchet.json` 為 240 個名稱、0 對、0 個複雜度豁免。

Asset 4.29.6／shell v112、schema 13 不變，可直接回滾至 v4.29.5 image。

### 草稿由功能向工作區登記（SPEC-107，v4.29.5）

- `app-workspace.js` 新增 `registerWorkspaceForm()`、`registerWorkspaceEditor()`、`onWorkspaceModalOpen()`；`app-goals.js` 登記目標表單、`app-shoes.js` 登記鞋款編輯、`app-account.js` 登記 Email 區塊。
- 本機草稿格式不變，舊版存下的目標與鞋款草稿照常還原。`scripts/architecture_ratchet.json` 為 241 個名稱、7 對。

Asset 4.29.5／shell v111、schema 13 不變，可直接回滾至 v4.29.4 image。

### 資料快取重設由功能登記（SPEC-106，v4.29.4）

- `app-resources.js` 新增 `registerResourceCache()`；`app-spending.js` 與 `app-goals.js` 登記各自的失效重設，bridge 不再改寫功能的狀態。
- `refreshCoreData()` 移到 `app-core.js`；資料到達 hook 改為 `arrived(resource, value, current)`，`app-workspace.js` 以它對帳草稿。
- 登記函式（`registerPanel`、`registerResourceReader`、`registerDataHooks`）移到最早載入的 `app-lifecycle.js`：工作區在 `app-core.js` 之前載入，載入時就要登記；`architecture-check` 新增 `load_order_violations()`，script 載入時只能呼叫較早載入的函式。`scripts/architecture_ratchet.json` 為 244 個名稱、10 對。

Asset 4.29.4／shell v110、schema 13 不變，可直接回滾至 v4.29.3 image。

### 後端複雜度歸零與前端共用工具（SPEC-102～105，v4.29.3）

- 後端：帳號匯入（SPEC-102）、AI 對話／資料庫遷移／模型呼叫（SPEC-103）與其餘 8 個函式（SPEC-104）拆成具名步驟，後端沒有任何函式超過複雜度 10，`# noqa: C901` 歸零；行為、錯誤訊息、SQL 與遷移順序不變。
- 前端（SPEC-105）：`getThemeColor()` 移到 `app-state.js`、`reviewCard()` 移到 `app-charts.js`；比賽準備以 `registerPanel('monthly', …)` 登記，比賽表單以 `onRaceGoalShown()` 接收目標。`scripts/architecture_ratchet.json` 為 244 個名稱、13 對、0 個複雜度豁免。

Asset 4.29.3／shell v109、schema 13 不變，可直接回滾至 v4.29.2 image。

### 畫面殼層改由功能自行註冊（SPEC-101，v4.29.2）

- `app-core.js` 新增 `registerPanel()`、`registerResourceReader()`、`registerDataHooks()`；`renderActivePanel()`、`switchTab()`、`invalidatePanels()` 與 `loadData()` 只執行已登記的 hook，不再以名稱呼叫功能函式。
- 跑步紀錄的讀取與套用移到 `app-runs.js` 的 `runsResourceReader()`；月報分頁的載入移到 `app-reports.js`，目標表單基準移到 `app-goals.js`；`localDateISO()` 移到 `app-state.js`。
- 同版也包含 SPEC-099（閒置改為 suspend）與 SPEC-100（`architecture-check` 的耦合基準與後端 C901 複雜度規則）。`scripts/architecture_ratchet.json` 降為 244 個名稱、16 對。

Asset 4.29.2／shell v108、schema 13 不變，可直接回滾至 v4.29.1 image。

### 健行與步行不出現在跑步畫面（SPEC-098，v4.29.1）

- `read_models/runs.month_run_summary` 只彙總 `TRAINING_RUN`：`calendar` 與 `shoe_usage` 不再含健行與步行（總數本來就只算跑步）。`list_runs` 不變。
- `highlights.shoe_distance_mix` 只算 `TRAINING_RUN`；`shoe_statistics` 的最近 12 筆多回 `activity_type`。
- 前端摘要尚未回來時的暫時計算同樣只算跑步；單鞋分析標題改為「最近使用」。

Schema 13 不變，可直接回滾至 v4.29.0 image。

### 步行類型與 Strava 健行／步行選擇匯入（SPEC-097，v4.29.0）

- `run_metrics.ACTIVITY_TYPES` 加入 `walk`；訓練與配速類型不變，所以步行和健行一樣只計入鞋子。Strava `Walk`／步行 → `walk`。
- `POST /api/runs/import/strava/preview` 與 `/api/runs/import/strava` 新增 `include_walks_hikes`（預設 false）。預覽多回 `walk_hike_count`、`walk_hike_km`、`walk_hike_included`，匯入多回 `skipped_walk_hike`。
- `_migrate_schema_thirteen` 與 `scripts/rollback_schema_thirteen.sql` 改以 `activity_type NOT IN ('road', 'trail')` 移動里程，涵蓋步行。

Schema 13 不變。回滾到 v4.28.0 前先執行 `UPDATE runs SET activity_type = 'hike' WHERE activity_type = 'walk';`（v4.28.0 不認得 `walk`，兩者統計規則相同）。

### 運動類型（SPEC-096，v4.28.0）

- Schema 13：`runs.activity_type VARCHAR NOT NULL DEFAULT 'road'`，值為 `road`／`trail`／`hike`（Pydantic 驗證）。既有紀錄為 `road`，所有統計不變。
- `run_metrics.TRAINING_ACTIVITY_TYPES`（road、trail）決定月跑量、目標、熱力圖、連續天數、每週負荷、年度回顧、月報與跑步總計；`PACE_ACTIVITY_TYPES`（road）決定配速趨勢、月平均配速、比賽準備度與單鞋平均配速；鞋子里程、退役預估、輪替時間軸日期與選鞋建議看所有類型。輪替時間軸的 `km`／`run_count` 只算跑步，健行併入 `other_km`。
- `monthly_mileages.km` 改為 `adjustment_km` 加上該月路跑與越野跑；健行只寫入鞋子里程。改類型時以「舊值扣回、新值加上」調整月份。
- 帳號備份 v5 的 run 多了 `activity_type`；v1–v4 不得帶非路跑類型，fingerprint 不含此欄位以維持舊預覽相容；以舊備份合併時不覆寫既有類型。
- Strava：`TrailRun`／越野跑 → trail，`Hike`、`Walk`、健行、步行 → hike；其他活動照舊略過。

回滾：停止寫入並驗證 schema-13 備份後執行 `scripts/rollback_schema_thirteen.sql`（把健行里程加回 `monthly_mileages`，保留欄位，版本標記回 12），再回到 v4.27.2 image；再次升級時 migration 會把健行里程扣回。v5 備份無法匯入 v4.27.2。

### 核心資料搬進 native store（SPEC-095，v4.27.2）

- `runtime/core-data.mjs` 新增 `createCoreDataStore()`：唯讀 `view`（getter、凍結），`apply()` 只替換該資源的欄位並凍結其複本，`reset()` 回到預設值。
- `app-state.js` 的 7 個核心資料全域變數改為 `let coreData`（凍結佔位物件）；`app-resources.js` 以 `useCoreDataStore()` 安裝 store，`applyCoreResource()` 是唯一的寫入點。12 個 script 改讀 `coreData.<field>`。
- `check_architecture.core_data_violations()` 取代 `core_data_writers()`，另外找出讀取已移除全域變數的行。
- 前端測試 helper 以 `seedCoreData()` 把 fixture 放進真正的 store。

Asset 4.27.2／shell v104、schema 12 不變，可直接回滾至 v4.27.1 image。

### 前端核心資料只有一個寫入點（SPEC-094，v4.27.1）

- 新 native module `frontend/runtime/core-data.mjs`：`coreDataPatch()` 定義鞋款（排序成新陣列）、月跑量（挑選顯示年份）、目標、Strava 匯入紀錄與支出（格式檢查）各自寫入哪些欄位，`coreDataDefaults()` 是登出重設的預設值。
- `app-resources.js` 的 `applyCoreResource()`／`resetCoreData()` 是唯一寫入點；`app-core`、`app-workspace`、`app-goals`、`app-spending`、`app-strava` 改呼叫它，`render()` 不再就地排序。`dashboard-data` 重設移到 `app-resources.js`，年份選擇的重設改名為 `dashboard-selection`。
- `check_architecture.core_data_writers()` 讓其他 script 寫入這些全域變數時 `architecture-check` 失敗。

Asset 4.27.1／shell v103（多一個 native module）、schema 12 不變，可直接回滾至 v4.27.0 image。

### 整體審查修正（SPEC-093，v4.27.0）

- 前端 `appCalendarDate()`／`localDateISO()` 依 `APP_UTC_OFFSET_MINUTES`（台灣 UTC+8，與 `backend/clock.py` 相同）計算日期，不再用裝置時區。
- `services/runs.update_run` 只改距離時檢查已記錄時間的配速；`accounts.register` 只讓全新部署（open 模式、沒有任何帳號）的第一個帳號註冊管理員名稱；`accounts.username_key()` 只轉換 A–Z 大小寫，與 `uq_users_username_lower` 索引一致；`delete_account` 刪除以帳號 id 命名的限流紀錄；重設密碼寄信上限以 `email_codes.attempt_key()` 為 key。
- `auth.get_current_user` 要求 `aid`；`email_codes.code_key()` 衍生驗證碼專用金鑰，部署當下尚未使用的驗證碼失效。
- `llm.LLMConfig` 由 `create_app` 以 `Settings.openrouter_api_key`、`OR_MODEL`、`LLM_MAX_OUTPUT_TOKENS` 設定；環境變數名稱不變。Agent 串流開始前與每次工具呼叫後歸還資料庫連線。
- `read_models/rounding.round_metric` 改為四捨五入，read model 統一使用；`agent.py` 的轉接函式移除。

Asset 4.27.0／shell v102、schema 12 不變，可直接回滾至 v4.26.1 image（回滾後新版發出的驗證碼同樣失效）。

### 程式碼審查修正（SPEC-092，v4.26.1）

- 預覽的 `gear_groups` 為每個衝突活動的裝備建立群組並加上 `conflict_count`（`count`／`km` 仍只算可直接匯入的活動）。
- `strava_import.DuplicateConflictLinkError` 在同一筆手動紀錄被選兩次時丟出，`POST /api/runs/import/strava` 回 400「同一筆手動紀錄只能連結一個 Strava 活動」；其他不符的選擇仍回 409。
- `routers/errors.CodedHTTPException` 讓註冊名額已滿回 `error.code = "capacity"`。
- 前端衝突狀態列、重複連結檢查，以及「登出所有裝置」的重入保護。

Asset 4.26.1／shell v101、schema 12 不變，可直接回滾至 v4.26.0 image。

### Strava 與手動紀錄衝突時讓使用者選擇（SPEC-091，v4.26.0）

- `strava_import.manual_matches` 的衝突帶 `duration_seconds`、`gear`、`candidate_run_ids`（當天未被自動連結的手動紀錄）；新的純函式 `resolve_conflicts` 驗證並套用選擇，連結時只在距離接近且配速合理時補時間。
- 預覽新增 `manual_conflicts`（含候選紀錄的距離、時間、鞋名）；`manual_conflict_samples` 格式不變。
- `POST /api/runs/import/strava` 新增選填 form 欄位 `conflicts`（`{"<strava_id>": "skip" | "import" | <run_id>}`）。格式錯誤回 400，選擇與目前資料不符回 409，整筆匯入不套用。
- 前端在鞋款配對下方逐筆列出衝突與下拉選單。

Asset 4.26.0／shell v100、schema 12 不變，可直接回滾至 v4.25.2 image；舊版忽略 `conflicts` 欄位，衝突照舊略過。

### 模組解耦（SPEC-090，v4.25.2）

- `backend/analytics.py` → `read_models/insights.py`、`backend/goals.py` → `read_models/goal_progress.py`、`backend/reports.py` → `read_models/report_snapshot.py`，內容不變；原本只檢查 `reports.py` 的架構規則改由 read models 共同規則涵蓋。
- `notify_password_changed` 從 `routers/auth.py` 移到 `routers/password_notices.py`；`check_architecture.router_cross_imports()` 讓 route module 互相 import 時失敗。
- 前端 `app-trend-charts.js`（熱力圖、每週跑量與長距離、星期分布、年度累計）與 `app-race-goal.js`（目標賽事表單）在原檔之後載入；shell 多兩個資產。
- `llm.py` 的模型快取與設定刻意維持 process-wide，理由見 SPEC-090 Non-goals。

Asset 4.25.2／shell v99、schema 12 不變，可直接回滾至 v4.25.1 image。

### 內建前端函式庫納入稽核與跑鞋索引（SPEC-089，v4.25.1）

- `package.json` devDependencies 加入 `chart.js 4.4.7` 與 `marked 15.0.12`，只供稽核與測試比對，瀏覽器仍載入 `frontend/vendor/`。升級內建檔案時要一起更新 `package.json` 與鎖定檔，否則 `unit_tests/test_vendored_libraries.py` 會失敗。
- `scripts/task.py dependency_audit_commands()`：`verify` 與 `audit-deps` 先跑 `pip_audit`，再跑 `npm audit --package-lock-only --audit-level=moderate`。
- `migrations._ensure_lookup_indexes` 在啟動時建立 `idx_shoes_user_id`（`IF NOT EXISTS`），`models.Shoe` 宣告同名索引；schema 仍是 12。
- 這一版也帶上 MIT `LICENSE`。

Asset 4.25.1／shell v98、schema 12 不變，可直接回滾至 v4.25.0 image；舊版不受索引影響，不需要回滾 SQL。

### 登出所有裝置與註冊不洩漏帳號名稱（SPEC-088，v4.25.0）

- 新增 `POST /api/auth/logout-all`：`accounts.logout_everywhere` 在帳號的寫入交易裡把 `token_version` 加 1，所有舊 token（包括送出請求的這一個）下一次請求回 401。前端在「資料與同步」新增區塊，成功後才清除這台的登入。
- `accounts.register` 在邀請制下先兌換邀請碼，再檢查名稱、管理員名稱與名額；被拒時整個交易回滾，邀請碼不會被用掉。無效邀請碼一律回 `Invalid invite code`。

Asset 4.25.0／shell v97、schema 12 不變，可直接回滾至 v4.24.2 image；舊版沒有這個 API，按鈕會顯示失敗訊息。

### 登入綁定帳號、Actions 釘選與瀏覽器儲存（SPEC-087，v4.24.2）

- `accounts.login` 簽發的 token 多帶 `aid`（帳號的 `backup_id`），`auth.get_current_user` 在 `aid` 與帳號不符時回 401 `Session expired; please log in again`。`users.id` 沒有 AUTOINCREMENT，最新的帳號刪除後同名重新註冊會拿到相同的 id 與 `token_version`，只靠名稱和版本分不出來。沒有 `aid` 的舊 token 照常接受，最遲 2026-11-27 全部到期。
- workflow 與 `browser-setup` composite action 的 `uses:` 改為 `owner/repo@<commit SHA> # vX.Y.Z`，釘選的就是原本主版本標籤指向的 commit；Dependabot 會一併更新 SHA 與註解。
- `app-state.js` 新增 `readStoredValue`／`writeStoredValue`／`removeStoredValue`／`isLocalStorageEvent`，登入狀態、主題偏好與 Strava 日期範圍的寫入改走這些函式；瀏覽器封鎖網站資料時 app 照常啟動，登入只存在頁面記憶體。
- 403 的 `error.code` 從 `capacity` 改為 `forbidden`（管理員 API 與註冊名額已滿都是 403）；`detail` 不變，前端沒有讀 `error.code`。

Asset 4.24.2／shell v96、schema 12 不變，可直接回滾至 v4.24.1 image；舊版會忽略 token 裡的 `aid`。

### 思考秒數從這一輪開始算（SPEC-086，v4.24.1）

- `createAgentReasoning(container, before, startedAt)` 改由呼叫端傳入這一輪的起點（`waitStartedAt`：送出訊息時，`tool_done` 與 `reasoning_start` 時重設），不再以第一個 `thinking` 事件為起點。免費模型多半在排隊與處理 prompt 時花掉大部分時間，思考內容常在最後才一口氣送到，舊算法因此顯示「已思考 1 秒」。

Asset 4.24.1／shell v95、schema 12 不變，可直接回滾至 v4.24.0 image。

### AI 對話即時顯示思考過程（SPEC-086，v4.24.0）

- `llm.call_llm_stream(include_reasoning=True)` 把 OpenRouter 串流的 `delta.reasoning`（沒有時讀 `reasoning_details` 的文字與摘要，加密內容略過）以 `ReasoningText` 產出，不併入回答 `content`；預設 `False`，月報不受影響。請求不帶 `reasoning` 參數，各模型維持原本的推理設定。
- Agent SSE 新增 `{"type": "thinking"}` 事件；思考內容不進入工具標記解析、下一輪 prompt 與對話歷史。舊前端會忽略這個事件。
- `app-agent.js` 每輪模型呼叫建立一個 `<details class="agent-reasoning">`，以純文字累加、回答或工具開始時收合並顯示秒數；空泡泡顯示「思考中… N 秒」，工具完成後重新計時。

Asset 4.24.0／shell v94、schema 12 不變，可直接回滾至 v4.23.1 image。

### 寄信憑證、管理員名稱與驗證碼次數（SPEC-085，v4.23.1）

- `mailer.smtp_mailer` 以 `ssl.create_default_context()` 做 STARTTLS；正式映像已含系統 CA。若憑證驗證失敗，綁定 email 會回 503「寄信失敗」，忘記密碼照常回同樣訊息並在 log 記下錯誤類型。
- `accounts.register` 在邀請制下把 `ADMIN_USERNAMES` 裡的名稱視為已被註冊（同一個寫入交易，邀請碼不消耗）；`accounts.delete_account` 拒絕管理員（400 `Admin accounts cannot be deleted`）。`open` 模式不受影響。
- `email_codes._redeem` 先以條件式 UPDATE 計入一次，再比對雜湊；`rate_limits.enforce_code_attempt_limit` 的 `code-attempt` 視窗每個帳號每天 10 次（重設以帳號 id 為 key，帳號與 email 共用；綁定以登入帳號為 key）。被攻擊的帳號當天可能無法用 email 重設，仍可用密碼登入或請管理員產生臨時密碼。

Asset 4.23.1／shell v93、schema 12 不變，可直接回滾至 v4.23.0 image；`code-attempt` 限流桶 24 小時後自動清除。

### 新帳號引導（SPEC-084，v4.23.0）

- 新增 `frontend/app-onboarding.js`：三步完成狀態由已載入的鞋子、月跑量（任何月份大於 0 km）與 `runningGoal.version > 0` 推導，沒有新 API。`app-dashboard.render` 回報到達的資源，鞋子、月跑量與目標都載入過一次才可能顯示，避免既有帳號看到閃爍；登出時清空。
- 「略過引導」存在 `localStorage` 的 `onboarding-dismissed:<小寫帳號>`；第 2 步在有鞋子前停用。

Asset 4.23.0／shell v92、schema 12 不變，可直接回滾至 v4.22.1 image。

### 密碼變更通知信（SPEC-083，v4.22.1）

- `services/email_codes.notify_password_changed` 依帳號或 email 找到使用者，有綁定 email 才寄通知；`routers/auth.change_password`、`confirm_password_reset` 與 `routers/admin.reset_password` 在服務成功後呼叫。`mailer.deliver_later` 把寄信排在回應之後並吞掉寄信錯誤（已記 log），忘記密碼的驗證碼也改用它。
- 登入／註冊頁新增同一組「淺色／深色／跟隨系統」按鈕（SPEC-082），`applyTheme` 同步兩處的 `aria-pressed`。
- 正式站以 `fly secrets unset` 移除 `MIGRATION_PASSWORD`：正式資料庫早已完成舊版升級，也沒有啟用 `SEED_DATA`。

Asset 4.22.1／shell v91、schema 12 不變，可直接回滾至 v4.22.0 image（回滾不需要 `MIGRATION_PASSWORD`）。

### 淺色／深色／跟隨系統（SPEC-082，v4.22.0）

- 原本只有一顆亮色／暗色切換按鈕、預設暗色。側邊欄改成三選一的分段按鈕（`aria-pressed` 標示目前選擇），偏好 `light`／`dark`／`system` 存在 `localStorage`，無效值視為 `system`。
- `app-core.resolveTheme` 依偏好與 `prefers-color-scheme` 決定顯示的主題，`setThemePreference` 只在顯示的主題改變時重畫圖表，並監聽裝置的淺色／深色切換；`meta[name="theme-color"]` 跟著更新。啟動 inline script 依同樣規則加上 `boot-light`，CSP hash 已重新產生。
- 沒存過偏好的裝置從「預設暗色」變成「跟隨系統」。

Asset 4.22.0／shell v90、schema 12 不變，可直接回滾至 v4.21.3 image；存成 `system` 的裝置在舊版會顯示暗色。

### 個人資料清理第二輪（SPEC-081，v4.21.3）

- 比賽準備的測試、版面假資料與 README 範例原本照抄站長真實的比賽日期、目標與參考成績，改成虛構的 12/13 半馬、10 km 52:00（28°C），相關預估與長距離期限重新計算；Strava 匯入測試裡的真實跑步也換掉。
- 時間輸入提示改為 `5200 → 52:00`，參考距離提示改為 10。
- `seeding.py` 與舊版資料庫升級（`migrations.py`）的預設帳號改為 `Demo`。正式站早已升級，不受影響；只有從非常舊的資料庫升級時，帳號名稱會是 `Demo`。
- 邀請碼範例改為 `RUNNER24`；README 的 clone 網址改成 `<你的 GitHub 帳號>`，CHANGELOG 移除指向 GitHub 帳號的發版連結（docs-check 不接受相對連結）。

Asset 4.21.3／shell v89、schema 12 不變，可直接回滾至 v4.21.2 image。

### 公開 repo 的個人資料清理（SPEC-081，v4.21.2）

- `backend/seeding.py` 原本是站長真實的 8 雙鞋（尺寸、購買日、價格）與 2023 年起的月跑量，改成虛構資料；只有 `SEED_DATA=true` 的新資料庫會用到。
- 共用測試資料改成虛構的價格、尺寸與月跑量；管理員備註提示改為「例如：給跑友」，尺寸提示改為 `us10/28cm`。
- CHANGELOG、版本說明、規格、README 與程式註解的真實總計、單鞋里程與鞋名改成性質相同的虛構例子。git 歷史未改寫（`main` 不允許 force push），舊 commit 仍可查到。

Asset 4.21.2／shell v88、schema 12 不變，可直接回滾至 v4.21.1 image。

### 移除登入頁的更改密碼（SPEC-080，v4.21.1）

- 登入頁的「更改密碼」表單與新的「忘記密碼？」並排、容易混淆，已移除（`change-form`、`showChangeForm`、`handleChangePassword`）。登入後的「資料與同步」新增「更改密碼」，`app-account.changePassword()` 以目前帳號呼叫既有的 `POST /api/auth/change-password`；不帶 token，打錯目前密碼的 401 不會被當成登入過期。管理員臨時密碼的提示改指向這裡。
- 公開 README 的備份範例路徑不再含站長的本機帳號名稱。

Asset 4.21.1／shell v87、schema 12 不變，可直接回滾至 v4.21.0 image。

### Email 驗證碼找回密碼（SPEC-079，v4.21.0）

- 忘記密碼先前只能請管理員產生臨時密碼。現在使用者可以在「資料與同步」綁定 email，登入頁「忘記密碼？」用帳號或 email 收 6 位數驗證碼重設密碼，舊 token 全部失效。
- `backend/mailer.py` 以 STARTTLS 登入 Gmail SMTP（`SMTP_USERNAME`／`SMTP_PASSWORD`，應用程式密碼的空格會自動移除），由 `create_app` 注入 `app.state.mailer`；沒有設定時為 `None`，`/registration` 回 `mail_enabled: false`，Email 區塊隱藏、「忘記密碼」提示找管理員，相關 API 回 503。登入頁啟動時不發 API 請求（打開「忘記密碼」才查詢），PWA 離線啟動與網路靜止檢查不受影響。log 只記錄失敗類型。
- `services/email_codes.py`：驗證碼只存以 `SECRET_KEY` 為金鑰的 HMAC，10 分鐘有效、錯 5 次失效、用過刪除；同一 email 不能綁兩個帳號。忘記密碼的請求不論帳號或 email 是否存在都回 `{"ok": true}`，信以 BackgroundTasks 在回應後寄出，寄信失敗也不改變回應。
- `rate_limits.enforce_mail_limits`：每個 IP 10 分鐘 5 封、每個目標帳號 10 分鐘 3 封、全站每小時 100 封。
- 舊版資料庫的 legacy 升級路徑也會先補上 `users.email`，避免以目前的 ORM 讀取使用者時缺欄位。

Schema 12。回滾：停止寫入並備份後執行 `scripts/rollback_schema_twelve.sql`（保留欄位與資料表、移除 email 索引），再部署 v4.20.4 image。

### 異地備份的解密檢查修正（SPEC-078，v4.20.4）

- 第一次手動執行時快照下載、還原演練與加密都成功，但 `openssl … | tar -tzf - | grep -Eq` 在 `grep` 找到第一筆就結束，`tar` 回報 `stdout: write error`，`pipefail` 讓整步失敗、沒有上傳。改為先把解密後的清單存成變數，再逐一確認資料庫、checksum 與 manifest。

Asset 4.20.4／shell v85、schema 11 不變。

### 每日加密異地備份（SPEC-078，v4.20.3）

- 自動備份先前只有部署前、放在同一個 Fly volume 的快照。新的 `.github/workflows/offsite-backup.yml` 每天以既有的 `scripts/offsite_backup.py` 把快照下載到 runner 暫存目錄（checkout 之外），驗證並做隔離還原演練，再用 `openssl enc -aes-256-cbc -pbkdf2 -iter 600000` 加密、刪除明文、先解密驗證，只上傳 `.tar.gz.enc`（保留 30 天）。
- repo 公開，所以第一步就檢查 `BACKUP_PASSPHRASE`（至少 20 字元），缺少就失敗；workflow 只有 `contents: read`，log 只印檔名與大小。
- 正式站程式沒有變更。

Asset 4.20.3／shell v84、schema 11 不變；停用 workflow 即可回滾。

### 側邊欄的邀請碼管理入口（SPEC-077，v4.20.2）

- 管理員面板原本是「資料與同步」最下面的摺疊區塊，不好找。現在側邊欄「資料與同步」旁有「邀請碼管理」按鈕（`app-account.refreshAdminEntry` 依 `/auth/me` 的 `is_admin` 顯示），開啟 `templates/admin-modal.html` 的獨立視窗；關閉時清掉一次性的邀請碼與臨時密碼。權限仍由後端判斷。

Asset 4.20.2／shell v83、schema 11 不變，可直接回滾至 v4.20.1 image。

### 自訂邀請碼（SPEC-076，v4.20.1）

- 註冊表單的提示「例如 K7QM-3XPA」看起來像真的邀請碼，改為「向管理員索取」。
- `InviteCreate.code` 選填：`invites.create_invite` 去掉空白與符號、轉大寫，接受 4～20 個 ASCII 英數字，重複回 409；`redeem_invite` 接受同樣的長度範圍。自訂碼仍只存 SHA-256，面板提醒自訂碼比較好猜。

Asset 4.20.1／shell v82、schema 11 不變，可直接回滾至 v4.20.0 image；舊版只接受 8 碼，自訂碼在回滾期間無法使用。

### 邀請制註冊與帳號管理（SPEC-075，v4.20.0）

- 註冊先前對所有人開放（上限 100 個帳號）。`REGISTRATION_MODE` 預設為 `invite`，無法辨識的值一律視為 `closed`；`GET /api/auth/registration` 讓註冊表單決定是否顯示邀請碼欄位。邀請碼 8 碼（排除 0／O、1／I／L），只存 SHA-256；註冊在同一個交易扣用，失敗的註冊不會用掉邀請碼。
- 管理員由 `ADMIN_USERNAMES`（Fly secret）決定，`routers/admin.py` 對其他帳號回 403。管理員可產生、查看、停用邀請碼，並以 `accounts.admin_reset_password` 產生臨時密碼（同時讓對方的 token 失效），在 email 找回密碼完成前先用這個方式協助。
- `accounts.delete_account` 重新檢查密碼（打錯回 400，不會被當成登入過期而登出），在單一交易內依 metadata 由子表到父表刪除所有含 `user_id` 的資料表，最後清掉刪除時產生的稽核紀錄與使用者本身。邀請碼不屬於任何帳號，刪除管理員帳號不受影響。
- 帳號名稱不分大小寫：`accounts.find_user` 以 `lower(username)` 查詢，schema 11 在沒有大小寫重複時加上唯一索引；登入失敗鎖定以 case-fold 後的名稱計算。
- AI 每個帳號每天的預設上限 50 → 20 次。登入與註冊頁新增隱私說明。

Schema 11。回滾：停止寫入並備份後執行 `scripts/rollback_schema_eleven.sql`（保留 `invites`、移除名稱索引），再部署 v4.19.4 image；舊版會恢復開放註冊。

### 登入耗用的 CPU 與 Strava 上傳記憶體（SPEC-074，v4.19.4）

- bcrypt cost 12 在本機每次約 0.2 秒，Fly 共用 CPU 更慢。原本登入、註冊、改密碼的全站上限每分鐘 300 次，等於每分鐘 60 秒以上的 CPU；預設改為每個 IP 20 次、全站 60 次。被攻擊時正常使用者可能要等一分鐘才能登入。
- `routers/strava.strava_upload_slot()` 比照備份還原的 `restore_slot`，每個程序同時只解析一個 Strava CSV，忙碌立即回 429（`Retry-After: 5`）；取得之後才消耗 `enforce_strava_upload_limits()` 的帳號視窗（預設每分鐘 10 次）。

Asset 4.19.4／shell v80、schema 10 不變，可直接回滾至 v4.19.3 image。

### 被大量請求灌爆時的防護（SPEC-073，v4.19.3）

- 先前只有登入、註冊、AI 與備份預覽有頻率限制。`middleware.ApiRateLimitMiddleware` 現在對每個 `/api/` 請求檢查來源位址每分鐘的上限（預設 600），在驗證、session 與路由之前回 429；計數放在記憶體（`ApiRequestLimiter`，最多 10,000 個位址），不寫 SQLite，避免灌爆時每個請求都要搶唯一的 writer。靜態檔、首頁與健康檢查不受限。
- `fly.toml` 新增 `[http_service.concurrency]`（requests，soft 25／hard 50），超過時由 Fly 代理排隊或拒絕，不讓唯一一台 256 MB 機器被湧入的請求用光記憶體。
- `client_address` 從 `rate_limits` 移到 `middleware`，兩種限流用同一個位址判斷。

Asset 4.19.3／shell v79、schema 10 不變，可直接回滾至 v4.19.2 image。

### 過去年份的圖表看得到全年（SPEC-072，v4.19.2）

- 年度月跑量對比先前把沒有月跑量資料的月份當成空白（`spanGaps: false`），2024 年從 9 月才有資料時，線只從 9 月畫起。`yearOverYearSeries` 依 `localDateISO()` 判斷已開始的月份：過去的年份 12 個月都補 0，今年補到本月，之後的月份與未來年份仍為空白。
- 每週跑量與每週最長一次先前固定是年份最後 16 週。`GET /api/analytics/trends` 新增選填的 `weeks_end`，`trends.weekly_window` 把視窗限制在這一年內並回傳 `weekly_window: {end, has_earlier, has_later}`；前端兩張圖共用「‹ 較早／較晚 ›」，換年份時回到最近 16 週。AI 工具仍取最近 16 週。
- 只有今天所在的週叫「本週」；過去年份被 12/31 截斷的最後一週在提示框標示「只算到 12/31」，說明文字不再出現「本週 0.0 km」。

Asset 4.19.2／shell v78、schema 10 不變，可直接回滾至 v4.19.1 image。

### 公開站台的 AI 每日額度與防護補強（SPEC-071，v4.19.1）

- 註冊開放（上限 100 個帳號），AI 先前只有每分鐘限額，任何帳號都能整天呼叫並消耗 OpenRouter 額度。現在 `rate_limits.enforce_agent_request_limits` 在同一交易再消耗每帳號（預設 50）與全站（預設 200）兩個 24 小時視窗，滿了回 429 並附 `Retry-After`。限流桶的保留時間從 1 小時改為 24 小時，模型刷新冷卻上限維持 3600 秒。
- 正式環境的 `create_app` 不再掛載 `/docs`、`/redoc`（回 JSON 404）；`/openapi.json` 保留，因為 `release-check` 用它比對部署後的路由契約。
- `SECURITY_HEADERS` 新增 `Strict-Transport-Security: max-age=31536000; includeSubDomains`。
- 密碼至少 8 碼與登入失敗鎖定（同一 IP 對同一帳號 15 分鐘 10 次）原本就有，這版不變。

Asset 4.19.1／shell v77、schema 10 不變，可直接回滾至 v4.19.0 image。

### 跑步里程與跑鞋里程分開顯示（SPEC-070，v4.19.0）

- 跑鞋分頁的「總里程」是所有跑鞋里程的合計，包含記在鞋上的步行與健行（例如 1,456.7 km），和 Strava 個人頁的跑步總計（例如 1,234.5 km）不是同一個數字，容易誤會。
- 新增 `GET /api/runs/totals`（`run_count`、`total_km`），只讀使用者自己的跑步，包含已刪除鞋款上的跑步（刪鞋不刪跑步）。跑鞋分頁的「跑步里程」卡顯示這個合計與筆數；原「總里程」改名「跑鞋里程（含步行、健行）」，平均每 km 成本仍以跑鞋里程計算。
- 移除「需補鞋類別」卡（類別覆蓋仍在下方的類別摘要），摘要維持六張、兩欄三列的手機版面。跑步新增、編輯、刪除與 Strava 匯入後會重新讀取跑步里程。

Asset 4.19.0／shell v76、schema 10 不變，可直接回滾至 v4.18.4 image。

### 近 90 天沒穿的鞋不預估退役日（SPEC-069，v4.18.4）

- 退役預估先前在近 90 天沒有紀錄時一律改用計畫月跑量。對偶爾穿的鞋（例如一年只健行幾次的越野鞋，近 90 天 0 km），預設的 60 km／月會推算出明年就退役的日期，完全不合理。
- 現在 `forecasting.retirement_forecast` 區分兩種情況：有逐筆紀錄但近 90 天沒有 → `forecast_source: "idle_90_days"`，不給日期；從沒有紀錄的新鞋 → 仍用計畫月跑量。批次預估仍是一次查詢（同時算近 90 天里程與紀錄筆數）。單鞋分析、跑鞋清單、AI 工具共用同一結果。
- 只用 90 天判斷，不用 30 天：一個月沒穿的比賽鞋仍有近 90 天的實際月均可以參考。

Asset 4.18.4／shell v75、schema 10 不變，可直接回滾至 v4.18.3 image；`idle_90_days` 對舊前端會顯示成「依計畫月跑量」與「無法預估」。

### 跑鞋里程與 Strava 相同的捨去規則（SPEC-068，v4.18.3）

- 以實際 `activities.csv` 對照 Strava「我的鞋履」：鞋子里程是公尺欄位的合計，畫面無條件捨去到小數點第一位（例如合計 512.352 km，Strava 顯示 512.3）。App 先前四捨五入，小數點第二位為 5～9 時會多 0.1。
- `floorShoeKm`／`formatShoeMileage` 以 `Math.floor(km × 10 + 1e-6) / 10` 捨去（微小的 epsilon 避免 4.35 這類二進位浮點數被多捨一位），套用到跑鞋清單、首頁總里程卡、單鞋分析的總里程、壽命圖提示與輪替時間軸。只改顯示，資料與 API 不變。
- 匯入早已讀公尺欄位（公里欄位被 Strava 捨去到 0.01），README 補上對帳規則與步行里程的處理方式。

Asset 4.18.3／shell v74、schema 10 不變，可直接回滾至 v4.18.2 image。

### 輪替時間軸顯示鞋子里程（SPEC-067，v4.18.2）

- 時間軸先前只顯示跑步紀錄的合計，和跑鞋清單的鞋子里程不同；差距是記在鞋上、但不在跑步日誌的里程，主要是 Strava 的「步行」活動（暖身、緩和），匯入只收跑步類型。`GET /api/analytics/shoe-timeline` 每雙鞋新增 `shoe_km`（鞋子里程）與 `other_km`（鞋子里程減跑步合計），提示框顯示「鞋子里程」與「跑步 … 次｜步行與暖身 …」；差距為零或負數時只顯示跑步。
- 跑鞋清單（現役與退役）的里程顯示到小數點第一位，和 Strava 的裝備清單一致；行內編輯仍使用完整的儲存值。

Asset 4.18.2／shell v73、schema 10 不變，可直接回滾至 v4.18.1 image。

### 手機數字鍵盤輸入時間（SPEC-066，v4.18.1）

- 時間欄位用數字鍵盤（`inputmode="numeric"`），但 iOS 的數字鍵盤沒有冒號，只能打出整數分鐘。現在輸入時會從右邊每兩位自動補冒號：`5200` → `52:00`、`15959` → `1:59:59`；刪除數字也會重新分組，貼上的 `1:05:30` 不變，一、兩位數仍視為整數分鐘。跑步新增、編輯與比賽目標的三個時間欄位都適用。

Asset 4.18.1／shell v72、schema 10 不變，可直接回滾至 v4.18.0 image。

### 比賽準備（SPEC-065，v4.18.0）

- 「訓練分析」的「配速分析」改為「比賽準備」。設定目標賽事（日期、距離、目標時間）與選填的參考成績（距離、時間、氣溫）後，顯示倒數、目標配速、預估完賽與差距、長距離準備與近 8 週強度分布。
- 預估完賽以 Riegel 公式 `T2 = T1 × (D2/D1)^1.06` 計算；參考成績在 25°C 以上時標示「涼爽時通常更快」。
- 強度以目標配速為基準：輕鬆慢 45 秒以上、穩定慢 15–45 秒、比賽配速快 10 秒到慢 15 秒、更快。以整次跑步的平均配速分類，有熱身或間歇的課表會落在較慢的區間。
- 長距離門檻是比賽距離的 75%，近 8 週建議至少 2 次；最後一次長距離建議在賽前 14 天前完成，之後的建議改為減量。
- 移除月跑量與配速、累積跑量與配速、距離與配速、配速分布四張圖；`GET /api/analytics/pace` 只回傳配速趨勢（有目標時每筆帶強度）。
- 比賽目標不在 JSON 帳號備份內，也不寫入異動歷史。

Asset 4.18.0／shell v71、schema 10（新增 `race_goals`）。回滾到 v4.17.1：停止寫入並確認 schema 10 備份可讀後，以 Python
`sqlite3.Connection.executescript` 執行 [`scripts/rollback_schema_ten.sql`](../scripts/rollback_schema_ten.sql)（守衛確認目前是 10，只把 marker 改回 9），
再部署 v4.17.1 image。`race_goals` 保留，schema 9 程式不讀寫它；再次升級後沿用。

### 分頁改名與作品集 README（v4.17.1）

- 「月跑量」分頁改名為「訓練分析」，「AI」分頁改名為「AI 教練」；內容、網址與資料都不變。
- README 前半改寫為作品集介紹，原有的操作、部署與 API 說明移到「使用與維運手冊」。

Asset 4.17.1／shell v70、schema 9 不變，可直接回滾至 v4.17.0 image。

### 配速分析（SPEC-064，v4.17.0）

- 月跑量分頁新增「配速分析」，涵蓋全部紀錄、不隨年份切換：配速趨勢、月跑量與配速、累積跑量與配速、距離與配速、配速分布 5 張圖，配速軸越上面越快。
- 平均配速以時間加權計算；跑量包含沒有時間的跑步。相關係數至少 8 個點才顯示，並說明「前 3 個月平均跑量」與當月配速的關係。
- 訓練趨勢的「星期幾跑量與配速」加上每個星期幾的平均配速折線（`/api/analytics/trends` 的 `weekday[].pace`），說明列出最快與最慢的星期幾。
- 新增唯讀 API `GET /api/analytics/pace`。

Asset 4.17.0／shell v69、schema 9 不變，可直接回滾至 v4.16.1 image。

### Strava 繁中匯出的時段用語（SPEC-063，v4.16.1）

- 解析器先前只認得「上午／下午」，「晚上 11:30」等時段讀不到時間而直接使用 UTC 日期，台灣清晨的跑步被記到前一天，SPEC-062 也因日期不同而無法和手動紀錄配對。現在認得午夜、半夜、凌晨、清晨、早上、上午、中午、下午、傍晚、晚上與 24 小時制時間。
- 已因此記錯日期的紀錄，重新匯入時由 SPEC-047 的日期修正移到台灣日期；若它和手動紀錄重複，請在網頁上刪除，刪除後不會再被匯入。

Asset 4.16.1／shell v68、schema 9 不變，可直接回滾至 v4.16.0 image。

### Strava 匯入辨識手動輸入的跑步（SPEC-062，v4.16.0）

- 先前 Strava 匯入只用活動 ID 判斷重複，手動輸入的跑步會被再新增一筆，跑鞋與月跑量變成雙倍。現在同一天只有一筆距離接近（0.3 km 或 5% 以內）的手動紀錄時，活動會連結到那筆紀錄（存入 Strava 活動 ID），並在沒有時間時補上移動時間；距離、日期、鞋款與既有時間都不改，里程不變。
- 同一天有手動紀錄但距離差太多，或同天多筆無法一對一時，活動不匯入也不連結，預覽顯示筆數與例子。只有連結、沒有新活動時也可以按匯入。
- 匯入歷史的「重複」筆數包含連結與略過的活動。

Asset 4.16.0／shell v67、schema 9 不變，可直接回滾至 v4.15.0 image；已連結的紀錄在舊版被視為已匯入的 Strava 紀錄，不會重複。

### 跑步時間與配速（SPEC-060，v4.15.0）

- 新增與編輯跑步時可以選填跑步時間（`32:15`、`1:05:30` 或整數分鐘），後端依時間與距離算出配速；配速每公里須在 1:00～60:00 之間。編輯時清空欄位會刪除時間。
- 跑步列表新增「時間」「配速」欄；月份總里程卡片與單雙鞋分析顯示平均配速，以總時間 ÷ 有時間紀錄的距離計算，沒有時間的跑步不列入。
- Strava 匯入讀取 `移動時間`（沒有時用 `經過時間`）。重新匯入同一份 CSV 時，預覽顯示「另有 N 筆既有紀錄會補上跑步時間」，匯入只補還沒有時間的紀錄，不覆寫已有的時間；距離被手動改到配速不合理的紀錄會略過。
- 帳號備份升為 v4，包含跑步時間；v4 無法由 v4.14.x 以前的版本匯入。合併匯入時，備份裡沒有時間的跑步不會清除既有時間。

CI 同時改為每次 push、每個 PR 與每週排程都跑完整測試（包括只改文件），`main` 只能透過 CI 全綠的 PR 合併（SPEC-061）。

Asset 4.15.0／shell v66、schema 9（`runs.duration_seconds`，既有資料為 NULL）。回滾到 v4.14.1：停止寫入並確認 schema 9 備份可讀後，以 Python
`sqlite3.Connection.executescript` 執行 [`scripts/rollback_schema_nine.sql`](../scripts/rollback_schema_nine.sql)（守衛確認目前是 9，只把 marker 改回 8），
再部署 v4.14.1 image。`duration_seconds` 欄位保留，schema 8 程式不讀寫它；再次升級後沿用已存的時間。

### 訓練趨勢的進行中週次與說明修正（SPEC-056 修訂，v4.14.1）

- 「每週最長一次」的近期平均只算已結束的週；本週還沒跑步時不畫 0 km 的點。每週跑量圖的 4 週平均也不為進行中的週畫點。
- 週目標說明列出「年度目標 ÷ 52.1 週」；星期分布以跑步次數計算平均每次距離。

Asset 4.14.1／shell v65、schema 8 不變，可直接回滾至 v4.14.0 image。

### 在安全時自動套用新版（SPEC-059，v4.14.0）

- 新版裝好後，App 在背景、剛回到前景還沒操作，或閒置 5 分鐘時自動換成新版，不必在每台裝置按「立即更新」。
- AI 正在回答、月報產生中、有彈窗或行內編輯開著、有請求還沒完成、AI 輸入框或登入表單還有文字時先等待；使用中的畫面仍顯示提示，可以馬上更新。
- 完成的 AI 對話存在分頁的 sessionStorage，重新載入（包括自動更新）後還在；關閉分頁、登出或換帳號就清除。
- 這個行為本身是新版程式：各裝置第一次升到 v4.14.0 時仍要手動更新最後一次。

Asset 4.14.0／shell v64、schema 8 不變，可直接回滾至 v4.13.0 image（回滾後恢復只提示、按了才更新）。

### 資料正確性、訓練分析與 AI 統計工具（SPEC-055～058，v4.13.0）

- 刪除 Strava 匯入的跑步時記住活動 ID（schema 8 的 `run_tombstones.strava_id`），重新匯入同一份 CSV 不會再建立那筆跑步或增加里程；預覽顯示「另有 N 筆先前刪除過的活動不會重新匯入」，要找回請從異動歷史復原。升級時從仍保留的刪除稽核紀錄回填，已被保留上限清掉的無法回填。
- 年度回顧在年份進行中時與前一年同期（1/1 到同月同日）比較；已退役的鞋不再有預估退役日期；換鞋提醒全站統一為 80% 注意、90% 準備換鞋；跑步日誌卡片顯示所選月份。
- 登入相關欄位改用標準 `autocomplete`，密碼管理器可以填入；登出與換帳號仍清空欄位。
- 訓練趨勢新增週目標虛線、每週最長一次與星期幾跑量；AI 助手新增目標進度、訓練趨勢、年度回顧與支出 4 個工具（共 12 個）。
- README 新增完整 API 一覽並由 `docs-check` 檢查；版本說明移到本檔。

Asset 4.13.0／shell v63、schema 8。回滾到 v4.12.0：停止寫入並確認 schema 8 備份可讀後，以 Python
`sqlite3.Connection.executescript` 執行 [`scripts/rollback_schema_eight.sql`](../scripts/rollback_schema_eight.sql)（守衛確認目前是 8，只把 marker 改回 7），
再部署 v4.12.0 image。`strava_id` 欄位與索引保留，schema 7 程式不讀寫它們；再次升級時會回填回滾期間刪除的活動。

### 安全標頭與文件一致性（SPEC-053／SPEC-054，v4.12.0）

- 頁面加上嚴格的 Content-Security-Policy：只允許同源 script，以及建置時以 SHA-256 雜湊放行的三段啟動 script（主題、樣式載入、開機逾時）。原本樣式表上的 inline `onload` 改為可雜湊的 script，離線頁改用不需 script 的「重新連線」連結。
- 所有回應加上 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`／`frame-ancestors 'none'`、`Referrer-Policy: same-origin`、`Cross-Origin-Opener-Policy: same-origin` 與 `Permissions-Policy`；`.js`／`.mjs` 固定以 `text/javascript` 提供。
- 移除 `allow_origins=["*"]` 的 CORS 設定：前端與 API 同源，其他網站的頁面無法再讀取 API 回應。
- `docs-check` 會檢查 README 目錄結構列出每個後端／前端模組與 script，且 SDD 有安排每個應用模組；漏列或列了不存在的檔案都會失敗（SPEC-053）。
- 程式整理：測試專用的 token 簽章移到 `unit_tests/token_helpers.py`，正式的認證只用注入的密鑰；合併重複的 legacy tool-call 掃描、月跑量查詢與 schema 驗證器。

Asset 4.12.0／shell v62、schema 7 不變，可直接回滾至 v4.11.0 image（回滾後恢復舊的 CORS 與無安全標頭）。

### 主畫面與分頁圖示改版（SPEC-052，v4.11.0）

- PWA 與 iOS 主畫面圖示改為碳黑底、volt「速度線＋箭頭」標誌配磨耗進度環，和介面內的品牌標誌一致；Android 的圓形裁切也不會切到進度環。
- 瀏覽器分頁圖示改用同一個 volt 標誌的 SVG，並保留 PNG 備援。
- 已加入 iOS 主畫面的捷徑不會自動換圖示，請刪除後從 Safari 重新「加入主畫面」；Android 會在 Chrome 下次檢查時自動更新。

Asset 4.11.0／shell v61、schema 7 不變，可直接回滾至 v4.10.0 image。

### 運動科技風視覺改版（SPEC-051，v4.10.0）

- 整個介面改成運動科技風：碳黑底加細格線、螢光黃綠主色、DIN 風格數字、斜線「速度條」標記與英文區塊小標；登入頁、開機畫面與側欄使用新的「速度線＋箭頭」標誌，分頁圖示改為線條 SVG。
- 亮色主題重新配色：螢光黃綠只用在按鈕等底色，文字與線條改用深綠，跑鞋表格的生命進度、圖表與熱力圖在白底上都看得清楚。
- 圖表、跑鞋磨耗色階、熱力圖與跑步月曆都改讀 CSS 主題 token，月曆依當天距離顯示由下往上的亮度。版面尺寸、操作流程與資料都不變。

Asset 4.10.0／shell v60、schema 7 不變，可直接回滾至 v4.9.0 image。

### 近 90 天月均里程佔比與圖表空白修正（SPEC-050，v4.9.0）

- 跑鞋頁的圓餅圖改為「近 90 天月均里程佔比」：每雙現役鞋的數字就是單鞋分析裡的「實際月均」，中間顯示合計；近 90 天沒穿的鞋不佔扇形。
- 現役表格移除「月跑量」欄。計畫月跑量仍在編輯視窗，近 90 天沒有紀錄的鞋，退役預估以它回退。
- 「跑鞋輪替時間軸」與「每雙鞋的距離分布」用跑步紀錄繪製。讀取途中跑步紀錄或目標資料才到，或中途切到別的分頁，以前會留下空白的圖，要重新整理才恢復；現在會自動重畫。

Asset 4.9.0／shell v59、schema 7 不變，可直接回滾至 v4.8.0 image。

### 新版部署提示（SPEC-049，v4.8.0）

- App 開著時也會檢查有沒有新部署：回到前景、視窗取得焦點、網路恢復，以及每 30 分鐘一次（同時觸發的只算一次，隱藏或離線時不檢查）。
- 偵測到新版時右下角（手機在底部分頁列上方）跳出「有新版本 v<版號>」，按「立即更新」才重新載入；按「稍後」先隱藏，下次開啟 App 就是新版。重新載入時表單草稿會保留，AI 對話會清除。
- v4.0.0～v4.7.3 偵測到新版會直接重新載入；已開著 v4.7.3 的頁面升級到本版時仍會自動載入一次，之後改為提示。

Asset 4.8.0／shell v58、51 個 release assets、schema 7 不變，可直接回滾至 v4.7.3 image。

### 備份還原上限與頻率限制（SPEC-047 修訂，v4.7.3）

- 帳號備份 JSON 上限從 20 MB 降為 10 MB，跑步與異動歷史各從 50,000 筆降為 10,000 筆。帳號本身最多只能有 5,000 筆跑步（`MAX_RUNS_PER_USER` 預設）及 5,000＋5,000 筆保留歷史，配額內的完整帳號匯出約 7 MB，仍可下載與還原。`MAX_RUNS_PER_USER` 設超過 10,000 時，跑步數超過的帳號需改用管理員完整資料庫備份。
- 備份預覽每個帳號每分鐘最多 20 次、全站 60 次（選檔或切換匯入模式都會重新預覽；`RESTORE_PREVIEW_RATE_LIMIT_PER_MINUTE`／`RESTORE_PREVIEW_GLOBAL_RATE_LIMIT_PER_MINUTE`）；每個伺服器程序一次只處理一個預覽或還原，其他請求立即回 429「請稍後再試」，不排隊。
- 原因：解析一份上傳的備份會用到檔案大小數倍的記憶體，舊上限下一份刻意做大的檔案就可能讓 256 MB 的機器記憶體不足而重啟；預覽也不再同時保留兩份完整副本。

Asset 4.7.3／shell v57、51 個 release assets、schema 7 不變，可直接回滾至 v4.7.2 image（回滾後恢復舊上限與無頻率限制）。

### 備份檔名、AI 錯誤訊息與 router 解耦（SPEC-047 修訂，v4.7.2）

- 帳號備份 JSON 的檔名改用台灣時間，不再在凌晨標成前一天。
- AI 對話與月報出錯時顯示整理過的訊息（例如「這個免費模型目前請求過多或今日額度已滿」），不再顯示模型供應商的原始錯誤內容；詳細內容只寫進伺服器 log。
- 所有 router 都不再自行查詢資料庫，改由 read model 或 service 負責。

Asset 4.7.2／shell v56、51 個 release assets、schema 7 不變，可直接回滾至 v4.7.1 image。

### 保留上限與小修正（SPEC-047 修訂，v4.7.1）

- 匯入含異動歷史的備份不再擠掉本機可復原的紀錄：本機與備份帶入的歷史各保留最新 5,000 筆。
- 過期的還原預覽改在每次啟動時清除，避免占用磁碟。
- 年目標固定兩位小數；`MODEL_REFRESH_COOLDOWN_SECONDS` 上限 3600 秒。

Asset 4.7.1／shell v55、51 個 release assets、schema 7 不變，無資料 migration，可直接回滾至 v4.7.0 image。

### 程式審查修正、有界歷史與模組解耦（SPEC-047，v4.7.0）

[SPEC-047](../docs/specs/047-review-hardening-and-decoupling.md) 修正一次全面程式審查找到的問題：

- **Strava 日期**：改用台灣日期，重新匯入可修正舊紀錄。
- **小修正**：跑步更新送 `expected_version: null` 改回 422；匯出檔名改用台灣時間；同月份新增跑步不再浪費月跑量 ID。
- **登入鎖定**：同一網路對同一帳號輸錯 10 次只暫停該網路 15 分鐘，帳號擁有者換個網路仍可登入；跨網路累計 100 次才暫停整個帳號。
- **保留上限**：每帳號保留最新 5,000 筆異動紀錄、1,000 筆操作回執與 50,000 筆刪除身分。
- **SECRET_KEY**：正式環境要求至少 32 bytes。

內部改動：

- import 時不再做 I/O；限流只用 SQLite 一套計數，且不 commit 請求交易。
- 稽核 trigger 每次啟動依目前欄位重建。
- 前端改以 `data-*` 屬性委派事件。
- 測試不再留下未關閉的 SQLite 連線。

Asset 4.7.0／shell v54、51 個 release assets、schema 6 → 7。

上線步驟：

1. 部署前建立並驗證異地備份，在私有副本重複升級兩次，確認業務資料不變。
2. 確認 Fly 的 `SECRET_KEY` 至少 32 bytes。
3. 部署後執行匿名 `release-check`。
4. 用自己的 Strava 匯出檔預覽一次，確認清晨跑步的修正方向正確（例如 10/31 → 11/01）再匯入。

回滾步驟：

1. 停止寫入並另做 schema 7 備份。
2. 以 Python `sqlite3.Connection.executescript` 執行 [`scripts/rollback_schema_seven.sql`](../scripts/rollback_schema_seven.sql)，重建空的舊回執表並把 marker 改回 6。
3. 部署 v4.6.0 image。

### 冷啟動加速、購買日前跑步提醒與瀏覽器偵測（SPEC-046，v4.6.0）

[SPEC-046](../docs/specs/046-cold-start-purchase-date-warnings-and-browser-probe.md) 讓後端啟動不再載入 OpenAI SDK（第一次 AI 請求才載入），Docker image 預先編譯 `backend/`，縮短 Fly 閒置停機後第一次開啟的等待；
新增／編輯跑步與 Strava 配對時，日期早於鞋款購買日會提醒（不阻擋）；`verify-all` 與 Stop hook 改以實際啟動 Chromium／WebKit 判斷瀏覽器可用性，缺 Linux 系統函式庫時跳過並提示 `sudo npx playwright install-deps chromium webkit`。
schema 6 不變、Asset 4.6.0／shell v53，可回滾至 v4.5.1 image。

### 清除舊空表與已刪除鞋款標籤（SPEC-045，v4.5.1）

[SPEC-045](../docs/specs/045-legacy-tables-and-deleted-shoe-labels.md) 啟動時刪除不再使用的空表 `operation_history`、`app_settings`（仍有資料則保留），資料庫由 19 張表變為 17 張；
年度堆疊圖把已刪除鞋款合併為「已刪除的鞋款」，不再顯示 `#15` 這類內部編號。鞋款／跑步主鍵維持全域穩定編號，刪除不重排。
schema 維持 6、Asset 4.5.1／shell v52，可直接回滾至 v4.5.0 image。

### 月跑量年度目標總覽（SPEC-044，v4.5.0）

[SPEC-044](../docs/specs/044-annual-goal-overview.md) 移除「查看月份」選單，月跑量分頁改以一張年度目標卡同時顯示 12 個月的達標狀態、年度進度與本月進度；
目標設定收進「調整目標」，開始年份改為選單並說明用途。新增唯讀 `GET /api/running-goal/year`；Asset 4.5.0／shell v51、schema 6 不變，可回滾至 v4.4.0 image。

### 支出併入跑鞋分頁（SPEC-043，v4.4.0）

[SPEC-043](../docs/specs/043-spending-in-shoes-tab.md) 移除「支出」分頁，支出卡片、兩張支出圖與支出明細移到跑鞋分頁最下方，內容不變；導覽剩 4 個分頁。
Asset 4.4.0／shell v50、schema 6 不變，可回滾至 v4.3.0 image。

### 移除跑步摘要卡、距離分布配色與 AI 分頁合併（SPEC-042，v4.3.0）

[SPEC-042](../docs/specs/042-run-log-tiles-distance-colors-and-ai-tab.md) 移除跑步日誌頂端的四張摘要卡與個人紀錄（保留「今天穿哪雙」）；
每雙鞋的距離分布改為 5 km 一段並用紅、黃、綠、藍、紫區分；AI 助手與月報合併為一個「AI」分頁，在面板內切換。
Asset 4.3.0／shell v49、schema 6 不變，可回滾至 v4.2.0 image。

### 年度回顧、首頁摘要與手機底部分頁列（SPEC-040，v4.2.0）

[SPEC-040](../docs/specs/040-highlights-review-and-mobile-navigation.md) 新增年度回顧、跑步日誌頂端摘要（本週、連續天數、目標進度環、累計里程碑）、近 30 天里程碑與個人新紀錄、「今天穿哪雙」建議、每雙鞋距離分布與年度月跑量對比；
月跑量分頁統一為一個年份選單，同一雙鞋在所有圖表顏色一致，手機版改用固定底部分頁列。全部由後端計算，只使用既有跑步日誌與鞋款資料。
Asset 4.2.0／shell v48、schema 6 不變，無資料 migration，可回滾至 v4.1.3 image。

### 輪替時間軸只列現役鞋（SPEC-038 修訂，v4.1.3）

跑鞋分頁的輪替時間軸不再顯示已退役的鞋，只列出仍在輪替中的現役鞋與閒置提醒；`GET /api/analytics/shoe-timeline` 同步排除退役鞋。
Asset 4.1.3／shell v47、schema 6 不變，可回滾至 v4.1.2 image。

### 移除月跑量紀錄表（SPEC-039，v4.1.2）

[SPEC-039](../docs/specs/039-compact-monthly-records.md) 移除月跑量分頁底部的「月跑量紀錄」表格、新增表單與月份編輯對話框（v4.1.1 曾先改為收合）。
月跑量仍由跑步日誌自動累加，既有歷史／手動調整資料、圖表、目標、報告、備份與 `/api/monthly-mileage` 都保留。
Asset 4.1.2／shell v46、50 個 release assets、schema 6 不變，可回滾至 v4.1.1 image。

### 訓練趨勢與跑鞋輪替（SPEC-038，v4.1.0）

[SPEC-038](../docs/specs/038-training-trends-and-shoe-rotation.md) 在月跑量分頁新增年度跑步熱力圖（含有跑天數、最長／目前連續天數）、
近 16 週每週跑量與 4 週平均（比前 4 週平均多 30% 以上標示暴增），以及年度累計跑量對照目標線與全年推估；
跑鞋分頁新增輪替時間軸，標出超過 30 天沒穿的現役鞋。全部由後端計算，只使用既有跑步日誌。
Asset 4.1.0／shell v44、schema 6 不變，無資料 migration，可回滾至 v4.0.3 image。

### 本機資料庫自動重新連線（SPEC-037，v4.0.3）

[SPEC-037](../docs/specs/037-reconnecting-local-workspace-store.md) 修正瀏覽器（特別是 iPhone Safari）在背景或記憶體壓力下關閉本機資料庫後，
離線待送跑步與草稿無法讀寫直到重新整理的問題；下一次讀寫會自動重新連線。本版也更新依賴並穩定 WebKit 瀏覽器測試。
Asset 4.0.3／shell v43、schema 6 不變，無資料 migration，可回滾至 v4.0.2 image。

### 安全強化與跨平台安裝（SPEC-036，v4.0.1）

[SPEC-036](../docs/specs/036-security-hardening-and-portable-locks.md) 修正 AI／月報 Markdown 的 XSS，
被自身上限拒絕的請求不再消耗全站額度。新註冊與改密碼需至少 8 個字元；同一帳號 15 分鐘內密碼錯誤 10 次後，
該帳號的登入與改密碼會暫停 15 分鐘（其他帳號不受影響）。鎖定檔改為跨平台編譯，Windows 可直接執行 setup。
Asset 4.0.1／shell v42、schema 6 不變，可回滾至 v4.0.0 image。

### 穩定測試版（v4.0.0）

目前上線測試的穩定版，預期不再特別調整。PWA 在部署新版後會自動載入最新版；跑步紀錄和鞋款選單不再顯示內部數字編號。

### 資料與同步操作簡化（SPEC-035，v3.10.5）

目前前端使用 Asset 3.10.5／shell v40、schema 6。同步區依待送跑步及網路狀態顯示動作；草稿、備份／匯入、歷史和本機清理預設收合。

### 來源復原搬移與跨分頁同步（SPEC-034，v3.10.4）

v3.10.4 使用 Asset 3.10.4／shell v39、schema 6、51 個 release assets。
[SPEC-034](../docs/specs/034-portable-recovery-and-sync-refresh.md) 修正來源網站復原後再次搬移的重複跑步、浮點尾差造成的假更新，以及其他分頁送出後畫面未刷新的問題。

新下載使用 **備份 JSON v3**，每筆跑步的 `aliases` 保留同一來源復原前的 ID；省略異動歷史仍保留這項來源身分。
單檔最多 50,000 個別名，共用 20 MiB 限制，超限拒絕下載，不靜默裁切。別名須唯一且不能指向不同跑步；若既有對應已衝突，預覽會拒絕，不會自動刪除或合併資料。
新版仍接受 v1/v2；v1 指紋沿用舊算法，避免升版後重建舊檔。舊 App 不接受 v3，請先更新接收端再匯入，不能手動刪除別名或改版本以繞過檢查。

里程累積與比較統一兩位精度，既有儲存浮點尾差不會觸發無意義的版本更新。
「更新雲端資料」即使沒有待送出紀錄也會讀取雲端；回到前景或同帳號另一分頁成功送出時同樣刷新，保留未送出的輸入。
支援 BroadcastChannel 的瀏覽器會接收跨分頁提交通知；通知不可用時，回到前景或按「更新雲端資料」仍可刷新。通知期間又收到提交會補做一次讀取，舊帳號通知不影響目前帳號。

無 schema migration。部署前驗證正式異地備份及隔離還原；回滾可部署 v3.10.3 image
`registry.fly.io/running-shoes@sha256:5def65ac422062ac5a7e4c932d5d8dd4c76c5e1a184e46d11759d9781e4af690`。
回滾後 v3 檔案需保留至接收端重新升級才能匯入，DB 對應仍相容，不還原舊業務快照。

### 復原與同步身分（SPEC-033，v3.10.3）

v3.10.3 使用 Asset 3.10.3／shell v38、schema 6、51 個 release assets。
[SPEC-033](../docs/specs/033-recovery-and-sync-identity.md) 補足刪除、復原與再次匯入的組合操作：
同帳號舊備份不重建已刪跑步；明確復原後，原來源及舊 ID 的對應會跟隨復原紀錄，後續更新匯入仍可修改該筆資料。
每次離線送出使用獨立租約，重新登入接手後不受舊請求的延遲結果影響。
同步已送出而畫面讀取失敗時會明確提示重新整理；誤刪復原已成功而讀取失敗時，按「重新載入資料」只重試讀取。
核心刷新驗證由 resource bridge 共用；跑步來源復原別名由 `backend/services/run_identity.py` 管理，服務仍由呼叫端持有交易。

本版無 schema migration，回滾可使用 v3.10.2 immutable image
`registry.fly.io/running-shoes@sha256:bac44457f12adfde6473e9d9a973b330e1bf69eac7e44feb3fb6ed1f5a55429a`，
不還原業務資料快照。發布驗證涵蓋 verify、40 組版面、雙引擎 CRUD／PWA、main/tag CI 及正式站匿名 release-check。

### 可靠帳號資料搬移（SPEC-032，v3.10.2）

v3.10.2 使用 Asset 3.10.2／shell v37、schema 6、51 個 release assets。
[SPEC-032](../docs/specs/032-trustworthy-account-transfer.md) 將提交成功與畫面載入分開：若匯入已完成但讀取失敗，
按「重新載入資料」只重新讀取，不會再次匯入；提交回應不確定時仍沿用原操作重試。
預覽分別顯示新增、實際變更與內容相同，並保留已刪除跑步及額外本機資料。

`GET /api/export/account?include_history=true` 預設包含全部異動歷史；兩個下載入口均可明確取消「包含異動歷史」，
產生檔名以 `_without_history.json` 結尾的資料檔，業務資料不會省略。匯出與匯入共用集合、格式、秘密檢查及容量上限（v4.7.3 起為 10 MiB），
下載前驗證可重新匯入；超限會顯示原因，不產生檔案、不靜默截斷。每份最多 5,000 雙鞋、10,000 筆跑步、
2,412 個月份／月報、1,000 筆 Strava 摘要及 10,000 筆異動歷史（v4.7.3 起；原為 20 MiB、50,000 筆）。取消歷史後仍超限時，需使用下方管理員完整資料庫備份流程。

本版無 schema migration。部署前完成異地備份及隔離還原；若需回滾可直接使用 v3.10.1 immutable image
`registry.fly.io/running-shoes@sha256:ba35ff3051b2c627ebf3b59fdb091747e93db2c0fc3a91c14320ca8411bde804`，
schema 6 保持相容，不還原舊業務快照。

### 匯入操作隔離（SPEC-030，v3.10.1）

v3.10.1 使用 Asset 3.10.1／shell v36、schema 6、51 個 release assets。
[SPEC-030](../docs/specs/030-import-operation-isolation.md) 修正跨帳號清除、無變更匯入的假衝突及預覽完成順序問題。
每份預覽獨立有效 20 分鐘，同帳號最多 8 份、合計 64 MiB；關閉／換檔會以本人
`DELETE /api/account-restore/preview/{token}` 捨棄不用的 token，失敗由到期清理回收。其他分頁與晚到請求不會撤銷仍有效的預覽；業務資料變更仍需重新預覽。
相同內容的更新不增加版本或異動紀錄，額外資料的編輯仍可正常儲存。

Schema 5→6 只以交易重建 `restore_previews` 的 `(user_id, token)` 主鍵並保留現有預覽，不修改業務表。
部署前建立異地備份、校驗與隔離還原，並在私有副本重複升級驗證資料不變。
回滾優先 forward fix；確需回 v3.10.0，先進入維護環境停止所有 HTTP／背景寫入、另做 schema 6 備份，
以 Python `sqlite3.Connection.executescript` 在掛載的資料庫執行
[`scripts/rollback_preview_schema.sql`](../scripts/rollback_preview_schema.sql)，再部署先前 v3.10.0 immutable image
`registry.fly.io/running-shoes@sha256:a6281907140cc065db385eb68769ed86fc2cbbb4757678c48d04755d361bbb78`。
此程序只捨棄暫存預覽、恢復 schema 5 預覽主鍵及 marker，不以舊快照覆蓋跑步資料；不得混跑兩版。
重新上線後需重新預覽並執行匿名 release-check。

### 雲端下載與本機匯入更新（SPEC-028／029，v3.10.0）

v3.10.0 使用 Asset 3.10.0／shell v35、schema 5、50 個資產。詳見 [使用指南](../docs/user-guide.md) 與 [資料搬移規格](../docs/specs/029-account-data-transfer.md)。

- `POST /api/account-restore/preview?mode=merge|update` 預設只新增；update 僅接受 v2，明確更新同來源鞋款與跑步、檔案內月份調整、目標及月報。模式與資料一起綁定本人預覽 hash／revision，apply 不接受切換模式。
- 更新保留接收端額外資料、已刪除跑步及不存在於檔案的內容；不是整個帳號的鏡像取代。鞋款刪除狀態依檔案更新，不按同品牌型號合併。所有總里程於後端重算，月報匯入會撤銷同月份舊生成的保存資格。
- 同步按鈕與下載在目前視窗顯示明確結果；接收網站／帳號、來源與更新筆數在確認前可見。使用者確認匯入才修改目前網站的資料，部署驗證不執行正式帳號匯入。
- 無 schema migration；回滾可直接部署 v3.9.0 image，維持 schema 5。新版已成功匯入的資料仍為既有格式；未完成的新預覽需重新預覽。部署前照常建立、校驗正式備份並完成隔離還原演練。

### Schema 2 上線與回滾

v3.4.0 只新增 `run_creation_requests` 表與 user/key 唯一約束，沒有改寫既有鞋款、日誌或里程。
部署前必須用下方異地備份工具下載快照並完成 checksum 與隔離還原演練；舊 v3.3.1 不接受 schema 2 marker，不能直接切回舊 image。
優先 forward fix。若確實回滾，停止所有 app writes、另做 schema 2 備份，確認 schema 2 只有新增 receipt 表後，
在停止的資料庫上執行 `UPDATE schema_metadata SET value='1' WHERE key='schema_version' AND value='2';`，保留 receipt 表與業務資料，再部署已驗證的 v3.3.1 image。
重新發布舊程式仍須新的 shell revision。不要以舊快照覆蓋已新增的正式資料；完整還原只用於確認可接受資料回溯的災難復原。

### 可恢復的帳號工作區（SPEC-027，v3.9.0）

側欄「資料與同步」提供草稿、同步佇列、備份合併還原及異動歷史。Asset 3.9.0／shell v34，共 50 個資產；發布流程包含正式備份、隔離還原驗證、CI 與部署後匿名 release-check。

- 跑步、月跑量與目標表單自動存入 IndexedDB；鞋款、跑步、月份的彈窗／行內編輯保留原 ID、version 與輸入，可在工作區選擇恢復或捨棄。重開仍使用原版本，伺服器有新異動會回報衝突。資料按 origin／帳號分區，登出保留本機資料，另一帳號不可顯示或同步；共用裝置可按「清除此帳號的本機資料」。
- 僅新增跑步支援離線寫入。先以同一 IndexedDB 交易持久化 payload／operation ID 並消耗對應草稿，成功才清除仍相同的表單；等待時的新輸入保留。尚未同步不計入統計。連線且開啟 App、回到前景或按同步按鈕時重試；不承諾關閉 App 後背景同步。
- 多分頁以 120 秒原子 lease 避免同時發送，失聯重播同 operation ID，由伺服器交易回執防止重複。401 暫停等待重新登入；刪鞋、版本／配額或格式錯誤會列為「需要處理」，必須明確重新配對或移除，絕不默默換鞋。移除／清除會失去尚未同步紀錄，介面會先確認。瀏覽器儲存不可用時保留輸入並提示，連線可使用一般新增。
- 最近鞋款、月跑量、目標及目前月份跑步另存本機快照；它們可能過期，不作為伺服器權威。Service worker 只快取公開 shell，IndexedDB 不存 token／密碼。瀏覽器回收空間或使用者清除網站資料會移除本機草稿／佇列，請定期同步、下載備份；本機資料不是加密保險箱。
- 完整備份以同一資料庫讀取快照匯出，並行新增不會產生跨集合不一致。備份 JSON v2 包含穩定來源身分、鞋款基礎里程、月份歷史調整與異動歷史。選檔後先驗證／預覽，確認才在一個交易合併，保留既有暱稱、月份調整、目標與月報；不按同品牌型號合併鞋款。相同來源 ID／Strava ID 不重建，mapping 保留已刪紀錄的身分，重複匯入不撤銷後續刪除。新跑步正常累加里程。Strava 匯入摘要保留既有項目，剩餘容量內按新到舊合併，超額略過並在預覽列出，不清除既有摘要。舊 v1 格式仍接受，只保證完全相同檔案重複匯入不重建。
- 預覽僅限本人、有效 20 分鐘；預覽後資料異動須重新預覽。上限 10 MB、5,000 雙鞋、10,000 筆跑步／歷史、2,412 個月份／月報及 1,000 筆匯入歷史（v4.7.3 起），並受目標帳號配額限制；預覽有每帳號與全站頻率限制，每個伺服器程序一次只處理一個預覽或還原；拒絕非有限數值、無效參照、未知欄位與認證內容，失敗整筆回滾。超過還原限制的大型完整匯出不會截斷，需另行規劃資料搬移；不會靜默部分還原。
- Schema 5 起，鞋款、跑步、月跑量、目標每次寫入都在同一交易記錄前後值、原因及操作身分；升級前的歷史無法回溯產生。v4.7.0 起每個帳號保留最新 5,000 筆異動紀錄，更早的無法再顯示或復原；v4.7.1 起從備份帶入的唯讀歷史另計 5,000 筆，不會擠掉本機紀錄。刪除過的跑步身分另存，不受影響。歷史分頁僅限本人；可復原刪除的跑步／鞋款及清除的月份，仍檢查原鞋款、目前版本、配額與 Strava 重複。復原會重新計算里程，原事件只可復原一次；備份帶入的歷史明確標為唯讀。
- `/api/operations` 統一 operation ID、更新／刪除 expected_version、成功回執與錯誤 `{detail, error: {code, message}}`。既有 CRUD 保留相容性，新增／帶版本的異動可附 `Idempotency-Key`；未提供版本的舊式刪除不取得新契約的重播保護。年度、目標與洞察已移除相容鏡像 Map，統一由 resource store 擁有請求與快取。

Schema 5 增加 user metadata、回執、預覽、mapping、異動、context 與主鍵配置表；既有業務資料／里程不改寫。Run／month ID 不因刪除而重用，避免恢復草稿寫到新紀錄；allocator 僅讀全域最大主鍵與 sequence 這類配置 metadata，不讀取其他帳號的業務值。上線前必須建立、校驗正式備份並完成隔離還原演練。若回滾至 v3.8.0，先停止所有寫入、另備份 schema 5，保留新增表／欄位／triggers，將 `schema_metadata` marker 降至 4，再切回舊映像及通過 readiness／匿名 release-check；舊版不再保證離線操作回執與主鍵不重用，不能混跑新舊寫入。重新升級需保留本機 queue 並使用新 shell revision。

### 行內草稿、衍生資源與月報生成（SPEC-026，v3.8.0）

- 新增跑步草稿所選鞋款被刪除後，保留「請重新選擇」，直到明確選擇替代鞋款；重繪或跨日不默默換鞋。
- 資源完成只失效依賴它的分頁。鞋款／月跑量行內編輯保留輸入 DOM 與表格列快照；背景刷新、主題或跨日重繪不觸發部分數字儲存。Enter／使用者離開欄位才提交原始 id／version，Escape 取消，換帳號清理。
- 年度彙總、目標進度與首頁洞察透過 resource store 合併同 key 的 pending 與成功結果；失效後拒絕舊回應，失敗可重試。完整刷新導致的有效日誌失效可以啟動新讀取，單純重繪不增加請求。
- Strava 匯入期間停用配對選單；失敗可在同一視窗重新調整。舊操作不解鎖替換視窗。
- 月報採「最新開始的生成」：同帳號同月份的新請求開始後，舊請求即使較晚完成也不保存，串流回傳錯誤而非成功。新請求失敗／取消時保留先前成功報告，不讓舊請求重新取得資格。不同帳號／月份互不撤銷；LLM 等待不持有資料庫交易。
- Schema 4 僅新增 `report_generations`，每帳號／月份一筆最新身分，不產生可見的空月報；既有報告、里程與版本不改寫。Asset 3.8.0／shell v33，共 45 個資產。

Schema 4 上線前，執行異地備份、checksum 與隔離還原驗證。回滾優先 forward fix；若需回 v3.7.2，先停止所有實例與寫入、另備份 schema 4，確認新增表是唯一 schema 差異，
再對停止寫入的資料庫執行 `UPDATE schema_metadata SET value='3' WHERE key='schema_version' AND value='4';`，保留新增表與業務資料，部署已驗證的 v3.7.2 image。禁止混跑兩版月報生成服務；回滾後失去生成順序保護。還原部署前快照會遺失後續寫入，僅作災難復原選項。

### 首次顯示目標表單的草稿保護（v3.7.2）

- 切換月跑量時，在欄位可操作前同步初始化目標草稿 baseline；圖表仍於下一個 animation frame 繪製。即使在第一個 frame 前輸入並失焦，後續重繪及晚到的目標回應也不覆蓋草稿。
- 雙引擎 E2E 明確暫停首次 panel frame，先輸入再釋放，以固定重現原先的時序缺口。正式版本為 asset revision 3.7.2／shell v32，44 個資產、schema 3。

### 離線 worker 更新與佇列驗證（v3.7.1）

- v3.7.0 main CI 的 trace 顯示 worker update 卡在尚無 installing candidate 的 script request；相同 tag 的 PWA 已通過，不能以此略過 main 失敗。
- WebKit 離線 fixture 對 worker script 回 503，避免背景 register/update 在 TCP drop 後持續重試。每次恢復連線前，明確驗證離線 `registration.update()` 在 10 秒內失敗，然後驗證下一個在線候選正常處理；離線 shell／API exclusion 與 failed-upgrade gates 保留。
- v3.7.1 使用 asset revision 3.7.1／shell v31，仍是 44 個資產、schema 3。v3.7.0 tag 保留原始內容；正式發布及部署使用後續通過檢查的修正版。

### 匯入所有權與逐資源呈現（SPEC-025，v3.7.0）

- 編輯原鞋款已刪除的日誌，跨日／背景刷新仍保留「請重新選擇」；明確選取替代鞋款後才能儲存，避免自動轉移里程。
- Strava 預覽、匯入與視窗操作由 `runtime/strava-controller.mjs` 管理。取消／重開後，舊成功或失敗不關閉新視窗、不清除新預覽，也不解鎖其他提交；已完成的匯入仍刷新資料。
- Strava 歷史納入 resource store；匯入成功使舊讀取失效，新歷史及下次預設日期不會被晚到的舊回應覆蓋。
- 鞋款移至現役／退役保留點擊前和等待期間的其他未儲存欄位；再次儲存只更新這些欄位並使用新版本。狀態操作本身仍更新月跑量。
- 各資源完成即套用及呈現，慢來源不再阻擋已完成資料或持續蓋住啟動畫面；整批 Promise 仍可等待全部完成，失敗按來源保留。
- 單鞋及批次分析共用 SQL read model：三次查詢取得全歷史統計、12 個月聚合及每雙鞋最多 12 筆最近紀錄，不載入全部 Run entities；統計欄位及日期政策維持相容。
- PWA worker observer 同時觀測既有與新 installing candidate，deadline 涵蓋 update 呼叫與終態；失敗文字附註冊狀態時間線、目前階段及最近合成 HTTP 請求。中斷資產 fixture 在 headers 後截斷宣告的 body，避免 WebKit TCP 重試使錯誤掛起；worker 拒絕長度不符的未壓縮回應，避免截斷內容仍被當成成功。
- Asset revision 3.7.0／shell v30；schema 維持 3。部署前做異地備份及隔離還原演練，回滾可直接部署相容 schema 3 的 v3.6.1 image；不以舊資料覆寫正式站。

### 草稿狀態轉移與資源模組（SPEC-024，v3.6.1）

- 鞋款移至退役／現役成功後，保留的新草稿會同步最新模式、月跑量與版本；再次儲存只提交實際修改的欄位，避免撤銷剛完成的狀態轉移。
- 目標以 server baseline 比較草稿，失焦、主題切換與背景重繪皆保留未儲存內容；儲存期間的新修改也會保留，帳號切換會清理。
- `runtime/resource-store.mjs` 不依賴 DOM 或 HTTP，注入 session 與快取 hooks；同資源／key 的並行讀取共用 pending request，成功與錯誤各自管理，失效或換帳號後拒絕舊結果。
- `app-resources.js` 註冊既有快取 adapters；`app-core.js` 負責 reader 組合、套用結果與 render。某個來源失敗仍能更新其他成功來源，完整／部分刷新沿用 SPEC-023 的異動範圍。
- v3.6.1 使用 asset revision 3.6.1／shell v29；schema 仍為 3，沒有資料 migration，API method/path 不變。

### 表單保護、暱稱與部分刷新（SPEC-023，v3.6.0）

- 月跑量新增成功只清除與送出時相同的年月及里程草稿；舊回應不會解鎖新操作、覆蓋新帳號錯誤或關閉重開的視窗。
- 跑步、月跑量與鞋款共用原生表單操作模組。等待期間改過的編輯草稿會保留，成功回應的版本用於下一次儲存。
- 新增／編輯鞋款可設定最多 80 字的暱稱（留空表示沒有暱稱）。跑步與 Strava 選單顯示暱稱、品牌型號、購買日期和 #ID，區分同款鞋；鞋款表、CSV／XLSX 與帳號備份保留暱稱。
- 月跑量異動只重讀月跑量；鞋款異動重讀現役與退役清單；跑步異動重讀鞋款、月跑量、明細與摘要。首次登入及手動重試仍完整讀取，匯入另更新 Strava 歷史。
- 購鞋支出快取只因鞋款異動失效；逐筆目標與年度統計因日誌異動失效。不同資源分別檢查請求身分及登入 session，舊完整讀取不會蓋掉新的部分刷新，其他來源成功也不會掩蓋尚未恢復的載入錯誤。
- 認證與目標寫入位於 `backend/services/accounts.py`／`goals.py`，密碼與 token primitives 位於 `backend/credentials.py`；router 保留輸入、rate limits 及 HTTP 轉換。
- v3.6.0 使用 asset revision 3.6.0／shell v28。Schema 3 新增 `shoes.nickname`，舊鞋預設空字串，保留原始里程與版本；新舊資料庫均提供 server default。

Schema 3 正式上線前，必須執行異地備份、checksum 與隔離還原演練。優先 forward fix；若要回滾 v3.5.1，先停止所有 writes、另做 schema 3 備份並確認只有新增 nickname 欄位，
再於停止的資料庫執行 `UPDATE schema_metadata SET value='2' WHERE key='schema_version' AND value='3';`，保留 nickname 欄位和新業務資料，部署已驗證的 schema 2 image。
不要以舊快照覆蓋新資料。重新發布舊來源仍須新 shell revision。

### 交易與草稿安全（SPEC-020，v3.5.0）

- 新增日誌等待回應期間，可繼續修改下一筆草稿；成功只清除仍符合送出快照的輸入，不覆蓋新日期、里程、鞋款或查看月份。
- 跑步、鞋款與月跑量的寫入由 application services 統一管理；取得 SQLite writer reservation 後才讀取配額與業務版本。並行新增不會突破鞋款／日誌上限，里程與重送回執維持同一交易。
- `create_app(config=...)` 的鞋款、日誌、註冊、Strava 配額及上傳限制由該 app instance 注入；測試不必改 router 全域常數。
- `runtime/run-controller.mjs` 擁有跑步明細／分頁／年度 cache、編輯快照與新增操作，明確注入 transport、session 與 key factory。DOM bridge 保留既有 handler，帳號切換統一清理 controller。
- 首頁、目標與月報共用日期區間邊界；月報的月份／上月同期／年度累積以一次 SQL 聚合取得，不再每月各查一次，仍不把手動歷史調整算成逐筆日誌目標。
- v3.5.0 維持 schema 2，不需資料 migration。回滾至 v3.4.0 image 可讀寫相同資料；重新發布舊來源仍需新 shell revision，不以舊備份覆蓋正式資料。
