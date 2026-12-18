## Why

模型存放區（model-store）存的是兩張表。每個引擎工作開始前，後端把它套用位置後寫成 STL 交給引擎：5M 三角形要 0.9 秒、258 MB，10M 要 1.9 秒、531 MB。引擎讀進去後，這份 STL 就沒有用了。牙模一鍵處理整理模型後，也為了引擎多寫一份 STL。

kuroshio 可以直接讀兩張表（kuroshio 分支 `feature/read-indexed-mesh`）。兩張表的三角形與 STL 相同、順序相同，所以引擎的結果相同。

這是《後端一溝通與排隊執行清單》的 task 18。畫面不用改：task 8 之後畫面只送指紋與位置。

## What Changes

- `config.engines_read_tables()`：三個引擎設定（`SLICER_ENGINE_CLI`、`HOLLOW_ENGINE_CLI`、`SLA_ENGINE_CLI`）的 `--help` 都提到 `.imesh` 時為真。每個引擎只問一次。`ENGINE_READS_TABLES=0/1` 可以直接指定。
- 為真時，`_land_model` 只寫 `model.imesh`，不寫 `model.stl`。多顆模型合成一份兩張表，三角形順序與原本的 STL 相同。
- 引擎的命令列經由 `stl_io.engine_copy()` 取得輸入檔：有 STL 就給 STL，沒有就給兩張表。切片、產生支撐、匯出支撐點、抽殼、切割都相同。
- 為真時，牙模一鍵處理整理後的模型只存兩張表。
- 為假時（Prusa 引擎）：寫出的檔案、命令列、結果都與改動前相同。

不在本 change：引擎略過焊接（kuroshio 的清理步驟有自己的容差，略過會改變結果）；上傳 STL 的舊路徑（仍交給引擎 STL）。

## Capabilities

### Modified Capabilities

- `model-store`：引擎讀得懂兩張表時，落地的檔案只有兩張表。

## Impact

- `agent/config.py`、`agent/stl_io.py`、`agent/model_store.py`、`agent/api_v2.py`、`agent/jobs.py`、`agent/sla_operations.py`、`agent/ortho_pipeline.py`
- 需要 kuroshio 含 `feature/read-indexed-mesh` 才會生效。引擎是舊版 kuroshio 或 Prusa 時沒有任何變化。
- 引擎路徑是「切換引擎的轉接程式」的環境（kuroshio devstack），要設 `ENGINE_READS_TABLES=0`，或確認兩個引擎都讀得懂。
