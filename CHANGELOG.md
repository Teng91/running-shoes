# Changelog

## [Unreleased]

### Fixed
- **Stop hook 啟動器的強制終止寬限不再早於子程序樹清理**（TENG-105、#332）：`scripts/claude_stop_hook.py` 改以明確的 `CHILD_TERMINATE_GRACE_SECONDS = 2` 呼叫 `stop_process_tree()`，`scripts/claude_stop_hook_launcher.cjs` 將 `TERMINATE_GRACE_MS` 調高至 `6000` 毫秒並匯出，確保忽略 `SIGTERM` 的獨立 session 子程序與後代能由 Python hook 確實升級 `SIGKILL` 回收，不再因啟動器搶先殺掉 hook 而殘留為孤兒程序。

## [5.8.12] - 2026-12-31

### Fixed
- **距離比賽超過 24 週時，課表說明不再建議超出上限的週數**（TENG-104、#326）：尚未自訂課表週數的舊賽事若距離比賽超過 24 週，課表說明以前會寫出「可以改成 4～24 週，例如從本週開始的 30 週」，推薦了表單與後端皆拒絕的數值。現在只在 4～24 週內且與預設週數不同時才附上「從本週開始的 N 週」範例，超過 24 週時說明停在「可以改成 4～24 週。」。

## [5.8.11] - 2026-12-31

### Fixed
- **打開網站時，填到一半的跑步不再遺失已選的鞋款**（TENG-103、#325）：跑鞋清單比草稿晚出現時（例如剛點完畫面、已切到其他分頁，或跑鞋還沒載入），以前會誤顯示「原鞋款已刪除，請重新選擇」。現在會等清單出現後選回原本的鞋；鞋款真的已刪除時仍會提醒。

## [5.8.10] - 2026-12-31

### Fixed
- **連續修改同一雙鞋，中間有一次被拒絕，之後仍能繼續修改**（TENG-102、#324）：以前列表還沒更新時再改一次，會被要求重新載入。鞋款在別處改過時，仍會擋下。

## [5.8.9] - 2026-12-30

### Fixed
- **每天固定距離跑步的使用者，課表的輕鬆跑不再比長跑長**（TENG-96、#316）：每週最多 6 次仍放不下時，該週長跑會調高到整數公里，每週總里程不變。
- **刪除比賽後立刻從清單消失**（SPEC-193）：以前清單重新讀取失敗時，那一列還留著，可以再刪一次。
- **跑鞋視窗連按 Enter 只送出一次**（SPEC-193）：以前在等待前一次儲存時連按，會詢問或送出兩次。
- **比賽日的一鍵帶入只提供能儲存的時間**（SPEC-193）：配速不合理的跑步不再出現，以前要按下儲存才會被拒絕。
- **累積里程超過 1,000,000 km 的帳號也能下載與還原備份**（SPEC-193）。
- **還原預覽的比賽數量與實際還原一致**（SPEC-193）：會先保留下來的已結束目標也算進上限。
- **登出後不留下前一個帳號的標題**（SPEC-193）：跑步清單與訓練圖的日期回到預設，前一個帳號晚完成的還原也不會重畫畫面。
- 較小的修正（SPEC-193）：回到前景時只同步一次；異動歷史重新打開失敗時，不再顯示「載入更早的異動」；第一次建立跑量目標時也檢查版本；帶 `Idempotency-Key` 的更新與刪除沒有版本號時，重試也不會重複寫入；一筆異常的模型資料不再讓整份模型清單讀不到；帳號叫 `demo` 時不再多建立一個預設帳號。

### Changed
- 前端跨檔直接使用的名稱由 70 個降到 31 個，功能之間改用凍結的命名空間（SPEC-193）。
- 帳號畫面、API schema、模型串流與架構檢查各自拆成較小的檔案，原本的匯入路徑不變（SPEC-193）。
- 清理 AI 工具、模型清單與統計讀取中的舊格式相容分支與重複函式（TENG-97、#317）；補上六處帳號隔離的回歸測試（TENG-98、#318）。
- 新增依真實順序載入整個頁面的測試（SPEC-193）。

## [5.8.8] - 2026-12-30

### Fixed
- **操作失敗時會說明原因**（SPEC-192）：匯出失敗以前畫面沒有任何訊息；帳號或密碼打錯時顯示英文。較舊的異動載入失敗時，已顯示的內容不再消失。
- **伺服器拒絕的新跑步會留在表單**（SPEC-192）：以前表單照樣清空，看起來像已存好，其實停在「待送出」。現在保留內容並顯示原因；離線時新增的跑步仍會等連線後送出。
- **慢的網路也能還原大的備份**（SPEC-192）：預覽與還原的時限從 20 秒改為 90 秒。
- **在另一個分頁登入，不再清空這個分頁填到一半的登入表單**（SPEC-192）。
- **圖表程式沒載入時，其他功能照常**（SPEC-192）：比賽目標表單、熱力圖與花費年份以前會跟著不能用。
- **減量週的輕鬆跑不再比長距離還長**（SPEC-192）：課表改由品質跑讓出距離，每週總里程不變。
- **壽命進度到處一致**（SPEC-192）：鞋櫃、提醒與匯出都取一位小數，同一雙鞋不會一邊顯示 90%、另一邊還沒到。
- **年度回顧**（SPEC-192）：跨 1 月 1 日的那一週在兩年都算整週；今年只計算已經購入的鞋。目標開始前的年份不再顯示落後。
- **過期的編輯一律要求重新載入**（SPEC-192）：以前欄位同時不合理時，會先顯示欄位錯誤。
- 較小的修正（SPEC-192）：連點邀請碼按鈕只送出一次；重新打開忘記密碼時不顯示前一次的結果；按 Escape 取消表格編輯不留下草稿；月報產生中不能換模型；還原帳號後，開著的月報會更新；手機上的跑步分頁按鈕不再擠在一起。

### Changed
- AI 抓取模型清單時不再占用資料庫連線；更換 API key 後不沿用舊清單；沒有設定 key 時直接說明（SPEC-192）。
- `version-check` 也檢查 `service-worker.js`，並擋下沿用舊 `cache_name` 的新版號（SPEC-192）。

## [5.8.7] - 2026-12-29

### Fixed
- **比賽當天新增跑步、改完目標後，也能馬上記錄成績**（SPEC-191）：網路很慢時，剛新增的跑步和比賽目標同時更新，儲存成績仍可能被要求重新載入，現在會等到最新資料再送出。完賽時間在別台裝置改過時，仍不會被覆蓋。

## [5.8.6] - 2026-12-29

### Fixed
- **第一次用 Chrome 打開網站快很多**（SPEC-190）：以前 Chrome 會一個接一個下載四十多個程式檔，第一次打開要等 8–12 秒；現在會同時下載。安全設定沒有放寬。
- **資料更新時畫面不再上下跳動**（SPEC-190）：以前每次存檔後，跑步頁的洞察卡片、月份頁的目標進度與跑鞋頁的花費會先縮成一行「載入中」再恢復，下面的按鈕跟著移動，可能按空。現在原本的內容會留到新數字出現。
- **刪除跑步後立刻從清單消失**（SPEC-190）：以前清單更新前還能再刪一次，並跳出英文訊息。找不到跑步、跑鞋或月份里程時，也改用中文說明。
- **選錯 Strava 檔案時會說明是格式錯誤**（TENG-93、#307）：第一行無法解析的 CSV（例如只用 CR 換行的舊 Mac 格式，或誤選單行的 JSON 檔）以前顯示「伺服器發生錯誤」，現在回 400「CSV 格式錯誤」。層數過多的鞋款配對或重複活動選擇，以及含不完整 Unicode 字元的帳號資料檔，也改回 400。
- **還原預覽的新增月份數與實際一致**（TENG-93、#307）：以「只新增」再次還原同一來源時，先前還原過、後來刪除的月份不會重建，預覽也不再把它算成新增；檔案裡有新跑步落在該月份時仍會計入。

### Security
- **同時下載帳號備份不再耗盡記憶體**（TENG-92、#306）：以前每個同時進行的帳號資料 JSON 下載都會多用約 65–90 MB，兩個大帳號同時下載就可能超過正式機器的 256 MB，讓整個網站重啟。現在下載與備份還原共用一個名額，一次只處理一份，忙碌時立即回 429 並請你稍後再試。

## [5.8.5] - 2026-12-29

### Fixed
- **改完比賽目標後可以馬上記錄成績**（SPEC-189）：比賽當天改完目標就打開成績表單，網路較慢時儲存會被要求重新載入，現在會直接接續。完賽時間在別台裝置改過時，仍不會被覆蓋。

## [5.8.4] - 2026-12-28

### Fixed
- **存完後可以馬上再改同一筆**（SPEC-188）：以前網路較慢時，跑步、跑鞋或比賽成績存完就再打開，會看到剛改掉的舊數字，儲存或刪除還會被要求重新載入；新增跑步後馬上改那雙鞋也一樣。現在會直接接續剛才的內容。同一個欄位在別台裝置改過時，仍不會被覆蓋。
- **載入失敗提示不再讓按鈕按了沒反應**（SPEC-188）：畫面上方的「部分資料載入失敗」出現或消失時整頁會移動，剛好按著按鈕時，那一下可能沒有作用；現在會等按完再變動。跑鞋分析還在載入時按「關閉」也一樣，現在按一次就會關上。

## [5.8.3] - 2026-12-28

### Fixed
- **在跑鞋表格改完數字後可以馬上接著編輯同一雙鞋**（SPEC-187）：以前儲存還沒完成就按同一列的「編輯」，表單會顯示舊數字，儲存時被要求重新載入；連續改同一列的兩格時，第二格會被拒絕。現在會接續剛才的儲存，已輸入的內容保留。別台裝置改過的資料仍不會被覆蓋。

## [5.8.2] - 2026-12-28

### Security
- **同時登入失敗不再讓全站停擺**（TENG-87、#299）：以前一次錯誤登入會占著一條資料庫連線再等第二條，15 個同時的錯誤登入就會互相等待，全站（包含健康檢查）停擺約 30 秒，部分登入回 500 且沒有記入失敗次數。限流計數現在用自己的小型連線池，登入、改密碼、刪除帳號與管理員重設密碼在比對或產生密碼雜湊前先歸還連線，健康檢查也只用一條連線。限流額度與 API 不變。

### Fixed
- **第一次按按鈕就有效**（SPEC-186）：按住滑鼠的瞬間畫面不再重畫或移動。跑鞋表格改完里程直接按另一列的「編輯」、從別的視窗切回來馬上按按鈕，以及 Safari 上日期早於購鞋日時按「新增」，都不必再按第二次。
- **用鍵盤輸入月份時不再閃過載入錯誤**（SPEC-186）：跑步紀錄與月報等年份打完才讀取；沒打完就離開時恢復原本的月份。
- **重設密碼後可以立即登入**（TENG-88、#300）：以前輸錯太多次被暫停登入的人，用 email 驗證碼重設密碼或拿到管理員的臨時密碼後，仍要等最多 15 分鐘。現在重設成功就清除該帳號的登入失敗次數；驗證碼錯誤時不會清除，其他帳號不受影響。

## [5.8.1] - 2026-12-28

### Fixed
- **登入前切換主題不再清空表單**（SPEC-185）：在登入、註冊或忘記密碼頁按「淺色／深色」，或裝置自動切換深淺色時，填到一半的內容會保留，不再跳回登入頁。
- **Strava 匯入可以用鍵盤輸入日期**（SPEC-185）：以前每打一個數字就重新上傳檔案，打完兩個日期就出現「匯入過於頻繁」。現在停下 0.8 秒才重新預覽。
- **改完日期後第一次按按鈕就有效**（SPEC-185）：以前畫面會在按下時跳動，「取消」「匯入」或跑步列表的「編輯」要再按一次。

## [5.8.0] - 2026-12-28

### Removed
- **鞋款暱稱**（SPEC-183）：表單、匯出檔、選單、圖表與 API 都不再有暱稱，資料表升到 schema 17。升級後已填寫的暱稱會消失。含暱稱的舊備份照常匯入，暱稱略過。

### Fixed
- **圖表載入失敗時立即顯示提示**（SPEC-184）：以前畫面只留空白，等到下次儲存任何資料才跳出「載入失敗」，像是那次儲存出錯。現在當下就顯示「部分資料載入失敗，畫面可能不是最新的」，重新載入成功才消失。配速資料讀取失敗時，比賽卡片與課表仍會顯示。
- **換到較西的時區後仍可修改跑步**（SPEC-184）：沒有改日期的跑步不再被當成未來日期擋下；改成其他未來日期仍會拒絕。
- **刪除的邀請碼 ID 不再重用**（SPEC-184）：管理員在另一個還沒更新的分頁按「停用」時，不會停用到之後產生的邀請碼。
- **AI 看得懂沒有「我」的年份問句**（SPEC-184）：「去年跑了多少」「整年跑得怎麼樣」和「今年跑了多少」一樣先查你的資料。

### Changed
- **維運手冊獨立成一份文件**（SPEC-184）：部署、發版、備份、還原與同步的步驟從 README 移到 `docs/operations.md`，並補上手動回滾 schema 的步驟。
- **整理程式碼與文件**（SPEC-184）：根目錄的規則模組不再依賴 `read_models/`，由架構檢查擋住；Strava 與備份還原共用同一段「一次處理一份」的程式；移除已不會出現的舊還原預覽格式；更正架構文件與 README 裡和程式不符的說明。

## [5.7.24] - 2026-12-28

### Security
- **每 IP 限流與登入鎖定把 IPv6 的 `/64` 網段視為同一來源**（TENG-82、#289）：以前用完整位址計算，同一台電腦在自己的網段內換位址就不受每 IP 上限限制，還能累積 100 次失敗，讓已知帳號從任何地方都不能登入。IPv4 不變，IPv4-mapped 位址（`::ffff:a.b.c.d`）視為原本的 IPv4。
- **未登入的上傳不再讀進記憶體**（SPEC-182、TENG-83、#290）：Strava 與備份上傳先驗證登入 token 才讀取內容，不合格直接回 401。先前十幾個未登入的大檔就可能讓 256 MB 的正式機器記憶體不足。同時最多處理 2 份上傳，超過回 429；90 秒內沒傳完的上傳回 408 並釋放名額。

### Fixed
- **綁定 email 時拒絕多了符號的地址**（TENG-84、#291）：`runner@example.com,`、`<runner@example.com>` 等字串以前收得到驗證碼也能綁定，但之後用正確的 email 找不回密碼，同一個信箱也能綁到多個帳號。現在只接受信件會原樣寄達的地址，其他回「Email 格式不正確」且不寄信；`(@):.com` 不再回 500。App 在送出前就會提示。已綁定的 email 不變。
- **網址過長時不再回 500**（TENG-85、#292）：網址其中一段超過 255 位元組時和其他未知網址一樣回首頁，不會在 server log 留下 traceback。
- **500 回應也帶 `X-Request-ID` 與安全標頭**（TENG-85、#292）：未處理的錯誤改回 JSON（`error.code` 為 `internal_error`）和中性訊息，不含例外內容；server log 以同一個 request ID 記錄原因，回報問題時可以對照。已開始串流的回應仍直接中斷。

## [5.7.23] - 2026-12-27

### Changed
- **清理重複的程式碼**（SPEC-181）：十項分析資料的讀取改由 `appShell.loadPanelData()` 負責；比賽目標、比賽紀錄、模型清單、跑步目標與帳號動作的防連點都用 `appForms.getFormOperations()`；登入與註冊共用請求、錯誤訊息與進入 App 的步驟；後端「使用中的鞋款」查詢與每雙鞋的月里程各只剩一份。畫面、API 與統計數字不變。

### Fixed
- **登出前的請求晚到時不再解開下一個帳號的防連點**（SPEC-181）：同一個分頁換帳號後，前一個帳號還沒結束的寄送驗證碼、儲存時區等請求，不會讓下一個帳號進行中的同名動作可以重複送出。

## [5.7.22] - 2026-12-27

### Fixed
- **Strava 匯入遇到極端日期不再整份失敗**（SPEC-180）：日期換成帳號時區後超出曆法範圍（例如 `9999年12月31日 下午11:00`）時只略過那一列，不再回 500。
- **距離與每公里成本統一四捨五入**（SPEC-180）：Strava 的 5005 m 存成 5.01 km（原本是 5.00），和手動輸入與 README 的說明一致；鞋款的每公里成本、折數與使用率也用同一條規則。已經匯入的紀錄不變。
- **表單錯誤以中文說明**（SPEC-180）：後端拒絕欄位時指出是哪一欄、違反什麼限制，例如「買價不可為負數」，不再顯示英文；AI 對話與登入共用同一套說明。
- **品牌配色不分大小寫**（SPEC-180）：`ASICS`、`HOKA`、`adidas` 等寫法也使用品牌色。
- **文件**（SPEC-180）：更正 v5.7.20 說明裡的稽核索引欄位，使用指南的「異動紀錄與誤刪復原」和畫面一致。
- **已上線但沒有 tag 的版號不再當成未發佈**（SPEC-179、TENG-79、#281）：部署後回滾或發版失敗的版號，前端內容不同時 `version-check` 要求升版。缺漏的 tag 或 GitHub Release 會在下一次合併到 `main` 時補上，即使這次不部署；重跑 `release` 只補缺少的部分。只影響 CI，App 不變。

## [5.7.21] - 2026-12-27

### Fixed
- **下載途中網路卡住時不再停在「匯出中」**（TENG-80、#282）：匯出、帳號備份、月報與啟動時的登入檢查把讀取內容也算進逾時，卡住時顯示錯誤並恢復按鈕，可以直接重試。匯出與備份的時限改為 90 秒（和上傳相同），其餘維持 20 秒。下載期間不會自動更新 App，登出會中止下載。
- **架構檢查補上認不出來的寫法**（TENG-76、#277）：`# ruff: disable[C901]`、`# ruff: ignore[C901]` 與 `# ruff: file-ignore[C901]` 和 `# noqa: C901` 一樣計入複雜度豁免；`coreData` 與登入身分的寫入檢查涵蓋所有賦值運算子（含 `||=`、`??=`、`&&=`）與 `++`／`--`，`coreData` 另外擋 `delete`。只影響檢查工具，App 不變。

### Changed
- **清理重複的檢查工具**（TENG-81、#283）：移除架構檢查中已由其他規則涵蓋或只認舊名稱的三段檢查；`docs-check` 直接讀 `task.py` 的 `PUBLIC_TASKS`，新增指令時一定要補 README；三個瀏覽器測試入口共用略過流程；Stop hook 改用 `task.py` 的設定，載入失敗時仍會擋下。只影響檢查工具，App 不變。

## [5.7.20] - 2026-12-26

### Fixed
- **修正 v5.7.19 回歸項目**（SPEC-178）：`POST /api/runs/import/strava` 改以 `service_errors()` 捕捉 `Unauthorized`（併發刪帳號回 401 而非 500）；`app-workspace.js` 的 `pagehide` 改以無參 wrapper 呼叫 `persistWorkspaceDrafts()`，關閉／切換分頁時不再被 `event.target === document` 過濾掉；`app-auth.js` 的 `reconcileStoredAuth()` 在 `localStorage` 被封鎖或無法寫入（記憶體工作階段）時略過比對，避免 `pageshow` 誤登出（恢復 SPEC-087），並將 `pageshow` 監聽移至頂層確保早於 `app-dates.js` 與 `app.js` 執行。
- **備份驗證、Strava 日期與查詢效能**（SPEC-178）：`BackupRun` 拒收空白字串 `strava_id`（避免撞 partial unique index 回 500），`BackupGoal` 將目標公里數進位至 2 位小數並要求 `>= 0.01`（避免 `ZeroDivisionError`）；`routers/strava.py` 以 `normalize_date_range()` 正規化儲存的起訖日期；`app_factory.py` 重用單一 `StaticFiles` 實例；`read_models/pace.py` 改用 O(N) 雙指標滑動視窗、`read_models/race_results.py` 預先抽取跑步日期集；補齊 `rate_limit_buckets(window_started)`、`runs(user_id, shoe_id)`、`audit_events(user_id, imported, id)` 三條只讀索引（不升 schema）；`account_import.py` 以 `Conflict` 取代 `assert`；`seeding.py` 改用 `demo_user.id` 範圍與 `allocate_id()`。
- **前端競態、登出清理與無障礙**（SPEC-178）：`app-race-goal.js` 僅於 session／op 有效時寫入 `raceGoal`；`app-spending.js` 離頁抵達時標記 `shoes` 分頁過期；`app-dates.js` 跨日／換時區時重載已載入跑鞋的 90 天退役預估與支出月份跨度；`app-account.js` 補齊 `accountActionLocks` 連點鎖、改以 `appApi.authRequest` 讀取註冊設定並保護 `showResetForm()`；`app-reports.js` 補上 `withRequestDeadline`；`app-models.js` 補上登出重設與 op 守衛；`app-monthly-charts.js` 在 `Chart` 未載入時仍建立年份選單與年度回顧；登出與關閉／重開彈窗完整清空與解鎖儀表板、歷史分頁按鈕、目標摘要、Strava 彈窗、單鞋分析與比賽課表標題；刪除跑鞋一律強制關閉彈窗、取消行內編輯移除 `<input>`；AI 重試改為語意化 `<button>` 並補齊表單錯誤 `role="alert"` 與 `aria-label`。
- **文件與測試修正**（SPEC-178）：修正 `README.md` 雲端同步 `database_backup.py` 的參數（`--source`、`--output-dir`、`--destination`）與快照路徑擷取；修正 `rollback_schema_fourteen.sql` 與 `test_migrations.py` 的 `SPEC-120` 註解；移除 `unit_tests/test_import_paths.py` 未使用的 `settings_module`；同步 `README.md`、`docs/architecture.md` 與 `docs/testing-strategy.md`。
- **`main` 綠燈但正式站沒有更新**（SPEC-176、TENG-74、#274）：前一次執行在排隊時被取代、失敗、被回滾或因 `[skip ci]` 沒跑，接著合併只改文件的 PR 時，前一次的修改不會上線也沒有警告。部署判斷改為和正式站目前的 commit 比對，查不到就部署，要補部署的修改也會補跑瀏覽器測試。
- **`gh api` 失敗時的輸出不再當成檔案清單**（SPEC-176）：只取到一部分的 PR 檔案清單可能略過瀏覽器測試，比對失敗的錯誤內容則會讓 `main` 不部署；現在一律改跑全部並部署。

### Changed
- **檢查工具**（SPEC-177）：`verify` 的 `mypy` 納入 `scripts/`；架構檢查涵蓋載入期間的命名空間呼叫，以及 class 方法與箭頭函式的長度；同名模組要連同資料夾寫進架構文件。

## [5.7.19] - 2026-12-26

### Fixed
- **操作端點、併發刪帳號與 Strava 匯入邊界**（SPEC-175）：`POST /api/operations` 拒收非標準 JSON `NaN`/`Infinity`（回 400 而非 500）與 `delete`/`history.restore` 的多餘欄位；帳號併發刪除後寫入端點回 `401` 而非外鍵 500；Strava CSV 缺少時間欄時不再誤讀匿名空欄 `""`；裝備對應拒收 JSON 布林值；編輯已軟刪鞋款的跑步時允許原樣帶入同一個 `shoe_id`。
- **備份還原、分析與保存邊界**（SPEC-175）：備份還原將帶時區偏移的月報與 Strava 匯入時間統一轉成 UTC（`update` 重匯不再誤報變更）、`merge` 模式累加月跑量精確進位、`BackupRaceResult` 拒收未來日期、跨來源／v1 還原尊重 `run_tombstones.strava_id` 不再復活已刪 Strava 活動；`dashboard_analytics` 檢視 `goal.start_year` 之前的月份正確計算 `daily_average_km`；`shoe_analytics` 與 `shoe_timeline` 的退役預測與日期邊界對齊 `as_of`；`retention.py` 同時間戳回執保留精確上限；用戶端傳輸中途斷線在結構化日誌記為 `499`。
- **前端工作區、續期、匯出與表單隔離**（SPEC-175）：`clearAuth()` 重設 `lastSessionRenewal`，`pageshow`（bfcache）重核登入狀態、續期與跨日；`app-workspace.js` 過濾非工作區表單輸入避免每次鍵擊寫入 IndexedDB、佇列渲染補序號、草稿還原防呆缺失 DOM ID；`app-exports.js` 套用逾時保護、登出後忽略 401 錯誤並阻擋 modal JSON 連點；`app-spending.js`／`app-goals.js`／`app-pace-charts.js` 失敗補 `markPanelStale()` 並於重載前清除舊支出圖表；`app-race-goal.js`／`app-race-results.js`／`app-account.js` 改用 operation token 鎖與自動更新忙碌保護；`beginInlineEdit()` 覆寫前先取消既有行內編輯。
- **回滾腳本與工具健全度**（SPEC-175）：`rollback_schema_twelve.sql` 先清除暫時 `email_codes` 列以免 schema-11 刪除帳號觸發外鍵失敗；`rollback_schema_thirteen.sql` 新建月跑量 ID 高於 `entity_sequences` 不再重用已刪 ID；`claude_stop_hook.py` 隔離子行程群組。

### Changed
- **移除未使用的原生加密依賴與死碼**（SPEC-175）：`requirements.in` 由 `pyjwt[crypto]` 改為 `pyjwt`，自生產映像移除未使用的 `cryptography`、`cffi`、`pycparser`；移除 `models.py` 未使用的 11 個 ORM `relationship`、`schemas.py` 不可達分支、`insights.py` 重複區域別名與 `app-dashboard.js` 死 `try/catch`。
- **補強檢查腳本與同步文件**（SPEC-175）：清零 `mypy scripts` 10 處型別錯誤、升級後端循環 import 測試為完整傳遞 DFS、強化 `.mjs` 禁用瀏覽器全域檢查、納入 `SECURITY.md` 與 `diagnostics-*` 文件驗證，並修正 `README.md`、`docs/user-guide.md`、`AGENTS.md` 與測試過時註解。

## [5.7.18] - 2026-12-26

### Fixed
- **沒寫完的月報不再覆蓋完整的報告**（SPEC-174）：模型達到長度上限或中途斷線時顯示原因，不存檔；AI 對話同樣會說明，沒寫完的工具參數也不再被執行。
- **AI 對話**（SPEC-174）：今天沒有可用模型時以中文說明並保留輸入的文字；最後一輪不再顯示工具標記；不再連續送出兩則 `user` 訊息。
- **退役時間軸**（SPEC-174）：沒有退役日期時顯示說明，不再畫出 1970 年；只有一個日期時座標軸不再跨好幾年。
- **離線新增別月的跑步後，月份選單與列表一致**（SPEC-174）。
- **登出後的晚到狀態**（SPEC-174）：重新整理模型清單途中登出不再跳出對話框；月報的月份與標題不留給下一個帳號，預設月份跟著帳號時區與跨月更新。
- 對未知的非 API 路徑送出寫入要求回 404，不再回首頁與 200；內容沒變的靜態檔回 304（SPEC-174）。

### Changed
- 文件：修正請求大小限制、複雜度基準、瀏覽器測試逾時與舊格式 token 的說明。

## [5.7.17] - 2026-12-26

### Fixed
- **版號檢查不再因「同一份內容已測過」而跳過**（#265、TENG-70）：兩個 PR 用同一個新版號時，後合併的那個可能在前一個發佈後直接部署，已安裝的 App 收不到。現在合併到 `main` 時一律再檢查一次，失敗就不部署；只改 `.dockerignore` 也會部署。
- **備份 WAL 資料庫不再留下 `.tmp-shoes-*.db-shm`／`-wal` 殘留檔**（TENG-71、#266）：`scripts/database_backup.py` 的 `_sqlite_snapshot()` 在複製完成後將快照切換為 `PRAGMA journal_mode=DELETE`，讓 `verify` 與 `drill` 不再於備份目錄產生附屬檔；失敗清理與到期保留一併刪除同名的 `-wal`／`-shm`／`-journal`，建立備份後並自動清除超過一天的舊 `.tmp-shoes-*` 殘留檔而不影響進行中的並行備份。

### Changed
- **PWA 測試也以拒絕連線模擬斷網**（SPEC-173）：與離線工作區測試共用 `unit_tests/offline_origin.cjs`，移除為 WebKit 準備的假回應；只影響測試，App 不變。

## [5.7.16] - 2026-12-26

### Added
- **CI 會擋下「改了前端卻沒升版號」的 PR**（SPEC-173）：`version-check` 比對 App 殼層與同版號的 release tag，內容不同就失敗並列出檔案。先前這種修改會部署上線，但已安裝的 App 收不到。

### Fixed
- **連不上伺服器時以中文說明**（SPEC-173）：登入、註冊與其他請求不再顯示瀏覽器的 `Failed to fetch`；GET 仍會重試一次。
- **WebKit 離線測試不再偶發失敗**（SPEC-173）：測試改以拒絕連線模擬斷網，並移除測試本身的三處競態；不影響正式程式。

### Changed
- 分頁、資料與動作的登記表只在 `app-lifecycle.js` 內使用，外殼改經凍結的 `appFeatures`（SPEC-173）；跨 script 的共用名稱由 77 降到 70。
- 每個圖表 script 只清自己畫的圖，圖表字型由 `appCharts.chartFont()` 提供（SPEC-173）。
- 清理重複與沒有用到的程式碼（SPEC-173）：匯入共用 `yearly_goal_km()`、AI 教練共用同一則錯誤事件、移除 `toolSeq` 與 `stage` 參數，`check_docs.py` 不再重列目錄樹已盤點的路徑。

## [5.7.15] - 2026-12-26

### Fixed
- **儲存跑量目標後同步更新訓練趨勢與年度回顧**（TENG-65、#253）：`saveRunningGoal()` 成功後除了失效 `goal`、`goal-progress` 與 `dashboard-analytics`，也一併失效 `training-trends` 與 `year-review` 快取，讓同一頁的每週跑量目標線、年度累計目標線與年度回顧目標百分比立即改用最新目標重繪；儲存失敗時維持既有快取不變。
- **帳號設定與管理員操作登出後不再把晚到錯誤寫進下一個帳號，邀請碼到期日依帳號時區顯示**（#255、TENG-67）：`frontend/app-account.js` 的帳號設定（寄送／確認／移除 email、刪除帳號、登出所有裝置、更改密碼、載入 email 區段）與管理員視窗（載入／產生／停用／刪除邀請碼、重設臨時密碼）在請求前後比照 `saveTimeZone()` 檢查 `isCurrentAuthSession(session)`，登出或切換帳號後晚到的錯誤與回應不再覆蓋已清空的狀態列或重載邀請碼；邀請碼清單與產生結果改用 `appCalendar.localDateISO(new Date(invite.expires_at))` 依帳號時區顯示到期日（SPEC-147、SPEC-161）。
- **比賽紀錄 409 衝突後自動重讀，刪除最後一筆不再隱藏狀態訊息**（#254、TENG-66）：`app-race-results.js` 的儲存與刪除收到 409 時透過 `showRaceResultFailure()` 失效 `race-results`（記錄目前目標賽事時一併失效 `race-readiness`）並重畫，同時保留使用者已輸入的內容，關閉重開或重試即使用最新版本；並將 `#race-result-status` 移出 `#race-history` 外，避免刪除最後一筆比賽紀錄隱藏區塊時連帶把「比賽紀錄已刪除，可以在異動歷史復原。」藏起來。
- **同一天有兩筆同距離的路跑、一筆沒有時間時，比賽準備不再載入失敗**：`race_readiness()` 只依日期與距離排序，不再拿缺少的跑步時間和秒數比大小；`GET /api/analytics/race` 與 AI 教練的 `race_training_plan` 不再因此失敗。
- **註冊成功後自動登入斷線時，改為提示「註冊成功！請登入」**：先前錯誤留在註冊表單，再按一次會變成「帳號已被註冊」。
- **比賽紀錄較早送出的課表讀取晚失敗時，不再關掉較新的課表**。
- **數字環境變數留空時使用預設值**：先前 `SMTP_PORT=` 這類空值會讓伺服器啟動失敗；填了不是整數的內容時，錯誤訊息會指出變數名稱（不印出內容）。

### Changed
- 同步備份視窗說明與文件現況（TENG-69，#257）：`workspace-modal.html` 更正異動歷史上限為 10,000 筆並於更新匯入說明補上「比賽紀錄」；同步 `docs/user-guide.md`（移除已下線的月跑量表單與編輯草稿敘述）、`docs/architecture.md`（更新 `runtime/race-plan-view.mjs` 載入邊界、`read_models/goal_progress` 路徑、SPEC-080 更改密碼流程、SPEC-040 手機底部分頁列、SPEC-059 自動更新重載與 SPEC-159 單一 `frontend-browser` job）、`docs/testing-strategy.md`（四個功能分頁與月報）與 `README.md`（七個彈窗片段）。
- 清理圖表、支出與匯出模組的重複程式碼與無作用防護（TENG-68，#256）：`app-exports.js` 抽出共用的 `downloadAuthenticatedBlob()` 處理 `Content-Disposition`、session 檢查與 60 秒延遲釋放；`app-trend-charts.js` 與 `app-monthly-charts.js` 的月／日格式化改用 `raceFormat.raceShortDate()`；`app-spending.js` 的圖表提示框改呼叫 `fmtMoney()` 並移除 `renderSpendingCards()` 不可達的 `!summary` 防護；移除 `app-pace-charts.js` `paceAxis()` 未使用的 `extra` 參數，並將 `app-strava.js` 的 SPEC-047 註解移回 `stravaDateCorrectionText()`。
- 更正過時的文件：每個帳號的還原預覽合計上限是 30 MiB（v4.7.3 起）；`docs/architecture.md` 的限流與 LLM 設定來源、run controller 的讀取邊界與 `FLY_API_TOKEN` 的存放位置；`README.md` 補上異地備份 job 也引用該 token；`docs/testing-strategy.md` 的自動更新條件（SPEC-059）。

## [5.7.14] - 2026-12-24

### Fixed
- **聊天室用輸入法選字不再誤送**（SPEC-172）：注音等輸入法組字中按 Enter 只選字，不送出訊息；一般 Enter 與 Shift+Enter 不變。
- **比賽目標不再蓋掉另一台裝置的修改**（SPEC-172）：表單開著時背景讀到新版本，儲存與刪除仍送出畫面內容所屬的版本，過期時由伺服器拒絕。
- **XLSX 匯出不再因控制字元失敗**（SPEC-172）：鞋款文字含試算表不能存放的字元時，匯出會去除它；去除後才判斷公式開頭。
- **登入與註冊錯誤不再顯示「[object Object]」**（SPEC-172）：帳號或密碼超過長度上限時，以中文說明是哪個欄位；重設與更改密碼也一樣。
- **刪除帳號一定清除本機資料**（SPEC-172）：有跑步正在同步也會清除草稿與待送紀錄；瀏覽器清除失敗時會提示。
- **提示文字更新**（SPEC-172）：清除本機資料後配速預覽跟著清空；看過去年份的長跑說明不再寫「不含本週」。
- **超出範圍的整數回 422**（SPEC-172）：大於 SQLite 整數上限的 ID、版本與位移不再造成 500。
- **待送跑步同步中按移除、重新配對或清除本機資料不再誤報為「本機儲存失敗」**（#247、TENG-59）：`workspace-controller.mjs` 的三個狀態拒絕（`repairedRecord`、`removedRecord`、`refuseLeasedQueue`）改標註 `code: 'workspace_refusal'`；`app-workspace.js` 的 `workspaceActionError()` 將業務性拒絕顯示於 `#workspace-sync-status` 且不寫入 `localWorkspace.error`，同步進行中保持同步按鈕停用、同步完成後自動恢復正常狀態；真正的儲存錯誤維持現有行為，並於 `clearLocalWorkspace()` 成功清除後清掉過期的儲存錯誤。
- **`app-local-store.js` 保留 IndexedDB request 層級錯誤並正確重試 `UnknownError`**（TENG-58、#246）：`runWorkspaceTransaction()` 原本在 `tx.onerror` 便以 `tx.error` 拒絕 Promise，但依 IndexedDB 規格此時 `tx.error` 仍為 `null`，導致所有 request 層級失敗都被蓋成一般的 `Error('無法存取本機資料')`，使 SPEC-120 的 `UnknownError` 重試失效且隱藏 `QuotaExceededError` 等真實原因。現在改在 `tx.onerror` 記錄 `event.target.error` 並等 `tx.onabort` 完成回滾後才拒絕，`fakeIndexedDB()` 也改為照真實事件順序與交易暫存回滾驗證。

### Changed
- 課表版面模組只由 `raceFormat.racePlanView()` 載入，取代兩份相同的載入程式。
- 測試核對前後端的課表預設週數一致，並檢查每個請求整數都有上限。

### Removed
- 重複或用不到的程式碼：`app-goals.js` 重複的失效、`UploadLimitMiddleware._paths` 的還原預覽路徑。
- 清理前端核心重構殘留（TENG-60，#248）：移除零呼叫的 `run-controller.mjs` `isCurrentEditor()`、移除 `core-data.mjs` 已無作用的 patch 欄位過濾、移除 15 處永遠為真的 `typeof` 防護（`persistWorkspaceDrafts`、`discardWorkspaceEditor`、`hideAppBoot`、`runController`），並移除 `shoeCategories()` 對舊字串／單數 `category` 的相容分支；`app-runs.js` 與 `app-core.js` 改用共用的 `appApi.newOperationKey` 與 `appStorage.writeStoredValue`。

## [5.7.13] - 2026-12-23

### Fixed
- **跨午夜後新增跑步的預設日期自動前進**（SPEC-171）：頁首日期跨過午夜更新時，還停在昨天預設值且沒有草稿的 `#run-date`（與跨月時的 `#run-month`）會一起前進到今天；使用者自己選過的日期、月份與草稿保持不動。
- **跑步表單配速預覽與早於購買日提醒同步更新**（SPEC-171）：從本機草稿恢復新增／編輯表單、換鞋自動切換運動類型，或點擊月曆選日期時，一併透過 `updateRunFormHints()` 更新配速預覽、運動類型說明與早於購買日提醒。
- **刪除帳號後不再回寫草稿到 IndexedDB**（SPEC-171）：`forgetLocalWorkspace()` 清除紀錄後立即 detach 工作區，避免隨後的登出流程（`sessionEnding`）把表單草稿寫回本機儲存。
- **登出／換帳號清空比賽目標狀態文字**（SPEC-171）：`race-goal-form` 重置時清空 `#race-settings-status`，不再把前一帳號的「比賽目標已儲存。」留給下一帳號。
- **比賽紀錄展開的課表隨資料更新**（SPEC-171）：補記跑步或異動使比賽紀錄重新載入時，若某筆比賽的課表正展開著會同步向後端重讀最新數字；同一份快取重畫時不重複請求。
- **未修改的行內里程編輯不再送出 PUT**（SPEC-171）：雙擊跑鞋表格的數值欄位但未變更就離開時，不送請求、不遞增版本，也不會多出一筆無變更的異動紀錄。
- **Strava 換檔預覽失敗清掉前一個檔案的健行筆數**（SPEC-171）：`previewStravaFile()` 開始預覽時清除並隱藏 `#strava-walk-hike` 說明文字，同時保留使用者的勾選狀態。
- **更新匯入錯誤訊息對齊現況**（SPEC-171）：拒絕 v1 備份的提示從「v2/v3」改為「v2 以後」，與畫面選項及實際支援的 v2～v7 一致。

### Removed
- 移除不可達與無作用的程式碼：`backend/routers/exports.py` 與 `backend/services/exports.py` 的 `None` 分支、`frontend/app-exports.js` 的冗餘 `backendMode` 對應，以及 `frontend/app-monthly-charts.js` 永遠走不到的 `years.length === 0`。

### Changed
- 更新過時註解：`backend/services/account_restore.py`（每小時亦會執行過期預覽清理）、`backend/middleware.py`（SQLite 限流窗位於 `rate_limits.py`）、`backend/models.py`（運動類型補上 `walk`）、`backend/tools/search_tool.py`（`FAILURE_PREFIX` 為 `is_failure()` 的舊格式備援）。

## [5.7.12] - 2026-12-23

### Fixed
- **Strava 匯入不再默默漏掉跑步**（SPEC-170）：匯入視窗原本從上次匯入結束日的隔天開始，匯出 CSV 之後到匯入當天的跑步因此永遠不在預設區間內，也沒有提示。現在從上次匯入帶進來的最後一筆跑步當天開始（重疊的活動由 Strava ID 判定重複）；檔案裡還有尚未匯入、但不在日期區間內的活動時，預覽會寫出筆數與日期。
- **「目前連續」跨年不再歸零**（SPEC-170）：連續天數從前一年底接著算，12 月 31 日當天也會顯示；年度的最長連續、年度回顧與 AI 教練的 `training_trends` 用同一個算法。
- **跑步里程卡片與進階分析載入失敗後會重試**（SPEC-170）：失敗一次後，切走再回到該分頁就會重新讀取，不必重新整理。
- **過期的分頁不再改到別的比賽**（SPEC-170）：刪除目標賽事後新設的目標從更高的版本開始，比賽紀錄的 ID 也不再重用；還開著舊目標或舊紀錄的分頁儲存時會被拒絕，不會覆寫新的資料。

### Changed
- `GET /api/runs/import/strava/history` 每筆多回 `latest_run_date`；Strava 預覽多回 `outside_new_count`、`outside_new_first_date`、`outside_new_last_date`；`GET /api/analytics/trends` 的 `streaks.current_days` 在非進行中的年份為 `null`。
- `AGENTS.md` 的模組地圖補上 13 個 `scripts/` 檔案。

### Removed
- 只有測試使用的 `monthly` 重新載入規則（`resource-store.mjs` 的 `dataRefreshPolicy`）。

## [5.7.11] - 2026-12-23

### Fixed
- **訓練分析頁的圖與比賽準備不再空白**：訓練趨勢或比賽準備還在載入時切到別的分頁，回來後那一區會一直是空的（比賽準備的按鈕還會顯示「設定比賽」）；比賽準備、個人最佳與比賽紀錄載入失敗一次後，切回來也不會重試。`renderTrends()`、`renderPaceAnalysis()`、`renderPersonalBests()` 與 `renderRaceResults()` 現在會以 `appShell.markPanelStale('monthly')` 標記，回到分頁時重畫，失敗的會重新讀取。
- **選好的分析年份不再自己跳掉**：選了選單上還沒有跑步紀錄的年份（例如一月初的新年度），月跑量重新載入後會跳回有紀錄的最新年份。使用者選過的年份現在會保留到選單不再提供它為止；沒有選過時仍預設為有紀錄的最新年份。
- **Strava 匯入預覽不再顯示已刪除鞋款的原名**：「當天已有手動紀錄」的候選跑步改用 `shoe_label()`，已刪除的鞋顯示「鞋款已刪除」。

### Changed
- 已刪除鞋款在每個畫面都叫「鞋款已刪除」：前端收斂到 `shoeFormat.DELETED_SHOE_NAME`（測試核對與後端 `DELETED_SHOE_NAME` 相同），年度堆疊圖與月曆原本寫「已刪除的鞋款」「已刪除」；輪替時間軸改用共用的 `shoeFormat.shoeName()`，不再可能顯示內部編號。
- 註解與文件對齊現況：使用者 ID 不再重用（v5.7.10）、repo 已公開、月報月份依帳號時區；`AGENTS.md` 的模組地圖補上 18 個後端模組。

## [5.7.10] - 2026-12-23

### Fixed
- **OpenRouter 模型清單抓取失敗會寫入伺服器日誌並短暫退避**（TENG-52，#238）：`llm._get_models()` 抓取失敗時以 `running_shoes.llm` 記一筆 warning（只含錯誤摘要，不含回應內容或 API key）；失敗後 60 秒內（`_MODELS_FAILURE_BACKOFF`）一般請求直接沿用過期快取或空清單，不再於全域鎖下重複外呼 OpenRouter；手動重新整理（已限流）仍會立即重試，成功後清除退避。
- **個人最佳成績遮蔽已刪除鞋款名稱，各 read model 統一刪除鞋款標示**（#237、TENG-51）：`personal_bests()` 原本 join `Shoe` 時未看 `is_deleted`，已軟刪除鞋款的品牌、型號與暱稱會照原樣出現在 `GET /api/analytics/personal-bests` 與比賽表單的參考成績。現在已刪除鞋款一律顯示「鞋款已刪除」，該筆跑步的成績照常計入。標示規則收斂到 `read_models/shoe_matching.py` 的 `DELETED_SHOE_NAME` 與 `shoe_label()`，`report_snapshot`、`insights._month_shoe_usage`、`shoes.shoe_names`（原為「原名（已刪除）」，Agent 年度回顧使用）與 `personal_bests` 共用同一規則。
- **刪除鞋款後再刪除或改配它的跑步，鞋款仍可復原**：`mileage` 更新會遞增已刪除鞋款的 `version`，`history._restore_shoe()` 因此誤判「已有後續異動」，且跑步又要求先復原鞋款而互相卡死。現在改比對刪除當下的鞋款欄位（不含 `version`、`mileage`），鞋款以目前里程復原；刪除後真的被編輯過仍會拒絕。刪鞋確認文字也改為說明可從異動歷史復原。

### Security
- **刪除帳號的使用者 ID 不再重用**：SQLite 會把最高的已刪除 ID 給下一個註冊者，仍在進行的舊請求（例如 AI 串流）可能讀寫到新帳號。註冊與 demo seed 改用 `identifiers.allocate_id(db, "users")`，啟動時同步既有帳號的序號；schema 16 不變。既有的 `backup_id` 檢查保留為第二道防線。

### Removed
- 只有測試使用的 `toggleTheme()` 移除，`default_secret_key()` 移到 `unit_tests/token_helpers.py`。

## [5.7.9] - 2026-12-21

### Changed
- **Stop Hook 預算由逾時上限推導、文件補上 v5.6.9～v5.7.8**（PR #235）：`scripts/claude_stop_hook.py` 的 `HOOK_BUDGET_SECONDS` 改由 `HOOK_TIMEOUT_SECONDS` 扣掉 `HOOK_KILL_HEADROOM_SECONDS`（30 秒）算出，測試核對 `HOOK_TIMEOUT_SECONDS` 與 `.claude/settings.json` 的 Stop hook `timeout` 相同；`docs/architecture.md` 的演進順序補上 v5.6.9～v5.7.8，`AGENTS.md` 說明 `release-check` 也保留並上傳重跑與失敗的診斷資料。執行行為不變。

## [5.7.8] - 2026-12-21

### Fixed
- **所有 `429` 回應統一回傳 `error.code = "rate_limited"`，直接請求 `/index.html` 也帶 `Cache-Control: no-cache, must-revalidate`**（PR #231、#229、TENG-47）：`app_factory.http_exception_handler` 的狀態碼對照表原本漏列 `429`，認證／登入鎖定／AI／還原預覽／Strava／驗證碼等 SQLite 限流與單槽忙碌的 `429` 回傳 `"http_error"`，與 `ApiRateLimitMiddleware` 的 `"rate_limited"` 不一致；對照表抽成 `HTTP_ERROR_CODES` 並補上 `429`。直接請求 `/index.html` 原本以一般靜態檔回傳而遺漏 SPA 外殼的重新驗證標頭，現在與 `/` 一樣走 `_index_response()`。

### Security
- **`write_transaction()` 在外層 `user_id=None` 時正確辨識巢狀交易**（PR #230、#227、TENG-45）：`backend/services/transactions.py` 原以 `db.info.get("application_transaction") is not None` 判斷是否已在交易中，外層以 `user_id=None` 開啟（如 `email_codes.request_email_binding`、註冊、改密碼、邀請碼）時，內層 `write_transaction()` 會誤以為沒有外層交易而提早 `commit`，使外層 `rollback()` 失效，且 `None` ↔ 具體 `user_id` 的跨帳號 scope 檢查被繞過。現在改以鍵是否存在判斷，同 scope 的巢狀呼叫共用外層交易（只 commit 一次），不同 scope（含 `None` 與具體帳號互換）一律拋出 `RuntimeError("Nested transaction cannot change user scope")`；`unit_tests/test_transactional_features.py` 新增巢狀回滾、雙向 scope 切換與寄送綁定碼只 commit 一次的回歸測試。
- **「登出所有裝置」與更改時區驗證帳號身分與 session 版本；刪除帳號只清以帳號 ID 命名的限流桶**（PR #232、#228、TENG-46）：`accounts.logout_everywhere()` 與 `set_timezone()` 原本只以 `users.id` 更新，驗證後帳號若被刪除會因 `write_contexts` 外鍵失敗回 500；若 SQLite 已把同一 ID 重用給新帳號，會把新帳號強制登出或改掉其時區；已撤銷的舊 session 也能在取鎖後寫入。現在以請求當下的 `id + backup_id + token_version` 條件寫入並檢查列數，帳號已刪除、已被取代或 session 已撤銷時回 409。刪除帳號清理 `rate_limit_buckets` 改依 `accounts.account_rate_limit_buckets()` 的 (scope, key) 配對，不再誤刪名稱與該 ID 相同帳號（如 `"1"`）的 `auth-failure-account` 登入鎖定。
- **密碼重設請求與驗證碼核銷在交易內核對帳號身分**（PR #233、#226、TENG-44）：`email_codes.request_password_reset()` 原本在交易外查詢帳號、commit 後再讀 ORM 的 `user.email` 寄信，查詢與簽發之間帳號被刪除會因外鍵失敗回 500，ID 被 SQLite 重用時會覆寫新帳號的重設碼並把碼寄到新帳號信箱，簽發後被刪除則拋 `ObjectDeletedError`。現在查詢與簽發收進同一個 `write_transaction`，只用交易內取得的信箱字串寄信。`_redeem()` 改為先在同一交易內確認請求驗證的帳號（綁定：`id + backup_id + token_version`；重設：`id + backup_id`）仍存在，不符即拋 409／`BAD_CODE`，不再遞增或刪除 ID 重用後新帳號、或已撤銷 session 的驗證碼。Asset 5.7.8／shell v173，schema 16 不變。

## [5.7.7] - 2026-12-20

### Fixed
- **`browser_runner.py` 支援 `SIGTERM` 清理、根行程提早退出時回收同群組殘留程序並忽略單一 PID `PermissionError`**（PR #223、#221、TENG-42）：`scripts/browser_runner.py` 的 `run_browser_command()` 在 POSIX 主執行緒暫時安裝 `SIGTERM`／`SIGHUP` handler（結束時還原，避免跳過 `finally` 並以 `128 + signum` 退出）；`stop_process_tree()` 在根行程提早退出（`process.poll() is not None`）時仍檢查並透過 `os.killpg` 與 `_owned_processes()` 回收同行程群組及脫離後代程序（寬限期後升級 `SIGKILL`）；`_signal_owned()` 與 `_kill_survivors()` 一併捕捉 `PermissionError`，避免單一 PID 異常中斷其餘子程序清理。
- **CI `release-check` 補齊重跑與失敗診斷 artifact 保留與上傳**（PR #222、#220、TENG-41）：`.github/workflows/verify.yml` 的 `release-check` job 原本雖寫入 `retried=true`，但重跑前未搬移 `.artifacts/browser`，也沒有任何 `actions/upload-artifact` 步驟，正式部署失敗回滾時截圖、Playwright trace、錯誤堆疊與 watchdog 紀錄全數遺失。現在比照 `frontend-browser`，重跑前先搬移 `.artifacts/browser` 至 `.artifacts/browser-release-check-first-attempt`，並新增 `release-check-first-attempt`（`retried == 'true'`）與 `release-check-failure-diagnostics`（`failure() || cancelled()`）兩個上傳步驟（皆保留 7 天、含隱藏檔、`if-no-files-found: ignore`），同步補齊 `unit_tests/test_deploy_workflow.py` 斷言。
- **修正 `check_architecture.py` 的前端單行函式計數與 `C901` 豁免掃描盲點**（PR #224、#219、TENG-40）：`frontend_function_lengths()` 原本只在第 0 欄 `}` 結束函式計數，導致單行頂層函式無法於同行結算而吞併後續 14 個函式與非函式區塊；現在於宣告行去除字串／註解雜訊並核對參數列後的函式主體大括號平衡，單行頂層函式立即記錄為 1 行，全部 511 個前端頂層函式皆獨立量測。`complexity_exemptions()` 改以 `tokenize` 僅掃描註解 token，涵蓋 `backend/`、`scripts/` 與 `unit_tests/`，同步攔截 `# noqa: C901`、無碼 `# noqa`、檔級 `# ruff: noqa`（無碼或含 `C901`）與 `# flake8: noqa`，並將 docstring 的複雜度門檻更新為 `9`。
- **Claude Stop Hook 改為共用總逾時預算並轉送終止訊號回收子程序樹**（PR #218、#217、TENG-39）：`scripts/claude_stop_hook.py` 原本只對單一檢查設 540 秒上限，依序執行 `verify`、瀏覽器探測與版面測試最壞可達約 1200 秒，超過 `.claude/settings.json` 的 600 秒上限而遭外層強制結束並放行失敗。現在整個 hook 共用 570 秒單調時鐘截止時間，逐步傳入剩餘秒數並動態縮短 `browser_runner.py` watchdog（上限調至 510 秒、與外層固定保留 30 秒回收緩衝），剩餘不足 90 秒時跳過版面檢查並在 stderr 與快取註明原因，同時於逾時與收到終止訊號時呼叫 `stop_process_tree()` 回收子程序樹；`scripts/claude_stop_hook_launcher.cjs` 改用非同步 `spawn`，於收到 `SIGTERM`／`SIGINT`／`SIGHUP` 時轉送終止訊號（Windows 使用 `taskkill /T /F`，POSIX 逾時升級為群組 `SIGKILL`），避免留下孤兒 Python／Playwright 程序。Asset 5.7.7／shell v172，schema 16 不變。

## [5.7.6] - 2026-12-16

### Security
- **網路搜尋來源拒絕含帳密、無主機名與無效埠號的連結**（PR #213、#208、TENG-25）：`search_tool._normalize_url()` 原本只檢查 netloc 非空，`https://adidas.com.tw@evil.com/phish` 會原樣成為前端可點擊連結、`https://:443/path` 與 `https://example.com:99999/` 混入來源統計。現在必須有主機名、不得含 userinfo、埠號須在 0–65535，netloc 只以主機與埠號重組。

### Fixed
- **月報快照不再洩漏已刪除鞋款名稱，孤立跑步紀錄也不會讓月報產生失敗**（PR #214、#211、TENG-28）：`report_snapshot._month_run_stats()` 原本未排除已軟刪除鞋款，`runs_per_shoe` 與 `primary_shoe` 會把原品牌型號寫進保存的 `stats_json` 與 LLM 提示詞；找不到對應鞋款的跑步紀錄更會拋 `KeyError` 中斷產生。現在比照總覽儀表板，已刪除或找不到的鞋款一律顯示「鞋款已刪除」，跑量與次數照常計入。
- **Agent 工具迴圈與搜尋規劃邊界缺陷**（PR #215、#210、TENG-27）：模型文字中 `"tool"` 為物件或陣列時不再拋 `TypeError` 中斷 SSE 串流；長訊息（>490 字背景）預取搜尋改取最後一個仍有內容的子句並限制 120 字，不再因查詢超過 500 字立即失敗並耗掉搜尋額度，預取搜尋也改經 `_execute_tool_safely` 隔離例外；未註冊的工具名回傳結構化 `unknown_tool` 失敗，`tool_done` 不再誤報成功；本機擋下的重複／超限 `web_search` 不再寫入來源摘要的查詢清單或計入搜尋失敗次數；`nearing_end_of_life` 的 `threshold` 為布林或 NaN／無限大時回退預設 0.8。Asset 5.7.6／shell v171，schema 16 不變。

## [5.7.5] - 2026-12-14

### Security
- **更改密碼與管理員重設臨時密碼時作廢該帳號所有待用的 email 驗證碼**（PR #204、#202、TENG-23）：`accounts.change_password()` 與 `admin_reset_password()` 在同一交易遞增 `token_version` 後，比照 email 驗證碼重設密碼刪除該帳號全部 `email_codes`；改密碼前 10 分鐘內寄出的重設密碼驗證碼不能再覆寫新密碼或管理員給的臨時密碼。
- **刪除帳號的密碼確認納入登入失敗鎖定**（PR #205、#203、TENG-24）：`POST /api/auth/delete-account` 原本只有每 IP 每分鐘限流，遭竊 token 可無限猜密碼；現在與 `/login`、`/change-password` 共用每來源＋帳號 15 分鐘 10 次、單帳號 100 次的失敗鎖定，答錯仍回 400 不登出；管理員被 `ADMIN_CANNOT_DELETE` 拒絕不計入失敗次數。
- **綁定／移除 email 驗證帳號身分與更新列數**（PR #206、#201、TENG-22）：`confirm_email_binding()` 先在第一筆交易兌換驗證碼、再開第二筆交易寫入信箱，兩筆之間若帳號被刪除且 SQLite 把同一 `users.id` 重用給新註冊帳號，舊帳號的信箱會被綁到新帳號，進而可用「忘記密碼」接管它。現在綁定、移除信箱與寄送綁定驗證碼都以請求當下的 `id + backup_id + token_version` 條件寫入並檢查列數；帳號已刪除、已被取代或已「登出所有裝置」時回 409，不再寫錯帳號，也不再因外鍵錯誤回 500。

### Changed
- **移除零呼叫的 `email_codes.reset_password()` 薄包裝**（PR #200、#197、TENG-20）：TENG-18 後重設密碼路由改用 `redeem_password_reset()`，舊包裝已無呼叫端也無測試覆蓋，直接刪除；行為不變。
- **README 與架構文件的認證、限流與 LLM 說明對齊程式碼現況**（PR #199、#198、TENG-21）：README 的 API 一覽改寫 `POST /api/auth/change-password` 以帳號＋舊密碼驗證、不需 Bearer token；限流說明分清驗證／AI 用 SQLite 共享固定視窗、全站 `/api/` 用程序內固定視窗；架構文件補上 LLM 未設定時 fail closed、token wrapper 強制注入 `secret_key`，shell cache 圖不再寫死版本；只改文件。Asset 5.7.5／shell v170，schema 16 不變。

## [5.7.4] - 2026-12-14

### Fixed
- **每 km 成本比較的 X 軸只寫鞋款、換行顯示完整名稱**（PR #195、SPEC-169）：原本標籤寫「品牌 鞋款」並截成「Mizuno Wave Ride…」，而且標籤太擠時隔一根才顯示一個。現在每根柱子都標出鞋款，太長時依單字換行（最多 3 行），品牌留在滑鼠提示。Asset 5.7.4／shell v169，schema 16 不變。

## [5.7.3] - 2026-12-14

### Security
- **密碼變更通知只寄給密碼實際被更改的帳號，帳號名稱含 `@` 也能用帳號名稱重設密碼**（PR #193、#188、TENG-18）：帳號名稱允許含 `@`，但 `email_codes._account()` 遇到 `@` 只查綁定 email；帳號 `bob@example.com` 更改密碼或被管理員重設時，通知信會寄給綁定 `bob@example.com` 的另一個帳號，本人收不到。`notify_password_changed` 改收被更改帳號的 ID（更改密碼與管理員重設以帳號名稱 `find_user` 找到，email 驗證碼重設由新的 `redeem_password_reset` 回傳），不再以識別字反查；`_account()` 找不到綁定 email 時回退查帳號名稱，`runner@taipei` 這類帳號可申請重設密碼。
- **更換綁定 email 後舊信箱的重設密碼驗證碼立即失效，重設時也核對驗證碼寄送的信箱**（PR #191、#186、TENG-16）：`confirm_email_binding` 改為比照 `remove_email` 刪除該帳號全部驗證碼，舊信箱外洩後改綁新信箱，舊信箱 10 分鐘內收到的重設密碼驗證碼不能再接管帳號；`reset_password` 只在帳號仍綁定驗證碼當初寄出的信箱、且帳號未被刪除重建（`backup_id` 相同）時才寫入新密碼，bcrypt 計算期間信箱被移除或改綁時回「Incorrect or expired code」且不覆寫密碼。

### Fixed
- **刪除帳號與管理員重設密碼不再誤刪／誤改重用同 ID 的帳號**（PR #192、#187、TENG-17）：`accounts.delete_account()` 在無鎖執行 bcrypt 驗證前記下 `backup_id`、密碼雜湊與 `token_version`，進入寫入交易後先確認同一列仍存在且未變更才刪除，否則回 `409`（含期間已被 `change-password`／`logout-all` 撤銷的 session）；`accounts.admin_reset_password()` 的更新條件加上 `backup_id` 並檢查更新列數，帳號已刪除或 ID 被新帳號重用時回 `404`，不改動新帳號。
- **含連字號或空白的 20 碼自訂邀請碼可以註冊**（PR #190、#189、TENG-19）：SPEC-076 讓管理員建立邀請碼時可輸入最多 24 字元（20 碼英數加連字號／空白），註冊時的 `invite_code` 與前端兩個邀請碼欄位卻仍限 20 字元，`ABCD-EFGH-IJKL-MNOP-QRST` 這類格式會被 422 擋下。現在兩端共用 `INVITE_CODE_INPUT_MAX_LENGTH = 24`，前端欄位同步改為 `maxlength="24"`。Asset 5.7.3／shell v168，schema 16 不變。

## [5.7.2] - 2026-12-14

### Fixed
- **AI 助理與月均佔比圓餅圖也標明新鞋月均以 14 天估算**（PR #184、SPEC-168）：SPEC-167 只改了單鞋分析與跑鞋表格。AI 的系統提示原本沒有說明 `forecast_source`，工具說明也寫「實際退役預測」，開穿一天的鞋可能被說成「近 90 天實際月均 10.9 km」；現在系統提示逐一說明各個依據，`first_14_days` 時要說「穿著未滿兩週，以 14 天估算」。「近 90 天月均里程佔比」圓餅圖的扇形提示也加上「（未滿兩週，以 14 天估算）」；計算方式不變。
- **開穿未滿兩週的鞋標明月均以 14 天估算**（PR #183、SPEC-167）：第一次跑步不到 14 天的現役鞋，月均依 SPEC-142 以 14 天為分母，單鞋分析卻寫「依近 90 天實際使用」與「實際月均」，讓 5 公里看起來像月均 10.9 公里是實際跑量。現在 `forecast_source` 回傳 `"first_14_days"`，「預估退役」與跑鞋表格提示改寫「穿著未滿兩週，以 14 天估算」，「近 30／90 天」卡片寫「月均（未滿兩週，以 14 天估算）」；計算方式不變。
- **文件檢查涵蓋設定 helper 讀取的環境變數**（PR #181、#180、TENG-15）：`scripts/document_contracts.py` 的 `settings_environment_variables()` 改以 AST 掃描 `backend/settings.py` 中任何 `<mapping>.get("X")`、`<mapping>["X"]` 與模組 helper 呼叫（含跨行），`REGISTRATION_MODE`、`ADMIN_USERNAMES` 等經 `values.get(...)` 讀取的設定缺漏 README 文件時，`docs-check` 不再靜默放行。
- **`release_check.fetch_public()` 發出重導向請求前即阻擋跨來源重導向並補齊 `HTTPError` 來源檢查**（PR #182、#179、TENG-14）：改以自訂 `HTTPRedirectHandler` 於送出重導向請求前以 `validate_origin()` 驗證目標來源，跨來源、非 HTTPS、非 HTTP(S) 協定或帶憑證的重導向一律直接拋出 `ValueError` 且不再發送請求至第三方；`HTTPError` 與正常回應分支亦保留來源防禦檢查並正確關閉回應連線。補上本機 loopback server 回歸測試涵蓋跨來源 200／401、多跳與同來源重導向。Asset 5.7.2／shell v167，schema 16 不變。

## [5.7.1] - 2026-12-12

### Fixed
- **資料庫備份腳本的災難還原與失敗快照處理**（PR #174、#170、TENG-10）：`scripts/database_backup.py restore` 現在可覆寫已損毀、為空或缺少資料表的目標資料庫（舊檔原樣保留為 `*.pre-restore-*.db`；非 SQLite 檔連同殘留 `-wal`/`-shm`/`-journal` 一併移開），仍會拒絕還原使用中的資料庫；`create` 改在暫存檔 `.tmp-shoes-*.db` 驗證通過後才更名就位，失敗時不殘留損壞快照、不再擠掉舊的有效備份；`verify` 遇到空白或格式錯誤的 `.sha256` 一律回報 `ValueError`。
- **私有名稱架構守衛涵蓋子套件、別名與完整路徑**（PR #176、#172、TENG-12）：`scripts/check_architecture.py` 的 `private_import_violations()` 改將匯入的模組（含相對匯入、`as` 別名與 `import backend.x`）解析為真實 `backend...` 模組路徑再比對，`from backend.services import accounts; accounts._x()`、`auth_mod._x()`、`backend.auth._x()` 等跨模組私有呼叫不再漏報；`from ... import bar` 匯入的一般物件也不再因同名頂層模組被誤判。
- **Claude Stop Hook 的 Python 回退與瀏覽器子程序回收**（PR #177、#173、TENG-13）：`scripts/claude_stop_hook_launcher.cjs` 對 `python3`／`python` 等純指令名稱實際執行 `--version` 探測，找不到 `python3` 時會正確回退到 `python`，全數不可用時回報並以 exit code 2 結束；`scripts/claude_stop_hook.py` 的版面測試改經 `scripts/browser_runner.py`（watchdog 480 秒，短於外層 540 秒），逾時時一併回收 Playwright 瀏覽器子程序樹。

### Security
- **強化敏感憑證掃描規則並補齊單元測試**（PR #175、#171、TENG-11）：`scripts/check_secrets.py` 新增 `age` 備份解密私鑰（`AGE-SECRET-KEY-1...`）、Fly.io token（`FlyV1 fm...` 與 `fo1_...`）與 GitHub fine-grained PAT（`github_pat_...`）三項掃描規則，並於 `main()` 重用第一次 `tracked_files()` 結果避免重複執行 `git ls-files`；新增 `unit_tests/test_check_secrets.py` 以執行期動態組合假憑證驗證所有規則與正常白名單行為。Asset 5.7.1／shell v166，schema 16 不變。

## [5.7.0] - 2026-12-10

### Added
- **邀請碼管理支援逐列永久刪除與一鍵清除失效邀請碼**（SPEC-166、PR #161、#160、TENG-6）：新增 `POST /api/admin/invites/{invite_id}/delete` 與 `POST /api/admin/invites/delete-inactive` 管理員端點，可永久刪除任意邀請碼（含仍可使用的碼，外洩時立即作廢）或單一交易一鍵清除所有已停用／已用完／已過期的邀請碼，不影響已註冊帳號並釋放自訂碼名稱；前端於清單每列新增「刪除」（可使用列保留「停用」）、於有失效碼時顯示「清除失效邀請碼（N）」，兩者皆須先確認才送出。

### Fixed
- **背景同步進行中新增或重新配對的跑步不再漏送**（PR #167、#164、TENG-8）：`frontend/runtime/workspace-controller.mjs` 的 `flush()` 在執行中再次被呼叫時會於本輪結束後重掃佇列（遇可重試失敗則停止），確保呼叫者等待完成時涵蓋呼叫前已排入的紀錄；`frontend/app-workspace.js` 的 `syncWorkspace()` 在同步／刷新期間收到新請求時會回到迴圈再執行一次 `flush()`，並於再次 flush 時保留前次刷新失敗提示，使「重新配對並重試」不再被既有同步吞掉。
- **本機工作區非同步儲存錯誤檢查 auth session，不再跨帳號污染狀態列**（SPEC-160、PR #168、#165、TENG-9）：`frontend/app-workspace.js` 的 `activateLocalWorkspace()` `.catch` 與 `workspaceStorageError(error, session)`（涵蓋 `workspaceDataArrived`、`persistWorkspaceDrafts` 與佇列重新配對／移除操作）改比對呼叫當下的 `isCurrentAuthSession(session)`，舊帳號晚到的 IndexedDB 失敗不再覆寫新帳號的 `localWorkspace.error` 或卡住 `#workspace-status`；並移除 `registerFeatureReset('local-workspace')` 中於 `authGeneration` 遞增後恆為無效的重複 `persistWorkspaceDrafts()` 呼叫，由 `sessionEnding` hook 單一負責。
- **跨月邊界切換帳號／套用帳號時區時同步更新月份與重繪順序**（SPEC-147、PR #166、#163、TENG-7）：`frontend/app-auth.js` 的 `showAppView()` 改為先執行 `runAuthViewHooks('appShown', { me })` 套用帳號時區再呼叫 `appShell.refreshPanels()`；`frontend/app-dates.js` 的 `account-timezone` 監聽器改於 `resumeCalendarDay()` 重繪前同步更新未經手動修改的 `#run-date` 與 `#run-month`；若時區在初次資料載入後或於設定中跨月更新，`frontend/app-runs.js` 亦會自動重新載入新月份的跑步紀錄。

### Security
- **升級 Node.js 至 `24.24.0` 安全版本**（PR #162）：同步更新 `package.json`、`package-lock.json`、CI workflows 與 `README.md` 的 Node.js 版本需求至 `>=24.24.0`。Asset 5.7.0／shell v165，schema 16 不變。

## [5.6.9] - 2026-12-09

### Fixed
- **跑鞋壽命門檻判定統一**：將跑鞋壽命使用率取位（四捨五入至小數點後 1 位）與 80%／90% 門檻判定統一至 `backend/shoe_metrics.py`（`lifecycle_usage_percent`、`shoe_lifecycle`），讓 `list_my_shoes`、`nearing_end_of_life`（含月報）、`dashboard_analytics` 提醒、`shoe_analytics` 與 `highlights.shoe_suggestion` 在 79.96%／89.96% 等邊界值結果一致，不再出現矛盾提醒（PR #154、#148、TENG-2）。
- **AI 工具錯誤訊息精準化**：Agent `tool_done` 事件改依工具回傳的 `status` 與已知 `error` 代碼呈現訊息；資料庫工具的 `shoe_not_found`、`ambiguous_shoe`、`same_shoe_selected` 與 `duplicate_call_blocked`、`search_call_limit_reached` 改顯示對應中文說明，非 `web_search` 工具的未知失敗改報「資料工具執行失敗」，不再一律誤報為「搜尋服務暫時無法連線」（PR #156、#149、TENG-3）。
- **LLM 串流收尾防洩漏與保留錯誤訊息**：`backend/llm.py` 的 `_close_quietly()` 補上例外攔截，關閉 provider stream 失敗時不再跳過關閉 client（避免 HTTP 連線池洩漏），也不再蓋掉原本已轉譯為友善提示的 `LLMError`（PR #152、#147、TENG-1）。

### Changed
- **AI／LLM 模組死碼清理**：移除 `backend/llm.py` 未使用的 `_DEFAULT_MODEL` 常數與 `backend/agent.py` `_chunk_event` 不可達的 `if turn.wants_tools` 分支，並精簡重複註解與 `backend/tools/search_tool.py` 無效的 `\n` 過濾條件（PR #157、#150、TENG-4）。
- **活文件同步更新**：更新 `docs/user-guide.md` 備份格式版本說明至 `v7`（相容 `v1–v6`），補齊比賽紀錄（`race_results`）於備份、還原與異動復原的說明；更正 `README.md` 過時的 browser jobs 數量與目錄樹註解（PR #158、#151、TENG-5）。
- **公開 Repo 安全設定與排程保活**：repo 重新公開後，`FLY_API_TOKEN` 改存於 `production` environment secret、`main` 恢復由 ruleset 保護（PR #153、SPEC-148）；`.github/workflows/offsite-backup.yml` 加回每日 `keep-schedules-enabled` job，避免公開 repo 60 天無 commit 時被停用每日備份排程（PR #155、SPEC-116）。Asset 5.6.9／shell v164，schema 16 不變。

## [5.6.8] - 2026-12-09

### Changed
- **只為正式映像的輸入部署**（SPEC-165）：CI 是否部署改看允許清單（`backend/`、`frontend/`、`Dockerfile`、`fly.toml`、`requirements.txt`、版號、API 契約、映像內的備份與回滾腳本、release-check 與部署流程本身），只改檢查腳本、PR 範本或其他 workflow 時不再重新部署同一份程式碼；檔案清單取不到或被截斷時照常部署。只在 `verify` 跑的腳本（架構、文件、密鑰檢查、ratchet、stop hook、備份與回滾 SQL）不再觸發約 10 分鐘的瀏覽器測試。README 改寫實測的 CI 時間（完整 PR 約 12–13 分鐘）。
- 架構檢查遇到改名或刪除的純模組時寫出模組名稱，不再因 `FileNotFoundError` 中斷；AGENTS、README 與測試策略的文字更正（原 PR #145）。

### Fixed
- 補上 SPEC-160 帳號切換重設的回歸測試：目標賽事表單、管理員面板與本機工作區錯誤。Asset 5.6.8／shell v163，schema 16 不變。

## [5.6.7] - 2026-12-07

### Changed
- **架構檢查接手比賽規則純模組的依賴規則**（SPEC-164）：`race_result_rules.py` 連間接依賴都不能碰 service 或 FastAPI；它與還原的欄位修改模組自己（含相對 import）不 import service、SQLAlchemy 或 FastAPI。原本只在單元測試裡看直接 import。
- 還原的欄位修改（`build_changes`）與儲存比賽目標（`save_race_goal`）拆成步驟函式，複雜度從 ruff 上限 9 降到 7 以下；行為不變。
- 異地備份的測試確認快照與 checksum 下載都把自己的本機檔案交給重試清除。
- 文件：架構文件更正還原步驟清單，異地備份一節改寫成每日排程與重試的現況；README 寫明 Fly CLI 重試與 GitHub 排程常延後數小時。Asset 5.6.7／shell v162，schema 16 不變。

## [5.6.6] - 2026-12-07

### Fixed
- **異地備份的下載重試真的會重來**（SPEC-163）：下載中途斷線時，重試前先刪掉留下的半個檔案（`flyctl ssh sftp get` 不覆寫既有檔案，原本後面兩次重試都會失敗）。

### Changed
- 同一天修改目標時寫進比賽紀錄的規則移到不碰資料庫的 `backend/race_result_rules.py`，還原的欄位計算不再依賴任何 service；行為不變。
- 文件補齊：架構文件補上 v5.6.3～v5.6.6 的演進紀錄並更正 router 檢查範圍；測試策略補上 SPEC-159～163 並更正測試 job 數；CHANGELOG 與版本說明補上 SPEC-159；README 寫明驗證碼用過即失效、更新模式還原也會更新比賽紀錄。Asset 5.6.6／shell v161，schema 16 不變。

## [5.6.5] - 2026-12-07

### Fixed
- **還原時比賽紀錄跟著同一天的目標更新**（SPEC-162）：以備份「更新模式」還原、目標在同一天改了距離或目標時間時，那天的比賽紀錄跟著更新（原本留著舊的距離與目標，差距也用舊目標算），和在畫面上修改目標的規則相同：時間保留，新距離下配速不合理的時間清除；備份帶有那天的比賽時以備份為準。還原預覽把這筆算進將更新的比賽紀錄。
- 在一個分頁刪除目標賽事後，另一個分頁的舊表單按儲存不再把目標復活，改回「比賽目標已被刪除，請重新載入後再設定」。Asset 5.6.5／shell v160，schema 16 不變。

## [5.6.4] - 2026-12-07

### Fixed
- **換帳號不再看到前一個帳號的分析與 email**（SPEC-161）：同一分頁登出再登入另一個帳號時，分析頁的個人最佳、比賽卡片、每週課表、年度回顧、熱力圖與跑鞋圖說明先清空（原本要等新資料到達，載入失敗時一直留著）；帳號設定的 email、驗證碼與各狀態文字（可能含前一個人的 email）一併清除；匯出對話框在登入過期或其他分頁登出時會關閉，不再蓋在登入表單上。
- 頁面開著跨過午夜時，第一個動作是點擊或打開跑步表單也不再吃掉換日：之後回到頁面時，倒數、連續天數與目標進度等依今天計算的結果會重新整理。Asset 5.6.4／shell v159，schema 16 不變。

## [5.6.3] - 2026-12-07

### Changed
- 只改開發依賴（`requirements-dev.*`、`pyproject.toml`）的 PR 不跑瀏覽器測試、合併後不部署；測試用的 `httpx2` 與正式版同為 2.13.1；E2E 伺服器放寬登入速率上限。移除零引用的程式碼與被 `release_check.py` 取代的 `scripts/smoke_test.py`，頁面載入只呼叫一次 `GET /auth/me`；架構檢查涵蓋所有 router，stop hook 涵蓋所有前端來源（SPEC-160）。Asset 5.6.3／shell v158，schema 16 不變。
- **CI 再加速並合併 job**（SPEC-159）：測試以 4 rounds bcrypt 加速（正式環境仍是 12 rounds）；三個瀏覽器套件與診斷往返合併成一個 `frontend-browser` job，只裝執行期依賴並快取 pip／npm；檔案分類併入 `verify`，純後端改動只跑 E2E、不影響正式映像的改動不部署；合併後 `main` 的程式碼和 PR 測過的完全相同（同一個 tree SHA）時跳過重複測試，沒有新版號時跳過 `release`。PR 的必要檢查改為 `verify` 與 `frontend-browser` 兩個。
- **私人 repo 的 CI 少跑一點**（SPEC-158）：repo 改回私人後，Actions 分鐘數計入每月額度。分支 push 不再跑 CI，pull request 與合併後的 `main` 各測一次（GitHub 免費方案的私人 repo 不能用 ruleset，所以 `main` 照舊先測再部署）；拿掉每週一的排程，以及異地備份每天重新啟用排程的 job（只有公開 repo 需要）。draft PR 不跑 CI，按「Ready for review」才跑；只改 Markdown 或 `docs/` 的 PR 與 push 不跑瀏覽器測試（這樣的 push 不部署）。版面矩陣暗色只測 3 種尺寸（40 → 26 組）並放寬每個瀏覽器的時限，`diagnostics-roundtrip` 併進 `frontend-pwa`（測試 job 5 → 4 個）。一次測試從 20 分鐘降到約 16 分鐘（只改文件約 5 分鐘），一個 PR 從約 57 分鐘降到約 37 分鐘，每月另省約 100 分鐘。

### Fixed
- **全面稽核的修正**（SPEC-160）：部署與休眠時 uvicorn 收得到 SIGTERM，資料庫正常收尾（`exec uvicorn`）。登出或換帳號後不再留下帳號刪除密碼、前一個帳號的目標賽事表單、管理員邀請碼與臨時密碼、完賽時間表單與週負荷視窗。同一天把目標賽事改成別的距離時，配速不合理的完賽時間會清除，帳號備份不會再因此無法匯出。備份還原快速切換模式又換檔時不再卡在「另一個備份還原正在處理」。舊版開機保險絲不再在載入失敗時留下空白頁。跨午夜或改時區時，比賽準備、比賽紀錄、訓練趨勢、年度回顧、輪替時間線與配速分析也會重新整理。AI 聊天選到無效模型不扣額度；驗證碼只能用一次；中斷的 AI 串流會關閉連線。Strava 補時間依既有紀錄自己的類型檢查配速（健行時間不再寫進路跑紀錄）；還原預覽不把健行算成新月份。本機工作區的暫時錯誤會清除、不帶到下一個帳號；登出時不再留下 2 分鐘的同步租約。異地備份與部署前快照在機器剛喚醒時會重試，錯誤寫出原因。
- CI 的 `frontend-pwa` 在剛上傳的合成診斷還下載不到時，等 20 秒再下載一次（SPEC-158 合併後 main 的第一次執行因此失敗、沒有部署）。
- AI 上網搜尋排序時，社群與購物網站改以完整網域比對：`dropbox.com`、`netflix.com` 這類網址不再因為含有 `x.com` 而被排到後面。

## [5.6.2] - 2026-12-01

### Fixed
- **比賽當天換目標也會保留比賽**（SPEC-157）：比賽當天把目標換成下一場或刪除目標，這場比賽會留在「比賽紀錄」（原本要到隔天），和記錄成績的規則一致。同一天的目標修改名稱或目標時間時，那天已記錄的比賽跟著更新，完賽時間不變。
- 以備份「更新模式」還原、目標換成另一天時，已到比賽日的目前目標先存成比賽紀錄（原本直接被覆寫，異動歷史也救不回來）；備份裡同一天的比賽紀錄優先。還原預覽與確認對話框說明會覆寫目標賽事與比賽紀錄。
- 從異動歷史復原比賽紀錄也受 200 場上限限制。
- 跑步分析的測試不再把 2026-12-01 寫死成未來的日期。

### Changed
- 目標賽事的欄位只剩一份清單 `models.RACE_GOAL_COLUMNS`，備份格式、目標讀取與比賽紀錄共用。Asset 5.6.2／shell v157，schema 16 不變。

## [5.6.1] - 2026-11-30

### Changed
- **共用狀態各有一個擁有者**（SPEC-156）：功能不再改寫外殼的重繪快取或共用的圖表表——外殼提供 `appShell`（含 `markPanelStale`），所有 Chart.js 圖表由 `app-charts.js` 的 `appCharts.drawChart()`／`dropCharts()` 畫出與移除。分析年份改由年份選單（`app-monthly-charts.js`）擁有，其他功能讀 `analysisYear()`；儀表板請求編號只在跑步洞察；帳號刪除改呼叫工作區的 `forgetLocalWorkspace()`，工作區改讀 `appInlineEdits.activeInlineDraft()`；表單與行內編輯收進 `appForms`、`appInlineEdits`，換鞋門檻移到 `shoeFormat`。跨 script 共用名稱 97 → 77；畫面與 API 不變。Asset 5.6.1／shell v156，schema 16 不變。

## [5.6.0] - 2026-11-30

### Added
- **比賽紀錄**（SPEC-155）：比賽當天起可以為目標賽事記下正式完賽時間（比賽當天有一筆不短於比賽距離的跑步時，可一鍵帶入它的移動時間），和當時的目標與預估比較快或慢多少。把目標換成另一場比賽或刪除目標時，比賽日已過的目標會自動留在「比賽紀錄」，每一場都能看課表（依實際跑步重算，比賽後的跑步不影響）、修改或清除完賽時間、刪除（可從異動歷史復原）；每個帳號最多 200 場。帳號備份升為 v7 並包含比賽紀錄，AI 教練的 `race_training_plan` 也讀得到。新增 `GET`／`POST /api/race-results`、`PUT`／`DELETE /api/race-results/{result_id}` 與 `GET /api/race-results/{result_id}/plan`。

### Changed
- **前端共用狀態收進命名空間、功能之間不再直接引用**（SPEC-154）：`app-state.js` 對其他 script 只提供 `appStorage`、`runRules`、`appCalendar`，主題狀態移到 `app-core.js`；身分只經 `captureAuthSession()` 讀取；跑步洞察與 Strava 只讀唯讀的 `runLog`；`shoeLabel` 移到 `shoeFormat`；新帳號引導改用 goals 自己的「設定目標」動作。跨 script 共用名稱 118 → 97。
- 課表把一週拆成每次跑步的計算移到 `read_models/race_plan_runs.py`；7 個複雜度 10 的函式拆開，ruff 上限降到 9。
- README 的訓練課表說明補上往上調整、每週拆成幾次跑與比賽後保留課表。
- Asset 5.6.0／shell v155，schema 16（回滾腳本 `scripts/rollback_schema_sixteen.sql`）。

## [5.5.6] - 2026-11-30

### Changed
- **比賽結束後保留課表，直到設定下一場比賽**（SPEC-153）：比賽日過後課表不再消失，每一週（含比賽週）都判定達成、部分完成或未達，之後不再改變；週六或更早比賽時，比賽週在比賽隔天就判定，不再顯示「本週還差 X km」。說明開頭改為比賽結束的總結（共幾週、達成幾週），並略過只對賽前有用的建議；按「調整比賽」改成下一場，就換成新的課表。`plan` 新增 `race_over`。Asset 5.5.6／shell v154，schema 15 不變。

## [5.5.5] - 2026-11-30

### Fixed
- **課表的每次跑步維持輕鬆為主、距離合理**（SPEC-152）：每週跑 4 次以上才排第二次品質跑，每週一定留有輕鬆跑，剩下的量不再加到品質跑（每週 3 次的半馬曾排成穩定 13、比賽配速 13）；品質跑合計最多週跑量 4 成、每次不超過長跑與比賽距離（5K 的比賽配速跑不再超過 5 km），本週說明的比賽配速與更快的跑步標「可分段」；輕鬆跑每次至少 3 km、不比長跑長，會比長跑長時多排一次（每週最多 6 次）；每次跑步的距離加起來剛好等於週跑量。課表說明改為次數「照平均」排，並說明少排與多排的情況。Asset 5.5.5／shell v153，schema 15 不變。

## [5.5.4] - 2026-11-29

### Changed
- **課表把每週拆成幾次跑、每次多遠**（SPEC-151）：每週依課表開始前 4 週平均每週跑的次數（3～6 次）列出每一次跑步：1 次長跑、品質跑每次約週跑量 2 成（至少 5 km）、其餘平分成輕鬆跑（每次至少 3 km），比賽週是比賽加輕鬆跑。表格新增「建議怎麼跑」欄（如「長跑 13 · 比賽配速 6 · 輕鬆 6×2」），本週說明列出每次距離與品質跑配速；強度欄的建議次數改由這些跑步加總，輕鬆跑不再顯示建議 0 次。`plan` 新增 `runs_per_week`，`plan.weeks` 新增 `runs`。Asset 5.5.4／shell v152，schema 15 不變。

## [5.5.3] - 2026-11-29

### Changed
- **課表跟著多跑的量往上排**（SPEC-150）：某週開始前的兩週都比建議多跑 1 成以上時，這週起改從實際跑量往上排並標示「已調升」，之後的週（含恢復、減量與比賽週）跟著調整；不超過連續兩週已跑的量，最長一次仍照原本每週最多加 10%。往上與往下（SPEC-123）的調整都改為每週判斷，包含減量週與比賽週，所以 4 週的短課表也會調整。已開始的週不變；規則上線時，正在進行的週依新規則重算一次。`plan.weeks` 新增 `raised`。Asset 5.5.3／shell v151，schema 15 不變。

### Fixed
- 文件更正（SPEC-148）：`FLY_API_TOKEN` 仍是 repository secret。v5.5.1 起部署、回滾與異地備份 job 只能在 `main` 的 `production` environment 中執行，但改放該 environment 的新 deploy token 在 CI 無法 `fly ssh console`，已刪除並撤銷；README、AGENTS.md、架構文件與 workflow 註解改為實際狀況，README 補上之後改放 environment 時的驗證與退回步驟。

## [5.5.2] - 2026-11-29

### Changed
- **前端 transport 收進 `appApi` 命名空間**（SPEC-149）：`app-api.js` 對其他 script 只提供凍結的 `appApi`，24 個 script 改以 `appApi.apiGet(...)` 等呼叫，串流改用 `appApi.responseSession()`，不再直接讀 transport 的私有紀錄。跨 script 共用名稱由 132 降為 118。請求、逾時、重試與登入過期的行為不變。Asset 5.5.2／shell v150，schema 15 不變。

## [5.5.1] - 2026-11-29

### Security
- **Fly 部署金鑰只給 `main`**（SPEC-148）：`FLY_API_TOKEN` 改為 `production` environment 的 secret，environment 只允許 `main` 使用；部署、回滾與異地備份 job 宣告這個 environment，其他 job 都不宣告。分支上改過的 workflow 不再讀得到正式站的金鑰。
- **異地備份改用公鑰加密**：每日備份改以 age 加密給 repository variable `BACKUP_AGE_RECIPIENT` 的公鑰，CI 只有公鑰、解不開自己上傳的 artifact，就算 CI 的 secret 外洩，公開的備份也打不開。加密前確認封存內有資料庫、checksum 與 manifest，加密後確認是 age 格式才上傳，明文在成功或失敗時都刪除。
- 新增 `SECURITY.md`，開啟 GitHub 的 private vulnerability reporting；repo 設定強制 Actions 釘選完整 commit SHA。

### Changed
- 備份 artifact 由 `.tar.gz.enc` 改為 `.tar.gz.age`；`BACKUP_PASSPHRASE` 不再使用，保留到最後一份舊備份到期（30 天）。README 補上 v5.5 的開發歷程。Asset 5.5.1／shell v149，schema 15 不變。

## [5.5.0] - 2026-11-28

### Added
- **帳號時區**（SPEC-147）：每個帳號有自己的時區（IANA 名稱，既有與新帳號都是 `Asia/Taipei`，行為不變）。在「資料與同步」的「時區」改成當地時區後，「今天」、跑步日期上限、本週／本月、連續天數、目標進度、退役預估、月報可選的月份、Strava 日期、匯出檔名與密碼變更通知都依這個時區計算；夏令時間依當天的規則。裝置在別的時區時會提供「改用這台裝置的時區」。已記錄的跑步日期不會改變。
- `GET /api/auth/me` 回傳 `timezone`；新增 `PUT /api/auth/timezone`。

### Changed
- Schema 15 新增 `users.timezone`（回滾腳本 `scripts/rollback_schema_fifteen.sql` 保留欄位）；`tzdata` 加入執行依賴。帳號備份維持 v6，不包含時區。只有 `Asia/Taipei` 帳號在重新匯入 Strava 時修正 v4.7.0 以前的 UTC 日期。Asset 5.5.0／shell v148，schema 15。

## [5.4.1] - 2026-11-28

### Changed
- **執行環境升級到 Python 3.13**（SPEC-146）：Python 3.11 將於 2027-10 結束支援。正式映像改用以 digest 固定的 `python:3.13-slim`，CI、異地備份與瀏覽器 job 的 Python、Ruff（`py313`）與 mypy 目標都改為 3.13。鎖定檔以 `uv pip compile --universal --python-version 3.13` 重新編譯，套件版本與雜湊不變；新的測試確認 Dockerfile、workflow、`pyproject.toml` 與 README 的編譯指令是同一個版本。本機虛擬環境建議以 3.13 重建。Asset 5.4.1／shell v147，schema 14 不變。

## [5.4.0] - 2026-11-28

### Security
- 每個 API 請求在解析前限制 1 MB（Strava 與備份上傳維持各自的上限），超過直接回 413，不登入的大型請求不再能耗盡伺服器記憶體（SPEC-142）。
- 前端建置用的原始檔（`templates/`、`css/`、`assets.json`）不再對外提供；過期的還原預覽每小時清除（SPEC-142）。

### Added
- 登入自動續期：App 開著或回到前景時，token 過了一半就換新，常用的人不會每週被登出；登入滿 30 天後仍要重新輸入密碼（`POST /api/auth/refresh`，SPEC-143）。
- 部署後的 release-check 失敗且這次沒有改 schema 時，CI 自動回到上一版映像；瀏覽器測試重跑時保留第一次的診斷並寫入 run summary（SPEC-144）。

### Fixed
- 剛開穿的鞋以開穿以來的天數（至少 14 天）計算月均，退役日期不再晚一年以上（SPEC-142）。

### Changed
- 前端共用格式化移到 `app-format.js`，功能之間不再直接呼叫彼此，`cross_script_names` 由 153 降為 132（SPEC-145）；LLM 轉接層不再讀環境變數；README 概覽的版本、規格、端點與測試數改由 `docs-check` 檢查。Asset 5.4.0／shell v146，schema 14 不變。

## [5.3.7] - 2026-11-28

### Fixed
- Strava 匯入時，在「當天已有手動紀錄」的衝突中手動連結一筆慢速健行或步行，現在會依健行的配速上限（每公里 120:00）補上移動時間，和自動連結一致（SPEC-141）。Asset 5.3.7／shell v145，schema 14 不變。

## [5.3.6] - 2026-11-28

### Fixed
- 月報產生與 AI 工具的非預期錯誤現在會寫入伺服器紀錄（階段、年月或工具名稱與 traceback，不含月報內容與工具參數），使用者看到的訊息不變（SPEC-140）。

### Changed
- 後端模組不再使用其他模組的私有函式（`normalize_gear`、`validate_completed_run_date` 改為公開），`architecture-check` 會擋下新的違規。Asset 5.3.6／shell v144，schema 14 不變。

## [5.3.5] - 2026-11-28

### Fixed
- 健行與步行的跑步時間可以慢到每公里 120:00，陡坡健行不再被當成打錯；路跑與越野跑維持每公里 1:00–60:00。錯誤訊息與即時提示會顯示該類型的範圍，Strava 匯入的慢速健行也會保留移動時間（SPEC-139）。

### Changed
- 讀取模型不再依賴應用服務、AI 工具不再自己查資料庫，`architecture-check` 會擋下這兩種違規；README 的 Strava 健行／步行匯入與鞋子里程說明更新到目前行為。Asset 5.3.5／shell v143，schema 14 不變。

## [5.3.4] - 2026-11-27

### Fixed
- 訓練課表的「強度（實際／建議）」欄全部統一成「實際/建議」格式（如 `輕鬆 1/0`、`穩定 1/1`、`比賽配速 0/1`），不再在沒有建議的區間或未開始的週省略斜線（SPEC-124）。Asset 5.3.4／shell v142，schema 14 不變。

## [5.3.3] - 2026-11-27

### Changed
- **移除跑鞋「月跑量」欄位**（SPEC-138）：新增／編輯跑鞋表單不再詢問人工填寫的「月跑量」；移至退役或現役時也不再送出或自動補算平均值。
- **退役預估**：從來沒跑過的新鞋不再依預設月跑量虛構退役日期，清單與單鞋分析顯示「—」並提示「還沒有跑步紀錄，不預估」，跑過一次後改依近 90 天實際里程預估。
- **AI 工具與匯出**：AI 教練 `list_my_shoes` 與 CSV／XLSX 匯出不再包含該鞋分配月跑量欄位；資料庫欄位、API 相容性與 v1–v6 帳號備份不變。Asset 5.3.3／shell v141，schema 14 不變。

## [5.3.2] - 2026-11-27

### Fixed
- 淺色主題：新手引導的目前步驟、Strava 衝突提示、日期與長距離警示、Strava 徽章與錯誤訊息改用主題色，對比至少 4.5:1（SPEC-137）。
- 跑鞋視窗：在欄位按 Enter 就能儲存；暱稱獨立一列，品牌與鞋款並排。
- 新手引導改指「訓練分析」頁；月報的模型選單和 AI 對話一樣叫「今日免費模型」。

### Changed
- 頁面預先載入所有原生模組，啟動時不再一個接一個下載；移除未使用的 CSS、token 與函式，樣板不再有 inline style，隱私說明與 logo 各只有一份來源。Asset 5.3.2／shell v140，schema 14 不變。

## [5.3.1] - 2026-11-27

### Fixed
- 個人最佳卡片的每一筆都標出那次跑步的日期與距離；之前只有取自較長跑步的成績才標，同一張卡有的有、有的沒有（SPEC-136）。Asset 5.3.1／shell v139，schema 14 不變。

## [5.3.0] - 2026-11-27

### Added
- 個人最佳：訓練分析分頁在比賽準備上方列出 5K、10K、15K、半馬最快的前 3 名，含配速、日期與鞋款；比較長的跑步以平均配速換算成該距離，所以一場半馬也能是 5K 最佳。新增唯讀 API `GET /api/analytics/personal-bests`（SPEC-136）。
- 個人最佳卡片的「設為比賽參考成績」會打開比賽設定並帶入參考距離與時間，按「儲存」才更新預估完賽。Asset 5.3.0／shell v138，schema 14 不變。

## [5.2.7] - 2026-11-27

### Changed
- 前端解耦：對話框的關閉方式、自動更新前的「忙碌中」判斷與資料變更後的重繪，都改由各功能向共用 script 登記，共用 script 不再呼叫任何功能的函式；登入時的 AI 對話恢復改走主畫面打開的 hook。跨 script 名稱 163 → 153（SPEC-135）。
- 「資料日期」在跨日回到 App 時也會更新；儲存年度目標後入門卡立即反映。Asset 5.2.7／shell v137，schema 14 不變。

## [5.2.6] - 2026-11-26

### Fixed
- 新手引導的「略過」、Strava 匯入的日期範圍與 AI 對話暫存改依帳號識別碼保存，同名重新註冊的新帳號不會沿用舊帳號的設定；先前以名稱保存的「略過」會由同名帳號接手一次（SPEC-134）。

### Changed
- 正式映像內含所有文件化的 schema 回滾腳本，基底映像以 digest 固定並由 Dependabot 每月更新（SPEC-134）。
- 前端解耦：比賽目標的儲存狀態、註冊方式改由寫入它的 script 持有；其他功能以 `signOutWithNotice`／`showLoginNotice` 回到登入畫面；`formatLocalTimestamp` 移到 `app-dates.js`。跨 script 名稱 166 → 163（SPEC-134）。

## [5.2.5] - 2026-11-26

### Fixed
- 月報請求因為月份在未來或模型不允許而被拒絕時，不再扣 AI 額度（SPEC-133）。
- 已存月報清單以最新請求為準，剛產生的月份不會被較舊的回應蓋掉。
- 支出的每月平均只除以各月份的金額，購買日期格式不正確的舊鞋款仍算進總額。
- 匯出下載不再在點擊後立刻釋放下載連結，避免部分 Safari／WebKit 取消下載。Asset 5.2.5／shell v135，schema 14 不變。

## [5.2.4] - 2026-11-26

### Fixed
- 產生月報時切到別的分頁再切回來，正在產生的報告不會再被「載入中」或「此月份尚無報告」蓋掉（SPEC-132）。
- 跑鞋 CSV／XLSX 匯出在登出或換帳號後才收到檔案時不再下載，和帳號備份下載一致。
- 訓練課表模組改在頁面載入時就匯入，新版上線後還開著的舊版頁面不會拿到不相容的新版模組；第一次載入失敗時會重試。Asset 5.2.4／shell v134，schema 14 不變。

## [5.2.3] - 2026-11-26

### Changed
- README 開發歷程補上 v5.1～v5.2（SPEC-131）。
- 忘記密碼的嘗試次數，對不存在的帳號改依帳號查詢的規則分組（名稱只忽略 A–Z 大小寫、email 忽略大小寫）；存在的帳號仍以帳號分組，回應不變。Asset 5.2.3／shell v133，schema 14 不變。

## [5.2.2] - 2026-11-26

### Fixed
- AI 教練：模型用文字一次寫出多個工具呼叫時，對話紀錄只留下實際執行的那一個，不再讓模型引用它沒拿到的數字；串流時重複送出完整工具名稱的供應商不再變成「未知工具」（SPEC-130）。
- 網路搜尋第一次失敗、第二次沒有結果時改回報「沒有結果」；搜尋失敗時不再把供應商的原始錯誤（可能含代理或內部網址）傳到畫面，只記在伺服器 log。
- 管理員名稱和帳號名稱改用同一個比對規則（只有 A–Z 不分大小寫），不同帳號不會同時符合同一個管理員名稱。
- 自動產生的邀請碼撞到既有邀請碼時會重抽；Strava 預覽沒勾健行與步行時，總筆數包含被排除的筆數。Asset 5.2.2／shell v132，schema 14 不變。

## [5.2.1] - 2026-11-26

### Fixed
- 用不同大小寫登入（例如註冊 `runner`、登入打 `Runner`），不會再看不到這台裝置上的離線待送跑步與草稿（SPEC-129）：本機資料改依帳號永久識別碼分區，登入後顯示的名稱也改用伺服器的寫法；之前用各種大小寫存下的本機資料會在第一次開啟時自動併入。
- 刪除帳號後，同一台裝置上新註冊的同名帳號不會再沿用舊帳號的本機草稿與待送跑步。Asset 5.2.1／shell v131，schema 14 不變。

## [5.2.0] - 2026-11-26

### Added
- 目標賽事的異動歷史與誤刪復原（SPEC-128）：新增、修改與刪除目標賽事會出現在「異動歷史與誤刪復原」，刪除的目標賽事可以按「復原誤刪」找回（含課表週數）；已經設定新的目標賽事時不會蓋掉它。目標賽事的異動不放進 JSON 備份的異動歷史，備份格式維持 v6。Asset 5.2.0／shell v130，schema 14 不變。

## [5.1.1] - 2026-11-26

### Changed
- 訓練課表的排版移到獨立的 native module（SPEC-127），畫面不變：`runtime/race-plan-view.mjs` 產生課表表格與說明文字，不碰 DOM；`app-pace-charts.js` 從 406 行降到約 340 行，只負責載入與寫入畫面。Asset 5.1.1／shell v129，schema 14 不變。

## [5.1.0] - 2026-11-25

### Added
- 帳號備份包含目標賽事（SPEC-126）：JSON 備份升為 v6，帶入比賽名稱、日期、距離、目標時間、參考成績與課表週數。「只新增」在接收帳號沒有目標賽事時加入，「新增並更新」覆寫為檔案內容，預覽會列出目標賽事。v1～v5 備份照常匯入。Asset 5.1.0／shell v128，schema 14 不變；舊版不接受 v6 檔案，回滾後請重新下載備份。

## [5.0.6] - 2026-11-25

### Fixed
- 課表週數留白時改由後端決定（SPEC-125）：`PUT /api/race-goal` 不帶 `plan_weeks` 時存入距離比賽剩下的週數（最多到距離預設、至少 4 週），和網頁的建議相同；之前直接呼叫 API 會改用距離預設週數，課表從比賽前 12～16 週開始。
- 還原視窗、使用指南與 README 的「新增並更新」改寫為支援 v2 以後的備份（原本寫 v2/v3、v2～v4）；README 開發歷程補上 v4.27～v5.0，課表說明補上 SPEC-122～124。Asset 5.0.6／shell v127，schema 14 不變。

## [5.0.5] - 2026-11-25

### Added
- 課表每週建議強度次數（SPEC-124）：每週 1 次比賽配速跑，累積期週跑量 25 km 以上再加 1 次更快（5K、10K）或穩定（半馬、全馬）的跑步，比賽週只有比賽，其餘輕鬆跑。強度欄改為「實際／建議」次數，本週說明列出建議次數與配速範圍。Asset 5.0.5／shell v126，schema 14 不變。

## [5.0.4] - 2026-11-25

### Changed
- 課表會依實際執行調整之後的週（SPEC-123）：累積期某週的前兩週實際跑量不到建議的 6 成時，這週起改從實際跑量重新累積，減量與比賽週跟著調整，課表標示「已調降」；已開始的週不會再變，也不會因跑得比較多而往上加。Asset 5.0.4／shell v125，schema 14 不變。

## [5.0.3] - 2026-11-25

### Fixed
- 課表不再砍掉有底子跑者的長跑（SPEC-122）：起點的長跑已經超過該距離的預設高峰（例如 10K 的 14 km）時，課表維持原本的長跑。

### Changed
- 課表最長一次不到比賽距離 75% 時，改為說明把課表拉長到幾週，或平常週跑量提高到多少就排得到，不再建議與跑量無關的「放寬目標時間」。Asset 5.0.3／shell v124，schema 14 不變。

## [5.0.2] - 2026-11-25

### Changed
- 課表的「比賽配速段」改成「強度（次）」（SPEC-121）：每週列出有填時間的路跑落在輕鬆、穩定、比賽配速、更快各幾次，區間與下方強度分布圖相同。

### Fixed
- 週數較短的課表，減量週不再比高峰週多：減量週與比賽週改以課表實際排到的最高週跑量計算。Asset 5.0.2／shell v123，schema 14 不變。

## [5.0.1] - 2026-11-25

### Changed
- 課表週數由使用者決定（SPEC-120）：比賽設定新增「課表週數（含比賽週）」，可填 4～24 週；留白時排「距離比賽剩下的週數」（最多到距離預設），課表從本週開始，不會再出現開始日早已過去、前幾週全是未達的課表。課表說明最前面改成本週的建議跑量、最長一次、已跑與還差多少；之前設定的比賽沿用預設週數，並提示到「調整比賽」修改。
- Schema 14 新增 `race_goals.plan_weeks`，`PUT /api/race-goal` 接受、`GET` 回傳；回滾腳本 `scripts/rollback_schema_fourteen.sql`。

### Fixed
- 本機資料在 Safari／WebKit 偶爾「恢復本機資料失敗：An internal error was encountered in the Indexed Database server」：開啟或交易遇到這個錯誤時換新連線重試一次（也修正 CI 的 WebKit E2E 偶發失敗）。Asset 5.0.1／shell v122。

## [5.0.0] - 2026-11-25

### Added
- 比賽訓練課表（SPEC-119）：設定目標賽事後，訓練分析分頁的「比賽準備」多了每週課表。依比賽距離排 8～16 週，從課表開始前 4 週的平均週跑量起算（不到 15 km 以 15 km 起算），每週最多加 10%、每 4 週一次恢復週、高峰後減量進入比賽週；每週列出建議跑量、最長一次、比賽配速段，以及實際跑量與達成／部分完成／未達。依目前跑量排不出足夠的長距離時會提醒。
- AI 教練新增 `race_training_plan` 工具（共 13 個），問「我的半馬課表這週要跑多少」等問題時讀同一份課表來解說，不自己排數字。
- `GET /api/analytics/race` 回應新增 `plan`（比賽結束後為 null）。Asset 5.0.0／shell v121，schema 13 不變。

## [4.29.14] - 2026-11-25

### Changed
- AI 模型清單的備援（SPEC-118）：本日總使用量前 50 名裡沒有免費且支援工具呼叫的模型時，改從整份當日排行榜依用量取前 5 個，不再直接停用 AI；前 50 名有這類模型時行為不變，不在當日排行榜上的模型仍不列入。Asset 4.29.14／shell v120，schema 13 不變。

## [4.29.13] - 2026-11-25

### Changed
- 現役與退役跑鞋表格對齊（SPEC-117）：退役跑鞋表格新增「預估退役」欄並顯示「已退役」，兩張表欄位、順序與欄寬一致；移至退役與移回現役照常運作。Asset 4.29.13／shell v119，schema 13 不變。

## [4.29.12] - 2026-11-25

### Changed
- 排程 workflow 每天續命（SPEC-116），正式站不變：`offsite-backup.yml` 新增獨立的 `keep-schedules-enabled` job，每天以 `GITHUB_TOKEN` 重新啟用 `offsite-backup.yml` 與 `verify.yml`，避免 repo 60 天沒有 commit 時 GitHub 悄悄停用異地備份與每週漏洞檢查；只有這個 job 有 `actions: write`，失敗只發警告。Asset 4.29.12／shell v118，schema 13 不變。

## [4.29.11] - 2026-11-25

### Changed
- 只有一個使用者的宣告搬到使用者身邊（SPEC-115），畫面不變：`BRAND_COLORS` 移到 dashboard，`byDate` 與 `fmtMoney` 移到支出，`monthRuns` 移到跑步紀錄畫面。跨 script 名稱由 170 降到 166。Asset 4.29.11／shell v117，schema 13 不變。

## [4.29.10] - 2026-11-25

### Changed
- 拆完最後 4 個超過 80 行的前端函式（SPEC-114），畫面與本機資料不變：輪替時間軸、月報產生、本機 IndexedDB 儲存與工作區 controller 都拆成具名步驟，前端已沒有超過 80 行的函式。Asset 4.29.10／shell v116，schema 13 不變。

## [4.29.9] - 2026-11-25

### Changed
- 每個功能登記自己的介面動作（SPEC-113），畫面不變：88 個按鈕、表單與輸入動作從 `app-actions.js` 搬到擁有處理函式的 21 個 script，以 `registerUiActions()` 在載入時登記；`app-actions.js` 只負責分派並凍結動作表，重複或太晚的登記會直接丟錯。跨 script 名稱由 237 降到 170。Asset 4.29.9／shell v115，schema 13 不變。
- 前端測試傳入的替身優先於共用輔助函式（SPEC-112），正式站不變：`featureContext()` 安裝共用函式後把測試傳入的值放回去，三個測試不再需要事後覆寫，SPEC-108 測試改用共用的 `extract()`。

## [4.29.8] - 2026-11-25

### Changed
- 前端函式長度上限（SPEC-111），畫面不變：`architecture-check` 擋住超過 80 行的新前端函式，既有的 4 個長函式記錄在基準裡只准變短；AI 對話的 `sendAgentMessage`（243 行）拆成請求、畫面準備、事件處理與結尾的步驟，鞋款的 `renderCharts`（193 行）拆成四張圖各自的函式。Asset 4.29.8／shell v114，schema 13 不變。
- 開發工具與測試也套用複雜度上限（SPEC-110），正式站不變：ruff 的 C901（上限 10）不再排除 `scripts/` 與 `unit_tests/`；任務執行器改為任務表，文件契約、架構檢查、release-check、診斷驗證與瀏覽器程序清理拆成具名的小函式，兩個測試抽出輔助函式。

## [4.29.7] - 2026-11-24

### Changed
- 登入身分只由 `app-session.js` 寫入（SPEC-109），登入行為不變：`startAuthSession()`／`endAuthSession()` 是唯一的寫入點，架構檢查擋住其他 script 改寫 `authToken`、`currentUser`、`authGeneration`；只有月報與單鞋分析使用的 4 個狀態變數搬到它們自己的 script。跨 script 名稱由 240 降到 237。Asset 4.29.7／shell v113，schema 13 不變。

## [4.29.6] - 2026-11-24

### Changed
- 前端不再有互相引用的 script（SPEC-108），畫面與登入流程不變：登入身分獨立成新的 `app-session.js`；401 時由 `app-api.js` 發出 `auth-session-expired` 事件、`app-auth.js` 登出；工作區與帳號以 `onAuthView()` 登記登入前後要做的事；跑步以 `registerWorkspaceRuns()` 與 `registerWorkspaceEditor('run', …)` 登記草稿與月份快取。互相使用的 script 由 7 對降到 0 對。Asset 4.29.6／shell v112，schema 13 不變。

## [4.29.5] - 2026-11-24

### Changed
- 鞋款編輯、目標表單與帳號設定向工作區登記自己的草稿（SPEC-107），畫面與草稿格式不變：工作區以 `registerWorkspaceForm()`、`registerWorkspaceEditor()`、`onWorkspaceModalOpen()` 取得各功能的存取方式，不再直接操作它們的表單與視窗。互相使用的 script 由 10 對降到 7 對。Asset 4.29.5／shell v111，schema 13 不變。

## [4.29.4] - 2026-11-24

### Changed
- 資料快取的重設由各功能自行登記（SPEC-106），畫面不變：支出與目標以 `registerResourceCache()` 登記失效時要重設的狀態，`refreshCoreData()` 移到 `app-core.js`，工作區改以資料 hook 接收仍符合畫面範圍的資料；登記函式移到最早載入的 `app-lifecycle.js`，架構檢查也擋住載入時呼叫較晚載入的 script。互相使用的 script 由 13 對降到 10 對。Asset 4.29.4／shell v110，schema 13 不變。

## [4.29.3] - 2026-11-24

### Changed
- 共用的前端小工具放到共用的位置（SPEC-105），畫面不變：`getThemeColor()` 移到 `app-state.js`、`reviewCard()` 移到 `app-charts.js`；比賽準備自行登記在月度分頁，比賽表單透過 `onRaceGoalShown()` 接收載入的目標。互相使用的 script 由 16 對降到 13 對。Asset 4.29.3／shell v109，schema 13 不變。
- 拆解帳號匯入的兩個最複雜函式（SPEC-102），功能與資料不變：`execute_import`（複雜度 32）改為依序呼叫鞋款、跑步、月跑量、目標、月報、Strava 匯入紀錄與稽核歷史的步驟函式，`build_changes`（22）拆出跑步 patch、預估總里程、鞋款與月跑量差異；拆完每個函式都在 10 以下，後端的 `# noqa: C901` 由 14 個降到 12 個。
- 拆解 AI 對話、資料庫遷移與模型呼叫的複雜函式（SPEC-103），功能不變：`run_agent_stream`（30）拆成每輪串流、記錄與工具執行的步驟，`run_startup_migrations`（24）依原順序呼叫各遷移步驟，`call_llm_stream` 與 `_fetch_free_models`（各 19）拆出 tool call 片段合併、參數正規化、免費模型篩選與每日排行統計；後端的 `# noqa: C901` 由 12 個降到 8 個。
- 拆完後端其餘的複雜函式（SPEC-104），功能不變：備份驗證、AI 查詢規劃、刪除復原、首頁統計、匯入計畫、網路搜尋、Strava CSV 解析與上傳大小限制都拆成具名的小步驟；後端不再有任何 `# noqa: C901`，之後超過複雜度 10 的函式會直接讓 lint 失敗。

## [4.29.2] - 2026-11-24

### Changed
- 拆解前端中心節點 `app-core.js`（SPEC-101），功能與畫面不變：殼層不再以名稱呼叫各功能，改由功能在載入時以 `registerPanel()`、`registerResourceReader()`、`registerDataHooks()` 登記自己要畫的面板、跑步紀錄的讀取與資料到達時的動作；`localDateISO()` 移到 `app-state.js`。互相使用的 script 由 25 對降到 16 對，跨 script 名稱由 255 個降到 244 個。Asset 4.29.2／shell v108，schema 13 不變。
- 正式站閒置時改為暫停（suspend）而不是停機：再次打開網站只要幾百毫秒就能恢復，不必等冷啟動；費用不變，資料不受影響。部署後的第一次喚醒仍是冷啟動（SPEC-099）。
- 架構檢查加上只准變少的基準（SPEC-100），功能與畫面不變：`architecture-check` 量測前端 classic script 之間共用的頂層名稱（255 個）與互相使用的 script 對（25 對），記在 `scripts/architecture_ratchet.json`；ruff 對後端啟用複雜度規則 C901（上限 10），既有 14 個超標函式暫時以 `# noqa: C901` 標記，標記數量同樣只能減少。

## [4.29.1] - 2026-11-22

### Fixed
- 健行與步行不再出現在跑步日誌的月曆、月份鞋款分布與主力鞋，跑鞋頁的距離分布也只算跑步；紀錄列表仍會列出並標示，方便編輯（SPEC-098）。單鞋分析的「最近跑步」改為「最近使用」並標示類型。Asset 4.29.1／shell v107，schema 13 不變。

## [4.29.0] - 2026-11-22

### Added
- 新的運動類型「步行」：和健行一樣只計入鞋子里程，平常走路不再被標成健行（SPEC-097）。

### Changed
- Strava 匯入預設不匯入健行與步行，預覽會顯示這段期間有幾筆、幾公里；要勾選「也匯入健行與步行」才會匯入，避免和以前手動加在鞋子上的里程重複計算。`Walk` 改記為步行。Asset 4.29.0／shell v106，schema 13 不變。

## [4.28.0] - 2026-11-22

### Added
- 跑步紀錄可以選擇運動類型：路跑、越野跑或健行（SPEC-096）。三種都計入鞋子里程；越野跑計入跑量與目標但不計入配速；健行只計入鞋子里程，不影響月跑量、目標、熱力圖、連續天數與配速分析。新增時預設沿用該鞋最近一次的類型，列表會標示越野跑與健行。
- Strava 匯入的越野跑（`TrailRun`）記為越野跑，健行與步行（`Hike`、`Walk`）記為健行；以前會略過的健行現在會補進鞋子里程。

### Changed
- 配速趨勢、平均配速、比賽準備度與單鞋平均配速只看路跑；跑步總計不含健行。帳號備份升為 v5（含運動類型），v1–v4 備份匯入時一律視為路跑。Schema 13（`runs.activity_type`，舊紀錄為路跑，統計不變）；asset 4.28.0／shell v105。

## [4.27.2] - 2026-11-21

### Changed
- 前端全域狀態拆分第二階段（SPEC-095），畫面與功能不變：核心資料改存在 `runtime/core-data.mjs` 的 store，所有 script 透過唯讀的 `coreData` 讀取（例如 `coreData.shoes`），原本的 7 個全域變數移除；讀取端改寫或就地排序共享陣列會直接丟錯，architecture-check 也擋住讀取已移除的全域變數。前端測試改以真正的 store 準備資料。Asset 4.27.2／shell v104，schema 12 不變。

## [4.27.1] - 2026-11-21

### Changed
- 前端全域狀態拆分第一階段（SPEC-094），畫面與功能不變：鞋款、月跑量、目標、Strava 匯入紀錄與支出這些核心資料改由新的 native module `runtime/core-data.mjs` 定義載入規則，只有 `app-resources.js` 的 `applyCoreResource()` 能寫入，architecture-check 擋住其他檔案直接修改；本機快取的月跑量也會挑選顯示年份。Asset 4.27.1／shell v103，schema 12 不變。

## [4.27.0] - 2026-11-21

### Fixed
- 在比台灣快的時區（例如日本）午夜後新增跑步，預設日期不再是「明天」而被拒絕：前端的今天、預設月份與年份都依服務的台灣日曆計算（SPEC-093）。
- 帳號名稱含非 ASCII 大寫字母（例如「Ärger」）時可以正常登入。
- 只改距離時，若與已記錄的跑步時間換算出不合理的配速會提醒一併修改或清除時間，不再留下異常配速。
- 刪除帳號後，下一個新帳號不會沿用舊帳號當天的 AI 與上傳額度；同一帳號以名稱或 email 申請重設密碼共用一個寄信上限。

### Security
- 尚未註冊的 `ADMIN_USERNAMES` 名稱只有全新部署的第一個帳號能註冊；之後的管理員請先註冊一般帳號，再把名稱加入 `ADMIN_USERNAMES`。
- 登入 token 必須帶帳號識別（v4.24.2 以前的舊格式已全部過期）；email 驗證碼改用專用的衍生金鑰，部署當下尚未使用的驗證碼需要重新寄送。

### Changed
- AI 對話在等待模型時不再占用資料庫連線；`llm.py` 的金鑰與輸出上限由 `create_app` 注入；統計數字一律四捨五入（例如 2.675 → 2.68）。Asset 4.27.0／shell v102，schema 12 不變。

## [4.26.1] - 2026-11-21

### Fixed
- Strava 衝突活動選「匯入為新紀錄」時，若它的裝備只出現在衝突活動裡，原本沒有鞋款配對可選而被默默略過；現在每個衝突的裝備都會列出配對（SPEC-092）。
- 兩筆衝突連結到同一筆手動紀錄時，前端直接提醒並停用匯入，後端回明確的錯誤，不再要求重新預覽；衝突下方即時顯示已選擇的連結與匯入筆數。
- 註冊名額已滿的 `error.code` 恢復為 `capacity`（其他 403 仍是 `forbidden`）；「登出所有裝置」連按兩下不再顯示失敗。Asset 4.26.1／shell v101，schema 12 不變。

## [4.26.0] - 2026-11-20

### Added
- Strava 匯入遇到當天已有手動紀錄、卻無法自動判斷是不是同一次的活動時，預覽會逐筆列出，可以選擇略過（預設）、連結到當天某一筆手動紀錄，或匯入為新紀錄（SPEC-091）。連結時保留手動輸入的距離與鞋款，只有距離接近時才補上時間。Asset 4.26.0／shell v100，schema 12 不變。

## [4.25.2] - 2026-11-20

### Changed
- 模組解耦（SPEC-090），功能與畫面不變：唯讀統計 `analytics.py`、`goals.py`、`reports.py` 移入 `read_models/`（`insights.py`、`goal_progress.py`、`report_snapshot.py`）；改密碼通知移到共用的 `routers/password_notices.py`，架構檢查禁止 router 互相 import；`app-monthly-charts.js` 拆出 `app-trend-charts.js`，`app-pace-charts.js` 拆出 `app-race-goal.js`。Asset 4.25.2／shell v99，schema 12 不變。

## [4.25.1] - 2026-11-20

### Added
- 以 MIT 授權釋出（`LICENSE`）。

### Security
- 內建的 Chart.js 4.4.7 與 marked 15.0.12 以相同版本列入 npm 鎖定檔，`verify` 與 `audit-deps` 會稽核 npm 套件，GitHub 的相依套件警示也看得到它們（SPEC-089）。

### Changed
- 跑鞋資料表加上擁有者索引，啟動時自動建立。Asset 4.25.1／shell v98，schema 12 不變。

## [4.25.0] - 2026-11-20

### Added
- 「資料與同步」新增「登出所有裝置」（SPEC-088）：手機遺失或懷疑別人登入過時，不用換密碼也能讓所有裝置（包括這一台）重新登入。

### Security
- 邀請制註冊改為先檢查邀請碼再檢查名稱，沒有有效邀請碼時無法試出哪些帳號名稱已被使用。Asset 4.25.0／shell v97，schema 12 不變。

## [4.24.2] - 2026-11-20

### Security
- 登入 token 綁定帳號本身（SPEC-087）：帳號刪除後有人用同一個名稱重新註冊，被刪帳號裝置上還沒過期的登入不能進入新帳號。之前簽發的 token 照常有效到期，不需要重新登入。
- GitHub Actions 全部釘選到 commit SHA（含第三方的 `superfly/flyctl-actions`），標籤被移動也不會改變部署 job 執行的程式。

### Fixed
- 瀏覽器封鎖網站資料（例如封鎖所有 Cookie 與網站資料）時頁面打不開；現在照常啟動，登入只保存在這個頁面，重新整理後要再登入。
- 403 回應的 `error.code` 改為 `forbidden`，原本一律是 `capacity`；畫面訊息不變。Asset 4.24.2／shell v96，schema 12 不變。

## [4.24.1] - 2026-11-20

### Fixed
- AI 對話的「已思考 N 秒」改從這一輪開始算（送出訊息或上一個工具完成），接續泡泡裡已經數到的秒數（SPEC-086）。原本從第一個思考片段才開始計時，模型等了 30 幾秒才一口氣送出思考內容時，每個區塊都只顯示「已思考 1 秒」。Asset 4.24.1／shell v95，schema 12 不變。

## [4.24.0] - 2026-11-20

### Added
- AI 對話即時顯示思考過程（SPEC-086）：推理模型回答前的思考內容會在答案上方即時出現，開始回答或查資料時收合成「💭 已思考 N 秒」，點開可再看；還沒有任何內容時，泡泡顯示「思考中… N 秒」。思考內容不保存、不送回下一輪，也不改變模型的推理設定。Asset 4.24.0／shell v94，schema 12 不變。

## [4.23.1] - 2026-11-20

### Security
- 寄信的 STARTTLS 改為驗證 Gmail 的憑證與主機名稱；原本 Python 預設不驗證，攔截連線的人可以讀到應用程式密碼和驗證碼（SPEC-085）。
- 邀請制下不能註冊 `ADMIN_USERNAMES` 裡的名稱，管理員帳號也不能刪除：管理員權限跟著名稱走，空出來的名稱會讓下一個註冊的人成為管理員。第一個管理員仍在 `REGISTRATION_MODE=open` 時註冊。
- 驗證碼的次數在比對前就計入，同時送出的猜測不能超過每組 5 次；每個帳號每天最多試 10 次驗證碼（帳號與 email 共用），重寄不重算。Asset 4.23.1／shell v93，schema 12 不變。

## [4.23.0] - 2026-11-19

### Added
- 新帳號引導（SPEC-084）：跑步頁最上方顯示「開始使用：三個步驟」（新增第一雙鞋、記錄跑步或匯入 Strava、設定月目標），每步有直接開啟表單的按鈕，完成的步驟打勾；三步都完成或按「略過引導」後不再顯示。已經有鞋子、跑量與目標的帳號看不到。Asset 4.23.0／shell v92，schema 12 不變。

## [4.22.1] - 2026-11-18

### Added
- 密碼變更通知信（SPEC-083）：登入後更改密碼、用 email 驗證碼重設、管理員產生臨時密碼時，都寄信到綁定的 email，寫明帳號、台灣時間與方式；不是本人操作時提示用「忘記密碼？」重設。寄信在回應後進行，失敗不影響密碼變更。
- 登入／註冊頁也可以選「淺色／深色／跟隨系統」（SPEC-082）。

### Changed
- 正式站移除用不到的 `MIGRATION_PASSWORD` secret（只在升級極舊的資料庫或啟用範例資料時需要）。Asset 4.22.1／shell v91，schema 12 不變。

## [4.22.0] - 2026-11-18

### Added
- 外觀主題改為「淺色／深色／跟隨系統」三選一（SPEC-082），預設跟隨裝置設定，裝置切換淺色／深色時畫面與圖表即時更新；啟動畫面依同樣規則顯示，手機狀態列顏色也跟著主題。原本存過淺色或深色的裝置維持原選擇。Asset 4.22.0／shell v90，schema 12 不變。

## [4.21.3] - 2026-11-18

### Changed
- 個人資料清理第二輪（SPEC-081）：比賽準備的測試與版面假資料改成虛構的比賽日期、參考成績與跑步；時間輸入的提示範例改為 `5200 → 52:00`、參考距離提示改為 10；範例資料與舊版升級的預設帳號名稱改為 `Demo`；邀請碼範例改為 `RUNNER24`；README 的 clone 網址不再寫 GitHub 帳號，CHANGELOG 移除發版連結。Asset 4.21.3／shell v89，schema 12 不變。

## [4.21.2] - 2026-11-18

### Changed
- 公開 repo 的個人資料清理（SPEC-081）：範例資料（`SEED_DATA`）改成虛構的鞋款與月跑量；管理員備註與鞋款尺寸的提示不再用真實帳號或尺寸；文件與測試的真實跑步總計、單鞋里程與鞋名改成虛構例子。git 歷史未改寫。Asset 4.21.2／shell v88，schema 12 不變。

## [4.21.1] - 2026-11-18

### Changed
- 登入頁移除「更改密碼」，只留登入、註冊與「忘記密碼？」；知道目前密碼時改到「資料與同步」→「更改密碼」，更改後所有裝置重新登入（SPEC-080）。管理員臨時密碼的說明指向新位置。
- README 的備份範例路徑改成通用的 `~/.local/share/...`。Asset 4.21.1／shell v87，schema 12 不變。

## [4.21.0] - 2026-11-18

### Added
- Email 驗證碼找回密碼（SPEC-079）：「資料與同步」可以綁定 email（輸入寄到信箱的驗證碼才綁定），登入頁新增「忘記密碼？」，用帳號或 email 收驗證碼並重設密碼。寄信使用專用 Gmail 的應用程式密碼（`SMTP_USERNAME`／`SMTP_PASSWORD`），沒設定時自動隱藏。
- 新 API：`POST /api/auth/email/request|confirm|remove`、`POST /api/auth/password-reset/request|confirm`；`/api/auth/registration` 新增 `mail_enabled`，`/api/auth/me` 新增 `email`。

### Security
- 驗證碼 6 位數、10 分鐘、最多試 5 次，只存 HMAC；忘記密碼不論帳號是否存在都回同樣結果，信在回應後才寄；每個 IP／帳號／全站都有寄送上限。Schema 12，asset 4.21.0／shell v86。

## [4.20.4] - 2026-11-18

### Fixed
- 每日加密異地備份的第一次執行在「上傳前解密檢查」失敗：`grep -q` 提早結束讓 `tar` 寫入中斷，在 `pipefail` 下整步失敗。現在先讀完整份清單，再確認 `.db`、`.sha256`、`manifest.json` 都在（SPEC-078）。Asset 4.20.4／shell v85，schema 11 不變。

## [4.20.3] - 2026-11-18

### Added
- 每日加密異地備份（SPEC-078）：`offsite-backup.yml` 每天 03:30（台北）從 Fly 下載正式資料庫、驗證並做還原演練，以 `BACKUP_PASSPHRASE` 用 AES-256 加密後存成 GitHub artifact，保留 30 天；只上傳加密檔。Asset 4.20.3／shell v84，schema 11 不變。

## [4.20.2] - 2026-11-18

### Changed
- 管理員的邀請碼與重設密碼功能從「資料與同步」移到側邊欄的「邀請碼管理」按鈕與獨立視窗，只有管理員看得到；關閉視窗時清掉畫面上的邀請碼與臨時密碼（SPEC-077）。Asset 4.20.2／shell v83，schema 11 不變。

## [4.20.1] - 2026-11-18

### Changed
- 註冊表單的邀請碼提示改為「向管理員索取」，不再顯示像真的邀請碼的範例（SPEC-076）。
- 管理員可以自訂好記的邀請碼（4～20 個英文字母或數字，不分大小寫）；留空仍自動產生 8 碼。Asset 4.20.1／shell v82，schema 11 不變。

## [4.20.0] - 2026-11-18

### Added
- 邀請制註冊（SPEC-075）：註冊預設需要邀請碼（`REGISTRATION_MODE`：invite／open／closed）。管理員（`ADMIN_USERNAMES`）在「資料與同步」產生、查看與停用邀請碼，並可替忘記密碼的人產生臨時密碼。
- 「資料與同步」新增「刪除帳號」：輸入密碼後永久刪除帳號與所有資料。登入與註冊頁新增隱私說明。
- 新 API：`GET /api/auth/registration`、`POST /api/auth/delete-account`、`GET/POST /api/admin/invites`、`DELETE /api/admin/invites/{invite_id}`、`POST /api/admin/reset-password`；`GET /api/auth/me` 新增 `is_admin`。

### Changed
- 帳號名稱不分大小寫（`Runner` 與 `runner` 是同一個帳號），登入失敗鎖定也不分大小寫。
- AI 每個帳號每天的預設上限從 50 次降為 20 次（全站 200 次不變）。Schema 11（`invites` 與 `lower(username)` 唯一索引），asset 4.20.0／shell v81。

## [4.19.4] - 2026-11-18

### Security
- 登入、註冊、改密碼的預設上限從每個 IP 每分鐘 120 次、全站 300 次降為 20／60 次：每次都要做約 0.2～0.3 秒的 bcrypt，原本的全站額度可以吃滿唯一的 CPU（SPEC-074）。
- Strava 預覽與匯入同時只處理一個上傳（忙碌時回 429），並限制每個帳號每分鐘 10 次（`STRAVA_UPLOAD_RATE_LIMIT_PER_MINUTE`），避免同時解析多個 10 MB 檔案撐爆 256 MB 記憶體。Asset 4.19.4／shell v80，schema 10 不變。

## [4.19.3] - 2026-11-18

### Security
- 所有 API 新增每個來源位址每分鐘 600 次的上限（`API_RATE_LIMIT_PER_MINUTE`），在驗證與資料庫之前以記憶體計數，超過回 429；`fly.toml` 設定同時請求上限（soft 25／hard 50），被大量請求灌入時由 Fly 先擋下（SPEC-073）。Asset 4.19.3／shell v79，schema 10 不變。

## [4.19.2] - 2026-11-18

### Added
- 每週跑量與每週最長一次新增「‹ 較早／較晚 ›」，在選定年份內一次切換 16 週；過去的年份不再只看得到 9～12 月（SPEC-072）。`GET /api/analytics/trends` 新增選填的 `weeks_end` 與回應的 `weekly_window`。

### Fixed
- 年度月跑量對比在沒有資料的月份斷線（SPEC-072）：Strava 紀錄從 2024 年 9 月開始，2024 年的線只從 9 月畫起。現在已經開始的月份沒有資料就畫 0，還沒到的月份才留白。
- 過去年份的每週跑量說明寫「本週 0.0 km」；現在只有今天所在的週叫本週，被 12/31 截斷的最後一週標示「只算到 12/31」。Asset 4.19.2／shell v78，schema 10 不變。

## [4.19.1] - 2026-11-18

### Security
- AI 對話與月報新增每日額度：每個帳號每天 50 次、全站每天 200 次，可用 `AGENT_DAILY_LIMIT_PER_USER`、`AGENT_GLOBAL_DAILY_LIMIT` 調整，避免公開註冊的帳號整天消耗 OpenRouter 額度（SPEC-071）。
- 正式站關閉 Swagger UI（`/docs`）與 ReDoc（`/redoc`），`/openapi.json` 保留給部署檢查；所有回應加上 `Strict-Transport-Security`。Asset 4.19.1／shell v77，schema 10 不變。

## [4.19.0] - 2026-11-18

### Added
- 跑鞋分頁新增「跑步里程」卡：所有跑步紀錄的合計與筆數，和 Strava 個人頁的跑步總計一致（例如 1,234.5 km · 210 次跑步），由新的 `GET /api/runs/totals` 提供（SPEC-070）。

### Changed
- 「總里程」卡改名為「跑鞋里程」並註明含步行、健行；移除「需補鞋類別」卡，摘要維持六張。Asset 4.19.0／shell v76，schema 10 不變。

## [4.18.4] - 2026-11-18

### Fixed
- 偶爾才穿的鞋（健行鞋、比賽鞋）近 90 天沒有紀錄時，退役日改用計畫月跑量（預設 60 km）推算，得出不合理的日期（SPEC-069）。現在穿過但近 90 天沒穿的鞋不預估，清單與單鞋分析顯示「—」；還沒穿過的新鞋才用計畫月跑量。API 的 `forecast_source` 新增 `idle_90_days`。Asset 4.18.4／shell v75，schema 10 不變。

## [4.18.3] - 2026-11-18

### Changed
- 跑鞋里程改成和 Strava 完全相同的顯示方式：無條件捨去到小數點第一位（SPEC-068）。Strava 把 512.352 km 顯示成 512.3，先前 App 四捨五入成 512.4。套用到現役／退役清單、首頁總里程、單鞋分析、壽命圖與輪替時間軸；儲存值與行內編輯不變。README 新增「里程如何與 Strava 對帳」。Asset 4.18.3／shell v74，schema 10 不變。

## [4.18.2] - 2026-11-18

### Fixed
- 輪替時間軸的里程和跑鞋清單對不上（SPEC-067）。時間軸只算跑步紀錄，清單是鞋子總里程，還包含記在鞋上的步行與暖身（Strava 的「步行」活動不會匯入成跑步）。提示框現在顯示鞋子里程，並拆成跑步與步行與暖身；跑鞋清單的里程和 Strava 一樣顯示到小數點第一位。Asset 4.18.2／shell v73，schema 10 不變。

## [4.18.1] - 2026-11-17

### Fixed
- 手機數字鍵盤沒有冒號，跑步時間、目標時間與參考成績時間打不出 `52:00`（SPEC-066）。現在直接打數字會從右邊每兩位自動補上冒號：`5200` → `52:00`、`15959` → `1:59:59`；一、兩位數仍是整數分鐘。Asset 4.18.1／shell v72，schema 10 不變。

## [4.18.0] - 2026-11-17

### Added
- 訓練分析新增「比賽準備」（SPEC-065）：設定目標賽事（日期、距離、目標時間，選填參考成績與氣溫）後，顯示倒數、目標配速、依 Riegel 公式預估的完賽時間、近 8 週強度分布（輕鬆／穩定／比賽配速／更快），以及長距離是否足夠（比賽距離 75% 為門檻、建議至少 2 次、最後一次在賽前 14 天前）。配速趨勢依強度上色並畫出目標配速。新增 `GET/PUT/DELETE /api/race-goal` 與 `GET /api/analytics/race`。

### Removed
- 移除只描述資料、無法指導訓練的「月跑量與配速」「累積跑量與配速」「距離與配速」「配速分布」；星期幾跑量與配速保留。Asset 4.18.0／shell v71，schema 10，回滾見 `scripts/rollback_schema_ten.sql`。

### Security
- 開發用依賴升級：`filelock` 4.1.1 → 4.2.7、`pip` 25.3 → 26.2.2，關閉 22 個 Dependabot 警告（只影響 `requirements-dev.txt`，正式環境依賴不變）。已不再使用 pip-tools，移除舊的 pip 版本限制說明。Repo 開啟 Dependabot security updates。
- 發版 workflow 的 commit 清單改以 UTF-8 解碼，Windows 本機跑測試時不再因中文 commit 訊息失敗。

## [4.17.1] - 2026-11-17

### Changed
- 分頁改名：「月跑量」改為「訓練分析」（目標、年度回顧、訓練趨勢與配速分析都是長期資料），「AI」改為「AI 教練」（對話與月報）。README 改寫成作品集形式，加上專案簡介、架構、核心流程、安全、設計取捨與開發歷程。Asset 4.17.1／shell v70，schema 9 不變。

## [4.17.0] - 2026-11-17

### Added
- 月跑量分頁新增「配速分析」（SPEC-064），涵蓋全部紀錄：配速趨勢（每次跑步與近 30 天平均）、月跑量與配速、累積跑量與配速（前 4 週平均週跑量對當週配速，含趨勢線與各區間差距）、距離與配速、配速分布。訓練趨勢的星期幾跑量同時顯示每個星期幾的平均配速。所有數字由後端計算，新增 `GET /api/analytics/pace`。Asset 4.17.0／shell v69，schema 9 不變。

## [4.16.1] - 2026-11-17

### Fixed
- Strava 繁中匯出的時段不只「上午／下午」（SPEC-063）。「晚上 11:30」（UTC）這類活動先前被記到前一天，現在換算成台灣的隔天清晨；凌晨、清晨、中午、傍晚等時段與 24 小時制也都能解析。已經記錯日期的紀錄重新匯入時會修正日期。Asset 4.16.1／shell v68，schema 9 不變。

## [4.16.0] - 2026-11-17

### Fixed
- Strava 匯入不再重複新增手動輸入過的跑步（SPEC-062）。同一天只有一筆距離接近（0.3 km 或 5% 以內）的手動紀錄時，改為連結到那筆紀錄並補上缺少的跑步時間，距離、鞋款與里程不變；同一天有手動紀錄但無法確定是同一次時不匯入，預覽列出筆數與例子。連結後的紀錄之後會被當成已匯入。Asset 4.16.0／shell v67，schema 9 不變。

## [4.15.0] - 2026-11-17

### Added
- 跑步紀錄可以填跑步時間，自動算配速（SPEC-060）：新增與編輯表單多一欄「跑步時間（選填）」，接受 `32:15`、`1:05:30` 或整數分鐘，邊輸入邊顯示配速。跑步列表新增時間與配速欄，月份卡片與單雙鞋分析顯示平均配速（總時間 ÷ 有時間的距離）。
- Strava 匯入讀取移動時間；重新匯入同一份 CSV 會替既有紀錄補上還沒有的時間，不覆寫已有的時間。
- 帳號備份升為 v4，包含跑步時間；舊版無法讀取 v4。Asset 4.15.0／shell v66，schema 9，回滾見 `scripts/rollback_schema_nine.sql`。

### Changed
- CI 更嚴謹（SPEC-061）：任何分支的 push、pull request（測試合併後的結果）與每週排程都跑完整測試，只改文件也跑。`main` 改由 ruleset 保護：只能透過 PR 合併，5 個測試 job 全部通過且分支跟上 `main` 才能合併，不能直接 push 或 force push。部署、發版流程不變。

## [4.14.1] - 2026-11-16

### Fixed
- 「每週最長一次」的近期平均改為只算已結束的週（過去 4 週，不含本週）；本週還沒跑長距離時不再當成 0 km 拉低平均，折線也不再掉到 0。每週跑量圖的 4 週平均同樣不為進行中的週畫點（SPEC-056 修訂）。

### Changed
- 週目標說明列出計算依據「年度目標 ÷ 52.1 週」（一個月約 4.35 週，不是每月目標 ÷ 4）。
- 星期幾跑量改為「跑最多的是週六：270.3 km、30 次，平均每次跑 9.0 km」，tooltip 顯示天數、次數與平均每次距離。Asset 4.14.1／shell v65，schema 8 不變。

## [4.14.0] - 2026-11-16

### Changed
- 新版裝好後在安全時自動套用（SPEC-059）：App 在背景、剛回到前景還沒操作，或閒置 5 分鐘時自動重新載入成新版，不必在每台裝置按「立即更新」。AI 正在回答、月報產生中、有彈窗或行內編輯、有請求還沒完成、輸入框還有文字時先等待；使用中的畫面仍可按提示馬上更新。
- 完成的 AI 對話保存在分頁的 sessionStorage，重新載入或自動更新後還在；關閉分頁、登出或換帳號會清除。
- 第一次升到 v4.14.0 時，各裝置仍需手動更新一次。Asset 4.14.0／shell v64，schema 8 不變。

## [4.13.0] - 2026-11-15

### Added
- 訓練趨勢新增週目標、每週最長一次與星期幾分析（SPEC-056）：每週跑量圖加上週目標虛線（年度目標 × 7 ÷ 全年天數）與達標週數，新增「每週最長一次（近 16 週）」與「星期幾跑量」兩張圖。
- AI 助手新增 4 個工具（SPEC-057）：`running_goal_progress`、`training_trends`、`year_review`、`spending_summary`，直接引用首頁與月跑量分頁相同的後端統計，共 12 個工具。
- README 新增完整的「API 一覽」（48 個端點），`docs-check` 會擋下漏列的端點（SPEC-058）。

### Fixed
- 刪掉的 Strava 跑步不再因重新匯入同一份 CSV 而回來（SPEC-055）。刪除時記住 Strava 活動 ID（schema 8），預覽顯示「另有 N 筆先前刪除過的活動不會重新匯入」；升級前刪除的活動在稽核紀錄還在時一併回填。需要找回時從異動歷史復原。
- 年度回顧在年份進行中時改與前一年同期比較，不再拿今年到今天的里程比去年全年。
- 已退役的鞋不再顯示「預估退役日期」，AI 使用分析也一樣。
- 換鞋提醒門檻統一為 80% 注意、90% 準備換鞋；跑步日誌頁的洞察原本要到 100% 才標為緊急。
- 跑步日誌卡片改顯示所選月份（例如「9 月總里程」），不再寫死「本月」。
- 登入、註冊與改密碼欄位改用標準 `autocomplete`，密碼管理器可以填入帳密（取代 SPEC-005 停用自動完成的決定，登出時仍清空欄位）；加上標準的 `mobile-web-app-capable` meta。

### Changed
- README 的版本說明移到 [`docs/release-notes.md`](docs/release-notes.md)，「## 測試」整理為「開發與測試」與「統計與操作規則」（SPEC-058）。
- 依賴更新：`opentelemetry-api` 1.45.1 → 1.45.2（CVE-2026-126360）。Asset 4.13.0／shell v63，schema 8，回滾見 `scripts/rollback_schema_eight.sql`。

## [4.12.0] - 2026-11-13

### Security
- 頁面加上嚴格的 Content-Security-Policy（SPEC-054）：只允許同源 script，以及建置時以 SHA-256 雜湊放行的三段啟動 script，inline 事件屬性、`eval` 與外部 script 都會被擋下。樣式表上的 inline `onload` 改為可雜湊的 script；離線頁改用不需 script 的「重新連線」連結。
- 所有回應加上 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`／`frame-ancestors 'none'`、`Referrer-Policy: same-origin`、`Cross-Origin-Opener-Policy: same-origin` 與 `Permissions-Policy`；`.js`／`.mjs` 固定以 `text/javascript` 提供。
- 移除 `allow_origins=["*"]` 的 CORS 設定，API 只接受同源呼叫。
- 正式的認證只用 app 注入的密鑰解碼，不再有退回環境預設密鑰的簽章 helper（SPEC-053）。

### Changed
- `docs-check` 會檢查 README 目錄樹列出每個後端／前端模組與 script、SDD 安排每個應用模組、README 寫了每個執行環境變數（SPEC-053）。README 補上 `OR_MODEL`、`ENVIRONMENT`、`DB_DIR`、`DATABASE_URL`、`FRONTEND_DIR` 與 `FLY_APP_NAME` 的說明。
- 瀏覽器 E2E、40 組版面與部署後 release-check 遇到任何 CSP 違規都會失敗。
- 合併重複的 legacy tool-call 掃描、月跑量查詢與 schema 驗證器，行為不變。

### Fixed
- 在 Windows（CRLF checkout、cp950、Python 3.11）上 5 個測試失敗：前端的 SPEC-052 圖示斷言，以及讀 workflow 與產生中文 release notes 的 Python 測試。共用 helper 改以 LF 讀取來源，Python 測試一律以 UTF-8 讀寫。Asset 4.12.0／shell v62，schema 7 不變。

## [4.11.0] - 2026-11-13

### Changed
- 主畫面與分頁圖示改版（SPEC-052）：PWA、iOS 主畫面圖示改為碳黑底配 volt「速度線＋箭頭」標誌與磨耗進度環，瀏覽器分頁的 `favicon.svg` 改用同一個標誌（取代紫色「R」）。圖示有向量來源 `frontend/icons/app-icon.svg`，以 `node scripts/render_icons.cjs` 產生 PNG。已加入 iOS 主畫面的捷徑需刪除後重新「加入主畫面」才會換圖示。Asset 4.11.0／shell v61，schema 7 不變。

## [4.10.0] - 2026-11-13

### Changed
- 運動科技風視覺改版（SPEC-051）：碳黑底加細格線、螢光黃綠（volt）主色、DIN 風格數字字體、斜線速度條標記與英文區塊小標；登入頁、開機畫面與側欄使用新的「速度線＋箭頭」標誌，分頁圖示由 emoji 改為線條 SVG。
- 亮色主題重新配色：螢光黃綠只當底色，文字與線條改用深綠；圖表、跑鞋磨耗色階、熱力圖與跑步月曆都改讀 CSS 主題 token，修正白底上淺綠文字看不清楚的問題。版面尺寸、操作與資料都不變。Asset 4.10.0／shell v60，schema 7 不變。

## [4.9.0] - 2026-11-12

### Changed
- 跑鞋頁的「月跑量佔比」改為「近 90 天月均里程佔比」（SPEC-050）：每雙現役鞋改用近 90 天跑步紀錄算出的實際月均（與單鞋分析的「實際月均」相同），不再使用手動填的計畫月跑量；圓餅中間顯示「近 90 天月均」合計。跑鞋清單 API 新增唯讀欄位 `actual_monthly_km_90_days`。
- 現役跑鞋表格移除「月跑量」欄。計畫月跑量仍可在編輯視窗修改，近 90 天沒有跑步紀錄的鞋，退役預估仍以它回退。

### Fixed
- 跑鞋頁的「跑鞋輪替時間軸」與「每雙鞋的距離分布」偶爾只剩標題和說明、圖是空白，要重新整理才回來。這兩張圖用跑步紀錄算，畫圖前會先清掉舊圖再讀資料；讀取期間跑步紀錄或目標資料才到，會把這次讀取作廢，但跑鞋頁沒有被標記成要重畫。現在這兩種資料到達時都會重畫跑鞋頁。讀取期間切到別的分頁再切回來也會重畫，不再留下空白。Asset 4.9.0／shell v59，schema 7 不變。

## [4.8.0] - 2026-11-11

### Added
- 新版部署提示（SPEC-049）：App 開著時，回到前景、視窗取得焦點、網路恢復及每 30 分鐘會檢查新部署；偵測到新版時顯示「有新版本 v<版號>」，按「立即更新」才重新載入，按「稍後」先隱藏。重新載入時表單草稿會保留，AI 對話會清除。

### Changed
- 不再於偵測到新版時自動重新載入頁面（v4.0.0 起的行為），避免中斷正在進行的 AI 對話。Asset 4.8.0／shell v58，schema 7 不變。

## [4.7.3] - 2026-11-11

### Security
- 帳號備份還原預覽不再能被一份刻意做大的檔案耗盡記憶體（SPEC-047 修訂）：上限從 20 MB 降為 10 MB，跑步與異動歷史各從 50,000 筆降為 10,000 筆，仍容納帳號配額內最大的真實資料（約 7 MB）。預覽加上每帳號每分鐘 20 次、全站 60 次的限制（可用環境變數調整），每個伺服器程序一次只處理一個預覽或還原，忙碌時立即回 429。

### Changed
- push 到 main 自動部署與發版（SPEC-048）：全部測試通過後，先在 Fly 主機建立並驗證資料庫快照，再 `flyctl deploy`、跑匿名 release-check；`package.json` 版號還沒有 tag 時自動打 tag 並以本檔對應段落發 GitHub Release。只有部署 job 拿得到 `FLY_API_TOKEN`，只有發版 job 能寫入 repo。browser 測試遇到 CI WebKit 偶發錯誤會自動重跑一次並留下警告。
- 預覽不再同時保留兩份完整 Python 副本，上傳緩衝交出後即釋放；近上限檔案的預覽記憶體峰值從約 262 MiB（舊上限 18 MiB 檔）降為約 57 MiB（10 MiB 檔）。每帳號暫存預覽上限從 64 MiB 降為 30 MiB。Asset 4.7.3／shell v57，schema 7 不變。

## [4.7.2] - 2026-11-09

### Fixed
- 帳號備份 JSON 的檔名改用台灣時間；Fly 主機在 UTC，原本晚上 0～8 點下載的備份會標成前一天（SPEC-047 修訂）。前端備用檔名也改用本地日期。

### Security
- AI 對話與月報不再把模型供應商的原始錯誤內容（可能含上游細節與帳號識別碼）顯示給使用者，改顯示依狀況整理的訊息（額度已滿、逾時、服務暫停等）；詳細內容只寫進伺服器 log。

### Changed
- 跑鞋清單、月跑量清單與已存月報的查詢從 router 移到 read model，`/health/ready` 的資料庫探測移到 `migrations.ready_schema_version()`；新增測試確保 router 不再自行查詢資料庫。Asset 4.7.2／shell v56，schema 7 不變。

## [4.7.1] - 2026-11-09

### Fixed
- 匯入含異動歷史的備份不再擠掉本機可「復原誤刪」的紀錄：本機異動與備份帶入的唯讀歷史改為各自保留最新 5,000 筆（SPEC-047 修訂）。
- 過期的還原預覽（每帳號最多 64 MiB）改在每次啟動時清除，不必等同一帳號再次預覽。
- 年目標固定兩位小數（月 12.3 km → 年 147.6 km），API、資料庫與備份匯出不再出現浮點尾數。
- `MODEL_REFRESH_COOLDOWN_SECONDS` 上限為 3600，與限流紀錄保留時間一致，避免冷卻被提早清除。

### Changed
- 移除三處沒有作用的 `except Exception: raise`；補上歷史復原衝突分支與 `/health/ready` 503 分支的測試。Asset 4.7.1／shell v55，schema 7 不變。

## [4.7.0] - 2026-11-09

### Fixed
- Strava 日期（SPEC-047）：匯出的 UTC 時間改換算為台灣日期，清晨跑步不再記到前一天或上個月；重新匯入時會修正仍停在舊 UTC 日期的紀錄並移動月跑量，手動改過的日期保留。
- `PUT /api/runs/{id}` 送 `expected_version: null` 改回 422，不再誤報 409「已被更新」；匯出檔名改用台灣時間；同月份新增跑步不再浪費月跑量 ID。
- 稽核 trigger 每次啟動依目前欄位重建，避免日後增刪欄位造成復原缺欄或寫入失敗。
- 測試的 SyntaxWarning（無效跳脫字元）與 330 個未關閉 SQLite 連線警告。

### Security
- 登入鎖定改為兩層：同一來源對同一帳號輸錯 10 次只暫停該來源，跨來源累計 100 次才暫停整個帳號，避免他人把已知帳號鎖在外面。
- 正式環境要求 `SECRET_KEY` 至少 32 bytes，缺少或太短時拒絕啟動；開發用預設密鑰也達 32 bytes。

### Changed
- Schema 6 → 7：新增 `run_tombstones`（刪除身分不再由稽核紀錄推導），替 `mutation_receipts` 加上 `recorded_at`，移除被取代的 `run_creation_requests`；提供 `scripts/rollback_schema_seven.sql`。
- 每個帳號保留最新 5,000 筆異動紀錄、1,000 筆操作回執與 50,000 筆刪除身分，資料庫不再無上限成長。
- 解耦：
  - 匯入 backend 模組不做 I/O，`create_app()` 唯一驗證密鑰並建立 engine。
  - 限流只用 SQLite、在獨立交易中 all-or-nothing 計數，限額來自注入設定。
  - 跑步清單與 Strava 歷史查詢移到 read model；上傳上限文字依實際限制產生。
  - 鞋款驗證規則各只定義一次；操作分派改為固定註冊表；`change_password` 改經 `write_transaction`。
- 前端以 `app-actions.js` 委派 `data-*` 動作，移除約 80 個 inline 事件。Asset 4.7.0／shell v54、51 個 release assets。

## [4.6.0] - 2026-11-09

### Added
- 購買日前跑步提醒（SPEC-046）：新增／編輯跑步的日期早於所選鞋款購買日時提醒確認，仍可儲存；Strava 匯入預覽每個鞋款群組回傳最早日期，配對鞋款較晚購買時提醒。

### Changed
- 冷啟動加速（SPEC-046）：後端啟動不載入 OpenAI SDK（本機載入時間約 600 → 385 ms），Docker image 預先編譯 `backend/`。Asset 4.6.0／shell v53。
- 瀏覽器檢查以 `scripts/browser_probe.cjs` 實際啟動 Chromium／WebKit 判斷；缺 Linux 系統函式庫時 `verify-all` 與 Stop hook 跳過並提示 `install-deps`，release-check 仍要求可用瀏覽器。

## [4.5.1] - 2026-11-09

### Changed
- 清除舊空表與已刪除鞋款標籤（SPEC-045）：啟動時刪除不再使用的空表 `operation_history`、`app_settings`（仍有資料則保留），資料庫 19 → 17 張表、schema 維持 6；年度堆疊圖把已刪除鞋款合併為灰色「已刪除的鞋款」，不再顯示內部編號，日曆標籤改為「已刪除」。Asset 4.5.1／shell v52。

## [4.5.0] - 2026-11-09

### Changed
- 月跑量年度目標總覽（SPEC-044）：移除「查看月份」選單，年度目標卡依上方年份一次顯示 12 個月達標狀態、年度累計與今天應有的進度、年底前每週需求及本月進度；目標設定收進「調整目標」，開始年份改為年份選單並附說明。新增唯讀 `GET /api/running-goal/year`。Asset 4.5.0／shell v51。

### Fixed
- 資料庫備份保留：同一個檔案系統時鐘刻度內連續建立的備份 mtime 相同時，改以檔名中的 UTC 時間排序，不會誤刪最新備份。
- `test_import_paths` 不再受開發者本機 `.env` 的 `SECRET_KEY` 影響。

## [4.4.0] - 2026-11-09

### Changed
- 支出併入跑鞋分頁（SPEC-043）：移除「支出」分頁，支出卡片、年度支出總覽、年度月支出與支出明細移到跑鞋分頁最下方，內容不變；導覽剩 4 個分頁，手機底部分頁列 4 欄。Asset 4.4.0／shell v50。

## [4.3.0] - 2026-11-09

### Changed
- 跑步日誌移除頂端四張摘要卡（本週、連續跑步、本月目標、累計跑量）、里程碑標籤與個人紀錄；保留「今天穿哪雙」。`GET /api/analytics/home` 只回傳選鞋建議（SPEC-042）。
- 每雙鞋的距離分布改為 5 km 一段（<5、5–10、10–15、15–20、≥20 km），依序以紅、黃、綠、藍、紫標示。
- AI 助手與月報合併為一個「AI」分頁，面板上方切換「對話／月報」；手機底部分頁列改為 5 欄。
- Asset 4.3.0／shell v49，schema 6 不變。

## [4.2.0] - 2026-11-09

### Added
- 月跑量分頁「年度回顧」：總跑量與前一年比較、年度目標達成率、跑步次數與天數、平均距離、最長連續、最長一次、最多的一週與月份、最常穿的鞋、買鞋數量與每 km 成本（SPEC-040）。
- 跑步日誌頂端摘要：本週跑量、連續天數、本月目標進度環、累計跑量與下一個里程碑，以及近 30 天的里程碑與個人新紀錄。
- 「今天穿哪雙」：依休息天數建議現役鞋（快到退役里程的鞋排最後），一鍵選入新增跑步表單。
- 跑鞋分頁「每雙鞋的距離分布」與月跑量分頁「年度月跑量對比」。
- API：`GET /api/analytics/home`、`GET /api/analytics/year-review`、`GET /api/analytics/shoe-distance-mix`。

### Changed
- 月跑量分頁只剩頂端一個年份選單，目標、回顧、趨勢與所有年度圖表一起切換。
- 同一雙鞋在所有圖表與表格使用相同顏色。
- 手機版改為固定底部分頁列；標題列「帳號」選單只保留同步、主題與登出。
- Asset 4.2.0／shell v48，schema 6 不變。

### Fixed
- Windows 上瀏覽器 E2E 結束時暫存資料夾偶爾被鎖住而刪除失敗，改為重試。

## [4.1.3] - 2026-11-09

### Changed
- 跑鞋輪替時間軸只列出現役鞋，已退役的鞋不再顯示；`GET /api/analytics/shoe-timeline` 不再回傳退役鞋與 `is_retired` 欄位（SPEC-038 修訂）。Asset 4.1.3／shell v47。

### Fixed
- CI 瀏覽器工作固定在 `ubuntu-24.04`：`ubuntu-latest` 改為 26.04 後，掛進 Playwright noble 容器的 tool-cache Python 缺少 ssl 模組，pip 無法安裝依賴。

## [4.1.2] - 2026-11-07

### Removed
- 月跑量分頁的「月跑量紀錄」表格、新增表單與月份編輯對話框（`app-monthly.js`）。既有月跑量與歷史／手動調整資料保留，圖表、目標、報告、備份與 API 不變；舊裝置上的月份草稿升級後被忽略（SPEC-039）。Asset 4.1.2／shell v46，release asset 50 個。

### Fixed
- Claude Code Stop hook 不再對未變更的工作區重播快取的失敗：回應 hook 回饋時不重複阻擋，之後的停止點重新驗證，避免暫時性網路錯誤（例如 pip-audit 連不到 PyPI）造成無限循環。

## [4.1.1] - 2026-11-06

### Changed
- 月跑量分頁的「月跑量紀錄」表格預設收合，只列出「年度月跑量」選擇的年份（最多 12 列），新增月份後切到該年份（SPEC-039）；Asset 4.1.1／shell v45。

### Fixed
- Claude Code Stop hook 以 UTF-8 讀取事件 JSON，不再因 Windows 主控台字碼頁（cp950）遇到中文或 emoji 時誤判為無效 JSON。

## [4.1.0] - 2026-11-06

### Added
- 月跑量分頁「訓練趨勢」：年度跑步熱力圖與有跑天數／最長／目前連續天數、近 16 週每週跑量與 4 週平均（比前 4 週平均多 30% 以上標示暴增）、年度累計跑量對照目標線與全年推估（SPEC-038）。
- 跑鞋分頁「跑鞋輪替時間軸」：每雙鞋首次到最後一次跑步的期間，標出超過 30 天沒穿的現役鞋（SPEC-038）。
- API：`GET /api/analytics/trends`、`GET /api/analytics/shoe-timeline`；Asset 4.1.0／shell v44，schema 6 不變。

## [4.0.3] - 2026-11-05

### Changed
- 依賴升級：certifi 2026.10.23、python-dotenv 1.2.4、httpx2 2.16.0、ruff 0.17.2、types-openpyxl 3.1.5.20261017；鎖定檔以 `uv pip compile --universal` 重編，保留 Windows 條件（取代 Dependabot #17–#21）。

### Fixed
- 本機工作區 IndexedDB 連線被瀏覽器關閉（iPhone Safari 背景、記憶體壓力或 versionchange）後，下一次讀寫自動重新連線，不再需要重新整理才能存取離線待送跑步與草稿（SPEC-037）。
- 瀏覽器測試的非同步等待改用 `waitForAsync`：Playwright `waitForFunction` 不會等待 async predicate，造成 WebKit 離線佇列測試間歇失敗；新增防回歸檢查。
- PWA 測試：失敗升級後先把 fixture 回復到已安裝版本並等候背景更新與流量結束才模擬斷線；改用 `serviceWorker.ready`；WebKit 偶發（約 1/70）更新佇列永久卡住且未送出請求時，於新瀏覽器重試一次（第二次或已送出未完成仍失敗）。
- Asset 4.0.3／shell v43；schema 6 不變，無資料 migration。

## [4.0.2] - 2026-11-05

### Changed
- 應用時區與「今天」集中於 `backend/clock.py`，取代 8 處各自寫死的 UTC+8；行為不變。
- 統計用四捨五入集中為 `backend/read_models/rounding.py` 的 `round_metric`，取代 4 份重複的 `_round`；輸出數值不變。
- Asset 4.0.1／shell v42 與 schema 6 不變，前端無需更新，無資料 migration。

## [4.0.1] - 2026-11-04

### Security
- AI 回覆與月報的 Markdown 改在 inert document 解析並以屬性 allowlist 清理，修正 `<img onerror>` 可在清理前執行的 XSS（SPEC-036）。
- 已超過自身上限的 IP／帳號不再消耗全站登入與 AI 額度，避免單一來源讓所有人無法登入。
- 新密碼至少 8 字元；同一帳號 15 分鐘內密碼錯誤 10 次後暫停登入與改密碼；不存在的帳號也執行 bcrypt，避免以回應時間推知帳號。
- 非預期的模型錯誤不再把例外原文傳給瀏覽器。

### Fixed
- 鎖定檔改為跨平台編譯：`uvloop` 只在非 Windows 安裝，並鎖定 Windows 需要的 `colorama`；Windows 可直接執行 `task.py setup`。
- Asset 4.0.1／shell v42，schema 6 不變。

## [4.0.0] - 2026-10-25

### Changed
- 資料與同步依狀態顯示操作；草稿、備份、歷史與本機清理區預設收合。
- PWA 偵測到新部署後會自動載入最新版，不再顯示確認更新提示。
- 跑步紀錄及鞋款選單移除使用者無法辨識的資料庫數字編號。
- Asset 4.0.0／shell v41，schema 6 不變。

### Release status
- 目前上線測試的穩定版；預期不再特別調整。

本專案的重要變更依 [Keep a Changelog](https://keepachangelog.com/zh-TW/1.1.0/) 分類，版本號遵循 [Semantic Versioning](https://semver.org/lang/zh-TW/)。完整部署說明另見各版本的 GitHub Release。

## [3.10.4] - 2026-10-25

### Fixed
- 來源網站復原手動跑步後再搬移，保留同一紀錄身分，不再重複計算跑量。
- 相同小數里程備份不因浮點尾差誤判更新；新的累積值保持兩位精度。
- 手動同步、前景與另一分頁提交後重新讀取雲端，保持未送出輸入與帳號隔離。

### Changed
- 帳號下載使用 archive v3，附有界、原生來源的跑步 aliases；仍讀取 v1/v2 並保留舊指紋。舊 App 需更新才能匯入 v3。
- Asset 3.10.4／shell v39，schema 6 不變。

## [3.10.3] - 2026-10-25

### Fixed
- 同帳號備份不再重建已刪除跑步；明確復原後保留所有來源別名，後續匯入可正確更新。
- 離線佇列每次送出使用獨立租約，舊請求不再覆寫重新登入後的同步狀態。
- 同步及誤刪復原區分提交成功與畫面刷新失敗，復原可單獨重試讀取。

### Changed
- 抽出跑步來源身分 service 與共用核心資料刷新驗證，補上組合流程回歸及使用指南。
- Asset 3.10.3／shell v38；schema 6 不變。

## [3.10.2] - 2026-10-24

### Fixed

- 匯入提交與畫面刷新分離；刷新失敗提供只讀重試，舊視窗／帳號的回呼不會改寫新狀態。
- 帳號匯出與匯入共用契約、集合與 20 MiB 限制，超限明確拒絕，不再產生無法匯入的檔案。
- 下載預設包含歷史，可明確取消歷史並於檔名／畫面揭露；不靜默截斷業務資料。
- 匯入計畫包含實際欄位差異及最終里程，預覽與執行共用，區分新增、實際變更、相同及保留刪除。
- 跑步月曆移除鞋款旁的次數文字，保留鞋款、每日里程與日期操作。

### Changed

- 新增 query-free `account_import_changes.py`，executor 只套用計畫 patch；時間比較、里程投影與差異統計集中。
- Asset 3.10.2／shell v37，schema 6 不變、51 個 release assets。

## [3.10.1] - 2026-10-24

### Fixed

- 非同步本機清除綁定 session 與操作，舊成功／失敗不修改新帳號，等待期間新輸入與編輯草稿保留。
- 匯入只更新有差異的欄位與里程，無變更／額外紀錄不增加版本、revision 或異動，避免假衝突。
- 每份預覽使用獨立 token，較早請求晚完成不再覆蓋最新預覽。關窗／過期回收，最多每人 8 份、合計 64 MiB。

### Changed

- 匯入規劃／來源辨識與寫入分離，預覽與套用共用計畫；交易與回執仍由 application service 管理。
- 原生 account restore controller 注入 session、transport 與 key，DOM bridge 只呈現；新增本人預覽 DELETE。
- Asset 3.10.1／shell v36、51 個 release assets；schema 6 僅調整預覽主鍵，保留現有 token。備份、升級與回滾步驟見 README／SPEC-030。

## [3.10.0] - 2026-10-24

### Added

- 帳號資料下載與匯入 UI 明示目前網站／帳號、來源與匯出時間。保留只新增模式，新增 v2「新增並更新同來源資料」，可更新先前匯入的鞋款、跑步、月份調整、目標及月報，保留額外資料與已刪除跑步。
- 繁體中文使用指南，說明雲端下載→本機版登入→選檔與模式→預覽→確認匯入，以及瀏覽器暫存與本機版資料庫的差異。

### Fixed

- 立即同步顯示空清單、離線、未就緒、進行中、完成及待處理結果，舊帳號完成不污染新帳號。
- 帳號資料下載在資料與同步視窗顯示進度／結果／錯誤，不再把失敗訊息放到隱藏的匯出視窗。
- 匯入更新後由後端重新彙總里程，支援跑步換鞋／換月份，並撤銷被更新月報的舊生成資格。

### Changed

- 預覽模式與內容共同綁定 hash、本人 revision 與操作回執；預設 merge 及舊預覽相容，update 僅接受 v2。
- Asset 3.10.0／shell v35，維持 schema 5 與 50 個 release assets；回滾可部署 v3.9.0 image，無須修改資料庫 schema。

## [3.9.0] - 2026-10-24

### Added

- SPEC-027：依帳號保存表單與編輯版本、最近資源快照；側欄「資料與同步」可恢復／捨棄草稿及清除目前帳號的本機資料。
- 新增跑步的 IndexedDB 同步佇列，原子消耗對應草稿、多分頁 lease、相同操作重播、登入過期暫停及明確刪鞋配對；離線重開可保留。
- 帳號備份 v2 及 v1 相容匯入：有界驗證、本人預覽、revision 檢查、來源 mapping、保留既有內容及一次交易合併；同檔／來源重複不重建。
- SQLite 同交易異動事件、本人歷史分頁及防衝突誤刪復原；匯入歷史唯讀，復原同步重算里程與配額。

### Changed

- 原生 workspace controller 注入 storage／session／transport，IndexedDB 與 DOM adapters 分離；移除年度、目標、洞察舊快取鏡像。
- 新 `/api/operations` 統一身分、版本與回執；既有 HTTP adapters 保持相容，錯誤補機器可讀 code。Schema 5 增加 metadata／歷史／mapping，run／month 主鍵不重用。
- README、SPEC-027、ADR-0010、SDD、測試策略與 harness 同步；Asset 3.9.0／shell v34、50 assets；本機驗收 508 Python、124 Node、94.66% 後端分支覆蓋率，包含 40 組版面與雙引擎 E2E／PWA，沒有 browser skip。正式 migration 須先完成備份與隔離還原，部署後執行匿名 release-check。

## [3.8.0] - 2026-10-23

### Fixed

- 新增跑步選定鞋款遭刪除後保留「請重新選擇」，重繪不默默改記其他鞋款。
- 鞋款／月跑量行內編輯保留 DOM、草稿與顯示列快照；背景來源、主題與跨日重繪不自動提交部分數字，明確提交仍檢查原版本。
- 月報以最新開始的生成身分驗證保存，舊請求不能覆蓋新內容與統計；失敗／取消保留之前成功報告。
- Strava 匯入期間停用配對，失敗只解鎖同一視窗；延後資源 dispatch 在發送前拒絕過期 session。

### Changed

- 依來源失效相依分頁；年度彙總、目標進度與洞察讀取由 resource store 合併 pending／快取與拒絕過期結果，格式錯誤可重試。
- 月報 application service、條件持久化、統計、LLM adapter 與 SSE 分離；月報 router 納入交易邊界檢查。
- Schema 4 僅新增 user／月份最新身分表，不改寫既有報告／里程；同步 README、SPEC-025／026、ADR-0009、SDD、測試策略與 rollback。
- Asset 3.8.0／shell v33，45 個 release assets；驗收基線為 475 Python、113 Node，完整 browser／CI 與部署證據見 GitHub Release。

## [3.7.2] - 2026-10-23

### Fixed

- v3.7.1 tag E2E 發現首次月跑量 panel 的延後 render 可能在使用者輸入後才建立 goal baseline，把 180 覆蓋回 125。現在切換分頁時先同步準備表單，再延後繪製圖表。
- Node 回歸與雙引擎 E2E 固定暫停第一個 panel frame，驗證先輸入／失焦、釋放 render 及晚到 server goal 仍保留草稿；不以重跑通過取代修正。
- Asset revision 3.7.2／shell v32，schema 3、44 個 release assets；v3.7.0／v3.7.1 tags 保留原始內容。
- 本機 verify：464 Python、106 Node；雙引擎 E2E／PWA 及匿名 44 資產 release-check 通過。

## [3.7.1] - 2026-10-23

### Fixed

- v3.7.0 main PWA CI 在 WebKit 的 worker script request 逾時，尚未建立 installing candidate。離線 fixture 改以 HTTP 503 結束背景 register/update，避免 TCP drop 後的重試阻塞 scope job queue。
- 每次恢復在線前驗證 offline registration.update 在 10 秒內失敗，再驗證後續候選更新；保留完整離線 shell、API exclusion、failed upgrades 與 recovery 測試，沒有放寬 deadline 或定向重跑取代修正。
- Asset revision 3.7.1／shell v31；schema 3、44 個 release assets。原 v3.7.0 tag 不改寫。
- verify-all 全數通過：464 Python、105 Node、95.29% backend branch coverage、40 組版面、雙引擎 E2E／PWA 無跳過。

## [3.7.0] - 2026-10-23

### Fixed

- 編輯已刪鞋款日誌跨日刷新仍要求重新選鞋，避免隱性轉移里程。
- Strava 舊匯入成功／失敗不修改替換視窗或新預覽，歷史舊 GET 不覆蓋新匯入結果；同視窗新預覽也不會重複提交。
- 鞋款現役／退役保留操作前與等待期間的未儲存暱稱等欄位，再儲存使用新版本且不撤銷狀態。
- PWA installer 拒絕長度不符的未壓縮 body，防止 WebKit 將截斷資產當作成功並啟用不完整 shell。

### Changed

- 原生 Strava controller 管理視窗、預覽／匯入 operation 與注入 transport/session，歷史納入 resource store。
- 各來源完成即套用並呈現，慢來源不再阻擋可用資料；獨立錯誤、session／request ownership 與精準失效保留。
- 單鞋／批次分析改 SQL 聚合與每鞋 recent12，固定三次 detail queries；AI 摘要只讀 aggregate，不載入完整 Run history。
- PWA observer 涵蓋已在 installing 的 candidate，update／終態共用 deadline，失敗附 worker timeline、fixture 階段與最近 HTTP 請求。
- 同步 README、SPEC-024／025、SDD 主圖、ADR-0008 與測試策略；asset revision 3.7.0／shell v30，schema 仍為 3。
- 本機 verify-all、最新 frontend-test 及 Agent eval 通過：464 Python、105 Node、95.29% backend branch coverage；40 組版面、雙引擎 E2E／PWA 無跳過，10 個 Agent evals 通過。

## [3.6.1] - 2026-10-23

### Fixed

- 鞋款移至退役／現役成功且保留新草稿時，同步模式、月跑量與版本；再次儲存只提交 dirty fields，避免撤銷狀態轉移。
- 目標以草稿 baseline 保護失焦、主題重繪及儲存期間的新修改，換帳號重設。

### Changed

- 原生 resource store 管理 session／request ownership、同資源讀取合併、獨立錯誤與快取失效；core 僅組合 readers、套用結果及呈現。
- WebKit PWA 離線 API probe 在 headers 後截斷 HTTP body，完整讀取 JSON 並檢查 server 計數；probe／worker update 各有期限，避免 fixture TCP 中斷後裸 fetch 長期 pending。
- Layout／CRUD／PWA 拆成獨立 CI jobs，加入階段 deadline、先落檔的原始錯誤、限時 trace／screenshot／close 與外層程序 watchdog。
- 新增 SPEC-024／ADR-0007、雙引擎草稿操作與卡住的 diagnostics／子程序回歸；同步 README module map、SPEC-023 狀態轉移追蹤與測試策略。
- 發布資產 revision 3.6.1／shell v29；schema 維持 3，沒有資料 migration。
- 本機 verify-all：462 Python、95 Node、95.26% backend branch coverage；40 組版面、雙引擎 E2E／PWA 無跳過，10 個 Agent evals 與合成 diagnostics 驗證通過。

## [3.6.0] - 2026-10-23

### Fixed

- 月跑量新增比對完整年月／里程草稿與操作身分；舊回應不清除新草稿或解鎖替換操作。
- 跑步／月跑量／鞋款編輯保留等待期間的新草稿，成功後更新可重用的 CAS 版本。
- 同款鞋選單改用暱稱、購買日期及 ID 辨識；暱稱持久化、輸出 escaping，CSV／XLSX 及帳號備份保留。

### Changed

- 原生 form operations 共用 session、epoch、ownership 與快照；依 mutation 精準重讀資源、清除相關快取並拒絕過期結果。
- 認證與目標寫入移入 services，純 credentials primitives 不依賴 HTTP；architecture gate 納入 auth／goals routers。
- 新增 schema 3 nickname additive migration；使用 asset revision 3.6.0／shell v28。
- 新增 SPEC-023／ADR-0006、具名測試追蹤、CI 合成 diagnostics 產生→上傳→下載驗證，README／SDD／測試策略同步。
- 本機 verify-all：458 Python、88 Node、95.26% backend branch coverage；40 組版面及雙引擎 E2E／PWA 無跳過，Agent evals 10 個通過。

### CI

- Browser job 使用與 lockfile 相符的 Playwright noble container，避免 Ubuntu mirror 下載拖過 job timeout；完整 layout／CRUD／PWA gates 保留。
- 失敗診斷明確包含 hidden files，上傳範圍限制在 .artifacts/browser/。
- 新增 SPEC-022、CI runtime／診斷契約回歸；保留既有 v3.5.1 image 與 tag 不變。

## [3.5.1] - 2026-10-22

### Fixed

- 改密碼以原 hash／登入版本作條件原子更新，過期並行請求回 409，避免覆寫新密碼與漏撤銷憑證。
- 註冊改以 SQLite writer reservation 保護同名／容量檢查與新增，空資料庫及跨程序均適用。
- README 的 shell／worker 資產數量更新為 40；docs-check 以 manifest 推導數量，阻擋後續漂移。

### Documentation and testing

- 新增 SPEC-021 並更新 SDD／ADR／TDD；新增重疊改密碼、spawn process 註冊容量／同名及文件數量負例。
- 核心修正 verify-all 通過：449 Python、81 Node、95.21% backend coverage；40 組版面及雙引擎 E2E／PWA 無跳過。
- 修補版使用 asset revision 3.5.1／shell v27，schema 維持 2。

## [3.5.0] - 2026-10-22

### Fixed

- 延遲的新增跑步成功回應保留等待期間的新日期、里程、鞋款與查看月份；同內容失敗重試沿用 key。
- 鞋款／日誌配額在 SQLite writer reservation 後驗證，跨 thread／process 並行不再突破上限。
- App factory 的 CRUD／註冊／Strava 配額與 upload guard 使用注入設定，不再由 router import-time 常數決定。

### Changed

- 跑步、鞋款、月跑量的 transaction／quota／version／mileage 移入 application services；HTTP adapter 統一轉換 domain errors。
- 原生 run controller 收斂明細、分頁、年度 cache、editor 與新增操作 state，明確注入 transport／session／key factory，boot 與 PWA manifest 整合。
- 日期區間統計共用 read model；月報月份、上月同期、YTD 一次 SQL conditional aggregate，重用於目標進度。
- Schema 維持 2；PWA shell v26／asset revision 3.5.0，與 v3.4.0 資料相容。

### Security

- Docker context 排除 SQLite WAL／SHM、DB 備份與 backups 目錄，防止遠端建置帶入工作區資料。

### Documentation and testing

- README 更正年度彙總說明，新增 SPEC-020／ADR-0005，更新 SDD／TDD／harness map。
- docs-check 驗證本地連結／anchor、spec sections／Owner／狀態、Implemented AC completion 與 traceability 測試檔；補齊早期規格章節並修正不存在的測試引用。
- 新增 thread／spawn process quota、app settings isolation、共享統計 query budget、native controller／DOM 草稿及雙引擎延遲 POST 回歸。
- 本機 verify-all／最終 verify：444 Python、81 Node、95.14% backend coverage；Agent eval 10 passed，40 組版面、雙引擎整合／PWA 均實際執行。

## [3.4.0] - 2026-10-22

### Fixed

- 跑步月份／分頁載入失敗後成功重試會清除自己的錯誤，不掩蓋全域資料載入失敗。
- 同源跨分頁登入／登出／換帳號立即清理舊資料與 pending JSON requests，不刪除其他分頁的新憑證。

### Added

- JSON CRUD／登入 deadline 與 GET 一次有限重試；新增日誌 Idempotency-Key 使用持久化、user-scoped transaction receipt，人工重試／並行重送只累計一次里程，內容衝突回 409。
- 年度每月／每鞋彙總 API，年度圖表不再分頁下載逐筆日誌。
- `release-check --base-url` 固定檢查完整 API、schema、39 個資產 hash／MIME、匿名雙引擎 boot/runtime/cache 與 Chromium 離線重開；E2E 先在真實 ASGI/CORS／暫存 SQLite 執行。

### Changed

- Schema 2 只新增 run_creation_requests，附備份與舊版 rollback marker 相容步驟；舊 API 無 key 仍相容。
- Playwright 1.63.0／npm lockfile 與 npm ci；失敗截圖、trace、錯誤輸出由 CI 保存；Docker context 排除本機 secrets／診斷／npm dependencies。
- PWA shell v25／asset revision 3.4.0；更新 SPEC-019、ADR-0004、SDD、TDD、README 及 harness。

### Testing

- 424 Python／78 Node／10 Agent eval、94.63% branch coverage；40 組排版、兩引擎 CRUD／session／跨分頁／PWA 與真實 ASGI/CORS release gate 通過，沒有跳過瀏覽器。
- 並行相同／衝突 key、quota replay、失敗 transaction、user isolation、schema 1→2，以及錯版本／hash／MIME／schema／API／匿名授權／browser failure 負面測試。

## [3.3.1] - 2026-10-21

### Fixed

- 修正正式站 CORS 的 `Vary: Origin` 造成原生模組離線載入失敗：僅公開同源 shell cache 查詢忽略 Vary，仍精確比對 URL／版本且排除 API。
- 發布 PWA shell v24／asset revision 3.3.1，保留已發布 v3.3.0 tag，不重用有問題的舊快取名稱。

### Testing

- 先以正式站同樣的 CORS response headers 重現離線啟動失敗，再由 Chromium／WebKit PWA regression 驗證修正；新增 SPEC-018，保留失敗升級、版本隔離及 API 不快取測試。

## [3.3.0] - 2026-10-21

### Security

- 發布稽核發現 CA bundle 漏洞，鎖定 certifi 2026.10.19 並重新生成正式／開發依賴雜湊，修補 [PYSEC-2026-4320／GHSA-6q48-6c7w-9gw2](https://github.com/certifi/python-certifi/security/advisories/GHSA-6q48-6c7w-9gw2)。

### Fixed

- 月跑量空白不再覆寫成零，目標頁與首頁／月報統一只計日誌；跨日更新日期限制且保留目前草稿。
- 刪鞋後年度堆疊圖保留歷史日誌；同名鞋款須消歧義並可用 user-scoped ID 選定。
- 平均月支出改由後端日曆年月計算，不受瀏覽器時區影響；新增跑步晚到回應不污染新帳號。
- 彈窗補齊焦點、Tab／Shift+Tab、Escape 與 aria 語義，修正背景 inert 導致無法返回焦點。

### Changed

- 共用 read models 與 shoe metrics 統一 API／工具／月報／匯出規則；批次鞋款分析消除 N+1。
- 新增日誌整月 summary、目標 progress、支出 summary API；明細每頁 200 筆，月曆／統計完整不截斷。
- 支出按需載入及局部重試；Strava 解析領域錯誤由 router 映射 HTTP，月報不再解析 AI 工具 JSON。
- 各功能註冊生命週期清理，原生 ES module runtime 由相容橋接載入；CSS、彈窗模板、模型、Markdown、工具 schema／parser 與 Node tests 依責任拆分。
- HTML／單一 CSS／PWA 清單由 assets manifest 生成並由 harness 驗證；shell v23 包含 native module MIME 檢查與非強制更新提示。

### Testing

- SPEC-017／ADR-0003 與架構／測試圖更新，新增統計不變量、身份歧義、query budget、跨日、完整分頁及兩引擎鍵盤流程。
- 架構檢查追蹤 transitive／relative imports，防止 service/read models 間接依賴 HTTP 或 AI adapters。

## [3.2.5] - 2026-10-20

### Fixed

- 全前端表單、日期／月份欄位、模型工具列與操作按鈕共用尺寸及行高；修正 WebKit 長選單溢出。
- 彈窗次要／主要操作明確分組，桌面等高對齊、手機換行不留下 spacer；保留新增、現役／退役編輯與停用行為。
- 表格數字與表頭統一右對齊及等寬數字，修正可編輯格的邊界；圖表標題與繪圖區起點、卡片文字節奏一致，跑鞋／支出六張摘要採平衡的三欄或兩欄排列。
- 補齊欄位 label 對應，修正跑鞋分析／Strava 彈窗被通用寬度覆蓋；PWA revision 3.2.5／shell v22。
- 月報狀態與產生按鈕保留間距，已儲存訊息不再顯示錯誤紅色，真正失敗仍有明確錯誤樣式。

### Testing

- 排版矩陣擴為 40 組（雙引擎、亮暗及 10 組尺寸），遍歷六個功能分頁、三個認證表單、全部彈窗及新增／編輯／錯誤／停用／行內輸入。
- 新增控制項、按鈕、工具列、圖表與數字欄位幾何斷言；啟動畫面測試改用明確 gate，避免固定延遲的競態。更新 SPEC-016、SDD、README 與測試矩陣。

## [3.2.4] - 2026-10-20

### Fixed

- 跑步日誌固定為首頁：重新整理、重新開啟與瀏覽器快取還原不再回到上次的 AI 助手或其他分頁。
- 移除分頁持久保存，保留本次使用的正常切換、登入狀態與主題偏好；一般前景／背景切換不強制切頁。
- 更新 PWA asset revision 3.2.4／shell v21，新增啟動、手機標籤／ARIA、重開及 PWA 離線導航回歸測試與 SPEC-015。

## [3.2.3] - 2026-10-20

### Added

- Fly 外部備份 CLI：下載一致 SQLite 快照與 checksum，private staging 驗證及隔離還原通過後才發布完整備份與 manifest；拒絕 Git 目錄，不自動刪除本地備份。
- `database_backup.py drill`：隨機 OS 暫存目的地，比對完整 schema、ordered row digest、各表筆數與 schema version，不接受正式還原目的地。
- `frontend-pwa`：以真正 Chromium／WebKit Service Worker 測試舊版線上 migration、HTTP／MIME 失敗更新、已安裝 shell 離線啟動、恢復更新、API 排除與 scoped cleanup，納入 verify-all／CI。

### Fixed

- PWA navigation 不再將新 HTML 寫入舊版 cache；完整資產安裝成功才接管，失敗保留舊 shell，僅清理本 app cache。
- PWA 安裝逐一讀完資源 response body，避免有限連線池被未消耗的串流佔滿；驗證資源 MIME 與 HTML revision。
- PWA asset revision `3.2.3`、shell v20，確保新版 HTML 與資產一起更新。

## [3.2.2] - 2026-10-20

### Fixed

- 登入／註冊／更改密碼加入共用操作鎖、取消與過期回應隔離；舊請求不能覆蓋新帳號或 loading 狀態。
- 跑鞋新增、編輯、刪除與移動以視窗 context 保存版本及 session，防止重送和晚到回應關閉新草稿。
- 月報 GET／歷史／串流統一輸出帶時區 UTC，讀取與生成都使用同一本地時間格式。

### Changed

- Strava 上傳後的 CSV／filter／DB service 工作移入 worker thread，保留原交易與帳號隔離。
- 拆出匯出、目標設定、跑鞋圖表與月跑量圖表，保留 plain-script 契約與原版面。
- PWA shell v19、asset revision 3.2.2 納入四個新增 modules。
- 新增 SPEC-013，更新 SDD、harness module 清單與 Node／Python／雙引擎回歸測試。

## [3.2.1] - 2026-10-20

### Fixed

- 跑步／月跑量編輯保存原始 ID、版本及 session，避免資料重新載入後修改錯筆或覆蓋較新內容；提交鎖與回應更新以視窗為單位。
- AI 串流只有成功 done 才保存完整對話；錯誤、提前 EOF 或連線中斷保留可見內容並提供重試，不污染歷史。
- 清單、退役時間軸與單鞋分析共用後端預估及來源，批次查詢不產生逐鞋 N+1。

### Changed

- 抽出 `app-streams.js`，共用認證 SSE 檢查、解碼、取消及 terminal state。
- 圖表按 active panel 載入、快取及失效，資料／主題更新不重畫隱藏分頁；年度跑步資料按需載入。
- PWA cache v18、asset revision `3.2.1` 納入新 module，避免混用舊版 shell。
- 新增 SPEC-012、模組圖、回歸追蹤矩陣與 deterministic Node／SQLite／雙引擎 browser 測試。

## [3.2.0] - 2026-10-19

### Changed

- 現役與退役跑鞋清單移除尺寸、買價、原價、折數四欄，保留使用指標與分析／編輯操作。
- 支出明細新增尺寸，集中呈現購鞋資訊；既有資料、編輯表單、匯出及成本計算保持不變。
- 無尺寸或無原價時以「—」呈現，不再顯示無意義的「—%」。
- 靜態資產版本更新為 3.2.0，PWA app shell cache 更新為 v17。

### Documentation

- 新增 SPEC-011，更新呈現責任說明、README、測試矩陣及欄位／資料持續性回歸測試。

## [3.1.0] - 2026-10-19

### Fixed

- SQLite 還原改用獨占鎖與 backup API，避免殘留 WAL 重播舊資料；拒絕忙碌目標、保留安全快照並驗證還原結果。
- 洞察快取綁定登入 session，登出清空快取與畫面，拒絕上一帳號的延遲分析回應。
- 登出中止 AI 串流、清除對話與重試內容並解鎖輸入，防止舊串流污染下一帳號。
- 統一認證回應與 body 的 session 檢查，舊請求 401 不再清除新登入；目前 session 過期仍正常登出。

### Changed

- 靜態資產版本更新為 3.1.0，Service Worker app shell 更新為 v16。
- 新增 WAL crash／busy restore、HTTP 競態與 Chromium/WebKit 帳號切換回歸測試。

### Documentation

- 新增 SPEC-010、session 隔離時序圖，更新備份操作、測試追蹤矩陣與驗證基線。

## [2.14.0] - 2026-10-19

### Changed

- 將前端啟動、state、API、認證、跑步洞察與 Strava UI 拆成獨立 module，保持 plain-script 載入與既有互動相容。
- 將 Strava upload router、匯入 transaction 與 run CRUD 分離。
- 將 analytics、exports、spending HTTP routes 分離，CSV／XLSX／帳號備份生成移入 framework-independent service。
- 將 Agent query planner、tool dispatcher、SSE protocol 與 runner 分離。
- Service Worker app shell 升級為 v11，納入所有新增前端 module。

### Documentation

- 新增 SPEC-006、前端 module 圖、PWA／Fly runtime 圖與集中式 changelog。
- 補齊 v2.13.0 的 app factory／typed settings release history。

## [2.13.1] - 2026-10-19

### Fixed

- 讓 PWA 啟動畫面在舊快取與冷啟動時更早出現。
- 登出與重新登入時清除帳密欄位，避免不同帳號共用裝置時殘留表單內容。

## [2.13.0] - 2026-10-19

### Added

- 新增 PWA 冷啟動 loading、逾時與重試狀態。

### Changed

- 導入可注入的 FastAPI app factory、typed settings 與最小 ASGI entry point。
- 將所有 HTTP endpoints 收斂至 feature routers，`backend/main.py` route budget 降為零。

## [2.12.0] - 2026-10-18

### Changed

- 強化資料載入、API 邊界、工程 harness 與架構驗證。


