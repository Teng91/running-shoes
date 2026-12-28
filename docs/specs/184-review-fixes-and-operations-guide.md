# SPEC-184：總檢查修正與獨立的維運手冊

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-181](181-shared-panel-reads-and-operations.md)（面板讀取）、[SPEC-147](147-user-timezone.md)（帳號時區）、[SPEC-170](170-stale-data-and-missed-runs.md)（刪除的 ID 不重用）、[SPEC-074](074-auth-cpu-and-upload-memory.md)（一次處理一份上傳）、[SPEC-034](034-portable-recovery-and-sync-refresh.md)（還原預覽格式）

## Problem

v5.7.24 的總檢查重現了四個問題：

1. **圖表載入失敗沒有提示**：載入失敗的提示列只在核心資料（鞋款、月份、跑步、目標）載入後更新。圖表或分析讀取失敗時畫面空白、沒有說明；之後儲存任何資料，舊的失敗才讓提示列出現，看起來像是這次儲存出錯。另外，配速趨勢讀取失敗會讓比賽卡片與課表一起消失。
2. **換到較西的時區後不能修改跑步**：帳號從台北改成檀香山後，「今天」可能早一天。已存在的跑步即使沒改日期，表單、前端檢查與 API 都當成未來日期拒絕。
3. **刪除的邀請碼 ID 會重用**：刪掉最新的邀請碼再產生一個，會拿到同一個 ID。還沒更新的管理員分頁按「停用」時，停用的是新的邀請碼。
4. **AI 看不懂沒有「我」的年份問句**：「今年跑了多少」會先查資料，「去年跑了多少」「整年跑得怎麼樣」不會。

同一次檢查也找到重複或不再使用的程式碼、反向的模組依賴，以及和程式不符的文件。README 超過 1,500 行，部署與備份的步驟夾在功能說明中間。

## Goals

- 四個問題都修正，並各有修正前會失敗的測試。
- 根目錄的規則模組不再依賴 `read_models/`，並由架構檢查擋住。
- 部署、備份與還原步驟集中在一份文件。

## Non-goals

- 不拆分前端的大型 script。
- 不改 API 路徑、回應形狀與統計數字。
- 不為 AI 新增指定去年的查詢；工具原本就接受 `year` 參數，由模型決定。

## Proposed design

- **載入失敗提示**：`resource-store.mjs` 每次讀取結束、失效或重設後呼叫 `onErrors(failed)`。`app-resources.js` 的 `showDataLoadErrors()` 是唯一顯示或隱藏提示列的地方。已經在自己的區塊顯示錯誤的讀取（跑步總里程、目標進度、異動紀錄、首頁洞察）帶 `ownMessage`，不計入提示列；支出卡片自己讀取與提示，不經過這個 store。格式不合的回應也算讀取失敗。
- **比賽準備**：比賽與配速各自繪製，一邊失敗時另一邊照常更新，失敗的一邊保留原本的內容。
- **跑步日期**：`services/runs.update_run()` 與 `saveRun()` 只檢查改過的日期。日期欄的 `max` 取今天與這筆跑步原日期較晚的一天，否則瀏覽器會先擋下表單。
- **邀請碼 ID**：改用 `allocate_id(db, "invites")`，啟動時把既有的最大 ID 計入。
- **年份問句**：「去年」「這一年」「整年」在沒有產品查詢意圖時視為個人問題。「去年上市的鞋評價」仍只上網搜尋。
- **一次一份上傳**：`routers/slots.exclusive_slot()` 取代 Strava 與還原各自的寫法，仍是兩個獨立的名額。
- **還原預覽**：不再讀取 SPEC-034 之前、沒有 `mode` 的預覽格式。預覽只保留 20 分鐘，不會有舊格式留下來；內容不符時回「還原預覽內容已變更」。
- **模組位置**：`rounding.py` 移到 `backend/` 根目錄；`forecasting.py` 只留純規則，批次查詢移到 `read_models/shoe_statistics.py`。
- **文件**：新增 `docs/operations.md`，內容是 README 原本的 Docker、Fly.io、發版、備份、還原與同步章節，另補「Schema 回滾」。README 保留連結。

## Security and data isolation

- 邀請碼只有管理員能操作；ID 不重用讓過期的畫面不會影響新的邀請碼。
- `forecasts_for_shoes()` 移動後仍以 `user_id` 限制查詢；沒有新的查詢或寫入。

## Migration, rollout, and rollback

- Schema／資料 migration：本規格沒有。同版的 SPEC-183 升到 schema 17。
- 上線與 smoke test：依標準流程部署後由 `release-check` 驗證。
- 回滾方式與資料相容性：和 SPEC-183 一起回滾。`entity_sequences` 多出的 `invites` 一列對舊版沒有影響。

## Acceptance criteria

- [x] AC-1：Given 圖表讀取失敗，Then 立即顯示提示列；不相關的儲存不會讓它出現或消失，重新讀取成功或登出後隱藏；比賽與配速其中一邊失敗時另一邊照常顯示。
- [x] AC-2：Given 跑步日期晚於帳號目前的今天，When 修改其他欄位，Then 可以儲存；改成其他未來日期仍被拒絕。
- [x] AC-3：Given 刪除最新的邀請碼，When 產生新的（包括重新啟動後），Then 拿到新的 ID，用舊 ID 停用回 404。
- [x] AC-4：Given 只提到去年、這一年或整年的跑量問題，Then 先查個人資料；產品評價問題只上網搜尋。
- [x] AC-5：Given 沒有 `mode` 的舊格式預覽，When 套用，Then 拒絕且不寫入；一次一份的名額忙碌時仍立即回 429。
- [x] AC-6：Given 根目錄的規則模組 import `read_models`，Then `architecture-check` 失敗。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/draft-resources.test.cjs::SPEC-184 the store tells its owner about every failed read except those with their own message`、`unit_tests/frontend/draft-resources.test.cjs::SPEC-184 a failed chart read shows the banner at once, and an unrelated save neither shows nor hides it`、`unit_tests/frontend/pace-analysis.test.cjs::SPEC-184 the race cards and plan are drawn without the pace trend, and the trend without them` |
| AC-2 | `unit_tests/test_user_timezone.py::test_a_run_keeps_its_date_when_the_account_moves_west`、`unit_tests/frontend/run-controller.test.cjs::SPEC-184 an edited run keeps its date after the account moves west, but takes no other future date` |
| AC-3 | `unit_tests/test_invites_and_accounts.py::test_a_stale_admin_page_never_reaches_a_newer_invite`、`unit_tests/test_migrations.py::test_startup_keeps_invite_ids_above_the_stored_ones` |
| AC-4 | `unit_tests/test_agent_evals.py::test_agent_query_plan_contract` |
| AC-5 | `unit_tests/test_account_restore.py::test_update_mode_over_http_and_a_preview_saved_without_its_mode_is_refused`、`unit_tests/test_account_restore.py::test_backup_preview_and_restore_run_one_at_a_time_per_process` |
| AC-6 | `unit_tests/test_architecture_boundaries.py::test_root_rules_never_import_read_models` |
