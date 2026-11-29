## Context

- 目前程式（`agent/model_classifier.py:231-245`）：
  - `qn = np.round(normals, 2)`，`qo = np.round(offsets / 0.2) * 0.2`。
  - `keys_matrix = np.column_stack([qn, qo])`，形狀 (M, 4)，float64。
  - `np.unique(keys_matrix, axis=0, return_inverse=True, return_counts=True)`。多欄 float 排序是主要耗時。
- 最大組的選擇不依賴 `np.unique` 的輸出順序：同面積時以 `first_seen`（組內最小的三角形索引）決勝。所以只要「哪些三角形同組」不變，結果就不變。
- 交接文件 `6_Handoff/HANDOFF-auto-support-preflight-perf.md` 寫「float `unique(axis=0)` 會把 `-0.0` 與 `0.0` 分成不同組」。2026-11-29 在 agent 的 `.venv`（numpy 2.5.2）實測：`np.unique(axis=0)` 會把 `-0.0` 和 `0.0` 合成同一組。交接文件的描述和目前環境不符。
- `requirements.txt` 沒有固定 numpy 版本。

## Goals / Non-Goals

**Goals:**

- 5M 面的分組時間降到 1 秒以內。
- 「哪些三角形同組」與目前 numpy 2.5.2 的行為完全相同，所以 `classify_dental_model` 與 `confirm_dental_model_type` 的結果不變。

**Non-Goals:**

- 不改量化精度（法向量 0.01、偏移 0.2 mm）與任何分類門檻。
- 不處理 design 以外的特徵（PCA、開放邊界）。

## Decisions

### D1. 整數鍵的算法

- `kn = np.rint(normals * 100).astype(np.int64)`，每個分量在 [-100, 100]。
- `ko = np.rint(offsets / 0.2).astype(np.int64)`。
- 打包：`key = ((kn0 + 100) * 201 + (kn1 + 100)) * 201 + (kn2 + 100)`，再 `key = key * K + (ko - ko.min())`，K 取 `ko.max() - ko.min() + 1`。溢位檢查：`201³ × K` 必須小於 2⁶³，否則改走 D3 的 float 路徑。
- `np.unique(key, return_inverse=True, return_counts=True)` 是 1D int64 排序，比多欄 float 快很多。
- 等價理由：
  - `np.round(x, 2)` 等於 `rint(x × 100) / 100`。不同整數除以 100 得到不同 float，相同整數得到相同 float。
  - `np.round(o / 0.2) × 0.2` 同理。
  - 整數沒有 `-0`，所以 `-0.0` 和 `0.0` 合成同一組，與 numpy 2.5.2 的現況相同。

### D2. 使用者決定：分組結果維持和現在相同

- 2026-11-29 使用者選擇「維持現有語意，分類結果和現在相同」。
- 實測現況是 `-0.0` 和 `0.0` 同組，所以整數鍵不需要另外用 `signbit` 區分正負零。
- 好處：分組不再依賴 numpy 版本的 float 比較細節，結果更穩定。

### D3. 非有限值走舊路徑

- 法向量或偏移含 NaN 或 Inf 時（例如含 NaN 座標的三角形），`rint` 轉 int64 的結果未定義。
- 這時改用目前的 float `np.unique(axis=0)`，行為與本次變更前相同。
- 溢位檢查失敗時同樣走這條路。

## Risks / Trade-offs

- [不同 numpy 版本的 float `unique` 對 `-0.0` 處理不同] → 本次以 numpy 2.5.2 為基準。新增測試固定「`-0.0` 與 `0.0` 同組」，未來升降 numpy 也能發現差異。
- [`rint` 與 `np.round` 的 half-to-even 規則不同] → 兩者都是 round-half-to-even（`np.round` 內部即 `rint(x × 10^d) / 10^d`）。用隨機與邊界值（x.xx5）測試比對分組。
- [打包溢位] → D1 的溢位檢查；牙科模型尺寸下 K 約數千，遠低於上限。

## Migration Plan

- 純 agent 內部改動，隨 agent 發布。
- 回滾：還原 `large_outer_flat_plane_stats()` 的分組區塊。

## Open Questions

（無）
