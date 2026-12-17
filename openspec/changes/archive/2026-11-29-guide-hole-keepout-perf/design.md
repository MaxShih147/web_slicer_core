## Context

- 呼叫路徑：`generate-supports`（`agent/api_v2.py:1087`）→ BackgroundTask → `run_support_generation`（`agent/jobs.py:825`，`@serialized_engine_job` 全域 FIFO）→ `generate_supports`（`agent/sla_operations.py:433`）→ `keep_supports_out_of_guide_holes`（:578）。
- 啟動條件：設定 `support_avoid_guide_holes: true`。前端只在 Surgical Guide 模式送這個設定（DS-Online `src/constants/orthoModes.js:209`）。
- 讀檔已走 `load_trimesh`，PR #4 後已用 numpy 讀法。每次請求只在 Python 讀一次。
- 各步驟都用 `asyncio.to_thread`，不佔事件迴圈。但純 Python 迴圈持有 GIL，而且在 engine 佇列內，會擋住其他 engine 工作。
- `drill_cylinders_for_keepout`（`agent/auto_orient_surg_guide.py:903`）：
  1. `_weld_and_build`：
     - Step 1 頂點焊接：Python 迴圈跑 N 個頂點，dict 以 tuple 為鍵。
     - Step 2 法向量、中心、面積：已向量化。
     - Step 3 邊對照表與相鄰表：Python 迴圈跑 M 個三角形 × 3 邊。5M 面約 1500 萬次 dict 操作。
  2. `_grow_patches`：Step 4 是固定種子、2° 門檻的純 Python BFS，跑過每一個三角形。
  3. 逐 patch 篩選：面數、法向量 |n_z| ≥ 0.9、直徑 5.5–14 mm、長寬比 ≤ 1.5，最後才做掃描線找孔。只有通過前面條件的 patch 才做掃描線。
- 沒有孔時不會提早結束：焊接、邊對照表、BFS 一定全部跑完。
- 25.5 秒沒有分段數字。猜測 Step 3 和 Step 4 是大項，要先量測確認。
- 既有決策：
  - `surgical-guide-vertex-weld-performance-decision`：auto-orient 路徑、1M 以下模型，焊接只佔約 3.1–3.5%，決定 `STOP_VERTEX_WELD`。當時的 `np.unique` 焊接候選在 8 個模型上 `rep_of_vertex` 完全相同，但沒有上線。
  - `STOP_EDGE_MAP`：邊對照表的候選已做原型量測，未達門檻。
  - `surgical-guide-bfs-region-growing-performance`：patch 成員必須逐位元相同，保留固定種子語意，不可改成 connected components。批次 frontier 試過，慢 3–5 倍，放棄。

## Goals / Non-Goals

**Goals:**

- 5M 面的 `drill_cylinders_for_keepout` 明顯變快（目標由任務 1.1 的量測決定）。
- `rep_of_vertex`、相鄰表（內容與順序）、每個 patch 的三角形清單（內容與順序）與目前逐元素相同。
- 導板孔避讓找到的圓柱、auto-orient 的結果都不變。

**Non-Goals:**

- 不改偵測規則（門檻、軸向條件、掃描線）。
- 不改 `keepout_from_mesh` 與 `move_points_off_holes`。
- 不處理 C++ engine 重複解析 STL（只在找到孔時才多跑一次 `export_support_points`）。

## Decisions

### D1. 先量測再決定範圍

- 在 5M 合成檔與 2 個真實手術導板檔上，分段量測 Step 1、Step 3、Step 4、逐 patch 篩選。
- 某段佔 `drill_cylinders_for_keepout` 不到 10% 時，不改那一段。
- 量測結果寫進 `measurements.md`。

### D2. 重新評估 STOP 決策的理由

- 舊決策的量測對象是 auto-orient 路徑、1M 以下模型。焊接只佔約 3%。
- 導板孔避讓路徑只跑焊接、邊對照表、BFS、篩選，沒有 auto-orient 的其他重運算，而且模型到 5M 面。這幾段的佔比高很多。
- 本 change 以新路徑與新尺寸的量測為準，不推翻舊決策在 auto-orient 路徑的結論。

### D3. 頂點焊接改 numpy

- 用 `np.lexsort` 對三軸量化值做穩定排序，相同的量化值排在一起。三軸的範圍可能超出 int64 打包的上限，所以不打包。
- 代表點取每組的最小索引。穩定排序讓每組的第一個就是最小索引，等於目前 dict 迴圈「第一次出現者為代表」的結果。
- 參考：舊決策的候選 2 已驗證 8/8 完全相同。

### D4. 邊對照表與相鄰表改 numpy（CSR）

- 目前規則：
  - 每條邊只配對前兩個使用它的三角形。第 3 個以後不加入相鄰表（非流形邊）。
  - `adj[f]` 的順序是迴圈處理順序：處理到三角形 f 的某條邊、而該邊已有第一個三角形時，雙方各 append 一次。
- BFS 讀 `adj[fidx]` 的順序會影響 `P.faces` 的順序，所以新相鄰表 SHALL 產生完全相同的順序。
- 作法：
  - 建 3M 條邊（排序後的頂點對、所屬三角形、邊在三角形中的位置 0/1/2）。
  - 以邊鍵穩定排序，每組取前兩個三角形配對。
  - 以「第二個三角形的處理順序（f × 3 + 邊位置）」排序配對事件，依序產生 append 事件，再轉成 CSR（`indptr`、`indices`）。
- 同一個三角形的兩條邊可能是同一條（焊接後有重複頂點的退化三角形）。這時第二次出現的三角形就是自己，相鄰表會加入自己兩次，與目前迴圈相同。
- 相容介面（task 1.3 的結果）：
  - `mesh.adj`：`_grow_patches()` 的 BFS 依序讀 `adj[f]`。改成 CSR 物件，`adj[f]` 回傳同內容、同順序的 list。
  - `mesh.edge_faces`：`_is_drill_patch_by_edges()` 用 `.get(key)` 查少數邊；`detect_concave_faces()` 依序走 `.values()`。改成相容物件，`.get(key)` 回傳 `[f0, f1]` 或 `None`，`.values()` 依「邊第一次出現」的順序產生 `(f0, f1)`，與 dict 插入順序相同。
  - 既有測試 `test_auto_orient_surg_guide_detect_concave_chunking.py` 自己用 dict 組 `edge_faces`。dict 仍可用。

### D5. BFS 長區

- 2026-11-30 使用者決定：不加入 numba 或 C++。真的需要時再確認。
- 作法（只用 Python）：
  - 讀 CSR 的 `indptr`、`indices`，先轉成 Python list，避免 numpy 單一元素存取的開銷。
  - `patch_id`、退化判斷也先轉成 Python list，BFS 結束後寫回 `mesh.patch_id`。
  - 夾角判斷先用 Python float（float64）算。結果與門檻差距小於 1e-6 時，改用原本的 float32 算式重算。float32 算式的誤差遠小於 1e-6，所以兩種算法的判斷一定相同。
- 不改固定種子語意、不改處理順序。
- 原型量測只快 1.0–1.3 倍。BFS 本身的 Python 迴圈仍是主要時間。

### D6. 範圍決定（task 1.2，2026-11-30）

量測見 `measurements.md`。轉向後的 5M：焊接＋相鄰表 53%、長平面區塊 31%、篩選 15%。

| 段落 | 決定 | 理由 |
|---|---|---|
| 焊接＋相鄰表（D3、D4） | 改 | 原型快 4.6–5.8 倍，結果完全相同 |
| 長平面區塊（D5） | 改成讀 CSR，加 float64 快速判斷 | 相鄰表改成 CSR 後一定要改讀法；不加 numba／C++，效益有限 |
| 篩選（含掃描線） | 這次不改 | 佔 15–18%，超過 10%，但原本沒有規劃；列為 Open Question |

## Risks / Trade-offs

- [相鄰表順序不同，造成 patch 三角形順序不同] → 測試比對 `adj` 逐元素相同、每個 patch 的 `faces` 清單相同。
- [記憶體尖峰] → 5M 面的邊陣列約 1500 萬列。用 int32／uint32，用完即釋放。量測峰值記憶體。
- [影響 auto-orient] → 用既有 `test_auto_orient_surg_guide_*.py` 確認 auto-orient 結果不變。`scripts/check_baseline.py` 預設模型在 `DS-Online/test-models/`，不得使用；改用真實手術導板檔。

## Migration Plan

- 純 agent 內部改動，隨 agent 發布。
- 回滾：還原 `_weld_and_build()`（與 `_grow_patches()`）的改動。

## Open Questions

1. ~~基準 5M 模型找到 0 個圓柱~~：已釐清。導板孔避讓假設模型已經擺好；照擺放結果轉向後，5M 找到 3 個，兩個真實導板找到 2、4 個。
2. ~~1M 面以上的真實導板檔~~：已補上 `Huge-face-model/` 的 1.3M、2.4M 加密導板。
3. ~~加入 numba 或 C++~~：2026-11-30 使用者決定先不加入，真的需要時再確認。
4. 篩選（含掃描線）佔 15–18%，要不要另開 change 處理？長平面區塊要不要改用 numba 或 C++？兩者已整理成提案：`6_Handoff/HANDOFF-guide-hole-keepout-next.md`（2026-11-30）。
