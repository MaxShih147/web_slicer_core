# Tasks

測試指令都從 repo 根目錄執行，使用 agent 的虛擬環境：`.venv\Scripts\python.exe -m pytest ...`（如果有 `.venv312`，就改用它）。下面寫成 `pytest ...`。

每個階段的順序都一樣：先寫測試並確認失敗，再實作讓測試通過，然後做 Code Review 檢核。Code Review 沒通過，就不進入下一個階段。

## 1. 基準

- [x] 1.1 執行 `pytest agent/tests/test_extract_sla_from_mechado.py agent/tests/test_slice_config_merge.py agent/tests/test_config_validation_422.py agent/tests/test_param_rules.py agent/tests/test_param_rules_contract.py agent/tests/test_pending_job_release.py agent/tests/test_support_points_api.py -q`，把通過數和失敗的測試名稱記在本任務下方。驗證：之後每個階段都拿這份紀錄比對，不能多出新的失敗。
  - 基準（2026-12-10）：158 passed，0 failed。

## 2. 收縮補償萃取（需求：從 mechado 萃取收縮補償並自動打開開關）

- [x] 2.1 在 `agent/tests/test_extract_sla_from_mechado.py` 新增 `TestShrinkageCompensation`，涵蓋 spec 的三個情境：三軸都收到（100.4 / 100.4 / 100）、只收到 Z（99.5，X/Y 為 100）、中性值也打開開關。斷言對象是 `_build_sla_config(mechado, None)` 回傳的 `SLAConfig`。驗證：這些新測試現在失敗，失敗原因是開關為 `False` 或數值為預設值。
- [x] 2.2 在 `agent/api_v2.py` 新增 design D1 的分組對照表（先只放收縮補償這一組），並在 `_extract_sla_from_mechado` 用 `put()` 寫入數值，至少寫入一個值時打開開關。驗證：2.1 的測試全部通過，第 1 組記下的測試沒有新的失敗。
- [x] 2.3 Code Review 檢核點：看 `git diff`，確認以下幾點。數值沒有乘或除以 100。開關只在至少寫入一個非 `None` 值時才打開。沒有讀取 `"Shrinkage Compensation"` 開關鍵。`_convert_v2_config_to_sla` 和 `_build_sla_config` 都沒有改動。函式的 docstring 已補上補償鍵的說明。

## 3. 一般層與底部層公差萃取（需求：一般層、底部層公差補償自動打開開關）

- [x] 3.1 在 `agent/tests/test_extract_sla_from_mechado.py` 新增 `TestToleranceCompensation`，涵蓋以下情境：A = -0.05、B = 0.02 時正負號不變；只收到 B 時 A 為 0；底部層 A = -0.04、B = 0.03，加上 `Bottom Layer Count` 4；只收到底部層的鍵時，一般層開關維持 `False`。驗證：這些新測試現在失敗。
- [x] 3.2 在對照表加入一般層和底部層兩組。驗證：3.1 和 2.1 的測試全部通過，第 1 組記下的測試沒有新的失敗。
- [x] 3.3 Code Review 檢核點：看 `git diff`，確認以下幾點。A 對應 `*_a`、B 對應 `*_b`，沒有對調。正負號沒有翻轉。一般層和底部層的開關各自判斷，互不影響。三組共用同一段迴圈，沒有複製貼上三份。

## 4. 沒收到鍵、null、開關鍵與寫出的 config.ini（需求：沒收到補償鍵時維持關閉）

- [x] 4.1 在 `agent/tests/test_extract_sla_from_mechado.py` 新增 `TestCompensationAbsentOrNull`，涵蓋以下情境：完全不送補償鍵時三個開關都是 `False`；`"Shrinkage Compensation X": null` 時開關維持 `False`；`"Shrinkage Compensation": false` 加上 X = 100.4 時開關為 `True`。驗證：測試通過（這一組是在鎖住第 2、3 組的行為，不需要先失敗）。
- [x] 4.2 在 `agent/tests/test_slice_config_merge.py` 新增兩個測試。第一個：帶 7 個鍵的 mechado 經 `_build_sla_config` 後，用 `generate_config_ini` 寫到 `tmp_path`，檔案中有 `shrinkage_compensation = 1`、`tolerance_compensation = 1`、`bottom_tolerance_compensation = 1` 和 7 個對應數值。第二個：snake config 送 `shrinkage_compensation: False` 時會蓋掉自動打開的開關（design D3）。驗證：兩個測試都通過。
- [x] 4.3 Code Review 檢核點：看 `git diff`，確認測試斷言的是寫進 `config.ini` 的文字，不只是 `SLAConfig` 屬性。確認舊的 fixture（`_mechado()` 不帶補償鍵）沒有被改動。執行第 1 組的全部測試，和基準比對沒有新的失敗。

## 5. execute 的 0% 檢查（需求：execute 開始切片前拒絕 0% 收縮補償）

- [x] 5.1 在 `agent/tests/test_param_rules.py` 為 design D4 的公開小函式新增測試，涵蓋以下情境：開關關閉時回傳 `None`；開關打開且 X 為 0 時回傳 `SHRINKAGE_COMPENSATION_INVALID`，`fields` 是 `("shrinkage_compensation_x",)`；三軸都不是 0 時回傳 `None`。驗證：這些新測試現在失敗，原因是函式還不存在。
- [x] 5.2 在 `agent/param_rules.py` 新增這個公開函式。它直接呼叫 `_check_shrinkage_compensation_invalid`，不另寫判斷。驗證：5.1 通過，`test_param_rules_contract.py` 沒有新的失敗。
- [x] 5.3 新增 `agent/tests/test_execute_shrinkage_check.py`，沿用 `test_config_validation_422.py` 的寫法：把 `jobs.JOBS_DIR` 換成 `tmp_path`，直接呼叫 `api_v2.execute_slice_job`。涵蓋以下情境：mechado X = 0 時回傳 422 `SHRINKAGE_COMPENSATION_INVALID`、`retryable is False`、`background.tasks == []`、`tmp_path / job_id` 不存在、pending job 仍在；改成 100.4 後再次執行會成功；不送收縮補償鍵時會成功。驗證：前兩個 422 相關的斷言現在失敗。
- [x] 5.4 照 design D4 調整 `execute_slice_job` 的順序：先 `_inject_retract_overrides` 和 `_build_sla_config`，接著做收縮補償檢查，最後才 `create_job`、存模型、寫 `prz_config.json`。錯誤用 `_ERROR_CODE_FACTORIES["SHRINKAGE_COMPENSATION_INVALID"]` 建立，訊息用 `Problem.suggestion`。驗證：5.3 全部通過。`test_config_validation_422.py`、`test_pending_job_release.py`、`test_support_points_api.py` 和基準比對沒有新的失敗。
- [x] 5.5 在 `docs/err_code_spec.md` 的 execute 端點「建立／排程階段錯誤」加上 `SHRINKAGE_COMPENSATION_INVALID // 收縮補償打開且任一軸為 0%（execute 開始切片前檢查）`。驗證：執行 `.venv\Scripts\python.exe -m agent.tools.error_codes --write` 後，`git diff docs/` 只有手寫的這一行變動，自動產生的表格沒有變。
- [x] 5.6 Code Review 檢核點：看 `git diff agent/api_v2.py`，確認以下幾點。`_inject_retract_overrides` 仍在 `_build_sla_config` 之前。檢查失敗時，`del _pending_jobs[job_id]` 和 `_discard_spool` 都不會執行。原本的 `except ValidationError` 和 `except APIError` 分支仍然包住新的程式碼。`prz_config.json` 寫出的內容和調整前相同。沒有在 execute 執行整套 `param_rules.evaluate`。

## 6. 整合驗收（自動）

- [x] 6.1 執行 `pytest agent/tests -q`，和第 1 組的基準與 `restore-agent-test-baseline` 已知的失敗清單比對。驗證：沒有新的失敗。如果有，在本任務下方記錄原因。
  - 本 change：13 failed、1919 passed。改動前的 HEAD（c0882b8，在暫時的 worktree 執行）：13 failed、1779 passed、122 skipped。兩邊失敗的是同樣 13 個測試，所以都不是本 change 造成的。這 13 個裡，只有 `test_6_11` 在 `restore-agent-test-baseline` 的清單上。其他 12 個單獨重跑後：10 個（power_throttling、log 擷取類、`test_pending_job_release::test_write_failure_keeps_the_bytes`）會通過，只在整套一起跑時失敗；2 個 trimesh 比對測試（`test_boolean_numpy_io`、`test_load_trimesh`）單獨跑也失敗，和本 change 改的程式無關。passed 的差額：worktree 沒有編好的引擎，所以有 122 個測試被 skip；1779 + 122 + 本 change 新增的 18 個 = 1919。
- [x] 6.2 用 `/code-review` 審查整個分支的 diff。驗證：沒有尚未處理的重要問題。有處理過的問題要在本任務下方記一行。
  - 審查範圍是 `dev` 對 `master`，所以也包含 `dev` 上其他 change 的程式。2 個 important（origin_write_guard、u_arch_ribs）都不在本 change 的範圍內。
  - 和本 change 有關的有 3 個 nit，都不改：(1) `""` 或 `false` 也會打開開關。前端契約固定送 7 個數字，非數字會由 pydantic 轉成 422（design D2）。(2) 負值和 NaN 沒有擋。依決策，範圍由前端驗證 90～110%，後端只保留 0% 規則。(3) err_code_spec.md 的 execute 段落沒列 `CONFIG_VALIDATION_ERROR`。這個缺漏在本 change 之前就有（`test_config_validation_422.py` 早已涵蓋 execute 的 422），不在本 change 處理。

## 7. 整合驗收（人工，用真的引擎）

- [x] 7.1 在 Web Slicer Core 視窗先執行 `set SLIC3R_LOGLEVEL=3`，再執行 `run_agent.bat`（或先改好這個視窗再跑 `C:\Users\kwshi\Desktop\DS-online.bat` 的其他服務）。驗證：後端正常啟動。
  - 2026-12-10：沒有用 `run_agent.bat`，改成直接用同一個 venv 跑 `uvicorn agent.main:app`，HTTP、port 5199，避開平常的 5179。環境變數 `SLIC3R_LOGLEVEL=3`，引擎是 `slicer-engine/bin/slicer-engine.exe`。後端正常啟動。
- [x] 7.2 用 API 建立一個切片 job：`prz_config.Print` 帶 X/Y = 100.4、Z = 100、A = -0.05、B = 0.02、Bottom A = -0.04、Bottom B = 0.03，然後執行切片。驗證：`agent/jobs/<job_id>/config.ini` 的 3 個開關都是 `1`，7 個數值都和送出的一樣。用同一份 `config.ini` 和模型手動執行引擎（`SLIC3R_LOGLEVEL=3`，見 design D5），引擎的 stdout 有 `[shrinkage] applying x=100.4 y=100.4 z=100`、`[tolerance] applying tc a=-0.05 b=0.02` 和 `[tolerance] applying btc a=-0.04 b=0.03`。
  - job `9f1bdba0`（`disk.stl`，`Bottom Layer Count` 4）：切片完成，406 層。`config.ini` 的 3 個開關都是 `1`，7 個數值和送出的一樣，`bottom_layer_count = 4`。
  - 計畫的假設有誤：引擎的 info 日誌寫在 **stdout**，不是 stderr。後端只讀 stdout 追蹤進度，不存檔，所以 `stderr.log` 是空的。改用同一份 `config.ini` 和模型手動執行引擎（`SLIC3R_LOGLEVEL=3`），stdout 有這三行：`[shrinkage] applying x=100.4 y=100.4 z=100`、`[tolerance] applying tc a=-0.05 b=0.02 layers=4..406`、`[tolerance] applying btc a=-0.04 b=0.03 layers=0..4`。
- [x] 7.3 用同一個模型切兩次，一次送 7 個中性值，一次完全不送補償鍵。驗證：兩次的層數相同，PRZ 檔大小相同或差異可以解釋。
  - 中性值 job `766d1839`（3 個開關都是 `1`）和不送鍵 job `9a645d8b`（3 個開關都是 `0`）：都是 406 層，預估時間都是 5386 秒，樹脂量都是 0.093162 ml。兩個 PRZ 都是 452504 bytes，MD5 相同（`57d6278351ff88e120dbca92fab0ff96`），逐位元組一致。對照：7.2 有補償的 job 樹脂量是 0.096536 ml，表示補償確實改變了幾何。
- [x] 7.4 用帶支撐的模型（另外上傳 support.stl），倍率設成 X = Y = 102 再切一次。驗證：在預覽或 UVtools 中，支撐仍接在模型上，沒有錯位。
  - 模型 `dev-interface/test-model/02_slope.stl`。support.stl 由 `generate-supports`（job `ca6995a7`）產生，和模型是配好的一對。同一組 model.stl + support.stl 切兩次：100% 不補償（job `dc2602af`）和 X = Y = 102%（job `730cbb37`），都是 918 層，`config.ini` 都是 `supports_enable = 0`（用上傳的支撐）。
  - 檢查方法：直接疊 100% 和 102% 的層圖，遠處的支撐一定會分開（放大 2% 會讓離中心 30～40 mm 的支撐移動約 0.7 mm，比支撐點本身還寬），所以不能用來判斷錯位。改成只用模型層（300、600）算出放大中心，把 100% 的層圖繞這個中心放大 1.02 倍，再和 102% 比。只有支撐的層重疊率是 0.968（第 50 層）和 0.957（第 99 層），沒放大前只有 0.346 和 0.161；模型層是 0.987～0.994。疊圖 `aligned_layer100.png` 中，支撐和模型都是黃色，沒有分開。使用者目視確認通過（2026-12-10）。
- [x] 7.5 用 API 送 X = 0。驗證：execute 回傳 422 `SHRINKAGE_COMPENSATION_INVALID`，`agent/jobs/` 底下沒有出現這個 job 的資料夾。
  - job `420873d2`：execute 回傳 HTTP 422、`SHRINKAGE_COMPENSATION_INVALID`、`retryable: false`。`agent/jobs/` 的內容和送出前相同，沒有這個 job 的資料夾。之後查詢狀態仍是 `created`，pending job 有保留。

## Workflow follow-up

- 通知 DS-Online 前端可以上線 `add-xyz-and-tolerance-compensation`。
- 前端上線後，在 http://localhost:5173 用真的樹脂設定切一次，確認日誌數值和畫面上的值一致。
- 完成後封存本 change。
