# SPEC-181：圖表讀取、防連點、登入流程與鞋款統計各只寫一份

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[ADR-0006](../adr/0006-form-operations-and-account-services.md)（操作身分）、[SPEC-139](139-review-layering-and-hike-pace.md)（read model 的邊界）、[SPEC-156](156-shared-state-ownership.md)（`appShell` 命名空間）、[SPEC-178](178-post-audit-regressions-and-hardening.md)（帳號設定連點鎖）

## Problem

v5.7.20 之後的全專案健檢列出四組各自維護的重複程式碼（SPEC-180 的 Non-goals）：

- 十項分析資料（訓練趨勢、年度跑步紀錄、年度回顧、跑鞋時間軸、距離分布、選鞋建議、比賽準備兩項、個人最佳、比賽紀錄）的「讀取、檢查格式、丟掉過期回應、失敗時記錄並標記重畫」寫了八份，細節已經不同。
- 防連點有三種寫法：`appForms.getFormOperations()`、六組手寫的 `*Op`／`*ActiveOp` 計數器，以及帳號頁的 `accountActionLocks`。最後一種只記動作名稱，前一個帳號的請求晚到時會解開下一個帳號正在進行的同名動作。
- 登入與註冊各寫一份登入請求、錯誤訊息與進入 App 的步驟。
- 後端「使用中的鞋款」查詢寫了四份；每雙鞋的月里程在首頁分析與月報各算一次。

## Goals

- 上述每一件事只有一份實作，畫面、API 與統計數字不變。
- 前一個帳號的請求不影響下一個帳號的防連點。

## Non-goals

- 不改有自己錯誤畫面的讀取：目標進度、首頁分析、總里程卡片與異動紀錄。
- 不改找回密碼（以 `AbortController` 取消）與匯出的流程。
- 不移除 `nearing_end_of_life()` 兩個同值的欄位，AI 工具的輸出包含它們。

## Proposed design

- `app-core.js` 新增 `loadPanelData(panel, resource, { path, key, label, valid, isLatest })`，經 `appShell` 提供。過期、換帳號或失敗時回傳 `null`；只有仍有效的失敗會寫入 console 並標記分頁重畫。各功能保留自己的請求編號與畫面。
- `runtime/form-operations.mjs` 新增 `busy(key)`，讓呼叫端在檢查輸入與跳出確認視窗之前就略過連點。比賽目標、比賽紀錄、模型清單、跑步目標與十個帳號動作都改用 `getFormOperations()`；登出時由它登記的 reset 清除。
- `app-auth.js` 以 `authPost()`、`refusedAuthText()`、`openSignedInApp()` 供登入與註冊共用；是否仍是同一次操作由呼叫端在每次等待後檢查。
- `read_models/shoe_statistics.py` 擁有 `shoes_by_status()`（依 ID 排序）與 `usage_by_shoe()`；`shoes.py`、`insights.py`、`highlights.py`、`report_snapshot.py` 與鞋款 router 共用。放在這裡是因為 `shoes.py` 匯入 `insights.py`，放在前者會循環匯入。

## Security and data isolation

- 兩個後端函式都以 `user_id` 過濾；別人的鞋與已刪除的鞋只顯示「鞋款已刪除」。
- 前端的操作身分包含工作階段，登出後晚到的回應不寫入畫面，也不解開下一個帳號的操作。

## Migration, rollout, and rollback

- Schema／資料 migration：無，schema 16、備份 v7 與 API 形狀不變。
- 上線與 smoke test：Asset 5.7.23／shell v188，依標準流程部署後由 `release-check` 驗證。
- 回滾方式與資料相容性：直接部署前一版 image，沒有資料變更。

## Acceptance criteria

- [x] AC-1：Given 面板讀取分析資料，When 回應有效、過期、屬於已登出的帳號、格式錯誤或失敗，Then 只有有效的回應會畫出；仍有效的失敗會記錄並在下次顯示時重讀，其他情況不留痕跡。
- [x] AC-2：Given 前一個帳號的請求還沒結束就登出，When 下一個帳號執行同一個動作，Then 不會被擋下；前一個請求晚到時，也不會讓進行中的動作能重複送出。
- [x] AC-3：Given 首頁分析與月報統計同一個月，Then 每雙鞋的名稱、里程、次數與順序相同，且不含其他帳號的跑步與鞋名。
- [x] AC-4：Given 前端原始碼，Then 沒有手寫的操作計數器，十項分析資料只經 `loadPanelData()` 讀取，登入請求與進入 App 的步驟各只有一份。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/resource-editing.test.cjs::SPEC-181 the panel loader keeps valid answers and drops superseded, foreign and failed ones` |
| AC-2 | `unit_tests/frontend/account.test.cjs::SPEC-181 a request of the previous account neither blocks nor unlocks the next account`、`unit_tests/frontend/account.test.cjs::SPEC-092 a second click while logging out everywhere sends nothing` |
| AC-3 | `unit_tests/test_statistics_consistency.py::test_dashboard_and_monthly_report_share_the_same_shoe_totals`、`unit_tests/test_runs_api.py::test_shoe_month_and_report_read_models_return_only_this_account` |
| AC-4 | `unit_tests/frontend/registries.test.cjs::SPEC-181 requests, panel reads and sign-in steps are written once` |
