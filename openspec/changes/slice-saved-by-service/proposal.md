## Why

《後端一溝通與排隊執行清單》的 task 5。切片完成後，`.prz` 要由頁面下載再寫進 File Library。頁面關閉時沒有人做這兩步，切片檔不會出現。

## What Changes

- 新增 `agent/library_save.py` 與 `POST /api/v2/slices/{job_id}/library-save`。`/api/health` 的 `capabilities` 新增 `slice_library_save_v1`。
- 頁面在切片執行中把存檔需要的資料交給本服務：File Library 位址、防重複代號、檔名、顯示名稱、metadata、卡片縮圖、`.prz` 標頭的兩張預覽圖。保存在 `<job>/library_save/request.json`。
- 切片完成後，本服務打包 `.prz`（與 `download.prz` 同一段程式），連同 `preview.zip`、縮圖、metadata 一起 `POST` 到 File Library。結果寫在 `<job>/library_save/state.json`，並出現在 `GET /api/v2/slices/{job_id}` 的 `librarySave`。
- `metadata.print_data` 的列印時間與樹脂量由本服務補上，格式與頁面相同。
- 存檔不在引擎佇列內執行：下一個工作不用等它。
- 沒有存成（File Library 沒有啟動、被拒絕）時，job 仍是 `completed`，`librarySave.state` 是 `failed`。再呼叫一次入口就再存一次。
- 安全：
  - `library_url` 只接受這台電腦的位址。
  - 寫入時帶上送出 request 的那個頁面的 `Origin`。那個頁面已經通過本服務自己的 Origin 檢查。File Library 不用改。
  - `https` 時以本服務的憑證與同資料夾的 `ca.crt` 驗證 File Library。
- `download.prz`、`preview.zip` 不變，舊版頁面照常使用。
- 只用標準函式庫送出請求：安裝版的 Python 沒有 `requests`／`httpx`。

不在本 change：
- 存檔沒有獨立的時間上限以外的管控（單次請求 120 秒）。
- 14 天後清理工作資料（task 7）。
