# Proposal

## Why

DS-Online 要加入尺寸補償：XYZ 收縮補償，以及一般層、底部層的公差補償。切片時前端只送 `prz_config`（三段式 mechado），後端由 `_extract_sla_from_mechado()` 從中取出 `SLAConfig`。但這個函式完全不讀補償鍵，所以前端送來的補償值都會被丟掉。認得這些鍵的只有舊函式 `_convert_v2_config_to_sla()`，而現在的切片流程不會經過它。另外，底層每種補償都有開關，預設是關閉的。只把數值傳下去，補償還是不會生效。

前端的 change（DS-Online `add-xyz-and-tolerance-compensation`）要等後端先上線。所以這個 change 是它的前置工作。

## What Changes

- `_extract_sla_from_mechado()` 改為讀取 `prz_config.Print` 的 7 個補償鍵，數值照原樣寫進 `SLAConfig`：
  - `Shrinkage Compensation X` / `Y` / `Z`：百分比，不換算。
  - `Tolerance Compensation A` / `B`：一般層內徑、外徑（mm），正負號不翻轉。
  - `Bottom Tolerance Compensation A` / `B`：底部層內徑、外徑（mm），正負號不翻轉。
- 收到哪一組的鍵，就打開哪一組的開關：
  - 收到 X/Y/Z 任一個，打開 `shrinkage_compensation`。
  - 收到一般層 A/B 任一個，打開 `tolerance_compensation`。
  - 收到底部層 A/B 任一個，打開 `bottom_tolerance_compensation`。
- 值是 `null` 的鍵視為沒收到。mechado 裡的開關鍵不讀，開關只由數值鍵決定。
- 沒收到補償鍵時，行為和現在相同（開關關閉），舊版前端不受影響。
- `execute_slice_job` 在建立 job 資料夾之前，用組好的最終 `SLAConfig` 執行 `param_rules.py` 的「收縮補償任一軸為 0% 就拒絕」規則。違規時回傳 HTTP 422 `SHRINKAGE_COMPENSATION_INVALID`，不建立 job 資料夾，pending job 保留。目前這條規則只檢查 `PUT /config` 的 snake config，從 mechado 進來的值不會經過它。
- 不改 PRZ 編碼、列印時間計算、snake config 覆蓋規則、支撐與挖空流程，也不改引擎（`third_party/prusaslicer_fork`）。

## Capabilities

### New Capabilities

（無）

### Modified Capabilities

- `slice-config-intake`：新增兩條需求。一是從 mechado 萃取補償值並自動打開開關，二是 execute 開始切片前檢查收縮補償是否為 0%。

## Impact

- 程式：`agent/api_v2.py`（`_extract_sla_from_mechado`、`execute_slice_job`），`agent/param_rules.py` 可能新增一個公開的小函式，讓 execute 只呼叫收縮補償這一條規則。
- 測試：`agent/tests/test_extract_sla_from_mechado.py`、`agent/tests/test_slice_config_merge.py`，以及 execute 的 422 測試（沿用 `test_config_validation_422.py` 的寫法）。
- API：`POST /api/v2/slices/{id}/execute` 多一種 422 回應（`SHRINKAGE_COMPENSATION_INVALID`）。請求格式不變。
- 輸出：帶補償鍵的切片，`config.ini` 中對應的開關會是 `1`。只送中性值（100%、0 mm）時，收縮補償開關也會打開，但縮放倍率是 1，切片結果和不補償時相同。
- 部署順序：本 change 要比 DS-Online 前端 change 先上線。
- 不影響：kuroshio（這次不處理）。
