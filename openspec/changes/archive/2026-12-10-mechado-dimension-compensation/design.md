# Design

## Context

動機見 proposal.md 的「Why」，需求見 `specs/slice-config-intake/spec.md`。

和這次設計有關的現況：

- 切片 job 的參數組裝在 `execute_slice_job`（`agent/api_v2.py`）。它先建立 job 資料夾、存模型，再呼叫 `_inject_retract_overrides(prz_cfg)` 並寫出 `prz_config.json`，最後呼叫 `_build_sla_config(prz_cfg, config, center)`。
- `_build_sla_config` 先用 `_extract_sla_from_mechado` 的結果當底，再用 snake config 的非 `None` 欄位逐欄覆蓋。DS-Online 切片時只呼叫 `createJob(mechadoConfig, center)`，不呼叫 `PUT /config`，所以切片 job 的 snake config 是空的。
- `SLAConfig`（`agent/models.py`）已經有全部補償欄位，預設是關閉、倍率 100、偏移 0。`generate_config_ini` 會把所有欄位寫進 `config.ini`，布林值寫成 `1` 或 `0`。
- 引擎（`third_party/prusaslicer_fork`）的行為：
  - `sla_trafo()` 在 `shrinkage_compensation` 打開時，把三軸各乘上 `值 / 100`，並印出 `[shrinkage] applying x=.. y=.. z=..`。
  - `apply_printer_corrections` 只在開關打開，而且 a 或 b 不是 0 時，才套用公差補償，並印出 `[tolerance] applying tc ...` 或 `[tolerance] applying btc ...`。
  - 這些日誌是 info 等級。引擎預設只印 error，要設環境變數 `SLIC3R_LOGLEVEL=3` 才看得到。後端呼叫引擎時會把整個環境變數原樣傳下去。
  - 這些日誌寫在引擎的 stdout，不是 stderr。後端只讀 stdout 來追蹤進度，不會存成檔案，所以 job 資料夾的 `stderr.log` 看不到它們（實際驗收時確認，見 tasks 7.2）。
  - 另外上傳的支撐（`--import-support-stl`）會套用和模型相同的物件轉換（`set_imported_support_mesh` 套用 `m_trafo`），所以縮放時會和模型一起縮放。
- `param_rules.py` 的 `_check_shrinkage_compensation_invalid` 只在 `PUT /config` 時執行，而且只看 snake config。mechado 帶進來的值不會經過它。
- `prz_encoder.py` 只用固定路徑讀 `Print.*` 的特定鍵，不會把整份 config 寫進 PRZ。列印時間用切完後的實際層數計算。

## Goals / Non-Goals

**Goals:**

- 只改萃取這一處，讓補償值和開關一起進入現有的合併流程。不新增其他旁路。
- execute 的 0% 檢查重用 `param_rules.py` 的同一條規則。

**Non-Goals:**

- 不改 `_convert_v2_config_to_sla`。舊流程本來就認得補償鍵，行為不變。
- 不改引擎日誌等級，也不讓後端程式自己設定 `SLIC3R_LOGLEVEL`。
- 不在 execute 執行整套參數規則，只執行收縮補償這一條。
- 不處理舊鍵 `Advanced.Inner Compensate` 和 `Advanced.Outer Compensate`。目前不讀，以後也不讀。

## Decisions

### D1：用一張分組對照表萃取補償值

在 `_extract_sla_from_mechado` 旁邊定義一張模組層級的對照表，分成三組。每組有一個開關欄位，和一組「mechado 鍵 → `SLAConfig` 欄位」的對應：

```
shrinkage_compensation        <- Shrinkage Compensation X/Y/Z            -> shrinkage_compensation_x/y/z
tolerance_compensation        <- Tolerance Compensation A/B              -> tolerance_compensation_a/b
bottom_tolerance_compensation <- Bottom Tolerance Compensation A/B       -> bottom_tolerance_compensation_a/b
```

萃取時逐組處理。先用現有的 `put()` 寫入非 `None` 的值。只要這一組至少寫入一個值，就把該組開關設為 `True`。

為什麼不直接呼叫 `_convert_v2_config_to_sla(print_c)`：舊函式也會讀開關鍵，例如 `"Shrinkage Compensation"`，而且它還會讀頂層的 snake 鍵。這樣會多出契約以外的路徑。前端契約是「開關只看數值鍵」，所以要另外寫。

為什麼不在 `_build_sla_config` 裡處理：開關是「從 mechado 萃取」這件事的一部分。放在萃取函式裡，`_extract_sla_from_mechado` 單獨被呼叫或測試時，結果也是完整的，合併規則也不用改。

### D2：數值照原樣傳遞，不換算、不轉型

倍率已經是百分比，偏移的正負號和引擎語意一致（a > 0 孔變小，b > 0 外輪廓變大），所以後端只負責搬運。型別轉換和非法值（例如字串）交給 `SLAConfig` 的 pydantic 驗證處理。execute 已經會把 `ValidationError` 轉成 422。

### D3：snake config 覆蓋規則不變

`_build_sla_config` 的逐欄覆蓋規則維持原樣。如果 snake config 明確送了 `shrinkage_compensation: false`，它會蓋掉自動打開的開關。這和現有的「snake 優先」規則一致。實際上切片 job 不會收到 snake config，所以兩者不會衝突。

### D4：execute 先組參數、先檢查，再建立 job 資料夾

`execute_slice_job` 的順序調整為：

```
_inject_retract_overrides(prz_cfg)        (只改記憶體中的 dict，不需要資料夾)
sla_config = _build_sla_config(...)
收縮補償檢查 -> 違規就 raise 422（pending job 保留）
create_job / 存模型 / 寫 prz_config.json
del _pending_jobs[job_id]
background_tasks.add_task(run_slicing, ...)
```

`_inject_retract_overrides` 必須在 `_build_sla_config` 之前執行，因為萃取時會讀它補進去的 retract 鍵。這個順序和現在相同。

檢查方式：在 `param_rules.py` 新增一個公開的小函式，只執行收縮補償那一條規則，並回傳 `Problem` 或 `None`。execute 拿到 `Problem` 時，用 `_ERROR_CODE_FACTORIES["SHRINKAGE_COMPENSATION_INVALID"]` 建立錯誤，訊息使用 `Problem.suggestion`。這和 `_raise_for_first_problem` 的做法相同。

其他做法：

- 在 execute 執行整套 `param_rules.evaluate("slice", ...)`。缺點是部分規則需要手動支撐點數量等資料，可能會誤擋目前能正常切片的 job，範圍也會變大。
- 不在後端檢查，只靠前端限制 90%～110%。缺點是舊版前端或直接呼叫 API 時，0% 還是會送進引擎。

附帶效果：`_build_sla_config` 的 `ValidationError` 也會在建立資料夾之前發生，所以 422 時不會再留下空的 job 資料夾。回應的狀態碼和錯誤碼不變。

### D5：驗收時才打開引擎日誌

程式不改日誌等級，也不改後端保存引擎輸出的方式。驗收以三樣東西為準：

1. 單元測試。
2. 經 API 切片後，`agent/jobs/<job_id>/config.ini` 的開關與數值。
3. 引擎 stdout 中的 `[shrinkage]` 與 `[tolerance]` 日誌。後端不會保存 stdout，所以要拿同一個 job 的 `config.ini` 和 `input/model.stl` 手動執行引擎，並設定 `SLIC3R_LOGLEVEL=3`。例如：`slicer-engine.exe --export-sla --output <暫存路徑>\model.sl1 --load agent\jobs\<job_id>\config.ini agent\jobs\<job_id>\input\model.stl > stdout.txt`，再在 `stdout.txt` 裡找這幾行。

公差補償的 a、b 都是 0 時，引擎不會印出 `[tolerance]` 日誌，所以驗收時至少要填一個不是 0 的偏移值。

為什麼不在程式裡固定打開：info 日誌會讓每次切片的 stdout 多出很多行，後端追蹤進度時要多讀這些內容，而且會改到正式環境的行為。

## Risks / Trade-offs

- [前端每次都送中性值，所以收縮補償開關每次都會打開] → 倍率 100 時每軸乘以 `100 / 100 = 1.0`，轉換結果和不補償時完全相同。偏移 0 時引擎會跳過公差補償。驗收時要比對一次「中性值」和「不送鍵」的切片層數，確認相同。
- [另外上傳的支撐在縮放後和模型錯位] → 程式顯示兩者套用相同的轉換，但還沒實際跑過。驗收時用倍率不是 100 的設定切一次帶支撐的模型，在預覽或 UVtools 中確認支撐有接在模型上。
- [Z 倍率改變實際層數] → 列印時間是用切完後的實際層數算的，不受影響。
- [缺 `Bottom Layer Count` 時，`SLAConfig` 預設 6 層，PRZ 編碼器預設 5 層] → 這是現有的不一致，不是這次造成的。前端每次都會送這個鍵，這次不處理。
- [調整 execute 的順序可能影響現有測試] → 先跑一次 execute 相關測試記下基準，調整後再跑一次比對。

## Migration Plan

1. 本 change 先上線。上線後，舊版前端不送補償鍵，行為不變。
2. 用帶 7 個鍵的請求驗收（見 D5）。
3. DS-Online 前端 change 上線。
4. 回滾：還原本 change 即可。前端送來的補償鍵會被忽略，切片回到沒有補償的狀態，不會報錯。
