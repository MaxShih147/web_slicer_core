## 1. 實作

- [x] 1.1 刪除後端的開口朝下轉正與 `skip_orient` 參數

## 2. 驗證

- [x] 2.1 `agent/tests/test_generate_base_manifold.py::test_base_is_built_on_the_model_as_given` 先紅後綠；全套 2 failed / 1865 passed，2 個失敗在未改動的基線相同
- [x] 2.2 出貨版 Python 與引擎、真實瀏覽器：新畫面＋新後端、舊畫面＋新後端、新畫面＋舊後端，1M 口掃底座結果的頂點數／三角形數／體積／位置相同
- [ ] 2.3 重新打包的 Local Agent 上由人員手動驗收
