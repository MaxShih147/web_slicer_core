## 1. 實作

- [x] 1.1 模型存放區（`agent/model_store.py`）與三個入口
- [x] 1.2 `stored` 模型的落地；`/confirm-model-type`、`/auto-orient` 可帶指紋
- [x] 1.3 牙模結果進存放區、狀態回報 `orthoResultModel`
- [x] 1.4 整串一鍵處理（`agent/auto_process.py`）
- [x] 1.5 capabilities、每日清理、移除 `use-model-from`、`docs/err_code_spec.md`

## 2. 驗證

- [x] 2.1 `test_model_store.py`、`test_auto_process_job.py` 先紅後綠；全套只剩基線既有的 2 條紅
- [x] 2.2 出貨版 Python 與引擎：新舊後端落地的 `model.stl` 逐位元相同（單顆、三顆含鏡射、移動旋轉後）
- [x] 2.3 瀏覽器實測四組（見前端 change）
- [ ] 2.4 Windows 安裝版
- [ ] 2.5 重新打包的 Local Agent
