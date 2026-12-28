## 1. 實作

- [x] 1.1 讀、寫、驗證、轉 STL
- [x] 1.2 各入口與 boolean 輸出
- [x] 1.3 health capability
- [x] 1.4 導板避孔與牙模清理改讀 `.imesh`

## 2. 驗證

- [x] 2.1 `agent/tests/test_indexed_mesh.py` 16 passed；全套 3 failed / 1833 passed，3 個失敗在未改動的基線相同
- [x] 2.2 1M／5M／10M 真實模型：兩種格式讀入的陣列相同
- [x] 2.3 出貨版 Python 與引擎：各入口新舊後端結果雜湊相同
- [ ] 2.4 Windows 安裝版實測
- [ ] 2.5 與 `feature/heavy-compute-subprocess` 合併後重跑
