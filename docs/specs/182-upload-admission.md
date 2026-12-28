# SPEC-182：上傳內容先確認登入與名額才讀取

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：TENG-83、[#290](https://github.com/Teng91/running-shoes/issues/290)、[SPEC-142](142-review-hardening.md)（請求大小上限）、[SPEC-074](074-auth-cpu-and-upload-memory.md)（一次解析一份 Strava CSV）、[SPEC-073](073-api-flood-guard.md)（每位址請求上限）

## Problem

`UploadLimitMiddleware` 把 Strava（11 MB）與備份（10 MB）的上傳整份讀進記憶體，之後才輪到路由檢查登入。「一次處理一份」的鎖也在讀完之後才生效。

本機 uvicorn 同時接收 12 個 11 MB、最後 1 byte 不送的 Strava 上傳，程序記憶體（RSS）：

| 情況 | 修正前 | 修正後 |
| --- | --- | --- |
| 閒置 | 90 MB | 90 MB |
| 12 個未登入的上傳 | 232 MB | 90 MB（全部回 401） |
| 12 個帶有效 token 的上傳 | 193 MB | 115 MB（讀 2 個，其餘 10 個回 429） |

正式機器只有 256 MB，Fly 允許 50 個同時請求，十幾個不必登入的請求就可能讓它重啟。每位址每分鐘 600 次的上限擋不住這個數量。讀取內容也沒有時限，停住的連線會一直占著已收到的部分。

## Goals

- 沒有有效 token 的上傳不讀任何內容就回 401。
- 同時留在記憶體裡的上傳有固定上限，已登入的帳號也一樣。
- 中斷、逾時、過大或處理失敗的上傳都會釋放名額。
- 正常的預覽、匯入與備份還原不變。

## Non-goals

- 不改各路徑的大小上限，也不改其他 `/api/` 寫入（最多 1 MB）的讀取方式。
- 不改成邊收邊寫入磁碟。
- 不分帳號分配名額；註冊採邀請制，帳號本身另有每分鐘的上傳次數限制。

## Proposed design

三個上傳路徑在 `middleware.UploadLimitMiddleware` 依序檢查，前一項不通過就不進行下一項：

1. `Content-Length` 超過上限回 413（原有行為）。
2. `_token_refusal()` 以 `credentials.decode_access_token()` 驗證 token 的簽章與期限，不查資料庫。不合格回 401，內容與 `auth.get_current_user` 的回應相同。帳號是否存在、`token_version` 與 `aid` 仍由該 dependency 檢查。
3. 取得名額（`MAX_CONCURRENT_UPLOADS` = 2，每個程序）。沒有名額立即回 429 與 `Retry-After: 5`，不排隊。
4. 讀取內容，限時 `UPLOAD_TIMEOUT_SECONDS` = 90 秒，和前端的 `TRANSFER_TIMEOUT_MS` 相同。逾時回 408 並關閉連線。時限只算傳輸，不算之後的解析。

名額保留到回應結束，因為路由解析時內容仍在記憶體裡，並在 `finally` 釋放。

名額是 2 而不是 1，讓一份檔案在解析時，另一份可以同時傳輸。還原面板遇到 429 會自動重試（既有行為），Strava 匯入則顯示訊息，請使用者稍後再試。

## Security and data isolation

- 沒有新的查詢或寫入。token 不寫入 log，也不出現在回應裡。
- 簽章有效但已撤銷的 token 仍可讓內容被讀取，受名額限制，之後由 dependency 回 401。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 16、備份 v7 不變。
- 上線與 smoke test：依標準流程部署後由 `release-check` 驗證。前端資產不變，因此不升版本，記在 CHANGELOG 的 Unreleased。
- 回滾方式與資料相容性：直接部署前一版 image。

## Acceptance criteria

- [x] AC-1：Given 三個上傳路徑，When token 缺少、格式錯誤、簽章不符或過期，Then 不讀取內容就回 401，內容與其他路由的 401 相同。
- [x] AC-2：Given 名額已滿，When 再送一個上傳，Then 不讀取內容就回 429 與 `Retry-After`；其他 `/api/` 寫入不受影響；名額保留到路由回應為止。
- [x] AC-3：Given 上傳中斷、取消、過大、逾時或路由失敗，Then 名額釋放；逾時回 408，且不計入解析時間。
- [x] AC-4：Given 已登入的帳號，When 連續預覽超過名額數的次數，Then 每次都成功；Given 已撤銷的登入，Then 仍回 401。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_upload_admission.py::test_an_upload_without_a_valid_token_is_refused_before_reading`、`unit_tests/test_upload_admission.py::test_the_app_answers_an_unsigned_upload_like_any_other_route` |
| AC-2 | `unit_tests/test_upload_admission.py::test_uploads_beyond_the_slots_are_refused_before_reading`、`unit_tests/test_upload_admission.py::test_the_slot_is_held_until_the_route_has_answered` |
| AC-3 | `unit_tests/test_upload_admission.py::test_a_disconnected_or_refused_upload_gives_its_slot_back`、`unit_tests/test_upload_admission.py::test_a_stalled_upload_times_out_and_gives_its_slot_back`、`unit_tests/test_upload_admission.py::test_the_time_limit_covers_the_transfer_not_the_route` |
| AC-4 | `unit_tests/test_upload_admission.py::test_signed_in_uploads_work_one_after_another_and_revoked_sessions_do_not` |
