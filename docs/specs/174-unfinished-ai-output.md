# SPEC-174：未寫完的 AI 內容、退役時間軸與晚到的狀態

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-059](059-automatic-updates-at-safe-moments.md)（對話保存）、[SPEC-133](133-report-spending-download-nits.md)（月報歷史的請求順序）、[SPEC-147](147-user-timezone.md)（帳號時區）

## Problem

全專案檢查時以模擬的模型與瀏覽器重現：

- **月報寫到一半就被當成完整報告**：模型因長度上限停止（`finish_reason: length`），或連線沒有結束原因就關閉時，`report_llm` 丟掉結束原因，寫了一半的內容存檔並覆蓋同月份原本完整的報告。
- **AI 對話同樣沒有提示**：半句回答以 `done` 結束。工具參數寫到一半時，不完整的 JSON 變成 `{}`，工具仍以錯的參數執行。
- **最後一輪的工具標記顯示給使用者**：最後一輪不再執行工具，但模型寫成文字的 `<tool>` 呼叫原樣留在回答裡。最後一輪的提示也可能接在另一則 `user` 訊息後面，部分模型不接受連續兩則。
- **沒有可用模型時顯示英文**：聊天室照樣送出空的模型 ID，畫面顯示 `String should have at least 1 character`。
- **退役時間軸**：沒有任何退役日期時畫出一排 `1970/1`；只有一個日期時座標軸跨好幾年。
- **離線新增別月的跑步**：月份選單跳到新月份，列表仍是原本的月份。
- **登出後的晚到狀態**：重新整理模型清單途中登出，登入頁跳出 `alert()`；上一個帳號選的月報月份與標題留給下一個帳號；帳號時區改變或跨月後，預設月份不更新。
- **寫入未知路徑回 200**：`POST /任意路徑` 得到首頁與 200；靜態檔有 `ETag`，帶著它再要求仍重送全部內容。

## Goals

- 沒寫完的月報不存檔、不覆蓋；沒寫完的回答附上原因，不寫進歷史，也不執行它要求的工具。
- 上述畫面顯示正確的內容，或說明為什麼沒有內容。
- 登出後晚到的回應不改變畫面。

## Non-goals

- 不自動續寫或重試模型，也不調整輸出長度上限。
- 不改 API 形狀、資料庫 schema 或備份格式。`forecast_monthly_km` 與 `actual_monthly_km_90_days` 的值相同，但兩個欄位都保留。

## Proposed design

- **結束原因**（`backend/llm.py`）：`incomplete_answer(result)` 是唯一的判斷：`length`、`content_filter`、`error` 與沒有結束原因都算沒寫完，並回傳給使用者看的說明；`stop` 與 `tool_calls` 是正常結束。`report_llm.stream_report_text()` 把說明轉成 `ReportModelError`，既有流程因此不存檔。`agent._finish_turn()` 送出 `error` 事件，不執行工具；前端原本就會保留已收到的文字、附上警告，而且不寫進歷史。
- **最後一輪**（`backend/agent.py`）：回答含有寫成文字的工具呼叫時，以 `reasoning_start` 清空後重送去掉標記的文字；只有標記時顯示「模型沒有回應」。`_add_user_note()` 把系統提示併入最後一則 `user` 訊息。沒有指定模型時改用 `resolve_allowed_model()`，不再讀永遠為空的 `llm.MODELS`。
- **聊天室與模型清單**：沒有模型時不送出，保留輸入的文字並說明；`app-models.js` 只讓目前 session 最新的一次載入更新選單，取消與登出不跳對話框。
- **月報月份**（`app-reports.js`）：使用者選過月份之前，欄位跟著帳號的上個完整月份（登出、`account-timezone` 與打開分頁時更新）；登出時清除標題，並讓進行中的歷史清單作廢。
- **退役時間軸**（`app-shoe-charts.js`）：座標軸從第一個日期的前一個月到最後一個日期的下一個月，刻度都在月初、最多八個；沒有日期時不畫圖，改顯示說明。
- **離線的跑步**（`app-runs.js`）：排進佇列的跑步還不在任何列表裡，所以月份不變。
- **靜態檔**（`backend/app_factory.py`）：只有 GET 與 HEAD 會退回首頁，其他方法回 404 JSON。內容沒變的靜態檔回 304；`service-worker.js` 與首頁一律送完整內容，因為已安裝的 App 靠它們得知更新。

## Security and data isolation

- 不新增資料讀取、權限或 secret。說明文字不含供應商的原始回應。
- 晚到的模型清單與月報狀態以 session 判斷，不跨帳號。

## Migration, rollout, and rollback

- Schema／資料 migration：無；schema 16 與備份 v7 不變。先前已存成一半的月報不會自動修復，重新產生即可。
- 上線與 smoke test：依標準 CI 流程，部署後由 `release-check` 檢查。
- 回滾方式與資料相容性：直接部署 v5.7.17 映像即可。

## Acceptance criteria

- [x] AC-1：Given 已有完整月報，When 重新產生時模型因長度上限或連線關閉而沒寫完，Then 顯示原因，原本的報告不變。
- [x] AC-2：Given AI 對話，When 回答沒寫完，Then 保留文字並附上原因，不寫進歷史；工具參數沒寫完時不執行工具。
- [x] AC-3：Given 最後一輪，When 模型仍寫出工具呼叫，Then 畫面不出現標記；送給模型的訊息沒有連續兩則 `user`。
- [x] AC-4：Given 今天沒有可用模型，When 送出訊息，Then 不送請求、保留輸入並以中文說明；後端沒有收到模型時使用清單的第一個。
- [x] AC-5：Given 沒有、一個或相隔數年的退役日期，When 畫退役時間軸，Then 分別顯示說明、前後各一個月，以及最多八個不重複的月份。
- [x] AC-6：Given 離線新增別月的跑步，When 排進佇列，Then 月份與列表一致；連線時新增仍跳到那個月份。
- [x] AC-7：Given 登出或更換帳號時區，When 模型清單晚到或打開月報，Then 不跳對話框、不留下上一個帳號的月份；使用者選過的月份不變。
- [x] AC-8：Given 未知的非 API 路徑，When 以 POST、PUT、PATCH 或 DELETE 要求，Then 回 404 JSON；沒變的靜態檔回 304，service worker 與首頁仍送完整內容。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_reports.py::test_a_cut_off_report_never_replaces_the_saved_one`、`unit_tests/test_llm.py::test_incomplete_answers_are_explained` |
| AC-2 | `unit_tests/test_agent.py::test_a_cut_off_answer_ends_with_an_error`、`unit_tests/test_agent.py::test_a_tool_call_whose_arguments_were_cut_off_never_runs`、`unit_tests/frontend/agent-thinking.test.cjs::SPEC-174 a cut-off answer keeps its text with a warning and stays out of the history` |
| AC-3 | `unit_tests/test_agent.py::test_the_last_turn_never_shows_a_written_tool_call`、`unit_tests/test_agent.py::test_the_model_never_receives_two_user_messages_in_a_row` |
| AC-4 | `unit_tests/frontend/agent-thinking.test.cjs::SPEC-174 without an available model nothing is sent and the typed question stays`、`unit_tests/test_agent.py::test_plain_response_streams_tokens_and_uses_default_model` |
| AC-5 | `unit_tests/frontend/presentation-shell.test.cjs::SPEC-174 the retirement chart keeps its axis around the dates it shows, or says there are none` |
| AC-6 | `unit_tests/frontend/run-controller.test.cjs::SPEC-174 a run queued offline leaves the shown month; a saved one moves to its month` |
| AC-7 | `unit_tests/frontend/crud-reports.test.cjs::SPEC-174 model menus ignore answers of an ended session and only the newest load draws`、`unit_tests/frontend/crud-reports.test.cjs::SPEC-174 the report month follows the account until one is picked, and signing out clears it` |
| AC-8 | `unit_tests/test_transport_hardening.py::test_unknown_paths_refuse_writes_and_unchanged_assets_answer_304` |
