# SPEC-177：補上檢查工具的盲點

- 狀態：Implemented
- Owner：Running Shoes maintainers
- 關聯 issue／ADR：[SPEC-053](053-documentation-inventory-and-hygiene.md)（文件清單）、[SPEC-106](106-resource-cache-hooks.md)（載入順序）、[SPEC-111](111-frontend-function-length.md)（函式長度）

## Problem

- `verify` 的 mypy 只檢查 `backend/`；`scripts/` 目前沒有型別錯誤，但之後變壞不會被擋下。
- 載入順序檢查只看得到 `fn()`，看不到 `appX.fn()`；後面 script 的凍結命名空間在載入期間同樣還不存在。
- 80 行上限只涵蓋頂層的 `function`，不含 class 方法與頂層箭頭函式。
- 架構文件的模組清單只比對檔名。`routers/errors.py` 有寫，`services/errors.py` 沒寫也會通過；`services/goals.py` 則因為 `race_goals.py` 含有相同字尾而通過。

## Goals

- 補上這四個盲點，並修正因此發現的文件缺漏。

## Non-goals

- 不改產品行為、API、schema 或 App 殼層，所以不升版號。
- 不為 class 本身設長度上限，只看每個方法。

## Proposed design

- `scripts/task.py` 執行 `mypy backend scripts`。
- `check_architecture.load_order_violations()` 也比對命名空間呼叫的第一個名稱；`frontend_function_lengths()` 另外量 class 方法（`Class.method`）與頂層箭頭函式。
- `document_contracts.unplaced_modules()` 以完整檔名比對；有同名檔案的模組，必須和它的資料夾寫在同一行。
- `docs/architecture.md` 補上 `services/errors.py` 與 `services/goals.py`。

## Security and data isolation

- 不碰使用者資料、密鑰或正式環境；只改本機與 CI 的靜態檢查。

## Migration, rollout, and rollback

- Schema／資料 migration：無。
- 上線與 smoke test：`python3 scripts/task.py verify` 通過即可。
- 回滾：revert 即可，沒有資料相依。

## Acceptance criteria

- [x] AC-1：Given 頂層敘述在載入期間呼叫後面 script 的命名空間，Then 架構檢查失敗；呼叫自己或前面 script 的命名空間、或在函式內呼叫，則通過。
- [x] AC-2：Given 超過 80 行的 class 方法或頂層箭頭函式，Then 架構檢查失敗；較短的只記錄長度。
- [x] AC-3：Given 同名模組只有其中一個寫進架構文件，Then 文件檢查列出缺少的那個。
- [x] AC-4：Given 目前的程式碼與文件，When 執行 `verify`，Then 新的檢查與 `scripts/` 的 mypy 都通過。

## Test traceability

| Acceptance criterion | Named test / command |
| --- | --- |
| AC-1 | `unit_tests/test_architecture_boundaries.py::test_scripts_call_only_earlier_scripts_while_loading` |
| AC-2 | `unit_tests/test_architecture_boundaries.py::test_long_class_methods_and_arrow_functions_count_too` |
| AC-3 | `unit_tests/test_docs_harness.py::test_sdd_tells_modules_with_the_same_file_name_apart` |
| AC-4 | `unit_tests/test_docs_harness.py::test_current_readme_tree_and_sdd_place_every_module`、`python3 scripts/task.py verify` |
