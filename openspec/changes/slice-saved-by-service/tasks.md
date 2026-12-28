## 1. 實作

- [x] 1.1 `agent/library_save.py`：保存 request、打包、送出、記錄結果
- [x] 1.2 `download.prz` 的打包抽成 `prz_stream`，兩邊共用
- [x] 1.3 `POST /api/v2/slices/{job_id}/library-save`；job 狀態帶 `librarySave`；capability
- [x] 1.4 `run_slicing` 完成後觸發存檔，不佔引擎佇列
- [x] 1.5 `https`：信任本服務的憑證與同資料夾的 `ca.crt`

## 2. 驗證

- [x] 2.1 `agent/tests/test_library_save.py`；全套 pytest
- [x] 2.2 安裝版 Python＋出貨版引擎＋真實 File Library＋真實瀏覽器
- [x] 2.3 以安裝版憑證連安裝版 File Library 的 `/health`（唯讀）
- [ ] 2.4 重新打包 Local Agent 後，兩個服務之間以 https 實際寫入
- [ ] 2.5 Windows
