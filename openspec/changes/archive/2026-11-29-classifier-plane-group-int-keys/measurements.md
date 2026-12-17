# 量測：classifier-plane-group-int-keys

- 日期：2026-11-29。同一台機器，agent `.venv`（numpy 2.5.2）。
- 前：`feature/classifier-plane-int-keys` 的 `23bc33d`（等於 `dev` 加上本 change 的規劃文件）。後：本 change 的實作。
- 腳本與原始資料：`6_Handoff/b1-plane-int-keys-2026-11-29/`（`b1_compare.py`、`before.jsonl`、`after.jsonl`）。
- 時間取中位數：30 萬面以上的檔，`large_outer_flat_plane_stats` 跑 5 次、`classify_dental_model` 跑 3 次；其餘分別 3 次、1 次。

## 1. 分類結果

測試檔共 20 個（依 md5 去重）：

- `4_Resource/牙科模型檔/各模式基礎測試/` 的 13 個檔。
- `4_Resource/牙科模型檔/各模式更多測試/` 中路徑含「口掃」的檔，去重後多 6 個。其中 3 個是沒有底座的口掃檔，3 個是有底座的口掃檔。
- `4_Resource/Huge-face-model/TriangleStress_5M.stl`（合成檔）。

前後比對 `classify_dental_model`、8 種 target 的 `confirm_dental_model_type`、`large_outer_flat_plane_stats` 的回傳值：**20 個檔全部相同**。

口掃檔：
- 沒有底座的 5 個（基礎測試 2 個＋更多測試 3 個）：前後都判為 `intraoral_scan`，`confirm(intraoral_scan)` 為 `true`。
- 有底座的 5 個：前後都判為 `u_shaped_dental_model`，`confirm(intraoral_scan)` 為 `false`。
  - 其中 2 個和 `各模式基礎測試/U型/` 的檔內容相同，去重後列在那個路徑。

## 2. 時間（秒）

| 檔案 | 面數 | 判斷 | `large_outer_flat_plane_stats` 前 → 後 | `classify_dental_model` 前 → 後 |
|---|---:|---|---:|---:|
| 最大的口掃資料夾檔：`U型口掃檔_有生成基座/101236274_shell_occlusion_u.stl` | 367,506 | u_shaped_dental_model | 0.354 → 0.067 | 0.651 → 0.398 |
| 最大的未加底座口掃檔：`U型口掃檔/160786359_shell_occlusion_u.stl` | 316,857 | intraoral_scan | 0.291 → 0.051 | 0.444 → 0.171 |
| `U型口掃檔/160785513_shell_occlusion_u.stl` | 311,917 | intraoral_scan | 0.316 → 0.055 | 0.418 → 0.181 |
| `U型口掃檔/160942830_shell_occlusion_l.stl` | 305,836 | intraoral_scan | 0.305 → 0.049 | 0.447 → 0.181 |
| `口掃/160786359_shell_occlusion_l.stl` | 291,327 | intraoral_scan | 0.292 → 0.049 | 0.429 → 0.238 |
| `口掃/141046498_shell_occlusion_l.stl` | 281,479 | intraoral_scan | 0.256 → 0.050 | 0.467 → 0.203 |
| `咬合板/Splint01.stl` | 545,428 | splint | 0.544 → 0.126 | 5.136 → 4.241 |
| `TriangleStress_5M.stl`（合成） | 5,157,984 | surgical_guide | 5.763 → 1.239 | 51.135 → 46.643 |

其餘 12 個檔的 `large_outer_flat_plane_stats` 都快約 4.5–6.5 倍，完整數字見 `after.jsonl`。

## 3. 5M 只量分組這一步

| 步驟 | 前 | 後 |
|---|---:|---|
| 分組（float `np.unique(axis=0)` → int64 鍵 1D `np.unique`） | 4.589 | 0.402 |
| 整個 `large_outer_flat_plane_stats` | 5.763 | 1.254 |

design 的目標「5M 面的分組時間降到 1 秒以內」已達成。

## 4. 觀察

- 30 萬面左右的口掃檔：`large_outer_flat_plane_stats` 快約 5–6 倍，每檔省約 0.25 秒。
- 5M 的 `classify_dental_model` 仍要 46.6 秒，FlatPlane 只佔約 1.2 秒，大部分時間在其他特徵。這不在本 change 範圍。
