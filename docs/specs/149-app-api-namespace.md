# SPEC-149：前端 transport 收進 appApi 命名空間

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-100](100-architecture-ratchet.md)（只准變少的耦合基準）、[SPEC-145](145-frontend-feature-decoupling.md)（共用格式化命名空間）

## Problem

- 傳統 script 共用一個全域範圍，script 之間的依賴只是一個裸名稱。`architecture_ratchet.json` 記錄 132 個被其他 script 使用的頂層名稱，其中 15 個來自 `app-api.js`（`apiGet`、`apiPost`、`API_BASE`、`authenticatedFetch`…），被 24 個 script 直接呼叫。
- 讀一個功能的程式時，看不出 `apiGet` 屬於哪個檔案；`app-streams.js` 甚至直接讀 `app-api.js` 的私有 `authenticatedResponses` WeakMap，等於能改寫 transport 的 session 紀錄。
- 改成原生 ES module 行不通：使用者都是傳統 script，無法同步 `import`，要一起轉就得改寫每個 script。

## Goals

- `app-api.js` 對其他 script 只提供一個凍結的 `appApi` 命名空間（和 SPEC-145 的 `runFormat` 同樣的做法），成員沿用原本的函式名稱（`appApi.apiGet`），找得到、也不用重學。
- 其他 script 不再使用 `app-api.js` 的任何頂層名稱，包括請求紀錄（`activeHttpRequests`、`mutationKeys`、`authenticatedResponses`）；串流改用 `appApi.responseSession(response)` 讀取回應所屬的 session。
- 跨 script 名稱由 132 降為 118，基準跟著調低。

## Non-goals

- 不改 `app-state.js` 與 `app-lifecycle.js`（這次只做 transport）。
- 不改任何請求的行為、逾時、重試、冪等鍵或 401 處理；不改 API。
- 不移除 `app-api.js` 的頂層函式：它們留在原處、由 `appApi` 引用，瀏覽器測試仍可在頁面中呼叫。

## Proposed design

- `app-api.js` 檔尾：`const appApi = Object.freeze({ API_BASE, apiGet, apiPost, apiPut, apiDelete, apiUpload, authHeaders, authRequest, authenticatedFetch, responseSession, jsonRequest, newOperationKey, readAuthenticatedBody, readAuthenticatedError, withRequestDeadline })`；新增 `responseSession(response)` 包裝私有的 WeakMap。
- 24 個 script 的 98 處裸名稱改為 `appApi.<名稱>`，只是換名稱，邏輯不變；transport 物件（例如 run controller 的 `put: appApi.apiPut`）照樣傳函式參考。
- 測試：`helpers.installApiNamespace(context)` 安裝一個 Proxy，讀 `appApi.X` 時回傳 context 自己的 `X`，所以既有測試照舊以 `apiGet`、`API_BASE` 等名稱放替身（建立 context 之後再換也有效）；自建 `node:vm` context 的測試另外呼叫它。
- `scripts/architecture_ratchet.json`：`cross_script_names` 132 → 118。

## Security and data isolation

- 不改資料邊界或權限；請求仍帶目前 session 的 token，回應與 body 讀取後照舊驗證 session（SPEC-010）。
- 其他 script 拿不到 `authenticatedResponses` WeakMap 本身，只能讀回應所屬的 session，不能寫入或覆蓋 transport 的紀錄。
- 不涉及 secret、備份或外部內容。

## Migration, rollout, and rollback

- Schema／資料 migration：無（schema 15 不變）。
- 上線與 smoke test：`release-check` 的匿名 boot 與資產檢查；上線後登入、新增一筆跑步、看月報列表。新 shell（v150）會依 SPEC-059 在安全時機自動更新。
- 回滾方式與資料相容性：直接回滾到 v5.5.1 image；前端資產隨 image 一起換，沒有資料或 API 相依。

## Acceptance criteria

- [x] AC-1：Given 載入 `app-api.js`，When 讀取 `appApi`，Then 它是凍結物件，`appApi.apiGet` 就是 `apiGet`，且不暴露 `authenticatedResponses` 或 `mutationKeys`。
- [x] AC-2：Given `assets.json` 的每個其他 script，When 去掉註解後搜尋 `app-api.js` 的頂層名稱（`appApi` 以外），Then 一個都找不到；跨 script 名稱基準是 118。
- [x] AC-3：Given 既有的前端回歸、瀏覽器 CRUD 與 PWA 測試，When 功能改經 `appApi` 呼叫，Then 全部照舊通過，401、逾時重試與串流的 session 檢查行為不變。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/frontend/registries.test.cjs::SPEC-149 other scripts reach the transport only through the frozen appApi namespace` |
| AC-2 | `unit_tests/frontend/registries.test.cjs::SPEC-149 other scripts reach the transport only through the frozen appApi namespace`、`python3 scripts/task.py architecture-check` |
| AC-3 | `unit_tests/frontend/goals-transport.test.cjs::running goals are loaded, editable, and rendered as monthly and yearly progress`、`python3 scripts/task.py frontend-e2e` |
